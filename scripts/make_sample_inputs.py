"""Create tiny SYNTHETIC inputs to smoke-test the pipeline and the site without the big downloads.

    python scripts/make_sample_inputs.py data_sample
    python scripts/build_areas.py --directory data_sample/directory.csv \
        --boundaries data_sample/boundaries.geojson --raster data_sample/pop.tif --sample

Place names and PINs are real; shapes and population numbers are made up.
"""
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

OFFICES = [  # office, pin, type, delivery, district, state, postal division (directory-style, upper case)
    ("KUKATPALLY S.O", "500072", "SO", "Delivery", "MEDCHAL MALKAJGIRI", "TELANGANA", "Hyderabad City Division"),
    ("K P H B COLONY S.O", "500072", "SO", "Delivery", "MEDCHAL MALKAJGIRI", "TELANGANA", "Hyderabad City Division"),
    ("BALANAGAR S.O", "500042", "SO", "Delivery", "MEDCHAL MALKAJGIRI", "TELANGANA", "Hyderabad City Division"),
    ("HYDERABAD G.P.O.", "500001", "HO", "Delivery", "HYDERABAD", "TELANGANA", "Hyderabad City Division"),
    ("ABIDS S.O", "500001", "SO", "Non Delivery", "HYDERABAD", "TELANGANA", "Hyderabad City Division"),
    ("AMEERPET S.O", "500016", "SO", "Delivery", "HYDERABAD", "TELANGANA", "Hyderabad City Division"),
    ("HANAMKONDA H.O", "506001", "HO", "Delivery", "HANUMAKONDA", "TELANGANA", "Warangal Division"),
    ("NALGONDA H.O", "508001", "HO", "Delivery", "NALGONDA", "TELANGANA", "Nalgonda Division"),
    ("KAKINADA H.O", "533001", "HO", "Delivery", "EAST GODAVARI", "ANDHRA PRADESH", "Kakinada Division"),
    ("RAJAHMUNDRY H.O", "533101", "HO", "Delivery", "EAST GODAVARI", "ANDHRA PRADESH", "Rajahmundry Division"),
    ("DOWLESWARAM B.O", "533125", "BO", "Delivery", "EAST GODAVARI", "ANDHRA PRADESH", "Rajahmundry Division"),
    ("VIJAYAWADA H.O", "520001", "HO", "Delivery", "KRISHNA", "ANDHRA PRADESH", "Vijayawada Division"),
    ("VISAKHAPATNAM H.O", "530001", "HO", "Delivery", "VISAKHAPATNAM", "ANDHRA PRADESH", "Visakhapatnam Division"),
    ("SRIKAKULAM H.O", "532001", "HO", "Delivery", "SRIKAKULAM", "ANDHRA PRADESH", "Srikakulam Division"),
    ("ONGOLE H.O", "523001", "HO", "Delivery", "PRAKASAM", "ANDHRA PRADESH", "Prakasam Division"),
    ("KURNOOL H.O", "518001", "HO", "Delivery", "KURNOOL", "ANDHRA PRADESH", "Kurnool Division"),
    ("NEWPIN S.O", "500099", "SO", "Delivery", "HYDERABAD", "TELANGANA", "Hyderabad City Division"),  # no boundary on purpose
    ("PUNE H.O", "411001", "HO", "Delivery", "PUNE", "MAHARASHTRA", "Pune City East Division"),       # must be filtered out
]


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(OFFICES, columns=["officename", "pincode", "officetype", "delivery", "district", "statename", "divisionname"]) \
        .to_csv(out / "directory.csv", index=False)

    # One small square per PIN, laid out on a grid near Hyderabad (shapes are fake).
    pins = sorted({o[1] for o in OFFICES} - {"500099", "411001"})
    geoms = [box(78.26 + 0.045 * i, 17.3, 78.3 + 0.045 * i, 17.35) for i in range(len(pins))]
    gpd.GeoDataFrame({"Pincode": pins}, geometry=geoms, crs="EPSG:4326").to_file(out / "boundaries.geojson")

    # ~100 m raster with a population gradient, float32, WorldPop-style nodata.
    res = 1 / 1200
    w, h = int(0.8 / res), int(0.15 / res)
    rng = np.random.default_rng(42)
    data = (rng.gamma(2.0, 20.0, (h, w)) * np.linspace(3, 0.3, w)).astype("float32")
    data[:5, :5] = -99999
    prof = dict(driver="GTiff", width=w, height=h, count=1, dtype="float32", crs="EPSG:4326",
                transform=from_origin(78.25, 17.4, res, res), nodata=-99999)
    with rasterio.open(out / "pop.tif", "w", **prof) as dst:
        dst.write(data, 1)
    print(f"sample inputs written to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "data_sample"))
