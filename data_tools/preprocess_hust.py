"""
Preprocess HUST Bearing Dataset → compact feature NPZ.

HUST Bearing Dataset (Hanoi University of Science and Technology)
  Paper:   Nguyen Thuan & Hoang Si Hong, "HUST bearing: a practical dataset
           for ball bearing fault diagnosis", BMC Research Notes (2023),
           DOI: 10.1186/s13104-023-06400-4
  Dataset: Mendeley Data, DOI: 10.17632/cbv7jyx4p9, CC BY 4.0
  Nature:  Real lab accelerometer recordings of bearing faults (academic testbench).

Sampling rate: 51,200 Hz (fixed).
Windowing:     5,120 samples (0.100 s) with 50% overlap (hop = 2,560 samples).
               Chosen over 0.5 s / 1.0 s after empirical comparison in
               data_tools/compare_hust_features.py (better AUROC and FAR on
               held-out normal under both per-bearing and cross-bearing splits).

Features (19 per window):
  - 7 time-domain: rms, crest_factor, kurtosis, skewness, peak_to_peak, std, shape_factor
  - 5 FFT bands (Hz, Nyquist = 25,600 Hz):
      0–1,000 Hz, 1,000–3,000 Hz, 3,000–6,000 Hz, 6,000–10,000 Hz, 10,000–25,600 Hz
  - 7 envelope-spectrum (Hilbert analytic amplitude, AC component):
      env_kurtosis, env_crest, and 5 envelope FFT bands:
      5–100 Hz, 100–300 Hz, 300–800 Hz, 800–2,000 Hz, 2,000–5,000 Hz

Splits (strictly by FILE, never by window):
  - PRIMARY (per-machine baseline): per bearing model, train on N at loads {00, 02},
    test on held-out N at load {04} + all fault files of that same bearing model.
  - SECONDARY (cross-bearing stress test): train on N of bearings {6204, 6205},
    test on held-out N of {6206, 6207, 6208} + all fault files.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import scipy.io
from scipy.signal import hilbert

LABEL_MAP: dict[str, str] = {
    "N":  "normal",
    "I":  "inner",
    "O":  "outer",
    "B":  "ball",
    "IB": "inner_ball",
    "IO": "inner_outer",
    "OB": "outer_ball",
}

BEARING_MODELS: dict[str, str] = {
    "4": "6204",
    "5": "6205",
    "6": "6206",
    "7": "6207",
    "8": "6208",
}

LOAD_CODES: dict[str, str] = {
    "00": "0W",
    "02": "200W",
    "04": "400W",
}

FS_HZ: float = 51_200.0
SEGMENT_SAMPLES: int = 5_120
OVERLAP_RATIO: float = 0.5

FFT_BANDS_HZ: list[tuple[float, float]] = [
    (0,       1_000),
    (1_000,   3_000),
    (3_000,   6_000),
    (6_000,  10_000),
    (10_000, 25_600),
]

ENV_BANDS_HZ: list[tuple[float, float]] = [
    (5,     100),
    (100,   300),
    (300,   800),
    (800,   2_000),
    (2_000, 5_000),
]

FEATURE_NAMES: list[str] = (
    [
        "rms", "crest_factor", "kurtosis", "skewness",
        "peak_to_peak", "std", "shape_factor",
    ]
    + [f"fft_band_{i}_{int(lo)}-{int(hi)}Hz" for i, (lo, hi) in enumerate(FFT_BANDS_HZ)]
    + ["env_kurtosis", "env_crest"]
    + [f"env_band_{i}_{int(lo)}-{int(hi)}Hz" for i, (lo, hi) in enumerate(ENV_BANDS_HZ)]
)

TRAIN_BEARING_MODELS: set[str] = {"4", "5"}
PRIMARY_TRAIN_LOADS: set[str] = {"00", "02"}
PRIMARY_TEST_NORMAL_LOADS: set[str] = {"04"}

_FNAME_RE = re.compile(r"^([A-Z]+)([4-8])(\d{2})\.mat$")


def parse_filename(fname: str) -> tuple[str, str, str] | None:
    """Parse HUST filename into (fault_prefix, bearing_code, load_code)."""
    m = _FNAME_RE.match(Path(fname).stem + ".mat")
    if m is None:
        return None
    prefix = m.group(1)
    if prefix not in LABEL_MAP:
        return None
    return prefix, m.group(2), m.group(3)


def _extract_features_segment(seg: np.ndarray) -> np.ndarray:
    """Extract 19 time, FFT-band, and Hilbert-envelope features from a 1D segment at 51,200 Hz."""
    n = len(seg)
    rms = np.sqrt(np.mean(seg ** 2))
    peak = np.max(np.abs(seg))
    std = np.std(seg)
    crest = peak / (rms + 1e-12)
    centered = seg - seg.mean()
    kurt = float(np.mean(centered ** 4) / (std ** 4 + 1e-12))
    skew = float(np.mean(centered ** 3) / (std ** 3 + 1e-12))
    p2p = float(np.ptp(seg))
    shape = float(rms / (np.mean(np.abs(seg)) + 1e-12))

    fft_mag = np.abs(np.fft.rfft(seg)) / n
    freqs = np.fft.rfftfreq(n, d=1.0 / FS_HZ)
    band_energies = [
        float(np.sum(fft_mag[(freqs >= lo) & (freqs < hi)] ** 2))
        for lo, hi in FFT_BANDS_HZ
    ]

    env = np.abs(hilbert(seg))
    env_ac = env - np.mean(env)
    env_std = float(np.std(env_ac))
    env_rms = float(np.sqrt(np.mean(env_ac ** 2)))
    env_kurt = float(np.mean(env_ac ** 4) / (env_std ** 4 + 1e-12))
    env_crest = float(np.max(np.abs(env_ac)) / (env_rms + 1e-12))
    env_fft = np.abs(np.fft.rfft(env_ac)) / n
    env_bands = [
        float(np.sum(env_fft[(freqs >= lo) & (freqs < hi)] ** 2))
        for lo, hi in ENV_BANDS_HZ
    ]

    return np.array(
        [rms, crest, kurt, skew, p2p, std, shape]
        + band_energies
        + [env_kurt, env_crest]
        + env_bands,
        dtype=np.float32,
    )


def mat_to_features(mat_path: Path) -> tuple[np.ndarray, dict]:
    """Load one .mat file and extract 19 features per 5,120-sample window at 51,200 Hz."""
    mat = scipy.io.loadmat(str(mat_path))
    vib = mat["data"].ravel().astype(np.float64)
    n_raw = len(vib)
    fs_field_stored = float(mat["fs"][0, 0])

    rpm_valid: bool | None = None
    if "rpm" in mat:
        rpm = mat["rpm"].ravel().astype(np.float64)
        rpm_ok = (
            np.isfinite(rpm).all()
            and -100 <= rpm.min()
            and rpm.max() < 10_000
            and abs(rpm.mean()) < 3_000
        )
        rpm_valid = bool(rpm_ok)

    hop = SEGMENT_SAMPLES // 2
    starts = range(0, n_raw - SEGMENT_SAMPLES + 1, hop)
    rows: list[np.ndarray] = []
    for s in starts:
        seg = vib[s : s + SEGMENT_SAMPLES]
        if np.isfinite(seg).all():
            rows.append(_extract_features_segment(seg))

    if not rows:
        raise ValueError(f"No valid segments in {mat_path}")

    matrix = np.stack(rows, axis=0)
    file_meta = {
        "source_file": mat_path.name,
        "n_raw_samples": n_raw,
        "duration_s": round(n_raw / FS_HZ, 3),
        "n_segments": len(rows),
        "fs_used_hz": FS_HZ,
        "fs_field_stored": fs_field_stored,
        "rpm_valid": rpm_valid,
    }
    return matrix, file_meta


def build_primary_splits(
    mat_files: list[Path],
    train_loads: set[str] = PRIMARY_TRAIN_LOADS,
) -> dict[str, tuple[list[Path], list[Path]]]:
    """
    PRIMARY (per-machine baseline):
      For each bearing model separately, train on Normal files at train_loads
      (default: 00, 02) and test on held-out Normal files at other loads (04)
      plus ALL fault files of that same bearing model.
    Returns dict[bearing_code -> (train_files, test_files)].
    """
    splits: dict[str, tuple[list[Path], list[Path]]] = {b: ([], []) for b in BEARING_MODELS}
    for f in sorted(mat_files):
        parsed = parse_filename(f.name)
        if parsed is None:
            continue
        prefix, bearing_code, load_code = parsed
        label = LABEL_MAP[prefix]
        train_list, test_list = splits[bearing_code]
        if label == "normal" and load_code in train_loads:
            train_list.append(f)
        else:
            test_list.append(f)
    return splits


def build_file_split(
    mat_files: list[Path],
    train_bearing_models: set[str] = TRAIN_BEARING_MODELS,
) -> tuple[list[Path], list[Path]]:
    """
    SECONDARY (cross-bearing stress test):
      Train on Normal files from train_bearing_models (6204, 6205);
      test on held-out Normal files (6206, 6207, 6208) + all fault files.
    """
    train_files: list[Path] = []
    test_files: list[Path] = []

    for f in sorted(mat_files):
        parsed = parse_filename(f.name)
        if parsed is None:
            continue
        prefix, bearing_code, _ = parsed
        label = LABEL_MAP[prefix]
        if label == "normal" and bearing_code in train_bearing_models:
            train_files.append(f)
        else:
            test_files.append(f)

    return train_files, test_files


def process(raw_dir: Path, out_path: Path, verbose: bool = True) -> None:
    """Read all .mat files, extract 19 features at 51,200 Hz, save NPZ."""
    mat_files = sorted(raw_dir.glob("*.mat"))
    if not mat_files:
        print(f"ERROR: No .mat files found in {raw_dir}", file=sys.stderr)
        sys.exit(1)

    parsed_files: list[tuple[Path, str, str, str]] = []
    for f in mat_files:
        result = parse_filename(f.name)
        if result is not None:
            parsed_files.append((f, *result))

    class_data: dict[str, list[np.ndarray]] = {v: [] for v in LABEL_MAP.values()}
    class_row_cursor: dict[str, int] = {v: 0 for v in LABEL_MAP.values()}
    file_registry: list[dict] = []
    n_sample_wins = 4
    sample_waveforms: list[np.ndarray] = []
    sample_window_indices: list[np.ndarray] = []
    waveform_files: list[str] = []

    for f, prefix, bearing_code, load_code in parsed_files:
        label = LABEL_MAP[prefix]
        matrix, file_meta = mat_to_features(f)
        mat = scipy.io.loadmat(str(f))
        vib = mat["data"].ravel()
        hop = SEGMENT_SAMPLES // 2
        n_seg = matrix.shape[0]
        win_idxs = np.linspace(0, max(0, n_seg - 1), num=n_sample_wins, dtype=np.int32)
        wf_stack = np.stack(
            [vib[int(w) * hop : int(w) * hop + SEGMENT_SAMPLES].astype(np.float32) for w in win_idxs],
            axis=0,
        )
        sample_waveforms.append(wf_stack)
        sample_window_indices.append(win_idxs)
        waveform_files.append(f.name)
        start_row = class_row_cursor[label]
        end_row = start_row + matrix.shape[0]
        class_row_cursor[label] = end_row
        class_data[label].append(matrix)

        file_meta.update({
            "fault_type": label,
            "fault_prefix": prefix,
            "bearing_model": BEARING_MODELS[bearing_code],
            "load_w": LOAD_CODES[load_code],
            "bearing_code": bearing_code,
            "load_code": load_code,
            "class_row_start": start_row,
            "class_row_end": end_row,
        })
        file_registry.append(file_meta)
        if verbose:
            print(f"  {f.name:<12} n_seg={matrix.shape[0]}  n_raw={file_meta['n_raw_samples']}")

    class_matrices: dict[str, np.ndarray] = {
        label: np.concatenate(mats, axis=0)
        for label, mats in class_data.items()
        if mats
    }

    all_paths = [f for f, *_ in parsed_files]
    primary_splits = build_primary_splits(all_paths)
    primary_meta = {
        BEARING_MODELS[b]: {
            "train_files": [f.name for f in tr],
            "test_files": [f.name for f in te],
        }
        for b, (tr, te) in primary_splits.items()
    }
    train_files, test_files = build_file_split(all_paths)

    save_dict: dict[str, object] = {
        f"X_{label}": arr for label, arr in class_matrices.items()
    }
    save_dict["sample_waveforms"] = np.stack(sample_waveforms, axis=0)
    save_dict["sample_window_indices"] = np.stack(sample_window_indices, axis=0)
    save_dict["waveform_files"] = np.array(waveform_files)
    metadata = {
        "source": (
            "HUST bearing: a practical dataset for ball bearing fault diagnosis "
            "(Nguyen Thuan & Hoang Si Hong, BMC Research Notes 2023, "
            "DOI: 10.1186/s13104-023-06400-4; Dataset DOI: 10.17632/cbv7jyx4p9)"
        ),
        "nature": "Real lab accelerometer recordings of bearing faults",
        "fs_hz": FS_HZ,
        "segment_samples": SEGMENT_SAMPLES,
        "overlap": OVERLAP_RATIO,
        "window_duration_s": SEGMENT_SAMPLES / FS_HZ,
        "feature_names": FEATURE_NAMES,
        "fft_bands_hz": FFT_BANDS_HZ,
        "env_bands_hz": ENV_BANDS_HZ,
        "primary_splits": primary_meta,
        "train_bearing_models": sorted(TRAIN_BEARING_MODELS),
        "train_files": [f.name for f in train_files],
        "test_files": [f.name for f in test_files],
        "file_registry": file_registry,
        "n_per_class": {label: arr.shape[0] for label, arr in class_matrices.items()},
    }
    save_dict["metadata"] = np.array([metadata], dtype=object)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(str(out_path), **save_dict)
    size_kb = out_path.stat().st_size / 1024
    print(f"Saved: {out_path} ({size_kb:.1f} KB), {len(FEATURE_NAMES)} features/window")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", default="data/raw/hust")
    parser.add_argument("--out", default="data/processed/hust_features.npz")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    process(Path(args.raw_dir), Path(args.out), verbose=not args.quiet)
