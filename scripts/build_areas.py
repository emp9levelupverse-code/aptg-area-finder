"""Build site/data/areas.json from the India Post directory, PIN boundaries and a WorldPop raster.

    python scripts/build_areas.py
    python scripts/build_areas.py --directory data_raw/pincode_directory.csv \
        --boundaries data_raw/pincode_boundaries.geojson \
        --raster data_raw/ind_pop_2026_CN_100m_R2025A_v1.tif

Steps
  1. Load the post-office directory, keep Andhra Pradesh + Telangana.
  2. Load PIN boundaries, keep PINs 50xxxx-53xxxx, fix geometries, dissolve to one shape per PIN.
  3. Crop the raster to the AP+TG bounding box (windowed read; the 700 MB national file
     becomes a ~100-200 MB local file that is reused on later runs).
  4. Zonal sum of people per PIN polygon (rasterstats).
  5. Write a compact areas.json and print a sanity-check summary.

Only area-level data is kept: office names, PINs, districts and population counts. No personal data.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import from_bounds
from rasterstats import zonal_stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gov_projection import SOURCE as GOV_SOURCE, calibrated_raster  # noqa: E402
from sources import PIN_PREFIXES, POP_YEAR, RAW, SITE_DATA, SOURCES, STATES, WORK  # noqa: E402

AREA_CRS = "EPSG:32644"  # UTM 44N: good enough for km² over AP/TG (76.7-84.8°E)

# ---------------------------------------------------------------- 1. directory

COLUMN_ALIASES = {
    "office": ["officename", "office", "postofficename", "poname", "name"],
    "pin": ["pincode", "pin", "pin_code", "postalcode"],
    "office_type": ["officetype", "type", "potype"],
    "delivery": ["delivery", "deliverystatus", "deliverystat"],
    "district": ["district", "districtname", "districtsname"],
    "division": ["divisionname", "division"],
    "state": ["statename", "state", "circlename"],
}
OFFICE_SUFFIX = re.compile(r"\s+(B\.?\s?O|S\.?\s?O|H\.?\s?O)\.?\s*$", re.I)


def _norm(c: str) -> str:
    return re.sub(r"[^a-z]", "", c.lower())


def _pick_columns(df: pd.DataFrame) -> dict[str, str]:
    by_norm = {_norm(c): c for c in df.columns}
    picked = {}
    for want, aliases in COLUMN_ALIASES.items():
        for a in aliases:
            if _norm(a) in by_norm:
                picked[want] = by_norm[_norm(a)]
                break
    missing = {"office", "pin"} - picked.keys()
    if missing:
        raise SystemExit(f"Directory file is missing column(s) {missing}. Columns found: {list(df.columns)}")
    return picked


def _clean_pin(s: pd.Series) -> pd.Series:
    return s.astype(str).str.extract(r"(\d{6})", expand=False)


def _title(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip().str.title()


def fetch_directory_api(resource: str, api_key: str) -> pd.DataFrame:
    """Optional: pull AP + TG records from the data.gov.in API (needs a free API key)."""
    import requests

    rows = []
    for state in STATES:
        offset = 0
        while True:
            r = requests.get(
                f"https://api.data.gov.in/resource/{resource}",
                params={"api-key": api_key, "format": "json", "limit": 1000, "offset": offset,
                        "filters[statename]": state},
                timeout=60,
            )
            r.raise_for_status()
            recs = r.json().get("records", [])
            rows += recs
            print(f"  api {state}: {offset + len(recs)} records", end="\r")
            if len(recs) < 1000:
                break
            offset += 1000
        print()
    if not rows:
        raise SystemExit("API returned no records; check the resource id and API key.")
    return pd.DataFrame(rows)


def load_directory(df: pd.DataFrame) -> pd.DataFrame:
    cols = _pick_columns(df)
    out = pd.DataFrame({k: df[v] for k, v in cols.items()})
    out["pin"] = _clean_pin(out["pin"])
    out = out.dropna(subset=["pin"])

    in_prefix = out["pin"].str[:2].isin(PIN_PREFIXES)
    if "state" in out:
        state_raw = out["state"].fillna("").astype(str).str.upper().str.strip()
        in_states = state_raw.isin(STATES.keys())
        odd = out[in_prefix & ~in_states]
        if len(odd):
            print(f"  note: {len(odd)} rows with PIN 50-53 are filed under other states "
                  f"({odd['state'].value_counts().head(5).to_dict()}); dropped.")
        keep = out[in_states].copy()
        st = state_raw[in_states]
    else:
        print("  note: no state column; selecting AP/TG by PIN prefix 50-53")
        keep = out[in_prefix].copy()
        st = pd.Series("", index=keep.index)
    if st.eq("TELANGANA").any():
        # Current directory: trust its state column (a few 507xxx offices moved to AP in 2014).
        keep["state"] = st.map(STATES)
    else:
        # Pre-2014 snapshot or no state column: PIN prefix 50 ~ Telangana.
        print("  note: no TELANGANA rows in this file (old snapshot?); splitting states by PIN prefix 50")
        keep["state"] = np.where(keep["pin"].str.startswith("50"), "Telangana", "Andhra Pradesh")
    keep["office"] = _title(keep["office"].astype(str).str.replace(OFFICE_SUFFIX, "", regex=True))
    keep["district"] = _title(keep.get("district", pd.Series("", index=keep.index)))
    keep["office_type"] = keep.get("office_type", pd.Series("", index=keep.index)).fillna("").astype(str).str.upper().str.strip()
    keep["delivery"] = _title(keep.get("delivery", pd.Series("", index=keep.index)))
    # Postal division ~ the main city/town the area belongs to ("Rajahmundry Division" -> "Rajahmundry").
    div = keep.get("division", pd.Series("", index=keep.index)).fillna("").astype(str)
    keep["city"] = _title(div.str.replace(r"(?i)\s*(postal\s*)?division\s*$", "", regex=True))
    bad = ~keep["pin"].str[:2].isin(PIN_PREFIXES)
    if bad.any():
        print(f"  note: dropped {bad.sum()} rows with placeholder / out-of-range PINs {sorted(keep.loc[bad, 'pin'].unique())[:5]}")
    keep = keep[~bad & keep["office"].ne("")].drop_duplicates(subset=["office", "pin"])
    return keep[["state", "district", "city", "office", "pin", "office_type", "delivery"]].sort_values(["state", "district", "office"])


# ---------------------------------------------------------------- 2. boundaries

def _read_vector(path: Path) -> gpd.GeoDataFrame:
    p = str(path)
    if p.lower().endswith((".parquet", ".geoparquet")):
        return gpd.read_parquet(path)
    if p.lower().endswith(".zip"):
        p = f"zip://{p}"
    return gpd.read_file(p)


def _detect_pin_column(gdf: gpd.GeoDataFrame) -> str:
    best, best_hits = None, 0
    for c in gdf.columns:
        if c == gdf.geometry.name:
            continue
        hits = gdf[c].astype(str).str.fullmatch(r"\s*\d{6}(\.0+)?\s*").sum()
        bonus = 1.5 if re.search(r"pin|postal|zip", c, re.I) else 1.0
        if hits * bonus > best_hits:
            best, best_hits = c, hits * bonus
    if not best:
        raise SystemExit(f"No 6-digit PIN column found in boundary file. Columns: {list(gdf.columns)}")
    return best


def load_boundaries(path: Path, pin_col: str | None) -> gpd.GeoDataFrame:
    gdf = _read_vector(path)
    if gdf.crs is None:
        print("  boundary file has no CRS; assuming EPSG:4326")
        gdf = gdf.set_crs("EPSG:4326")
    col = pin_col or _detect_pin_column(gdf)
    print(f"  {len(gdf)} features, PIN column = {col!r}, CRS = {gdf.crs.to_string()}")
    gdf = gdf.assign(pin=_clean_pin(gdf[col]))[["pin", "geometry"]].dropna(subset=["pin"])
    gdf = gdf[gdf["pin"].str[:2].isin(PIN_PREFIXES)]
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    gdf["geometry"] = gdf.geometry.make_valid()
    gdf = gdf.dissolve(by="pin", as_index=False)
    return gdf


def overlap_ratio(gdf: gpd.GeoDataFrame) -> float:
    g = gdf.to_crs(AREA_CRS)
    geoms = g.geometry.make_valid().buffer(0)
    total = geoms.area.sum()
    try:
        union = geoms.union_all().area
    except Exception as e:  # GEOS topology errors on messy source polygons: report, don't abort
        print(f"  (overlap check skipped: {e})")
        return float("nan")
    return max(0.0, (total - union) / total) if total else 0.0


# ---------------------------------------------------------------- 3. raster crop

def crop_raster(src_path: Path, bounds_wgs84: tuple[float, float, float, float], out_path: Path) -> Path:
    if out_path.exists() and out_path.stat().st_mtime > src_path.stat().st_mtime:
        print(f"  reusing {out_path.name}")
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(src_path) as src:
        b = bounds_wgs84
        if src.crs and src.crs.to_epsg() != 4326:
            from rasterio.warp import transform_bounds
            b = transform_bounds("EPSG:4326", src.crs, *b)
        pad = 0.05 if src.crs is None or src.crs.is_geographic else 5000
        win = from_bounds(b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad, src.transform)
        win = win.round_offsets().round_lengths().intersection(
            rasterio.windows.Window(0, 0, src.width, src.height))
        data = src.read(1, window=win)
        prof = src.profile | {
            "height": data.shape[0], "width": data.shape[1],
            "transform": src.window_transform(win),
            "compress": "deflate", "predictor": 3 if data.dtype.kind == "f" else 2,
            "tiled": True, "blockxsize": 512, "blockysize": 512, "BIGTIFF": "IF_SAFER",
        }
        with rasterio.open(out_path, "w", **prof) as dst:
            dst.write(data, 1)
    print(f"  cropped -> {out_path.name} ({data.shape[1]}x{data.shape[0]} px, "
          f"{out_path.stat().st_size / 2**20:.0f} MB)")
    return out_path


# ---------------------------------------------------------------- 4. zonal stats

def zonal_sum(gdf: gpd.GeoDataFrame, raster: Path) -> np.ndarray:
    with rasterio.open(raster) as src:
        crs, nodata = src.crs, src.nodata
    g = gdf.to_crs(crs) if crs else gdf
    stats = zonal_stats(g.geometry, str(raster), stats=["sum", "count"], nodata=nodata, all_touched=False)
    sums = np.array([s["sum"] or 0.0 for s in stats], dtype=float)
    # Polygons smaller than a pixel catch no pixel centre: retry those with all_touched.
    tiny = [i for i, s in enumerate(stats) if not s["count"]]
    if tiny:
        retry = zonal_stats(g.geometry.iloc[tiny], str(raster), stats=["sum"], nodata=nodata, all_touched=True)
        for i, s in zip(tiny, retry):
            sums[i] = s["sum"] or 0.0
    return sums


# ---------------------------------------------------------------- 5. output

def build_json(dirx: pd.DataFrame, pins: pd.DataFrame, meta: dict) -> dict:
    states = sorted(dirx["state"].unique())
    districts = sorted(dirx["district"].unique())
    types = sorted(dirx["office_type"].unique())
    deliv = sorted(dirx["delivery"].unique())
    cities = sorted(dirx["city"].unique())
    ci = {c: i for i, c in enumerate(cities)}
    si, di = {s: i for i, s in enumerate(states)}, {d: i for i, d in enumerate(districts)}
    ti, vi = {t: i for i, t in enumerate(types)}, {d: i for i, d in enumerate(deliv)}
    rows = [[si[r.state], di[r.district], ci[r.city], r.office, r.pin, ti[r.office_type], vi[r.delivery]]
            for r in dirx.itertuples()]

    def num(v, nd=0):
        return None if v is None or pd.isna(v) else (round(float(v), nd) if nd else int(round(float(v))))

    pin_obj = {}
    for r in pins.itertuples():
        pin_obj[r.pin] = {"pop": num(r.pop), "km2": num(r.area_km2, 2), "dens": num(r.density)}
    return {
        "meta": meta,
        "lookup": {"state": states, "district": districts, "city": cities, "office_type": types, "delivery": deliv},
        "row_fields": ["state", "district", "city", "office", "pin", "office_type", "delivery"],
        "rows": rows,
        "pins": pin_obj,
    }


def summarise(dirx: pd.DataFrame, pins: pd.DataFrame) -> None:
    # A PIN can (rarely) appear under two districts; assign it to its most common state/district.
    owner = (dirx.groupby("pin")[["state", "district"]].agg(lambda s: s.mode().iat[0]))
    names = dirx.groupby("pin")["office"].apply(lambda s: ", ".join(sorted(s)))
    p = pins.set_index("pin").join(owner, how="right").join(names)
    print("\n================ SUMMARY ================")
    print(f"{'State':16}{'PINs':>8}{'w/ boundary':>13}{'est. population':>18}")
    for st, g in p.groupby("state"):
        print(f"{st:16}{len(g):>8}{g['pop'].notna().sum():>13}{g['pop'].sum():>18,.0f}")
    print(f"{'TOTAL':16}{len(p):>8}{p['pop'].notna().sum():>13}{p['pop'].sum():>18,.0f}")
    print("\nTop 20 PIN codes by estimated population")
    top = p.dropna(subset=["pop"]).sort_values("pop", ascending=False).head(20)
    for pin, r in top.iterrows():
        dens = f"{r['density']:,.0f}/km2" if pd.notna(r["density"]) else ""
        print(f"  {pin}  {r['pop']:>10,.0f}  {dens:>12}  {r['state'][:9]:9}  {r['district'][:18]:18}  {r['office'][:60]}")
    print("=========================================")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--directory", type=Path, default=SOURCES["pincode_directory"]["dest"])
    ap.add_argument("--api", action="store_true",
                    help="fetch the directory from the data.gov.in API instead (env DATA_GOV_IN_API_KEY)")
    ap.add_argument("--api-resource", default="5c2f62fe-5afa-4119-a499-fec9d604d5bd")
    ap.add_argument("--boundaries", type=Path, default=SOURCES["boundaries"]["dest"])
    ap.add_argument("--pin-column", help="PIN attribute in the boundary file (auto-detected if omitted)")
    ap.add_argument("--raster", type=Path, default=SOURCES["worldpop"]["dest"])
    ap.add_argument("--population-label", default=GOV_SOURCE)
    ap.add_argument("--boundary-label", default="India Post delivery-office PIN boundaries (data.gov.in)", help="text shown on the site for the boundary source")
    ap.add_argument("--out", type=Path, default=SITE_DATA)
    ap.add_argument("--sample", action="store_true", help="mark output as synthetic sample data")
    a = ap.parse_args()

    print("1/5 Post-office directory")
    if a.api:
        key = os.environ.get("DATA_GOV_IN_API_KEY")
        if not key:
            raise SystemExit("Set DATA_GOV_IN_API_KEY (free key from data.gov.in -> My Account).")
        raw = fetch_directory_api(a.api_resource, key)
        RAW.mkdir(exist_ok=True)
        raw.to_csv(a.directory, index=False)
    else:
        if not a.directory.exists():
            raise SystemExit(f"Missing {a.directory}. See README -> 'Get the data'.")
        raw = None
        for enc in ("utf-8-sig", "latin-1"):
            try:
                raw = pd.read_csv(a.directory, dtype=str, encoding=enc)
                break
            except UnicodeDecodeError:
                continue
    dirx = load_directory(raw)
    print(f"  {len(dirx)} offices, {dirx['pin'].nunique()} PINs "
          f"({dirx.groupby('state')['pin'].nunique().to_dict()})")

    print("2/5 PIN boundaries")
    if not a.boundaries.exists():
        raise SystemExit(f"Missing {a.boundaries}. See README -> 'Get the data'.")
    bnd = load_boundaries(a.boundaries, a.pin_column)
    dir_pins, bnd_pins = set(dirx["pin"]), set(bnd["pin"])
    no_shape = sorted(dir_pins - bnd_pins)
    no_office = sorted(bnd_pins - dir_pins)
    print(f"  {len(bnd)} PIN polygons in AP/TG range; "
          f"{len(dir_pins & bnd_pins)}/{len(dir_pins)} directory PINs have a boundary")
    if no_shape:
        print(f"  {len(no_shape)} directory PINs have NO boundary (new PINs => boundaries may be outdated; "
              f"or non-delivery/PO-box PINs): {no_shape[:15]}{' ...' if len(no_shape) > 15 else ''}")
    if no_office:
        print(f"  {len(no_office)} boundary PINs are not in the directory (retired/renumbered?): "
              f"{no_office[:15]}{' ...' if len(no_office) > 15 else ''}")
    ov = overlap_ratio(bnd)
    if ov == ov:  # not NaN
        print(f"  polygon overlap: {ov:.2%} of total area {'(OK)' if ov < 0.01 else '(HIGH: population double-counted there)'}")
    bnd = bnd[bnd["pin"].isin(dir_pins)].reset_index(drop=True)

    print("3/5 Crop raster to AP + TG")
    bounds = tuple(bnd.to_crs("EPSG:4326").total_bounds)
    if not a.raster.exists():
        raise SystemExit(f"Missing raster {a.raster}. Run: python scripts/download.py worldpop")
    tag = "_".join(f"{b:.2f}" for b in bounds)  # cache key: re-crop if the boundary extent changes
    pop_r = crop_raster(a.raster, bounds, WORK / f"aptg_{tag}_{a.raster.name}")

    print("4/5 Zonal statistics")
    # Anchor to government figures: Census 2011 mandal counts x official state growth (see gov_projection.py).
    if (RAW / "SubDistricts_2011.parquet").exists() and not a.sample:
        year = int(m.group(1)) if (m := re.search(r"_(\d{4})_", a.raster.name)) else POP_YEAR
        pop_r = calibrated_raster(pop_r, year, WORK, RAW)
    bnd["pop"] = zonal_sum(bnd, pop_r)
    bnd["area_km2"] = bnd.to_crs(AREA_CRS).area / 1e6
    bnd["density"] = bnd["pop"] / bnd["area_km2"].where(bnd["area_km2"] > 0)
    pins = pd.DataFrame(bnd.drop(columns="geometry"))
    WORK.mkdir(exist_ok=True)
    pins.to_csv(WORK / "pin_population.csv", index=False)

    print("5/5 Write areas.json")
    meta = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "population_source": a.population_label,
        "population_year": int(m.group(1)) if (m := re.search(r"_(\d{4})_", a.raster.name)) else None,
        "boundary_source": a.boundary_label or a.boundaries.name,
        "directory_source": "India Post, All India Pincode Directory (data.gov.in, GODL)",
        "offices": int(len(dirx)),
        "pins": int(dirx["pin"].nunique()),
        "pins_with_population": int(pins["pop"].notna().sum()),
    }
    if a.sample:
        meta["sample"] = True
    doc = build_json(dirx, pins, meta)
    dirx.merge(pins[["pin", "pop"]], on="pin", how="left").to_csv(WORK / "pin_areas.csv", index=False)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"  wrote {a.out} ({a.out.stat().st_size / 1024:.0f} KB)")

    summarise(dirx, pins)
    return 0


if __name__ == "__main__":
    sys.exit(main())
