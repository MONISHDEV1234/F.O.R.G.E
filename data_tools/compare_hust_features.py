"""
Empirical comparison of HUST window lengths and envelope-spectrum features
under both split protocols:
  - PRIMARY (per-machine baseline): per bearing model, train on N at loads {00, 02},
    test on held-out N at load {04} + all faults of that bearing model.
  - SECONDARY (cross-bearing stress test): train on N of bearings {6204, 6205},
    test on held-out N of {6206, 6207, 6208} + all faults.

Metrics reported (no headline accuracy/F1 alone):
  - False-alarm rate (FAR) on held-out normal
  - Per-class recall for I, O, B, IB, IO, OB
  - Overall fault recall & AUROC (held-out normal vs all faults)
  - Prevalence shown next to every metric.

Run:
    cd /home/dark/Documents/FORGE/forge
    backend/venv/bin/python data_tools/compare_hust_features.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import scipy.io
from scipy.signal import hilbert
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data_tools.preprocess_hust import (
    BEARING_MODELS,
    FFT_BANDS_HZ,
    FS_HZ,
    LABEL_MAP,
    parse_filename,
)

RAW_DIR = ROOT / "data" / "raw" / "hust"

# Envelope spectrum bands (Hz) — bearing fault characteristic frequencies (BPFI, BPFO, BSF, FTF)
# and their harmonics typically lie in 0–1,000 Hz, with higher harmonics up to 5,000 Hz.
ENV_BANDS_HZ: list[tuple[float, float]] = [
    (5, 100),       # Shaft speed + FTF / low harmonics
    (100, 300),     # Fundamental BPFO / BPFI / BSF range for 6204-6208 at ~600-1000 RPM
    (300, 800),     # 2nd-5th harmonics
    (800, 2_000),   # Higher fault harmonics
    (2_000, 5_000), # High-frequency modulation
]


def extract_features_window(seg: np.ndarray, use_envelope: bool = False) -> np.ndarray:
    """Extract 12 base features + optional 7 envelope-spectrum features from a 1D segment."""
    n = len(seg)
    rms = float(np.sqrt(np.mean(seg ** 2)))
    peak = float(np.max(np.abs(seg)))
    std = float(np.std(seg))
    crest = peak / (rms + 1e-12)
    centered = seg - np.mean(seg)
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
    feats = [rms, crest, kurt, skew, p2p, std, shape] + band_energies

    if use_envelope:
        # Analytic signal via Hilbert transform → amplitude envelope (DC-removed)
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
        feats.extend([env_kurt, env_crest] + env_bands)

    return np.array(feats, dtype=np.float32)


def load_all_files(window_samples: int, use_envelope: bool) -> list[dict]:
    """Load and featurize all 99 HUST .mat files once for a given config."""
    hop = window_samples // 2
    records = []
    for f in sorted(RAW_DIR.glob("*.mat")):
        parsed = parse_filename(f.name)
        if parsed is None:
            continue
        prefix, bearing_code, load_code = parsed
        label = LABEL_MAP[prefix]
        mat = scipy.io.loadmat(str(f))
        vib = mat["data"].ravel().astype(np.float64)
        rows = []
        for s in range(0, len(vib) - window_samples + 1, hop):
            seg = vib[s : s + window_samples]
            if np.isfinite(seg).all():
                rows.append(extract_features_window(seg, use_envelope=use_envelope))
        if rows:
            records.append({
                "file": f.name,
                "prefix": prefix,
                "label": label,
                "bearing": bearing_code,
                "load": load_code,
                "X": np.stack(rows, axis=0),
            })
    return records


def eval_iforest(X_train: np.ndarray, test_records: list[dict]) -> dict:
    """Fit StandardScaler + IsolationForest on X_train (normal only) and score test_records."""
    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_train)
    clf = IsolationForest(
        n_estimators=200,
        contamination=0.01,
        random_state=42,
        n_jobs=-1,
    )
    clf.fit(X_tr_s)

    y_true_bin = []
    y_scores = []
    by_label: dict[str, list[int]] = {}

    for rec in test_records:
        X_te_s = scaler.transform(rec["X"])
        preds = clf.predict(X_te_s)        # 1 = normal, -1 = anomaly
        scores = -clf.decision_function(X_te_s)  # higher = more anomalous
        is_anom = (preds == -1).astype(int)

        lbl = rec["label"]
        by_label.setdefault(lbl, []).extend(is_anom.tolist())

        true_val = 0 if lbl == "normal" else 1
        y_true_bin.extend([true_val] * len(is_anom))
        y_scores.extend(scores.tolist())

    auroc = float(roc_auc_score(y_true_bin, y_scores))
    normal_preds = by_label.get("normal", [])
    far = float(np.mean(normal_preds)) if normal_preds else float("nan")

    fault_preds = []
    per_class = {}
    for lbl in ["inner", "outer", "ball", "inner_ball", "inner_outer", "outer_ball"]:
        arr = by_label.get(lbl, [])
        if arr:
            per_class[lbl] = (float(np.mean(arr)), len(arr))
            fault_preds.extend(arr)

    return {
        "auroc": auroc,
        "far": far,
        "n_normal": len(normal_preds),
        "fault_recall": float(np.mean(fault_preds)),
        "n_fault": len(fault_preds),
        "per_class": per_class,
    }


def run_primary_protocol(records: list[dict]) -> dict:
    """
    PRIMARY (per-machine baseline):
      For each bearing model separately, train on N at loads {00, 02},
      test on held-out N at load {04} + all faults of that same bearing.
      Aggregate predictions across all 5 bearings to compute pooled metrics.
    """
    all_y_true = []
    all_y_scores = []
    by_label: dict[str, list[int]] = {}

    for b_code in sorted(BEARING_MODELS.keys()):
        b_recs = [r for r in records if r["bearing"] == b_code]
        train_recs = [r for r in b_recs if r["label"] == "normal" and r["load"] in {"00", "02"}]
        test_recs = [
            r for r in b_recs
            if (r["label"] == "normal" and r["load"] == "04") or r["label"] != "normal"
        ]
        # Verify zero file overlap
        assert not ({r["file"] for r in train_recs} & {r["file"] for r in test_recs})

        X_train = np.concatenate([r["X"] for r in train_recs], axis=0)
        scaler = StandardScaler()
        X_tr_s = scaler.fit_transform(X_train)
        clf = IsolationForest(n_estimators=200, contamination=0.01, random_state=42, n_jobs=-1)
        clf.fit(X_tr_s)

        for rec in test_recs:
            X_te_s = scaler.transform(rec["X"])
            preds = (clf.predict(X_te_s) == -1).astype(int)
            scores = -clf.decision_function(X_te_s)
            lbl = rec["label"]
            by_label.setdefault(lbl, []).extend(preds.tolist())
            all_y_true.extend([0 if lbl == "normal" else 1] * len(preds))
            all_y_scores.extend(scores.tolist())

    normal_preds = by_label.get("normal", [])
    fault_preds = []
    per_class = {}
    for lbl in ["inner", "outer", "ball", "inner_ball", "inner_outer", "outer_ball"]:
        arr = by_label.get(lbl, [])
        if arr:
            per_class[lbl] = (float(np.mean(arr)), len(arr))
            fault_preds.extend(arr)

    return {
        "auroc": float(roc_auc_score(all_y_true, all_y_scores)),
        "far": float(np.mean(normal_preds)),
        "n_normal": len(normal_preds),
        "fault_recall": float(np.mean(fault_preds)),
        "n_fault": len(fault_preds),
        "per_class": per_class,
    }


def run_secondary_protocol(records: list[dict]) -> dict:
    """
    SECONDARY (cross-bearing stress test):
      Train on N of bearings {6204, 6205},
      test on held-out N of {6206, 6207, 6208} + all fault files.
    """
    train_recs = [r for r in records if r["label"] == "normal" and r["bearing"] in {"4", "5"}]
    test_recs = [
        r for r in records
        if not (r["label"] == "normal" and r["bearing"] in {"4", "5"})
    ]
    assert not ({r["file"] for r in train_recs} & {r["file"] for r in test_recs})
    X_train = np.concatenate([r["X"] for r in train_recs], axis=0)
    return eval_iforest(X_train, test_recs)


def main():
    configs = [
        ("0.1s (5120), 12 base",          5_120,  False),
        ("0.1s (5120), 19 base+env",      5_120,  True),
        ("0.5s (25600), 12 base",         25_600, False),
        ("0.5s (25600), 19 base+env",     25_600, True),
        ("1.0s (51200), 19 base+env",     51_200, True),
    ]

    for name, win, env in configs:
        print(f"\n{'='*72}")
        print(f"CONFIG: {name}")
        records = load_all_files(win, env)
        for proto_name, res in [
            ("PRIMARY (per-bearing, N@00+02 -> N@04+faults)", run_primary_protocol(records)),
            ("SECONDARY (cross-bearing, N@4+5 -> N@678+faults)", run_secondary_protocol(records)),
        ]:
            total = res["n_normal"] + res["n_fault"]
            prev = res["n_fault"] / total
            print(f"\n  [{proto_name}]")
            print(f"    Prevalence (fault): {prev*100:.1f}% ({res['n_fault']}/{total}; held-out normal={res['n_normal']})")
            print(f"    AUROC:              {res['auroc']:.4f}")
            print(f"    False-Alarm Rate:   {res['far']*100:.2f}% (on {res['n_normal']} normal windows)")
            print(f"    Overall Fault Rec:  {res['fault_recall']*100:.2f}% (on {res['n_fault']} fault windows)")
            cls_str = " | ".join(
                f"{k}={v[0]*100:.1f}% (n={v[1]})" for k, v in res["per_class"].items()
            )
            print(f"    Per-class recall:   {cls_str}")


if __name__ == "__main__":
    main()
