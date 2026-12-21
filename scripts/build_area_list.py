"""Build one CSV of every area in Andhra Pradesh + Telangana, in the same shape as the Hyderabad ward file.

    python scripts/build_area_list.py
    python scripts/build_area_list.py --lgd data_raw/lgd_wards_ap.xls data_raw/lgd_wards_tg.xls

Output: data_out/AP and Telangana areas - all.csv  (UTF-8 with BOM, opens cleanly in Excel)

Columns
  State, District, Main city, Corporation / ULB, Zone, Circle, Ward no., Ward / Area, PIN code(s),
  People (estimated, whole PIN), PIN match, Source

"People" comes from data_work/pin_population.csv, written by build_areas.py; run that first.

Rows come from three sources (each optional):
  1. Ward files you maintain: data_manual/wards/*.csv, with columns like
     Corporation, Zone, Circle, Ward no., Ward / Area   (an optional State / District column is respected)
  2. LGD "Wards of Urban Local Bodies" exports (lgdirectory.gov.in): every ward of every municipal
     corporation / municipality / nagar panchayat. Outside the big cities ward names are often just numbers.
  3. India Post directory: every named post-office locality (~16-17k in AP+TG), with its PIN.

Ward rows get PIN codes by matching the ward name against post-office names in the same state
(exact after normalising spaces/punctuation, else a strict fuzzy match marked "approx").
Matches are a convenience, not ground truth: a ward can span several PINs.
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_areas import load_directory  # noqa: E402
from sources import ROOT, SOURCES, STATES, WORK  # noqa: E402

OUT_COLS = ["State", "District", "Main city", "Corporation / ULB", "Zone", "Circle", "Ward no.", "Ward / Area",
            "PIN code(s)", "People (estimated, whole PIN)", "PIN match", "Source"]

WARD_ALIASES = {
    "state": ["state", "statename", "statenameenglish"],
    "district": ["district", "districtname", "districtnameenglish"],
    "ulb": ["corporation", "corporationulb", "ulb", "ulbname", "localbodyname", "localbodynameenglish",
            "urbanlocalbodyname", "municipality", "localbody"],
    "ulb_type": ["localbodytype", "localbodytypename", "ulbtype"],
    "zone": ["zone", "zonename"],
    "circle": ["circle", "circlename"],
    "ward_no": ["wardno", "wardnumber", "ward", "wardnum"],
    "ward_name": ["wardarea", "wardname", "wardnameenglish", "area", "areaname", "locality"],
}


def _norm_col(c: str) -> str:
    return re.sub(r"[^a-z]", "", str(c).lower())


def _pick(df: pd.DataFrame) -> dict[str, str]:
    by = {_norm_col(c): c for c in df.columns}
    return {k: next((by[a] for a in al if a in by), None) for k, al in WARD_ALIASES.items()}


def key(name: str) -> str:
    """Normalised name for matching: 'K P H B Colony' == 'KPHB Colony' == 'kphb-colony'."""
    s = re.sub(r"\b(s\.?o|b\.?o|h\.?o)\b\.?$", "", str(name).lower().strip())
    return re.sub(r"[^a-z0-9]", "", s)


def _state_name(v) -> str:
    s = str(v or "").strip().upper()
    return STATES.get(s, "") if s else ""


# ---------------------------------------------------------------- readers

def read_table(path: Path) -> pd.DataFrame:
    suf = path.suffix.lower()
    if suf == ".csv":
        for enc in ("utf-8-sig", "latin-1"):
            try:
                return pd.read_csv(path, dtype=str, encoding=enc)
            except UnicodeDecodeError:
                continue
    try:
        return pd.read_excel(path, dtype=str)
    except Exception:
        # LGD's ".xls" is sometimes an HTML table in disguise.
        tables = pd.read_html(path)
        return max(tables, key=len).astype(str)


def _find_header(df: pd.DataFrame) -> pd.DataFrame:
    """LGD exports put a title block above the real header; find the row that looks like one."""
    if _pick(df)["ward_no"] or _pick(df)["ward_name"]:
        return df
    for i in range(min(15, len(df))):
        hdr = df.iloc[i].astype(str).tolist()
        cand = df.iloc[i + 1:].set_axis(hdr, axis=1)
        p = _pick(cand)
        if p["ward_no"] or p["ward_name"]:
            return cand.reset_index(drop=True)
    return df


def load_ward_file(path: Path, source: str) -> pd.DataFrame:
    df = _find_header(read_table(path))
    p = _pick(df)
    if not (p["ward_no"] or p["ward_name"]):
        raise SystemExit(f"{path}: no ward number / ward name column. Columns: {list(df.columns)}")
    col = lambda k: df[p[k]].fillna("").astype(str).str.strip() if p[k] else pd.Series("", index=df.index)  # noqa: E731
    out = pd.DataFrame({
        "State": col("state").map(_state_name) if p["state"] else "",
        "District": col("district").str.title(),
        "Corporation / ULB": col("ulb"),
        "Zone": col("zone"), "Circle": col("circle"),
        "Ward no.": col("ward_no").str.replace(r"\.0$", "", regex=True),
        "Ward / Area": col("ward_name"),
        "Source": source,
    })
    if p["ulb_type"]:
        t = col("ulb_type")
        out["Corporation / ULB"] = out["Corporation / ULB"].where(t.eq(""), out["Corporation / ULB"] + " (" + t + ")")
    if p["state"]:  # LGD national exports: keep AP + TG only
        out = out[out["State"].ne("")]
    # "Ward No. 12" style names carry no information beyond the number
    generic = out["Ward / Area"].str.fullmatch(r"(?i)\s*(ward)?\s*(no\.?|number)?\s*[-:]?\s*\d+\s*")
    out.loc[generic, "Ward / Area"] = "Ward " + out.loc[generic, "Ward no."]
    return out[out["Ward / Area"].ne("") | out["Ward no."].ne("")]


# ---------------------------------------------------------------- PIN matching

def attach_pins(wards: pd.DataFrame, dirx: pd.DataFrame | None) -> pd.DataFrame:
    wards = wards.copy()
    wards["PIN code(s)"], wards["PIN match"] = "", ""
    if dirx is None or wards.empty:
        return wards
    idx: dict[tuple[str, str], set[str]] = defaultdict(set)   # (state, key) -> PINs
    dist_of: dict[str, Counter] = defaultdict(Counter)
    city_of: dict[str, Counter] = defaultdict(Counter)
    for r in dirx.itertuples():
        city_of[r.pin][r.city] += 1
        k = key(r.office)
        idx[(r.state, k)].add(r.pin)
        idx[("", k)].add(r.pin)
        dist_of[r.pin][r.district] += 1
    keys_by_state = defaultdict(list)
    for (st, k) in idx:
        keys_by_state[st].append(k)

    # Ward files without a State column: infer per file from exact name matches.
    for src, g in wards.groupby("Source"):
        if g["State"].eq("").all():
            pins = [p for n in g["Ward / Area"] for p in idx.get(("", key(n)), ())]
            st = Counter("Telangana" if p.startswith("50") else "Andhra Pradesh" for p in pins).most_common(1)
            if st:
                wards.loc[g.index, "State"] = st[0][0]

    for i, r in wards.iterrows():
        name = r["Ward / Area"]
        if not name or re.fullmatch(r"Ward \d+", name):
            continue
        k, st = key(name), r["State"]
        pins, how = idx.get((st, k)), "exact"
        if not pins:
            # Strict: similar overall AND same first 4 letters, so 'Meerpet' never becomes 'Ameerpet'.
            close = [c for c in difflib.get_close_matches(k, keys_by_state[st], n=3, cutoff=0.92)
                     if c[:4] == k[:4] and abs(len(c) - len(k)) <= 2]
            if close:
                pins, how = idx[(st, close[0])], "approx"
        if pins:
            wards.at[i, "PIN code(s)"] = " ".join(sorted(pins))
            wards.at[i, "PIN match"] = how
            if not r["District"]:
                wards.at[i, "District"] = sum((dist_of[p] for p in pins), Counter()).most_common(1)[0][0]
            wards.at[i, "Main city"] = sum((city_of[p] for p in pins), Counter()).most_common(1)[0][0]
    return wards


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wards-dir", type=Path, default=ROOT / "data_manual" / "wards")
    ap.add_argument("--lgd", type=Path, nargs="*", default=None,
                    help="LGD 'Wards of Urban Local Bodies' export(s); default: data_manual/lgd/*.xls*")
    ap.add_argument("--directory", type=Path, default=SOURCES["pincode_directory"]["dest"])
    ap.add_argument("--no-post-offices", action="store_true", help="wards only, no India Post locality rows")
    ap.add_argument("--out", type=Path, default=ROOT / "data_out" / "AP and Telangana areas - all.csv")
    ap.add_argument("--site-copy", type=Path, default=ROOT / "site" / "data" / "ap-tg-all-areas.csv",
                    help="also publish the list on the website (empty string to skip)")
    a = ap.parse_args()
    if a.lgd is None:
        a.lgd = sorted((ROOT / "data_manual" / "lgd").glob("*.xls*")) + sorted((ROOT / "data_manual" / "lgd").glob("*.csv"))

    dirx = None
    if a.directory.exists():
        raw = read_table(a.directory)
        dirx = load_directory(raw)
        print(f"India Post directory: {len(dirx)} offices, {dirx['pin'].nunique()} PINs")
    else:
        print(f"(no India Post directory at {a.directory}: wards won't get PINs, and no locality rows)")

    parts = []
    for f in sorted(a.wards_dir.glob("*.csv")) if a.wards_dir.exists() else []:
        w = load_ward_file(f, f"Ward list: {f.stem}")
        print(f"ward file {f.name}: {len(w)} wards")
        parts.append(w)
    for f in a.lgd:
        w = load_ward_file(f, "LGD urban wards")
        print(f"LGD {f.name}: {len(w)} wards in AP/TG, {w['Corporation / ULB'].nunique()} ULBs")
        parts.append(w)
    # Don't repeat ULBs already covered by a hand-maintained ward file (e.g. Hyderabad).
    if len(parts) > 1:
        manual = pd.concat([p for p in parts if p["Source"].iat[0].startswith("Ward list")] or [pd.DataFrame()])
        if not manual.empty:
            covered = {key(u.split("(")[0]) for u in manual["Corporation / ULB"]}
            for j, p in enumerate(parts):
                if p["Source"].iat[0] == "LGD urban wards":
                    drop = p["Corporation / ULB"].map(lambda u: key(u.split("(")[0]) in covered)
                    if drop.any():
                        print(f"  skipping {drop.sum()} LGD wards of ULBs already in your ward files")
                    parts[j] = p[~drop]
    wards = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=OUT_COLS)
    wards = attach_pins(wards, dirx)

    rows = [wards]
    if dirx is not None and not a.no_post_offices:
        po = pd.DataFrame({
            "State": dirx["state"], "District": dirx["district"], "Main city": dirx["city"],
            "Corporation / ULB": "", "Zone": "",
            "Circle": "", "Ward no.": "", "Ward / Area": dirx["office"], "PIN code(s)": dirx["pin"],
            "PIN match": "directory", "Source": "India Post",
        })
        rows.append(po)
    out = pd.concat(rows, ignore_index=True).reindex(columns=OUT_COLS).fillna("")
    pop_file = WORK / "pin_population.csv"
    if pop_file.exists():
        pop = pd.read_csv(pop_file, dtype={"pin": str}).set_index("pin")["pop"].round().astype("Int64")
        # One number per PIN listed; a ward matched to two PINs shows both PIN totals, never a made-up split.
        out["People (estimated, whole PIN)"] = out["PIN code(s)"].map(
            lambda ps: " ".join(str(pop[p]) if p in pop.index and pd.notna(pop[p]) else "-" for p in ps.split())
            if ps else "")
    else:
        print(f"(no {pop_file}: run build_areas.py first to fill the People column)")
    out["_w"] = pd.to_numeric(out["Ward no."], errors="coerce")
    out["_o"] = out["Source"].eq("India Post")
    out = out.sort_values(["State", "_o", "Corporation / ULB", "_w", "District", "Ward / Area"]) \
             .drop(columns=["_w", "_o"])

    a.out.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(a.out, index=False, encoding="utf-8-sig")
    print(f"\nwrote {a.out}  ({len(out)} rows)")
    if str(a.site_copy) not in ("", "."):
        a.site_copy.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(a.site_copy, index=False, encoding="utf-8-sig")
        print(f"wrote {a.site_copy}  (linked from the website)")
    print(out.groupby(["State", "Source"]).size().rename("rows").to_string())
    if len(wards):
        named = wards[~wards["Ward / Area"].str.fullmatch(r"Ward \d+")]
        print(f"\nward PIN matches: {named['PIN match'].value_counts().to_dict()} of {len(named)} named wards")
    return 0


if __name__ == "__main__":
    sys.exit(main())
