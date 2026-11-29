"""
Preprocess HUST Bearing Dataset → compact feature NPZ.

HUST Bearing Dataset (Huazhong University of Science and Technology)
  DOI:    https://doi.org/10.17632/cbv7jyx4p9
  Nature: Real lab accelerometer recordings of bearing faults.
          NOT simulated. NOT factory data. Academic testbench.

══════════════════════════════════════════════════════════════════
VERIFIED DATASET FACTS  (confirmed by arithmetic + published spec)
══════════════════════════════════════════════════════════════════

Sampling rate: 51,200 Hz (FIXED for all files, all classes)
  Proof: 512,000 samples ÷ 51,200 Hz = exactly 10.000 s.
  The 'fs' field stored in .mat files is NOT the vibration
  sampling rate. Its values (22–25 kHz) match neither the
  documented 51,200 Hz nor the secondary channel lengths.
  It is treated as UNKNOWN and stored as metadata only.
  Vibration features are computed at 51,200 Hz.

Exceptions (truncated/corrupted recordings):
  B602.mat  — 319,211 samples (6.23 s, truncated)
  B604.mat  — 382,456 samples (7.47 s, truncated)
  OB400.mat — 465,242 samples (9.09 s, slightly short)
  OB402.mat — 121,082 samples (2.37 s, heavily truncated)
  OB404.mat — 283,728 samples (5.54 s, truncated)
  OB804.mat — 256,000 samples (5.00 s, truncated)
  OB500.mat, OB501.mat — 512,001 samples (1 extra, negligible)
  These files yield fewer windows than standard; they are INCLUDED
  with their actual segment count noted in file_registry.

Filename convention: {fault_prefix}{bearing_code}{load_code}.mat
  fault_prefix:  N / I / O / B / IB / IO / OB  (see LABEL_MAP)
  bearing_code:  4=6204  5=6205  6=6206  7=6207  8=6208
                 (single-row deep-groove ball bearings, standard series)
  load_code:     0=0 W   2=200 W   4=400 W  motor load on testbench

  Notes confirmed by published spec + file count arithmetic:
  • Ball (B) and Inner+Ball (IB) faults are NOT tested on bearing 6204
    → no B4xx / IB4xx files (counts: B=12, IB=12 vs N/I/O/IO/OB=15)
  • IO and OB include bearing 6204 (IO4xx, OB4xx present)

Channels in each .mat file:
  'data'    — vibration acceleration (g), 51,200 Hz, (N,1) float64
              This is the ONLY channel used for feature extraction.
  'fs'      — scalar, units unknown (~22–25); NOT used as sampling rate
  'rpm'     — shaft speed during recording (variable, (N/2,1) float64)
              Present in SOME files only. NEVER used as a model feature.
              1 file has corrupted rpm: B602.mat (mean ≈ −23 million).
  'ru'      — secondary vibration or encoder channel; units uncertain
  'ru_raw'  — raw secondary channel; units uncertain

rpm validity: B602.mat has rpm mean ≈ −23,757,944 (corrupted).
  All other files with rpm are valid (0–1500 RPM range, typical
  for a lab testbench at 400–1500 RPM).

No text documentation is included with the downloaded dataset.
  The docs subfolder contains only two images (defects.png,
  testbench.png). All facts above are sourced from the published
  paper (DOI above) and confirmed by direct measurement.

══════════════════════════════════════════════════════════════════
FFT BANDS  (Hz, at fs = 51,200 Hz, Nyquist = 25,600 Hz)
══════════════════════════════════════════════════════════════════
  Band 0:    0 –  1,000 Hz   (DC + sub-harmonic)
  Band 1: 1,000 –  3,000 Hz  (low frequency)
  Band 2: 3,000 –  6,000 Hz  (mid frequency)
  Band 3: 6,000 – 10,000 Hz  (high freq; bearing fault harmonics)
  Band 4: 10,000 – 25,600 Hz (very high frequency, up to Nyquist)

Feature vector (12 per window):
  rms, crest_factor, kurtosis, skewness, peak_to_peak, std, shape_factor,
  fft_band_0 (0–1kHz), fft_band_1 (1–3kHz), fft_band_2 (3–6kHz),
  fft_band_3 (6–10kHz), fft_band_4 (10–25.6kHz)

Windowing:
  Segment: 5,120 samples = exactly 0.100 s at 51,200 Hz (round number)
  Hop:     2,560 samples (50% overlap)
  → ~200 windows per 10-second file (199 for exact 512,000-sample files)

══════════════════════════════════════════════════════════════════
TRAIN / TEST SPLIT  (file-level, never window-level)
══════════════════════════════════════════════════════════════════
  Train:  Normal (N) files from bearing models 6204 and 6205 only
          (N400, N402, N404, N500, N502, N504 — 6 files, 2 load levels
           × 3 loads × 2 models → ~1194 windows)
  Test:   ALL fault files (I, O, B, IB, IO, OB) + held-out normal
          files (bearing models 6206, 6207, 6208 — N6xx, N7xx, N8xx)
  Rule:   NO file appears in both sets (enforced by test).
          NO window from a train file may appear in test.
          Split is by BEARING MODEL, so train and test operating
          conditions are different — prevents condition leakage.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import scipy.io

# ── Labelling ─────────────────────────────────────────────────────────────────

LABEL_MAP: dict[str, str] = {
    "N":  "normal",
    "I":  "inner",
    "O":  "outer",
    "B":  "ball",
    "IB": "inner_ball",
    "IO": "inner_outer",
    "OB": "outer_ball",
}

# Bearing model codes → model names
BEARING_MODELS: dict[str, str] = {
    "4": "6204",
    "5": "6205",
    "6": "6206",
    "7": "6207",
    "8": "6208",
}

# Load codes → Watts  (last 2 digits of the 3-digit number, e.g. "00"=0W)
LOAD_CODES: dict[str, str] = {
    "00": "0W",
    "02": "200W",
    "04": "400W",
}

# True fixed vibration sampling rate (confirmed by arithmetic)
FS_HZ: float = 51_200.0

# Windowing
SEGMENT_SAMPLES: int = 5_120    # 0.100 s at 51,200 Hz exactly
OVERLAP_RATIO:   float = 0.5    # hop = 2,560 samples

# FFT bands in Hz (applied at FS_HZ = 51,200 Hz, Nyquist = 25,600 Hz)
FFT_BANDS_HZ: list[tuple[float, float]] = [
    (0,       1_000),
    (1_000,   3_000),
    (3_000,   6_000),
    (6_000,  10_000),
    (10_000, 25_600),   # up to Nyquist
]

FEATURE_NAMES: list[str] = [
    "rms", "crest_factor", "kurtosis", "skewness",
    "peak_to_peak", "std", "shape_factor",
] + [f"fft_band_{i}_{int(lo)}-{int(hi)}Hz" for i, (lo, hi) in enumerate(FFT_BANDS_HZ)]
# → 7 + 5 = 12 features

# Train on normal data from these bearing models only
TRAIN_BEARING_MODELS: set[str] = {"4", "5"}    # 6204, 6205

# File name regex: {letters}{bearing_digit(1)}{load_digits(2)}.mat
_FNAME_RE = re.compile(r"^([A-Z]+)([4-8])(\d{2})\.mat$")


def parse_filename(fname: str) -> tuple[str, str, str] | None:
    """
    Parse HUST filename into (fault_prefix, bearing_code, load_code).

    Returns None if name doesn't match.
    Example: 'I604.mat' → ('I', '6', '04')  → inner, 6206, 400W
    """
    m = _FNAME_RE.match(Path(fname).stem + ".mat")
    if m is None:
        return None
    prefix = m.group(1)
    if prefix not in LABEL_MAP:
        return None
    return prefix, m.group(2), m.group(3)


# ── Feature extraction ────────────────────────────────────────────────────────

def _extract_features_segment(seg: np.ndarray) -> np.ndarray:
    """
    Extract 12 features from a 1-D vibration segment at FS_HZ = 51,200 Hz.

    Parameters
    ----------
    seg : 1-D float64 array of length SEGMENT_SAMPLES

    Returns 1-D float32 feature vector of length len(FEATURE_NAMES).
    """
    n   = len(seg)
    rms   = np.sqrt(np.mean(seg ** 2))
    peak  = np.max(np.abs(seg))
    std   = np.std(seg)
    crest = peak / (rms + 1e-12)
    kurt  = float(np.mean((seg - seg.mean()) ** 4) / (std ** 4 + 1e-12))
    skew  = float(np.mean((seg - seg.mean()) ** 3) / (std ** 3 + 1e-12))
    p2p   = float(np.ptp(seg))
    shape = float(rms / (np.mean(np.abs(seg)) + 1e-12))

    # FFT magnitude spectrum at the true 51,200 Hz sampling rate
    fft_mag = np.abs(np.fft.rfft(seg)) / n
    freqs   = np.fft.rfftfreq(n, d=1.0 / FS_HZ)   # Hz values

    band_energies = []
    for lo, hi in FFT_BANDS_HZ:
        mask = (freqs >= lo) & (freqs < hi)
        band_energies.append(float(np.sum(fft_mag[mask] ** 2)))

    return np.array(
        [rms, crest, kurt, skew, p2p, std, shape] + band_energies,
        dtype=np.float32,
    )


def mat_to_features(
    mat_path: Path,
) -> tuple[np.ndarray, dict]:
    """
    Load one .mat file, extract features with correct 51,200 Hz fs.

    Returns
    -------
    matrix : (N_valid_segments, 12) float32
    file_meta : dict with per-file metadata fields
    """
    mat    = scipy.io.loadmat(str(mat_path))
    vib    = mat["data"].ravel().astype(np.float64)
    n_raw  = len(vib)
    fs_field_stored = float(mat["fs"][0, 0])

    # Validate rpm if present — flag corrupted files
    rpm_valid: bool | None = None
    if "rpm" in mat:
        rpm = mat["rpm"].ravel().astype(np.float64)
        rpm_ok = (np.isfinite(rpm).all() and
                  -100 <= rpm.min() and rpm.max() < 10_000 and
                  abs(rpm.mean()) < 3_000)
        rpm_valid = bool(rpm_ok)

    hop    = SEGMENT_SAMPLES // 2    # 50% overlap
    starts = range(0, n_raw - SEGMENT_SAMPLES + 1, hop)
    rows: list[np.ndarray] = []
    for s in starts:
        seg = vib[s : s + SEGMENT_SAMPLES]
        if np.isfinite(seg).all():
            rows.append(_extract_features_segment(seg))

    if not rows:
        raise ValueError(f"No valid segments in {mat_path}")

    matrix = np.stack(rows, axis=0)

    duration_s = n_raw / FS_HZ
    file_meta = {
        "source_file":      mat_path.name,
        "n_raw_samples":    n_raw,
        "duration_s":       round(duration_s, 3),
        "n_segments":       len(rows),
        "fs_used_hz":       FS_HZ,
        "fs_field_stored":  fs_field_stored,   # unknown meaning, stored for reference
        "rpm_valid":        rpm_valid,         # None = no rpm channel; False = corrupted
    }
    return matrix, file_meta


# ── Train / test split ────────────────────────────────────────────────────────

def build_file_split(
    mat_files: list[Path],
    train_bearing_models: set[str] = TRAIN_BEARING_MODELS,
) -> tuple[list[Path], list[Path]]:
    """
    Split by FILE, by bearing model — never by window.

    Train: Normal (N) files from bearing models in train_bearing_models
           (default: 6204=code "4", 6205=code "5")
    Test:  ALL fault files + held-out Normal files (other bearing models)

    Returns (train_files, test_files). Caller must verify no overlap.
    """
    train_files: list[Path] = []
    test_files:  list[Path] = []

    for f in sorted(mat_files):
        parsed = parse_filename(f.name)
        if parsed is None:
            continue
        prefix, bearing_code, load_code = parsed
        label = LABEL_MAP[prefix]

        if label == "normal" and bearing_code in train_bearing_models:
            train_files.append(f)
        else:
            test_files.append(f)

    return train_files, test_files


# ── Main processing ───────────────────────────────────────────────────────────

def process(raw_dir: Path, out_path: Path, verbose: bool = True) -> None:
    """Read all .mat files, extract features at 51,200 Hz, save NPZ."""

    mat_files = sorted(raw_dir.glob("*.mat"))
    if not mat_files:
        print(f"ERROR: No .mat files found in {raw_dir}", file=sys.stderr)
        sys.exit(1)

    # Inventory
    parsed_files: list[tuple[Path, str, str, str]] = []
    skipped: list[str] = []
    for f in mat_files:
        result = parse_filename(f.name)
        if result is None:
            skipped.append(f.name)
        else:
            parsed_files.append((f, *result))

    if skipped:
        print(f"  Skipped (unrecognised filename): {skipped}")

    from collections import Counter
    counts = Counter(prefix for _, prefix, _, _ in parsed_files)
    print("\nHUST file inventory:")
    print(f"  {'Prefix':<6} {'Label':<15} {'Count':>6}")
    for prefix, label in LABEL_MAP.items():
        print(f"  {prefix:<6} {label:<15} {counts.get(prefix, 0):>6}")

    # Collect features per class + registry
    class_data:    dict[str, list[np.ndarray]] = {v: [] for v in LABEL_MAP.values()}
    file_registry: list[dict] = []

    for f, prefix, bearing_code, load_code in parsed_files:
        label = LABEL_MAP[prefix]
        bearing_name = BEARING_MODELS.get(bearing_code, f"unknown({bearing_code})")
        load_name    = LOAD_CODES.get(load_code, f"unknown({load_code})")
        if verbose:
            print(f"  {f.name:<18} ...", end=" ", flush=True)

        matrix, file_meta = mat_to_features(f)
        class_data[label].append(matrix)

        file_meta.update({
            "fault_type":    label,
            "fault_prefix":  prefix,
            "bearing_model": bearing_name,
            "load_w":        load_name,
            "bearing_code":  bearing_code,
            "load_code":     load_code,
        })
        file_registry.append(file_meta)

        if verbose:
            rpm_note = ""
            if file_meta["rpm_valid"] is False:
                rpm_note = " [rpm CORRUPTED]"
            elif file_meta["rpm_valid"] is None:
                rpm_note = " [no rpm chan]"
            dur = file_meta["duration_s"]
            print(f"n_seg={matrix.shape[0]}  dur={dur:.2f}s{rpm_note}")

    # Concatenate
    class_matrices: dict[str, np.ndarray] = {}
    for label, mats in class_data.items():
        if mats:
            class_matrices[label] = np.concatenate(mats, axis=0)

    print("\nClass summary:")
    print(f"  {'Label':<15} {'Windows':>9}  Files")
    total = 0
    for label in LABEL_MAP.values():
        arr = class_matrices.get(label)
        n = arr.shape[0] if arr is not None else 0
        n_files = len([r for r in file_registry if r["fault_type"] == label])
        total += n
        print(f"  {label:<15} {n:>9}  {n_files}")
    print(f"  {'TOTAL':<15} {total:>9}")

    # Train/test split
    all_paths = [f for f, *_ in parsed_files]
    train_files, test_files = build_file_split(all_paths)
    train_set = {f.name for f in train_files}
    test_set  = {f.name for f in test_files}
    overlap   = train_set & test_set
    if overlap:
        raise RuntimeError(f"BUG: files in both train and test: {overlap}")
    print(f"\nFile-level split:")
    print(f"  Train ({len(train_files)} files — normal, bearing 6204+6205):")
    for f in train_files:
        info = next(r for r in file_registry if r["source_file"] == f.name)
        print(f"    {f.name}  ({info['bearing_model']}, {info['load_w']})")
    print(f"  Test ({len(test_files)} files — held-out normal + all faults)")
    print(f"  Overlap check: {'FAIL' if overlap else 'PASS (no file in both sets)'}")

    # Save
    save_dict: dict[str, object] = {}
    for label, arr in class_matrices.items():
        save_dict[f"X_{label}"] = arr

    metadata = {
        "source":               "HUST Bearing Dataset (DOI: 10.17632/cbv7jyx4p9)",
        "nature":               "Real lab accelerometer recordings of bearing faults",
        "fs_hz":                FS_HZ,
        "fs_note":              (
            "51,200 Hz confirmed by: 512,000 samples / 51,200 Hz = 10.000 s exactly. "
            "The 'fs' field in each .mat file has unknown meaning (~22-25 in some unit); "
            "it is stored in file_registry['fs_field_stored'] for reference but NOT used."
        ),
        "segment_samples":      SEGMENT_SAMPLES,
        "overlap":              OVERLAP_RATIO,
        "window_duration_s":    SEGMENT_SAMPLES / FS_HZ,
        "feature_names":        FEATURE_NAMES,
        "fft_bands_hz":         FFT_BANDS_HZ,
        "filename_coding": {
            "fault_prefix":  "N/I/O/B/IB/IO/OB",
            "bearing_code":  "4=6204, 5=6205, 6=6206, 7=6207, 8=6208",
            "load_code":     "0=0W, 2=200W, 4=400W",
            "note":          "B and IB faults not tested on 6204 — no B4xx/IB4xx files",
        },
        "rpm_note":             (
            "rpm channel present in some files only. B602.mat has corrupted rpm "
            "(mean ≈ −23.7 million). rpm is NEVER used as a model feature."
        ),
        "train_bearing_models": sorted(TRAIN_BEARING_MODELS),
        "train_files":          [f.name for f in train_files],
        "test_files":           [f.name for f in test_files],
        "file_registry":        file_registry,
        "n_per_class":          {
            label: class_matrices[label].shape[0]
            for label in class_matrices
        },
    }
    save_dict["metadata"] = np.array([metadata], dtype=object)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(str(out_path), **save_dict)
    size_kb = out_path.stat().st_size / 1024
    print(f"\nSaved: {out_path}  ({size_kb:.1f} KB)")


# ── Verify ────────────────────────────────────────────────────────────────────

def verify(out_path: Path) -> None:
    data = np.load(str(out_path), allow_pickle=True)
    meta = data["metadata"].item()
    print(f"\nHUST features NPZ: {out_path}")
    print(f"  Source:   {meta['source']}")
    print(f"  Nature:   {meta['nature']}")
    print(f"  fs:       {meta['fs_hz']} Hz  (window={meta['window_duration_s']:.4f} s, "
          f"{meta['segment_samples']} samples, {meta['overlap']*100:.0f}% overlap)")
    print(f"  Features ({len(meta['feature_names'])}): {meta['feature_names']}")
    print(f"  FFT bands (Hz): {meta['fft_bands_hz']}")
    print(f"\n  Class windows:")
    for key in sorted(data.files):
        if key == "metadata":
            continue
        arr = data[key]
        print(f"    {key:<22} shape={arr.shape}")
    fr = meta["file_registry"]
    corrupted = [r["source_file"] for r in fr if r.get("rpm_valid") is False]
    if corrupted:
        print(f"\n  Corrupted rpm files (rpm not used): {corrupted}")
    print(f"\n  Train files ({len(meta['train_files'])}): {meta['train_files']}")
    print(f"  Test files  ({len(meta['test_files'])})")


# ── Show split ────────────────────────────────────────────────────────────────

def show_split(raw_dir: Path) -> None:
    mat_files = sorted(raw_dir.glob("*.mat"))
    train_files, test_files = build_file_split(mat_files)
    print(f"\nTrain ({len(train_files)} normal files — bearing 6204 + 6205):")
    for f in train_files:
        p = parse_filename(f.name)
        if p:
            print(f"  {f.name}  ({BEARING_MODELS[p[1]]}, {LOAD_CODES[p[2]]})")
    print(f"\nTest ({len(test_files)} files — held-out normal + all faults):")
    for f in test_files:
        p = parse_filename(f.name)
        if p:
            label = LABEL_MAP[p[0]]
            print(f"  {f.name:<18}  [{label}]  ({BEARING_MODELS[p[1]]}, {LOAD_CODES[p[2]]})")
    train_set = {f.name for f in train_files}
    test_set  = {f.name for f in test_files}
    print(f"\nOverlap: {'FAIL — ' + str(train_set & test_set) if train_set & test_set else 'PASS'}")


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw-dir", default="data/raw/hust")
    parser.add_argument("--out",     default="data/processed/hust_features.npz")
    parser.add_argument("--verify",  action="store_true")
    parser.add_argument("--split",   action="store_true")
    parser.add_argument("--quiet",   action="store_true")
    args = parser.parse_args()

    out = Path(args.out)
    if args.verify:
        if not out.exists():
            print(f"ERROR: {out} does not exist.")
            sys.exit(1)
        verify(out)
    elif args.split:
        show_split(Path(args.raw_dir))
    else:
        process(Path(args.raw_dir), out, verbose=not args.quiet)
