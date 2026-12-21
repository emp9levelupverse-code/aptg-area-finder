"""Download raw inputs into ./data_raw, one dataset at a time, with explicit confirmation.

    python scripts/download.py --list
    python scripts/download.py worldpop            # asks y/N after showing URL + size
    python scripts/download.py worldpop --yes      # no prompt (CI / scripted use)

Manual-only sources (data.gov.in forms) just print instructions.
Downloads resume if interrupted (HTTP Range), and are written to <file>.part first.
"""
import argparse
import sys

import requests

from sources import RAW, SOURCES


def human(n: int | None) -> str:
    if not n:
        return "unknown"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def manual_help(key: str, src: dict) -> None:
    print(f"\nDownload manually:\n  {src['url']}\nand save it as:\n  {src['dest']}\n")


def download(key: str, assume_yes: bool) -> int:
    src = SOURCES[key]
    print(f"[{key}] {src['desc']}\n  source: {src['url']}\n  dest:   {src['dest']}\n  licence: {src['license']}")
    if src.get("manual"):
        print("  This source needs a browser (form / login).")
        manual_help(key, src)
        return 0
    if src["dest"].exists():
        print(f"  already present ({human(src['dest'].stat().st_size)}), skipping.")
        return 0

    try:
        head = requests.head(src["url"], allow_redirects=True, timeout=30)
        size = int(head.headers.get("Content-Length", 0)) or None
    except requests.RequestException as e:
        print(f"  HEAD failed: {e}")
        size = None
    print(f"  size:   {human(size)} (catalogue says {src['approx_size']})")

    if not assume_yes:
        if input("  Download now? [y/N] ").strip().lower() != "y":
            print("  skipped.")
            return 0

    RAW.mkdir(parents=True, exist_ok=True)
    part = src["dest"].with_suffix(src["dest"].suffix + ".part")
    done = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={done}-"} if done else {}
    try:
        with requests.get(src["url"], stream=True, timeout=60, headers=headers) as r:
            if r.status_code not in (200, 206):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            mode = "ab" if r.status_code == 206 else "wb"
            if mode == "wb":
                done = 0
            total = size or 0
            with open(part, mode) as f:
                for chunk in r.iter_content(chunk_size=1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        print(f"\r  {done / total:6.1%}  {human(done)} / {human(total)}", end="", flush=True)
        print()
        part.rename(src["dest"])
        print(f"  saved {src['dest']}")
        return 0
    except (requests.RequestException, OSError) as e:
        print(f"\n  DOWNLOAD FAILED: {e}")
        print("  Re-run the same command to resume, or:")
        manual_help(key, src)
        return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("keys", nargs="*", help=f"one or more of: {', '.join(SOURCES)}")
    ap.add_argument("--list", action="store_true", help="show the catalogue and exit")
    ap.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    a = ap.parse_args()

    if a.list or not a.keys:
        for k, s in SOURCES.items():
            state = "present" if s["dest"].exists() else "missing"
            print(f"{k:24} {s['approx_size']:>24}  [{state}]  {s['desc']}")
        return 0
    bad = [k for k in a.keys if k not in SOURCES]
    if bad:
        print(f"unknown dataset(s): {bad}")
        return 2
    return max(download(k, a.yes) for k in a.keys)


if __name__ == "__main__":
    sys.exit(main())
