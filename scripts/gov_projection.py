"""Government-anchored people estimates.

Method (every number traces back to a Government of India figure):
  1. Start from Census of India 2011 counts: every village its own count (Census_Villages), and the rest of each
     mandal (its towns and cities) the mandal count minus its villages (SubDistricts_2011, Tot_pop).
  2. Correct the WorldPop map against those counts, zone by zone: factor = census count / the map's people in
     that zone in its earliest year (2015, the closest to the census).
  3. Apply each zone's factor to the map for the target year. Places that grew fast since (e.g. Hyderabad's
     outer towns) keep their growth; places that emptied keep their decline.
  4. Scale each state so its total equals the official projection for the year:
     "Population Projections for India and States 2011-2036", Report of the Technical Group on Population
     Projections, National Commission on Population, MoHFW, July 2020, Table 21 (1 March, '000).

The result is a raster (people per ~100 m cell) whose sum over any area - PIN code, ward, city, village -
gives that area's estimate.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

SOURCE = ("Census of India 2011 village and mandal counts, grown to the year with the Government of India state "
          "population projection (National Commission on Population, MoHFW, 2020)")
BASE_YEAR = 2015  # earliest year of the WorldPop R2025A series
METHOD = 4  # bump when the method changes, so cached rasters are rebuilt

# '000 persons on 1 March of each year (Table 21).
PROJECTION = {
    "Andhra Pradesh": {2011: 49577, 2016: 51371, 2021: 52787, 2026: 53709, 2031: 54175, 2036: 54252},
    "Telangana":      {2011: 35004, 2016: 36462, 2021: 37725, 2026: 38636, 2031: 39207, 2036: 39467},
}


def official_total(state: str, year: int) -> int:
    """Projected people for `state` on 1 March `year` (linear between the 5-yearly table values)."""
    pts = PROJECTION[state]
    ys = sorted(pts)
    year = min(max(year, ys[0]), ys[-1])
    for a, b in zip(ys, ys[1:]):
        if a <= year <= b:
            return int(round((pts[a] + (pts[b] - pts[a]) * (year - a) / (b - a)) * 1000))
    return pts[ys[-1]] * 1000


def growth(state: str, year: int) -> float:
    return official_total(state, year) / official_total(state, 2011)


def calibrated_raster(raster: Path, year: int, work: Path, raw: Path) -> Path:
    """Write (or reuse) a people raster anchored to Census 2011 mandal counts x official state growth."""
    base_src = raw / raster.name.split("_", 5)[-1].replace(f"_{year}_", f"_{BASE_YEAR}_")
    if not base_src.exists():
        raise SystemExit(f"Need the WorldPop {BASE_YEAR} map as well: run  POP_YEAR={BASE_YEAR} python "
                         f"scripts/download.py worldpop   (expected at {base_src})")
    out = work / f"{raster.stem}_gov{year}_b{BASE_YEAR}_m{METHOD}.tif"
    if out.exists() and out.stat().st_mtime > raster.stat().st_mtime:
        print(f"  reusing {out.name}")
        return out
    import geopandas as gpd
    import rasterio
    from rasterio.features import rasterize

    key = ["stcode11", "dtcode11", "sdtcode11"]
    md = gpd.read_parquet(raw / "SubDistricts_2011.parquet", columns=["stname", *key, "Tot_pop", "geometry"])
    md["Tot_pop"] = md["Tot_pop"].astype("int64")
    md = md[md["stname"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].reset_index(drop=True)
    md["state"] = md["stname"].str.upper().map(lambda s: "Telangana" if "TELANGANA" in s else "Andhra Pradesh")
    vl = gpd.read_parquet(raw / "Census_Villages.parquet", columns=["stname", *key, "t_pop2011", "geometry"])
    vl = vl[vl["stname"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].reset_index(drop=True)
    vl["state"] = vl["stname"].str.upper().map(lambda s: "Telangana" if "TELANGANA" in s else "Andhra Pradesh")
    vl["t_pop2011"] = vl["t_pop2011"].fillna(0).astype(float)
    # Link each village to the mandal it lies in (by location: the two files' district codes don't agree).
    md["geometry"] = md.geometry.make_valid()
    pts = gpd.GeoDataFrame(geometry=vl.to_crs("EPSG:32644").representative_point().to_crs(md.crs), index=vl.index)
    hit = gpd.sjoin(pts, md[["geometry"]], how="left", predicate="within")
    vl["mandal_idx"] = hit.groupby(level=0)["index_right"].first().reindex(vl.index)
    # Urban remainder of each mandal (its towns/cities) = mandal count - its villages' counts (Census 2011).
    vsum = vl.groupby("mandal_idx")["t_pop2011"].sum()
    md["urban2011"] = (md["Tot_pop"].astype(float) - md.index.map(vsum).fillna(0).to_numpy()).clip(lower=0)
    # District check: where a district's mandals add up to less than its official Census count (Hyderabad: one
    # mandal's people are missing from the mandal file while its area sits inside neighbouring outlines), give
    # the missing people to that district's towns and cities, in proportion to their size.
    # Mandals are matched to 2011 districts by location: Telangana mandals carry the post-2016 district codes.
    dt = gpd.read_parquet(raw / "Districts_2011.parquet", columns=["stname", "dtname", "TOT_P", "geometry"])
    dt = dt[dt["stname"].str.upper().str.contains("ANDHRA|TELANGANA", na=False)].reset_index(drop=True)
    dt["geometry"] = dt.geometry.make_valid()
    mpts = gpd.GeoDataFrame(geometry=md.to_crs("EPSG:32644").representative_point().to_crs(dt.crs), index=md.index)
    md["dt2011"] = gpd.sjoin(mpts, dt[["geometry"]], how="left", predicate="within") \
        .groupby(level=0)["index_right"].first().reindex(md.index)
    have = md.groupby("dt2011")["Tot_pop"].sum()
    for code, row in dt.iterrows():
        gap = float(row["TOT_P"]) - float(have.get(code, 0))
        sel = md["dt2011"].eq(code)
        if gap > 0.05 * row["TOT_P"] and md.loc[sel, "urban2011"].sum() > 0:
            w = md.loc[sel, "urban2011"] / md.loc[sel, "urban2011"].sum()
            md.loc[sel, "urban2011"] += gap * w
            md.loc[sel, "Tot_pop"] += (gap * w).round().astype(md["Tot_pop"].dtype)
            print(f"  note: {row['dtname']}: mandals add up to {int(have.get(code, 0)):,}, district census count "
                  f"{int(row['TOT_P']):,}; {int(gap):,} people added to its towns")
    over = md.index.map(vsum).fillna(0).to_numpy() > md["Tot_pop"].to_numpy() * 1.02
    if over.any():
        print(f"  note: {over.sum()} mandals have village counts above the mandal count (boundary mismatch); "
              f"their towns get 0 and the state rescale absorbs the difference")

    M, V = len(md), len(vl)
    def clean(a: np.ndarray, nd) -> np.ndarray:
        a = a.astype("float64")
        if nd is not None:
            a[a == nd] = 0
        a[~np.isfinite(a) | (a < 0)] = 0
        return a

    with rasterio.open(raster) as src:
        prof = src.profile
        data = clean(src.read(1), src.nodata)
        with rasterio.open(base_src) as bs:  # same WorldPop grid: read the identical window
            from rasterio.windows import from_bounds
            win = from_bounds(*src.bounds, transform=bs.transform).round_offsets().round_lengths()
            base = clean(bs.read(1, window=win, boundless=True, fill_value=0), bs.nodata)
        if base.shape != data.shape:
            raise SystemExit(f"{base_src.name} grid does not line up with {raster.name}")
        md = md.to_crs(src.crs)
        vl = vl.to_crs(src.crs)
        md["geometry"] = md.geometry.make_valid()
        vl["geometry"] = vl.geometry.make_valid()
        # Zone ids: 1..M = urban remainder of mandal i; M+1..M+V = village j (burnt over the mandal).
        ids = rasterize(((g, i + 1) for i, g in enumerate(md.geometry)), out_shape=data.shape,
                        transform=src.transform, fill=0, dtype="int32")
        vid = rasterize(((g, M + j + 1) for j, g in enumerate(vl.geometry)), out_shape=data.shape,
                        transform=src.transform, fill=0, dtype="int32")
        inside = ids > 0
        ids = np.where((vid > 0) & inside, vid, ids)
        del vid
    n = M + V + 1
    target = np.concatenate([[0.0], md["urban2011"].to_numpy(), vl["t_pop2011"].to_numpy()])
    zstate = np.concatenate([[""], md["state"].to_numpy(), vl["state"].to_numpy()])
    model = np.bincount(ids.ravel(), weights=base.ravel(), minlength=n)
    del base
    cells = np.bincount(ids.ravel(), minlength=n)
    # Zones with no grid cell (tiny villages, or towns entirely covered by village shapes): give their people
    # to the mandal's urban remainder, or failing that keep them in the state total via the final rescale.
    orphan = (cells == 0) & (target > 0)
    vil_orphan = np.where(orphan[M + 1:])[0]
    for j in vil_orphan:
        i = vl.loc[j, "mandal_idx"]
        if pd.notna(i):
            target[int(i) + 1] += target[M + 1 + j]
            target[M + 1 + j] = 0
    factor = np.zeros(n)
    has_model = model > 0
    factor[has_model] = target[has_model] / model[has_model]
    result = data * factor[ids]
    # Zones where the map shows no buildings: spread their people evenly over the zone.
    flat = (~has_model) & (cells > 0) & (target > 0)
    if flat[1:].any():
        even = np.zeros(n)
        even[flat] = target[flat] / cells[flat]
        result += np.where(flat[ids], even[ids], 0.0)

    # Scale each state to the official projection for the year.
    placed = np.bincount(ids.ravel(), weights=result.ravel(), minlength=n)
    for st in ("Andhra Pradesh", "Telangana"):
        sel = zstate == st
        have = placed[sel].sum()
        f = official_total(st, year) / have
        result[sel[ids]] *= f
        print(f"  {st}: Census 2011 {md.loc[md['state'] == st, 'Tot_pop'].sum():,} "
              f"({len(vl[vl['state'] == st]):,} villages + towns) -> {year} {official_total(st, year):,} "
              f"(official projection; final state scale x{f:.4f})")

    work.mkdir(parents=True, exist_ok=True)
    prof.update(dtype="float32", nodata=-1, compress="deflate", predictor=3, tiled=True,
                blockxsize=512, blockysize=512)
    with rasterio.open(out, "w", **prof) as dst:
        dst.write(result.astype("float32"), 1)
    return out
