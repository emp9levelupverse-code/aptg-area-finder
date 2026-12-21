"""Dataset catalogue: where each input lives, where it goes, and roughly how big it is.

All raw inputs land in ./data_raw (git-ignored). Nothing here downloads anything;
see download.py for that.
"""
import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data_raw"
WORK = ROOT / "data_work"
SITE_DATA = ROOT / "site" / "data" / "areas.json"

STATES = {"ANDHRA PRADESH": "Andhra Pradesh", "TELANGANA": "Telangana"}
# Andhra Pradesh postal circle (covers both states): PINs 50xxxx-53xxxx.
# 50 = Telangana, 51-53 = Andhra Pradesh. Used as a fallback/sanity check only.
PIN_PREFIXES = ("50", "51", "52", "53")

# WorldPop R2025A has one national file per year, 2015-2030 (projections aligned to official
# national totals). Default: the current calendar year, so a yearly rebuild picks up the new estimate.
POP_YEAR = int(os.environ.get("POP_YEAR") or min(date.today().year, 2030))


def worldpop_source(year: int) -> dict:
    name = f"ind_pop_{year}_CN_100m_R2025A_v1.tif"
    return {
        "desc": f"WorldPop Global2 R2025A, India, {year} population, 100 m, constrained (people per pixel)",
        "url": f"https://worldpop-public-data.soton.ac.uk/GIS/Population/Global_2015_2030/R2025A/{year}/IND/v1/100m/constrained/{name}",
        "dest": RAW / name,
        "approx_size": "~750 MB",
        "license": "CC BY 4.0 (WorldPop, University of Southampton)",
        "page": "https://hub.worldpop.org/",
    }


SOURCES = {
    "worldpop": worldpop_source(POP_YEAR),
    "pincode_directory": {
        "desc": "India Post 'All India Pincode Directory till last month' (CSV). data.gov.in asks for a "
                "name/purpose form before download, so this is a manual download.",
        "url": "https://data.gov.in/resource/all-india-pincode-directory-till-last-month",
        "dest": RAW / "pincode_directory.csv",
        "approx_size": "~20 MB",
        "license": "Government Open Data License - India (GODL)",
        "manual": True,
    },
    "boundaries": {
        "desc": "India Post delivery-office PIN boundaries (official data.gov.in release, mirrored by DataMeet/ramSeraph)",
        "url": "https://github.com/ramSeraph/indian_admin_boundaries/releases/download/postal/Datagov_Pincode_Boundaries.parquet",
        "dest": RAW / "pincode_boundaries.parquet",
        "approx_size": "25 MB",
        "license": "Government Open Data License - India (GODL)",
    },
    "pincode_directory_mirror": {
        "desc": "India Post All India Pincode Directory (data.gov.in CSV, GitHub mirror, mid-2024). Used when no API key.",
        "url": "https://raw.githubusercontent.com/dropdevrahul/pincodes-india/main/pincode.csv",
        "dest": RAW / "pincode_directory.csv",
        "approx_size": "24 MB",
        "license": "Government Open Data License - India (GODL)",
    },
    "census_mandals": {
        "desc": "Census of India 2011 sub-district (mandal) boundaries with official population",
        "url": "https://github.com/yashveeeeeeer/india-geodata/releases/download/census/2011/SubDistricts_2011.parquet",
        "dest": RAW / "SubDistricts_2011.parquet", "approx_size": "53 MB",
        "license": "Census of India (Government of India)",
    },
    "census_districts": {
        "desc": "Census of India 2011 district boundaries with official population",
        "url": "https://github.com/yashveeeeeeer/india-geodata/releases/download/census/2011/Districts_2011.parquet",
        "dest": RAW / "Districts_2011.parquet", "approx_size": "24 MB",
        "license": "Census of India (Government of India)",
    },
    "census_villages": {
        "desc": "Census of India 2011 village boundaries with official population",
        "url": "https://github.com/yashveeeeeeer/india-geodata/releases/download/census/2011/Census_Villages.parquet",
        "dest": RAW / "Census_Villages.parquet", "approx_size": "29 MB",
        "license": "Census of India (Government of India)",
    },
    "sbm_wards": {
        "desc": "Urban local body ward boundaries (Swachh Bharat Mission - Urban, MoHUA)",
        "url": "https://github.com/yashveeeeeeer/india-geodata/releases/download/urban/boundaries/SBM_Wards.parquet",
        "dest": RAW / "SBM_Wards.parquet", "approx_size": "70 MB",
        "license": "Government of India (MoHUA)",
    },
    "sbm_ulbs": {
        "desc": "Urban local body (city / town) boundaries (Swachh Bharat Mission - Urban, MoHUA)",
        "url": "https://github.com/yashveeeeeeer/india-geodata/releases/download/urban/boundaries/SBM_ULBs.parquet",
        "dest": RAW / "SBM_ULBs.parquet", "approx_size": "15 MB",
        "license": "Government of India (MoHUA)",
    },
}
