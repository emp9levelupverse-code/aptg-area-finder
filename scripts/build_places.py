"""People counts for every district, mandal, city/town, ward and village in Andhra Pradesh + Telangana.

    python scripts/build_places.py            # after build_areas.py (reuses its cropped raster)

Inputs (data_raw/, see README "Get the data"):
  SubDistricts_2011.parquet   Census 2011 mandal boundaries + official population   (Census of India)
  Districts_2011.parquet      Census 2011 district boundaries + official population (Census of India)
  Census_Villages.parquet     Census 2011 village boundaries + official population  (Census of India)
  SBM_Wards.parquet           Ward boundaries of urban local bodies                 (Swachh Bharat Mission, MoHUA)
  SBM_ULBs.parquet            City / town boundaries (Telangana subset)             (Swachh Bharat Mission, MoHUA)
  ind_pop_<year>_CN_100m_R2025A_v1.tif   WorldPop current-year estimate

Every place gets two numbers where available:
  census2011  official Census of India 2011 count (districts, mandals, villages)
  people      current estimate = WorldPop people summed inside the place's boundary

Output: site/data/places.json and site/data/ap-tg-all-areas.csv (every place in one CSV).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_areas import crop_raster, zonal_sum  # noqa: E402
from gov_projection import SOURCE as GOV_SOURCE, calibrated_raster, official_total  # noqa: E402
from sources import POP_YEAR, RAW, ROOT, SOURCES, WORK  # noqa: E402

SITE = ROOT / "site" / "data"
# Districts of undivided Andhra Pradesh that formed Telangana in 2014 (Census 2011 names and spellings).
TG_2011 = {"adilabad", "nizamabad", "karimnagar", "medak", "hyderabad", "rangareddi", "ranga reddy", "rangareddy",
           "mahbubnagar", "mahabubnagar", "nalgonda", "warangal", "khammam"}
DISTRICT_FIX = {
    "Rangareddi": "Ranga Reddy", "Rangareddy": "Ranga Reddy", "Mahbubnagar": "Mahabubnagar",
    "Cuddapah": "Kadapa (Y.S.R.)", "Y.S.R.": "Kadapa (Y.S.R.)", "Ysr": "Kadapa (Y.S.R.)",
    "Sri Potti Sriramulu Nellore": "Nellore", "Spsr Nellore": "Nellore", "Visakhapatanam": "Visakhapatnam",
    "Medchalmalkajgiri": "Medchal-Malkajgiri", "Medchal Malkajgiri": "Medchal-Malkajgiri",
    "Jangoan": "Jangaon", "Warangal (Urban)": "Warangal Urban", "Praksam": "Prakasam",
    "Medchal-Malkajgiri": "Medchal-Malkajgiri", "Medchal - Malkajgiri": "Medchal-Malkajgiri",
}
CITY_FIX = {
    "Gvmc": "Greater Visakhapatnam Municipal Corporation (GVMC)",
    "Greater Hyderabad Municipal Corporation": "Greater Hyderabad Municipal Corporation (GHMC)",
    "Vmc": "Vijayawada Municipal Corporation", "Gmc": "Guntur Municipal Corporation",
}


def city_key(s: str) -> str:
    """'Greater Hyderabad Municipal Corporation (GHMC)' and 'GREATER HYDERABAD' -> 'hyderabad'."""
    s = re.sub(r"\(.*?\)", " ", str(s).lower())
    s = re.sub(r"\b(greater|municipal|corporation|municipality|nagar panchayat|cantonment board)\b", " ", s)
    return re.sub(r"[^a-z]", "", s)


def city(s) -> str:
    s = clean(s)
    s = re.sub(r"\s*\((M|Np|NP|MC|M Corp|TP|Mc|Tp)\)\s*$", "", s)
    return CITY_FIX.get(s, s)


def clean(s) -> str:
    s = re.sub(r"\s+", " ", str(s if s is not None else "")).strip(" -,.")
    if s.lower() in ("nan", "none"):
        return ""
    if s.isupper() or s.islower():
        s = s.title()
    return s


def district(s) -> str:
    s = clean(s)
    return DISTRICT_FIX.get(s, s)


def state_of(s) -> str:
    s = str(s).upper()
    if "TELANGANA" in s:
        return "Telangana"
    if "ANDHRA" in s:
        return "Andhra Pradesh"
    return ""


def people(gdf: gpd.GeoDataFrame, raster: Path, label: str) -> pd.Series:
    """People inside each shape, from the government-anchored raster."""
    print(f"  zonal sums: {len(gdf):,} {label} ...", flush=True)
    g = gdf.copy()
    g["geometry"] = g.geometry.make_valid()
    return pd.Series(zonal_sum(g, raster), index=gdf.index).round().astype("int64")


def fill_district(gdf: gpd.GeoDataFrame, districts: gpd.GeoDataFrame) -> None:
    """Fill blank district names from the Census district the shape's centre falls in."""
    miss = gdf["district"].eq("")
    if not miss.any():
        return
    pts = gpd.GeoDataFrame(geometry=gdf.loc[miss].to_crs("EPSG:32644").representative_point().to_crs(districts.crs),
                           index=gdf.index[miss])
    j = gpd.sjoin(pts, districts[["district", "geometry"]], how="left", predicate="within")
    gdf.loc[miss, "district"] = j.groupby(level=0)["district"].first().reindex(gdf.index[miss]).fillna("").values


def main() -> int:
    raster_src = SOURCES["worldpop"]["dest"]
    if not raster_src.exists():
        raise SystemExit(f"Missing {raster_src}. Run: python scripts/download.py worldpop")

    print("1/6 Census 2011 mandals")
    md = gpd.read_parquet(RAW / "SubDistricts_2011.parquet")
    md = md[md["stname"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].copy()
    md["state"] = md["stname"].map(state_of)
    md["district"] = md["dtname"].map(district)
    md["mandal"] = md["sdtname"].map(clean)
    md["census2011"] = md["Tot_pop"].astype("int64")

    bounds = tuple(md.to_crs("EPSG:4326").total_bounds)
    tag = "_".join(f"{b:.2f}" for b in bounds)
    raster = crop_raster(raster_src, bounds, WORK / f"aptg_{tag}_{raster_src.name}")
    year = int(m.group(1)) if (m := re.search(r"_(\d{4})_", raster_src.name)) else POP_YEAR
    raster = calibrated_raster(raster, year, WORK, RAW)
    md["people"] = people(md, raster, "mandals")

    print("2/6 Census 2011 districts")
    dt = gpd.read_parquet(RAW / "Districts_2011.parquet")
    dt = dt[dt["stname"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].copy()
    dt["state"] = dt["dtname"].str.lower().map(lambda n: "Telangana" if n in TG_2011 else "Andhra Pradesh")
    dt["district"] = dt["dtname"].map(district)
    dt["census2011"] = dt["TOT_P"].astype("int64")
    dt["people"] = people(dt, raster, "districts")

    print("3/6 Census 2011 villages")
    vl = gpd.read_parquet(RAW / "Census_Villages.parquet",
                          columns=["stname", "dtname", "sdtname", "vilname", "t_pop2011", "geometry"])
    vl = vl[vl["stname"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].copy()
    vl["state"] = vl["stname"].map(state_of)
    vl["district"] = vl["dtname"].map(district)
    vl["mandal"] = vl["sdtname"].map(clean)
    vl["village"] = vl["vilname"].map(clean)
    vl["census2011"] = vl["t_pop2011"].fillna(0).astype("int64")
    vl = vl[vl["village"].ne("")]
    vl["people"] = people(vl, raster, "villages")

    print("4/6 City / town wards (Swachh Bharat Mission)")
    wd = gpd.read_parquet(RAW / "SBM_Wards.parquet",
                          columns=["statename", "districtname", "ulbname", "ulbcode", "wardname", "wardcode", "geometry"])
    wd = wd[wd["statename"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].copy()
    wd["state"] = wd["statename"].map(state_of)
    wd["district"] = wd["districtname"].map(district)
    wd["city"] = wd["ulbname"].map(city)
    wd["ward_no"] = pd.to_numeric(wd["wardcode"], errors="coerce").astype("Int64")
    wd["ward"] = wd["wardname"].map(clean)
    numeric = wd["ward"].str.fullmatch(r"(?i)(ward\s*(no\.?)?\s*)?\d+") | wd["ward"].eq("")
    wd.loc[numeric, "ward"] = "Ward " + wd.loc[numeric, "ward_no"].astype(str).str.replace("<NA>", "?")
    wd = wd[wd["geometry"].notna() & ~wd.geometry.is_empty]
    wd = wd.drop_duplicates(subset=["state", "city", "ward_no", "ward"])
    # A district name is missing on some rows; borrow the city's most common one.
    common = wd[wd["district"].ne("")].groupby("city")["district"].agg(lambda s: s.mode().iat[0])
    wd.loc[wd["district"].eq(""), "district"] = wd.loc[wd["district"].eq(""), "city"].map(common).fillna("")
    wd = wd.to_crs("EPSG:4326")
    fill_district(wd, dt.to_crs("EPSG:4326"))
    wd["people"] = people(wd, raster, "wards")

    print("5/6 Cities and towns")
    ct = wd.dissolve(by=["state", "city"], as_index=False, aggfunc={"district": lambda s: s.mode().iat[0],
                                                                    "ward": "count"})
    ct = ct.rename(columns={"ward": "wards"})
    ulb = gpd.read_parquet(RAW / "SBM_ULBs.parquet")
    ulb = ulb[ulb["stnm"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].copy()
    ulb["state"] = ulb["stnm"].map(state_of)
    ulb["city"] = ulb["ulbnm"].map(city)
    ulb["district"] = ulb["distnm"].map(district)
    ulb = ulb[ulb["city"].ne("")].to_crs(ct.crs)
    ulb["key"] = ulb["state"] + "|" + ulb["city"].map(city_key)
    ct["key"] = ct["state"] + "|" + ct["city"].map(city_key)
    # Prefer the official city outline where there is one (ward files can miss wards, e.g. 5 of GHMC's).
    outline = ulb.drop_duplicates("key").set_index("key").geometry
    has = ct["key"].isin(outline.index)
    ct.loc[has, "geometry"] = ct.loc[has, "key"].map(outline).values
    print(f"  {has.sum()} cities use the official city outline, {(~has).sum()} are built from their wards")
    extra = ulb[~ulb["key"].isin(ct["key"])].drop_duplicates("key").assign(wards=0)
    ct = pd.concat([ct, extra[["state", "city", "district", "wards", "key", "geometry"]]], ignore_index=True)
    ct = gpd.GeoDataFrame(ct.drop(columns="key"), geometry="geometry", crs=wd.crs)
    fill_district(ct, dt.to_crs(ct.crs))
    ct["people"] = people(ct, raster, "cities/towns")

    print("6/6 Write")
    gen = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    doc = {
        "meta": {"generated": gen, "people_year": year, "calibration": GOV_SOURCE,
                 "official_totals": {st: official_total(st, year) for st in ("Andhra Pradesh", "Telangana")}},
        "districts": dt.sort_values(["state", "district"])[["state", "district", "census2011", "people"]].values.tolist(),
        "mandals": md.sort_values(["state", "district", "mandal"])[["state", "district", "mandal", "census2011", "people"]].values.tolist(),
        "cities": ct.sort_values(["state", "people"], ascending=[True, False])[["state", "district", "city", "wards", "people"]].values.tolist(),
        "wards": wd.sort_values(["state", "city", "ward_no"])[["state", "district", "city", "ward_no", "ward", "people"]]
                   .astype(object).where(lambda x: x.notna(), None).values.tolist(),
        "villages": vl.sort_values(["state", "district", "mandal", "village"])[["state", "district", "mandal", "village", "census2011", "people"]].values.tolist(),
    }
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "places.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"), default=int), encoding="utf-8")
    print(f"  wrote {SITE / 'places.json'} ({(SITE / 'places.json').stat().st_size / 2**20:.1f} MB)")

    # One CSV with every place, for the "full list" download.
    def frame(df, level, cols):
        f = pd.DataFrame({"Level": level, "State": df["state"], "District": df["district"]})
        for k, v in cols.items():
            f[k] = df[v] if v in df else ""
        return f
    parts = [
        frame(dt, "District", {"People (Census 2011)": "census2011", "People (estimated now)": "people"}),
        frame(md, "Mandal", {"Mandal": "mandal", "People (Census 2011)": "census2011", "People (estimated now)": "people"}),
        frame(ct, "City / town", {"City / town": "city", "People (estimated now)": "people"}),
        frame(wd, "Ward", {"City / town": "city", "Ward no.": "ward_no", "Area / ward / village": "ward", "People (estimated now)": "people"}),
        frame(vl, "Village", {"Mandal": "mandal", "Area / ward / village": "village", "People (Census 2011)": "census2011", "People (estimated now)": "people"}),
    ]
    areas = WORK / "pin_areas.csv"
    if areas.exists():
        pa = pd.read_csv(areas, dtype={"pin": str})
        parts.append(pd.DataFrame({"Level": "Post office area", "State": pa["state"], "District": pa["district"],
                                   "City / town": pa["city"], "Area / ward / village": pa["office"],
                                   "PIN code": pa["pin"], "People (estimated now)": pa["pop"].round().astype("Int64"),
                                   "Note": "people = whole PIN code"}))
    cols = ["Level", "State", "District", "Mandal", "City / town", "Ward no.", "Area / ward / village", "PIN code",
            "People (Census 2011)", "People (estimated now)", "Note"]
    allp = pd.concat(parts, ignore_index=True).reindex(columns=cols)
    allp.to_csv(SITE / "ap-tg-all-areas.csv", index=False, encoding="utf-8-sig")
    print(f"  wrote {SITE / 'ap-tg-all-areas.csv'} ({len(allp):,} rows)")

    print("\n================ CHECK ================")
    print("Census 2011 totals (official) vs people now (estimate), by state:")
    by = md.groupby("state")[["census2011", "people"]].sum()
    print(by.to_string(formatters={c: "{:,.0f}".format for c in by.columns}))
    print(f"\nPlaces: {len(dt)} districts (2011), {len(md)} mandals, {len(ct)} cities/towns, "
          f"{len(wd):,} wards, {len(vl):,} villages")
    print("\nTop 15 cities / towns by people now:")
    for r in ct.sort_values("people", ascending=False).head(15).itertuples():
        print(f"  {r.people:>12,}  {r.state[:9]:9}  {r.district[:20]:20}  {r.city}  ({r.wards} wards)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
