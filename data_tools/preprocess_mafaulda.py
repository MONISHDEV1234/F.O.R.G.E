"""
Preprocess MaFaulDa (Machinery Fault Database, UFRJ) -> compact feature NPZ.

Official source: https://www02.smt.ufrj.br/~offshore/mfs/page_01.html
Laboratory:      Signals, Multimedia, and Telecommunications Lab (COPPE/Poli/UFRJ)
Sampling rate:   50,000 Hz (5 s per CSV sequence = 250,000 samples).
Channels (8):    0: tachometer, 1..3: underhang (axial, radial, tangential),
                 4..6: overhang (axial, radial, tangential), 7: microphone.
Channels used:   Col 0 (tachometer), Col 2 (underhang_radial), Col 5 (overhang_radial).

Windowing:       5,000 samples (0.100 s at 50,000 Hz), 50% overlap (hop = 2,500).
                 Shaft-synchronous & low-frequency (<500 Hz) features use a 25,000-sample
                 (0.500 s, df = 2.0 Hz) Hann-windowed context centered on each window.
Features:
  - Base (19):   7 time-domain + 5 FFT bands (0..25 kHz) + 2 env stats + 5 env bands.
  - Sync (+11):  1x/2x/3x underhang amps, 1x/2x overhang amps, 1x cross-location phase
                 (cos, sin), and 4 low-frequency bands (<500 Hz: 5-30, 30-100, 100-250, 250-500 Hz).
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
SYNC_CONTEXT_SAMPLES: int = 25_000  # 0.5 s -> 2.0 Hz frequency resolution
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

LOW_BANDS_HZ: list[tuple[float, float]] = [
    (5, 30),
    (30, 100),
    (100, 250),
    (250, 500),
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

SYNC_EXTRA_NAMES: list[str] = [
    "sync_1x_underhang",
    "sync_2x_underhang",
    "sync_3x_underhang",
    "sync_1x_overhang",
    "sync_2x_overhang",
    "sync_1x_phase_cos",
    "sync_1x_phase_sin",
] + [f"low_band_{int(lo)}-{int(hi)}Hz" for lo, hi in LOW_BANDS_HZ]

SYNC_FEATURE_NAMES: list[str] = FEATURE_NAMES + SYNC_EXTRA_NAMES

CLASS_ZIPS: dict[str, str] = {
    "normal": "normal.zip",
    "imbalance": "imbalance.zip",
    "horizontal_misalignment": "horizontal-misalignment.zip",
}


def measure_tachometer_hz(tach: np.ndarray) -> tuple[float | None, str | None]:
    """
    Derive fundamental 1x shaft frequency (Hz) from tachometer rising edges.
    Uses midpoint crossing with 5 ms (250-sample) debounce.
    Returns (freq_hz, error_reason).
    """
    span = float(np.max(tach) - np.min(tach))
    if span < 1.0:
        return None, f"flat tachometer span={span:.3f}V"
    mid = 0.5 * (float(np.min(tach)) + float(np.max(tach)))
    crossings = np.where((tach[:-1] <= mid) & (tach[1:] > mid))[0]
    valid: list[int] = []
    last = -1000
    for c in crossings:
        if c - last > 250:  # 5 ms debounce -> max 200 Hz
            valid.append(int(c))
            last = int(c)
    if len(valid) < 3:
        return None, f"too few tach edges ({len(valid)})"
    dt_s = (valid[-1] - valid[0]) / FS_HZ
    if dt_s <= 0:
        return None, "zero tach duration"
    freq = (len(valid) - 1) / dt_s
    if not (5.0 <= freq <= 100.0):
        return None, f"out-of-range tach freq={freq:.2f}Hz"
    return float(freq), None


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


def extract_sync_features(
    uh_ctx: np.ndarray,
    oh_ctx: np.ndarray,
    f_shaft: float,
) -> np.ndarray:
    """
    Extract 11 shaft-synchronous & low-frequency (<500 Hz) features from
    0.5 s (25,000-sample, df=2 Hz) Hann-windowed underhang & overhang segments.
    """
    n = len(uh_ctx)
    win = np.hanning(n)
    norm_factor = float(np.sum(win)) * 0.5
    uh_fft = np.fft.rfft((uh_ctx - np.mean(uh_ctx)) * win) / norm_factor
    oh_fft = np.fft.rfft((oh_ctx - np.mean(oh_ctx)) * win) / norm_factor
    freqs = np.fft.rfftfreq(n, d=1.0 / FS_HZ)

    uh_mag = np.abs(uh_fft)
    oh_mag = np.abs(oh_fft)

    def _harm_amp(mag: np.ndarray, target_hz: float) -> float:
        bw = max(2.5, 0.06 * target_hz)
        mask = (freqs >= target_hz - bw) & (freqs <= target_hz + bw)
        if not np.any(mask):
            return 0.0
        return float(np.sqrt(np.sum(mag[mask] ** 2)))

    s1_u = _harm_amp(uh_mag, 1.0 * f_shaft)
    s2_u = _harm_amp(uh_mag, 2.0 * f_shaft)
    s3_u = _harm_amp(uh_mag, 3.0 * f_shaft)
    s1_o = _harm_amp(oh_mag, 1.0 * f_shaft)
    s2_o = _harm_amp(oh_mag, 2.0 * f_shaft)

    # 1x phase difference between underhang and overhang radial at peak bin near f_shaft
    bw1 = max(2.5, 0.06 * f_shaft)
    m1 = np.where((freqs >= f_shaft - bw1) & (freqs <= f_shaft + bw1))[0]
    if len(m1) > 0:
        idx_pk = int(m1[np.argmax(uh_mag[m1])])
        dphi = float(np.angle(uh_fft[idx_pk]) - np.angle(oh_fft[idx_pk]))
        p_cos = float(np.cos(dphi))
        p_sin = float(np.sin(dphi))
    else:
        p_cos, p_sin = 1.0, 0.0

    low_bands = [
        float(np.sum(uh_mag[(freqs >= lo) & (freqs < hi)] ** 2))
        for lo, hi in LOW_BANDS_HZ
    ]

    return np.array(
        [s1_u, s2_u, s3_u, s1_o, s2_o, p_cos, p_sin] + low_bands,
        dtype=np.float32,
    )


def _select_random_seeded(items: list[str], limit: int | None, seed: int = 42) -> list[str]:
    if limit is None or len(items) <= limit:
        return items
    rng = np.random.default_rng(seed)
    chosen = sorted(int(i) for i in rng.choice(len(items), size=limit, replace=False))
    return [items[i] for i in chosen]


def _process_csv_bytes(
    raw_bytes: bytes, source_name: str
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float, str | None]:
    """Parse cols (0=tach, 2=underhang_radial, 5=overhang_radial) and extract base + sync features."""
    arr = np.loadtxt(io.BytesIO(raw_bytes), delimiter=",", usecols=(0, 2, 5), dtype=np.float64)
    tach = arr[:, 0]
    uh = arr[:, 1]
    oh = arr[:, 2]

    f_tach, tach_err = measure_tachometer_hz(tach)
    if f_tach is None:
        f_shaft = float(Path(source_name).stem) * (50.0 / 51.2)
    else:
        f_shaft = f_tach

    n_raw = len(uh)
    starts = list(range(0, n_raw - SEGMENT_SAMPLES + 1, HOP_SAMPLES))
    base_rows: list[np.ndarray] = []
    sync_rows: list[np.ndarray] = []
    half_ctx = SYNC_CONTEXT_SAMPLES // 2

    for s in starts:
        base_f = extract_features_segment(uh[s : s + SEGMENT_SAMPLES])
        base_rows.append(base_f)

        center = s + SEGMENT_SAMPLES // 2
        c0 = max(0, min(n_raw - SYNC_CONTEXT_SAMPLES, center - half_ctx))
        c1 = c0 + SYNC_CONTEXT_SAMPLES
        sync_extra = extract_sync_features(uh[c0:c1], oh[c0:c1], f_shaft)
        sync_rows.append(np.concatenate([base_f, sync_extra], axis=0))

    X_base = np.stack(base_rows, axis=0)
    X_sync = np.stack(sync_rows, axis=0)

    wf_pick = np.linspace(0, len(starts) - 1, min(WAVEFORMS_PER_FILE, len(starts)), dtype=int)
    excerpts = np.stack(
        [uh[starts[i] : starts[i] + WAVEFORM_EXCERPT_SAMPLES].astype(np.float32) for i in wf_pick],
        axis=0,
    )
    return X_base, X_sync, excerpts, wf_pick.astype(np.int32), f_shaft, tach_err


def build_mafaulda_npz(raw_dir: Path, out_path: Path, max_fault_files: int = 24, seed: int = 42) -> None:
    """Process MaFaulDa zip archives into a compact NPZ with base (19) and shaft-sync (30) features."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    arrays: dict[str, np.ndarray] = {}
    file_registry: list[dict] = []
    tach_failures: list[dict] = []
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
                csv_names = _select_random_seeded(csv_names, max_fault_files, seed=seed)

            base_list: list[np.ndarray] = []
            sync_list: list[np.ndarray] = []
            row_cursor = 0
            n_train_files = int(round(len(csv_names) * 0.7)) if fault_type == "normal" else 0

            for idx, member in enumerate(csv_names):
                raw_bytes = zf.read(member)
                X_b, X_s, excerpts, win_idx, f_shaft, tach_err = _process_csv_bytes(raw_bytes, member)
                if tach_err is not None:
                    tach_failures.append({"file": member, "error": tach_err})
                split = "train" if (fault_type == "normal" and idx < n_train_files) else "test"
                n_seg = len(X_b)
                file_registry.append(
                    {
                        "source_file": Path(member).name,
                        "archive_member": member,
                        "fault_type": fault_type,
                        "split": split,
                        "measured_shaft_hz": round(f_shaft, 3),
                        "tach_error": tach_err,
                        "n_segments": n_seg,
                        "class_row_start": row_cursor,
                        "class_row_end": row_cursor + n_seg,
                    }
                )
                row_cursor += n_seg
                base_list.append(X_b)
                sync_list.append(X_s)
                if idx < 3 or (fault_type == "normal" and idx == n_train_files):
                    wf_files.append(Path(member).name)
                    wf_arrays.append(excerpts)
                    wf_indices.append(win_idx)

            if base_list:
                arrays[f"X_{fault_type}"] = np.concatenate(base_list, axis=0)
                arrays[f"X_sync_{fault_type}"] = np.concatenate(sync_list, axis=0)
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
        "sync_context_samples": SYNC_CONTEXT_SAMPLES,
        "channel_index": 2,
        "channel_name": "underhang_radial",
        "feature_names": FEATURE_NAMES,
        "sync_feature_names": SYNC_FEATURE_NAMES,
        "selection_method": "random_without_replacement",
        "selection_seed": seed,
        "max_fault_files": max_fault_files,
        "tach_failures": tach_failures,
        "file_registry": file_registry,
    }
    arrays["metadata"] = np.array([metadata], dtype=object)
    np.savez_compressed(str(out_path), **arrays)
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Saved {out_path} ({size_mb:.2f} MB), tach_failures={len(tach_failures)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Preprocess MaFaulDa zip archives -> NPZ")
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/mafaulda"))
    parser.add_argument("--out", type=Path, default=Path("data/processed/mafaulda_features.npz"))
    parser.add_argument("--max-fault-files", type=int, default=24)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    build_mafaulda_npz(args.raw_dir, args.out, max_fault_files=args.max_fault_files, seed=args.seed)


if __name__ == "__main__":
    main()
