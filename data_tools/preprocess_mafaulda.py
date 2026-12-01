"""
Preprocess MaFaulDa (Machinery Fault Database, UFRJ) -> compact feature NPZ.

Official source: https://www02.smt.ufrj.br/~offshore/mfs/page_01.html
Laboratory:      Signals, Multimedia, and Telecommunications Lab (COPPE/Poli/UFRJ)
Sampling rate:   50,000 Hz (5 s per CSV sequence = 250,000 samples).
Channels (8):    0: tachometer, 1..3: underhang (axial, radial, tangential),
                 4..6: overhang (axial, radial, tangential), 7: microphone.
Channel used:    Column 2 (underhang bearing radial accelerometer).

Windowing:       5,000 samples (0.100 s at 50,000 Hz), 50% overlap (hop = 2,500).
Features (19):   7 time-domain + 5 FFT bands (up to 25,000 Hz Nyquist)
                 + 2 envelope stats + 5 Hilbert-envelope FFT bands.
Splits:          Strictly by FILE (never by window):
                 - normal: ~70% of files -> train, remaining ~30% -> test
                 - imbalance, horizontal_misalignment: all -> test/replay
"""

from __future__ import annotations

import argparse
import io
import zipfile
from pathlib import Path

import numpy as np
from scipy.signal import hilbert

FS_HZ: float = 50_000.0
SEGMENT_SAMPLES: int = 5_000
HOP_SAMPLES: int = 2_500
ACCEL_COL_IDX: int = 2  # underhang radial accelerometer
WAVEFORM_EXCERPT_SAMPLES: int = 1024
WAVEFORMS_PER_FILE: int = 4

FFT_BANDS_HZ: list[tuple[float, float]] = [
    (0, 1_000),
    (1_000, 3_000),
    (3_000, 6_000),
    (6_000, 10_000),
    (10_000, 25_000),
]

ENV_BANDS_HZ: list[tuple[float, float]] = [
    (5, 100),
    (100, 300),
    (300, 800),
    (800, 2_000),
    (2_000, 5_000),
]

FEATURE_NAMES: list[str] = (
    [
        "rms",
        "crest_factor",
        "kurtosis",
        "skewness",
        "peak_to_peak",
        "std",
        "shape_factor",
    ]
    + [f"fft_band_{i}_{int(lo)}-{int(hi)}Hz" for i, (lo, hi) in enumerate(FFT_BANDS_HZ)]
    + ["env_kurtosis", "env_crest"]
    + [f"env_band_{i}_{int(lo)}-{int(hi)}Hz" for i, (lo, hi) in enumerate(ENV_BANDS_HZ)]
)

CLASS_ZIPS: dict[str, str] = {
    "normal": "normal.zip",
    "imbalance": "imbalance.zip",
    "horizontal_misalignment": "horizontal-misalignment.zip",
}


def extract_features_segment(seg: np.ndarray) -> np.ndarray:
    """Extract 19 time, FFT-band, and Hilbert-envelope features from a 1D segment at 50,000 Hz."""
    n = len(seg)
    rms = float(np.sqrt(np.mean(seg ** 2)))
    peak = float(np.max(np.abs(seg)))
    std = float(np.std(seg))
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


def _select_evenly(items: list[str], limit: int | None) -> list[str]:
    if limit is None or len(items) <= limit:
        return items
    idx = np.linspace(0, len(items) - 1, limit, dtype=int)
    return [items[i] for i in idx]


def _process_csv_bytes(raw_bytes: bytes) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Parse one MaFaulDa 8-column CSV and extract 19-feature windows + sample waveform excerpts."""
    arr = np.loadtxt(io.BytesIO(raw_bytes), delimiter=",", usecols=(ACCEL_COL_IDX,), dtype=np.float64)
    n_raw = len(arr)
    starts = list(range(0, n_raw - SEGMENT_SAMPLES + 1, HOP_SAMPLES))
    rows = [extract_features_segment(arr[s : s + SEGMENT_SAMPLES]) for s in starts]
    X = np.stack(rows, axis=0)

    wf_pick = np.linspace(0, len(starts) - 1, min(WAVEFORMS_PER_FILE, len(starts)), dtype=int)
    excerpts = np.stack(
        [arr[starts[i] : starts[i] + WAVEFORM_EXCERPT_SAMPLES].astype(np.float32) for i in wf_pick],
        axis=0,
    )
    return X, excerpts, wf_pick.astype(np.int32)


def build_mafaulda_npz(raw_dir: Path, out_path: Path, max_fault_files: int = 24) -> None:
    """Process MaFaulDa zip archives into a compact NPZ with file-level train/test splits."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    arrays: dict[str, np.ndarray] = {}
    file_registry: list[dict] = []
    wf_files: list[str] = []
    wf_arrays: list[np.ndarray] = []
    wf_indices: list[np.ndarray] = []

    for fault_type, zip_name in CLASS_ZIPS.items():
        zpath = raw_dir / zip_name
        if not zpath.exists():
            print(f"WARNING: {zpath} not found, skipping {fault_type}")
            continue
        with zipfile.ZipFile(zpath, "r") as zf:
            csv_names = sorted(n for n in zf.namelist() if n.lower().endswith(".csv"))
            if fault_type != "normal":
                csv_names = _select_evenly(csv_names, max_fault_files)

            class_rows: list[np.ndarray] = []
            row_cursor = 0
            n_train_files = int(round(len(csv_names) * 0.7)) if fault_type == "normal" else 0

            for idx, member in enumerate(csv_names):
                raw_bytes = zf.read(member)
                X_file, excerpts, win_idx = _process_csv_bytes(raw_bytes)
                split = "train" if (fault_type == "normal" and idx < n_train_files) else "test"
                n_seg = len(X_file)
                file_registry.append(
                    {
                        "source_file": Path(member).name,
                        "archive_member": member,
                        "fault_type": fault_type,
                        "split": split,
                        "n_segments": n_seg,
                        "class_row_start": row_cursor,
                        "class_row_end": row_cursor + n_seg,
                    }
                )
                row_cursor += n_seg
                class_rows.append(X_file)
                # Store waveform excerpts for up to 3 representative files per class
                if idx < 3 or (fault_type == "normal" and idx == n_train_files):
                    wf_files.append(Path(member).name)
                    wf_arrays.append(excerpts)
                    wf_indices.append(win_idx)

            if class_rows:
                arrays[f"X_{fault_type}"] = np.concatenate(class_rows, axis=0)
                print(f"Processed {fault_type}: {len(csv_names)} files, {row_cursor} windows")

    if wf_arrays:
        arrays["waveform_files"] = np.array(wf_files)
        arrays["sample_waveforms"] = np.stack(wf_arrays, axis=0)
        arrays["sample_window_indices"] = np.stack(wf_indices, axis=0)

    metadata = {
        "dataset": "MaFaulDa (UFRJ)",
        "source_url": "https://www02.smt.ufrj.br/~offshore/mfs/page_01.html",
        "fs_hz": FS_HZ,
        "segment_samples": SEGMENT_SAMPLES,
        "hop_samples": HOP_SAMPLES,
        "channel_index": ACCEL_COL_IDX,
        "channel_name": "underhang_radial",
        "feature_names": FEATURE_NAMES,
        "file_registry": file_registry,
    }
    arrays["metadata"] = np.array([metadata], dtype=object)
    np.savez_compressed(str(out_path), **arrays)
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Saved {out_path} ({size_mb:.2f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Preprocess MaFaulDa zip archives -> NPZ")
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/mafaulda"))
    parser.add_argument("--out", type=Path, default=Path("data/processed/mafaulda_features.npz"))
    parser.add_argument("--max-fault-files", type=int, default=24)
    args = parser.parse_args()
    build_mafaulda_npz(args.raw_dir, args.out, max_fault_files=args.max_fault_files)


if __name__ == "__main__":
    main()
