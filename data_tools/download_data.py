"""
Data download helper — documents dataset sources and optionally auto-downloads AI4I.

HUST Bearing Dataset:
  - Source: https://prod-dcd-datasets-cache-zipfiles.s3.eu-west-1.amazonaws.com/v43hmbwxpm-2.zip
            (Mendeley Data, DOI: 10.17632/v43hmbwxpm.2)
  - License: CC BY 4.0
  - Nature:  Real bearing-fault dataset from academic lab
  - Size:    ~1 GB raw; DO NOT commit raw files to git
  - Manual:  Download the zip and extract .mat files to data/raw/hust/
  - Or:      Copy from an existing local copy (e.g. forge-old)

AI4I 2020 Predictive Maintenance Dataset:
  - Source:  UCI ML Repository, ID 601
  - URL:     https://archive.ics.uci.edu/ml/machine-learning-databases/00601/ai4i2020.csv
  - License: CC BY 4.0
  - Nature:  PUBLISHED SYNTHETIC DATASET — NOT real factory data
  - Size:    ~510 KB
  - Auto-download: python data_tools/download_data.py --ai4i

Usage:
    python data_tools/download_data.py --info          # print dataset info only
    python data_tools/download_data.py --ai4i          # download AI4I from UCI
    python data_tools/download_data.py --checksums     # verify local checksums
"""

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

AI4I_URL  = "https://archive.ics.uci.edu/ml/machine-learning-databases/00601/ai4i2020.csv"
AI4I_DEST = Path("data/raw/ai4i/ai4i2020.csv")
AI4I_EXPECTED_SIZE_KB = (450, 600)   # tolerance range

DATASETS = {
    "hust": {
        "name":    "HUST Bearing Dataset",
        "source":  "Mendeley Data, DOI: 10.17632/v43hmbwxpm.2",
        "license": "CC BY 4.0",
        "nature":  "Real academic bearing-fault dataset",
        "size":    "~1 GB raw (.mat files)",
        "auto":    False,
        "note":    "Download manually and extract .mat files to data/raw/hust/. "
                   "Or copy from an existing local directory (e.g. forge-old).",
    },
    "ai4i": {
        "name":    "AI4I 2020 Predictive Maintenance Dataset",
        "source":  "UCI ML Repository, ID 601",
        "license": "CC BY 4.0",
        "nature":  "PUBLISHED SYNTHETIC DATASET — NOT real factory data",
        "size":    "~510 KB",
        "auto":    True,
        "url":     AI4I_URL,
        "dest":    str(AI4I_DEST),
        "note":    "Synthetically generated for research. No time axis. "
                   "Always label as synthetic in docs, UI, and presentations.",
    },
}


def print_info() -> None:
    for key, ds in DATASETS.items():
        print(f"\n{'─'*60}")
        print(f"  Dataset: {ds['name']}  [{key}]")
        print(f"  Source:  {ds['source']}")
        print(f"  License: {ds['license']}")
        print(f"  Nature:  {ds['nature']}")
        print(f"  Size:    {ds['size']}")
        print(f"  Note:    {ds['note']}")
        if ds.get("auto"):
            print(f"  Auto-download: python data_tools/download_data.py --{key}")
        else:
            print("  Auto-download: NO — download manually")


def download_ai4i() -> None:
    """Download AI4I CSV from UCI ML Repository."""
    dest = AI4I_DEST
    if dest.exists():
        kb = dest.stat().st_size / 1024
        print(f"  AI4I already present: {dest}  ({kb:.0f} KB)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  Downloading {AI4I_URL} ...")
    try:
        urllib.request.urlretrieve(AI4I_URL, str(dest))
    except Exception as e:
        print(f"ERROR: download failed: {e}", file=sys.stderr)
        sys.exit(1)
    kb = dest.stat().st_size / 1024
    lo, hi = AI4I_EXPECTED_SIZE_KB
    if not (lo <= kb <= hi):
        print(f"  WARNING: unexpected size {kb:.0f} KB (expected {lo}–{hi} KB). "
              "Verify the file before using it.")
    else:
        print(f"  Saved: {dest}  ({kb:.0f} KB)  ✓ size OK")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def print_checksums() -> None:
    """Print SHA-256 checksums of all files in data/raw/ and data/processed/."""
    for base in [Path("data/raw"), Path("data/processed")]:
        if not base.exists():
            continue
        for f in sorted(base.rglob("*")):
            if f.is_file():
                h = sha256_file(f)
                kb = f.stat().st_size / 1024
                print(f"  {h[:16]}…  {kb:8.0f} KB  {f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--info",       action="store_true", help="Print dataset info")
    parser.add_argument("--ai4i",       action="store_true", help="Download AI4I from UCI")
    parser.add_argument("--checksums",  action="store_true", help="Print local checksums")
    args = parser.parse_args()

    if args.info or not any(vars(args).values()):
        print_info()
    if args.ai4i:
        download_ai4i()
    if args.checksums:
        print_checksums()
