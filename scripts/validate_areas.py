"""Validate site/data/areas.json and places.json (used locally and in CI). Standard library only.

    python scripts/validate_areas.py [path]
Exit code 0 = valid.
"""
import json
import re
import sys
from pathlib import Path

_args = [a for a in sys.argv[1:] if not a.startswith("--")]
PATH = Path(_args[0]) if _args else Path(__file__).resolve().parent.parent / "site" / "data" / "areas.json"
MAX_BYTES = 20 * 2**20  # Cloudflare Pages per-file limit is 25 MiB
PIN = re.compile(r"^(50|51|52|53)\d{4}$")
# Crude guard against personal data sneaking in (phone numbers, e-mail addresses).
PII = re.compile(r"[\w.+-]+@[\w-]+\.\w+|(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")

errors: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)


def main() -> int:
    if not PATH.exists():
        print(f"FAIL: {PATH} not found")
        return 1
    size = PATH.stat().st_size
    if size > MAX_BYTES:
        err(f"file is {size / 2**20:.1f} MiB (> {MAX_BYTES / 2**20:.0f} MiB)")
    try:
        doc = json.loads(PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"FAIL: invalid JSON: {e}")
        return 1

    for k in ("meta", "lookup", "row_fields", "rows", "pins"):
        if k not in doc:
            err(f"missing top-level key {k!r}")
    if errors:
        return report()

    if doc["meta"].get("sample") and "--allow-sample" not in sys.argv:
        err("areas.json is SYNTHETIC sample data (meta.sample); build the real file before deploying")

    lk, rows, pins = doc["lookup"], doc["rows"], doc["pins"]
    if doc["row_fields"] != ["state", "district", "city", "office", "pin", "office_type", "delivery"]:
        err(f"unexpected row_fields {doc['row_fields']}")
    if not set(lk.get("state", [])) <= {"Andhra Pradesh", "Telangana"}:
        err(f"unexpected states {lk.get('state')}")
    if not rows:
        err("no rows")

    seen = set()
    for i, r in enumerate(rows):
        if len(r) != 7:
            err(f"row {i}: expected 7 fields, got {len(r)}")
            continue
        s, d, c, office, pin, t, dv = r
        for name, idx, table in (("state", s, "state"), ("district", d, "district"), ("city", c, "city"),
                                 ("office_type", t, "office_type"), ("delivery", dv, "delivery")):
            if not isinstance(idx, int) or not 0 <= idx < len(lk[table]):
                err(f"row {i}: bad {name} index {idx!r}")
        if not isinstance(pin, str) or not PIN.match(pin):
            err(f"row {i}: bad PIN {pin!r}")
        if not isinstance(office, str) or not office.strip():
            err(f"row {i}: empty office name")
        if (office, pin) in seen:
            err(f"row {i}: duplicate {office} / {pin}")
        seen.add((office, pin))
        if len(errors) > 50:
            break

    row_pins = {r[4] for r in rows}
    for pin, p in pins.items():
        if pin not in row_pins:
            err(f"pins[{pin}] has no rows")
        for k in ("pop", "km2", "dens"):
            v = p.get(k)
            if v is not None and (not isinstance(v, (int, float)) or v < 0):
                err(f"pins[{pin}].{k} = {v!r}")
        if len(errors) > 50:
            break

    blob = json.dumps(rows, ensure_ascii=False)
    m = PII.search(blob)
    if m:
        err(f"possible personal data found: {m.group(0)!r}")

    if not errors:
        with_pop = sum(1 for p in pins.values() if p.get("pop") is not None)
        print(f"OK: {len(rows)} rows, {len(row_pins)} PINs, {with_pop} with population, {size / 1024:.0f} KB")
    check_places(PATH.with_name("places.json"))
    return report()


def check_places(path: Path) -> None:
    """Sanity-check site/data/places.json: district growth since 2011 and state totals vs the official projection."""
    if not path.exists():
        return
    try:
        pl = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        err(f"places.json: invalid JSON: {e}")
        return
    blob = json.dumps(pl, ensure_ascii=False)
    if (m := PII.search(blob)):
        err(f"places.json: possible personal data found: {m.group(0)!r}")
    # State totals from mandals: they carry today's state (2011 districts don't: Khammam then included the
    # seven mandals that moved to Andhra Pradesh in 2014).
    totals: dict[str, int] = {}
    for st, *_, now in pl.get("mandals", []):
        totals[st] = totals.get(st, 0) + now
    for st, d, c11, now in pl.get("districts", []):
        # Any district far outside this band means a pipeline error, not real growth.
        if not c11 or not 0.8 <= now / c11 <= 1.6:
            err(f"places.json: district {d} ({st}) people now {now:,} vs Census 2011 {c11:,} is implausible")
    for st, want in (pl.get("meta", {}).get("official_totals") or {}).items():
        have = totals.get(st, 0)
        if abs(have - want) > 0.002 * want:
            err(f"places.json: {st} mandals add up to {have:,}, official projection {want:,}")
    for kind in ("mandals", "cities", "wards", "villages"):
        for row in pl.get(kind, []):
            if not isinstance(row[-1], int) or row[-1] < 0:
                err(f"places.json: bad people value in {kind}: {row}")
                break
    if not errors:
        print(f"OK: places.json {', '.join(f'{len(pl.get(k, [])):,} {k}' for k in ('districts', 'mandals', 'cities', 'wards', 'villages'))}"
              + (f"; state totals {', '.join(f'{k} {v:,}' for k, v in totals.items())}" if totals else ""))


def report() -> int:
    if errors:
        print(f"FAIL: {len(errors)} problem(s)")
        for e in errors[:50]:
            print("  -", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
