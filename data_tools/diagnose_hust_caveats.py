"""
Diagnostic script for Phase 3 caveats (Steps 2–5):
  2. Benchmark the actual 133-feature rolling product pipeline (TimeRollingBuffer +
     extract_part_features + PartIsolationForest) on the 3-load rotation.
  3. Protocol 3 (Load Coverage): train on 2 loads (N), test on the 3rd load,
     reporting FAR, NAMUR M rate, NAMUR O/F rate, AUROC, and recall.
  4. Missed outer files (O602, O802, O800): compare feature distributions and
     amplitudes vs normal training files and detected outer files (O604, O804).
  5. Attribution sanity: compute theoretical BPFO, BPFI, BSF for 6204–6208 at
     documented HUST shaft speed (~1,500 RPM / 25 Hz), check overlap with
     ENV_BANDS_HZ, and check if fft_band_4 is also triggered by normal load shift.

Run:
    cd /home/dark/Documents/FORGE/forge
    backend/venv/bin/python data_tools/diagnose_hust_caveats.py
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app.features.extractors import extract_part_features
from app.features.windows import TimeRollingBuffer
from app.ml.isolation_forest import PartIsolationForest
from app.ml.namur import map_namur
from data_tools.evaluate_hust import apply_persistence, bootstrap_file_cis, load_file_records

FAULT_CLASSES = ["inner", "outer", "ball", "inner_ball", "inner_outer", "outer_ball"]


def rolling_133_features(X_19: np.ndarray, feat_names: list[str]) -> np.ndarray:
    """Pass a file's 19-feature windows through the product TimeRollingBuffer(2.0s, min=3)."""
    buf = TimeRollingBuffer(window_seconds=2.0, min_samples=3)
    rows = []
    sensors = tuple(feat_names)
    for i, row in enumerate(X_19):
        ch = {name: float(row[j]) for j, name in enumerate(feat_names)}
        buf.push(i * 0.05, ch)
        if buf.ready:
            vec, _ = extract_part_features(buf.samples, sensors)
            rows.append(vec)
    return np.stack(rows, axis=0)


def step2_benchmark_133_pipeline(records: list[dict], feat_names: list[str]) -> None:
    print("=" * 76)
    print("STEP 2: PRODUCT 133-FEATURE ROLLING PIPELINE (3-LOAD ROTATION)")
    recs_133 = [{**r, "X133": rolling_133_features(r["X"], feat_names)} for r in records]

    rotations = [("00", "02", "04"), ("02", "04", "00"), ("04", "00", "02")]
    pooled_test = []

    for idx, (tr_l, va_l, te_l) in enumerate(rotations, start=1):
        val_scored, test_scored = [], []
        for b_code in sorted({r["bearing"] for r in recs_133}):
            b_recs = [r for r in recs_133 if r["bearing"] == b_code]
            tr = [r for r in b_recs if r["label"] == "normal" and r["load"] == tr_l]
            va = [r for r in b_recs if r["load"] == va_l]
            te = [r for r in b_recs if r["load"] == te_l]

            X_tr = np.concatenate([r["X133"] for r in tr], axis=0)
            scaler = StandardScaler()
            X_tr_s = scaler.fit_transform(X_tr)
            clf = IsolationForest(n_estimators=200, random_state=42, n_jobs=-1)
            clf.fit(X_tr_s)

            for r in va:
                val_scored.append({**r, "scores": -clf.decision_function(scaler.transform(r["X133"]))})
            for r in te:
                test_scored.append({**r, "scores": -clf.decision_function(scaler.transform(r["X133"]))})

        val_norm = np.concatenate([r["scores"] for r in val_scored if r["label"] == "normal"])
        # Calibrate p99 on val normal, k=3, n=5
        thresh = float(np.percentile(val_norm, 99.0))
        for r in test_scored:
            r["threshold"] = thresh
        pooled_test.extend(test_scored)

        y_t = np.concatenate([[0 if r["label"] == "normal" else 1] * len(r["scores"]) for r in test_scored])
        y_s = np.concatenate([r["scores"] for r in test_scored])
        norm_b = np.concatenate([(r["scores"] > thresh).astype(int) for r in test_scored if r["label"] == "normal"])
        flt_b = np.concatenate([(r["scores"] > thresh).astype(int) for r in test_scored if r["label"] != "normal"])
        ep = sum(apply_persistence((r["scores"] > thresh).astype(int), 3, 5)[1] for r in test_scored if r["label"] == "normal")
        print(f"  Rot {idx} (@{te_l}): AUROC={roc_auc_score(y_t, y_s):.4f} | FAR={np.mean(norm_b)*100:.2f}% ({ep} ep/50s) | Recall={np.mean(flt_b)*100:.2f}%")

    y_t = np.concatenate([[0 if r["label"] == "normal" else 1] * len(r["scores"]) for r in pooled_test])
    y_s = np.concatenate([r["scores"] for r in pooled_test])
    norm_b = np.concatenate([(r["scores"] > r["threshold"]).astype(int) for r in pooled_test if r["label"] == "normal"])
    flt_b = np.concatenate([(r["scores"] > r["threshold"]).astype(int) for r in pooled_test if r["label"] != "normal"])
    ep = sum(apply_persistence((r["scores"] > r["threshold"]).astype(int), 3, 5)[1] for r in pooled_test if r["label"] == "normal")
    cis = bootstrap_file_cis(pooled_test, n_boot=500, seed=42)
    print(f"  POOLED 133-feat (prev={np.mean(y_t)*100:.1f}%): AUROC={roc_auc_score(y_t, y_s):.4f} {cis['auroc']} | "
          f"FAR={np.mean(norm_b)*100:.2f}% ({ep} ep/150s) | Recall={np.mean(flt_b)*100:.2f}%")


def _bootstrap_protocol3_cis(
    file_records: list[dict],
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, tuple[float, float]]:
    """1,000-iteration file-level bootstrap 95% CIs for Protocol 3."""
    rng = np.random.default_rng(seed)
    norm_recs = [r for r in file_records if r["label"] == "normal"]
    flt_recs = [r for r in file_records if r["label"] != "normal"]

    b_auroc, b_m, b_of, b_rec = [], [], [], []
    for _ in range(n_boot):
        sn = [norm_recs[i] for i in rng.integers(0, len(norm_recs), size=len(norm_recs))]
        sf = [flt_recs[i] for i in rng.integers(0, len(flt_recs), size=len(flt_recs))]

        n_m = np.concatenate([r["is_m"] for r in sn])
        n_of = np.concatenate([r["is_of"] for r in sn])
        f_of = np.concatenate([r["is_of"] for r in sf])

        y_t = np.concatenate([np.zeros(len(n_m)), np.ones(len(f_of))])
        y_s = np.concatenate([r["anom"] for r in sn] + [r["anom"] for r in sf])

        b_m.append(float(np.mean(n_m)))
        b_of.append(float(np.mean(n_of)))
        b_rec.append(float(np.mean(f_of)))
        b_auroc.append(float(roc_auc_score(y_t, y_s)))

    def ci(arr: list[float]) -> tuple[float, float]:
        return float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))

    return {"auroc": ci(b_auroc), "namur_m": ci(b_m), "far_of": ci(b_of), "recall": ci(b_rec)}


def step3_two_load_protocol(records: list[dict], feat_names: list[str]) -> None:
    print("\n" + "=" * 76)
    print("STEP 3: PROTOCOL 3 — TRAIN ON 2 LOADS, TEST ON 3RD LOAD (PartIsolationForest)")
    loads = ["00", "02", "04"]
    pooled_file_recs: list[dict] = []

    for te_l in loads:
        tr_loads = [l for l in loads if l != te_l]
        rot_file_recs: list[dict] = []
        for b_code in sorted({r["bearing"] for r in records}):
            b_recs = [r for r in records if r["bearing"] == b_code]
            tr = [r for r in b_recs if r["label"] == "normal" and r["load"] in tr_loads]
            te = [r for r in b_recs if r["load"] == te_l]

            X_tr = np.concatenate([r["X"] for r in tr], axis=0)
            det = PartIsolationForest(n_estimators=200, random_state=42)
            det.fit(X_tr, feature_names=feat_names)

            for r in te:
                risks, anom_sc = det.score_batch(r["X"])
                rot_file_recs.append({
                    "file": r["file"],
                    "label": r["label"],
                    "is_m": ((risks >= 35.0) & (risks < 55.0)).astype(int),
                    "is_of": (risks >= 55.0).astype(int),
                    "anom": anom_sc,
                })

        pooled_file_recs.extend(rot_file_recs)
        cis = _bootstrap_protocol3_cis(rot_file_recs, n_boot=1000, seed=42)
        n_m = np.concatenate([r["is_m"] for r in rot_file_recs if r["label"] == "normal"])
        n_of = np.concatenate([r["is_of"] for r in rot_file_recs if r["label"] == "normal"])
        f_of = np.concatenate([r["is_of"] for r in rot_file_recs if r["label"] != "normal"])
        y_t = np.concatenate([np.zeros(len(n_m)), np.ones(len(f_of))])
        y_s = np.concatenate(
            [r["anom"] for r in rot_file_recs if r["label"] == "normal"]
            + [r["anom"] for r in rot_file_recs if r["label"] != "normal"]
        )
        print(
            f"  Train {tr_loads} -> Test @{te_l} (prev={np.mean(y_t)*100:.1f}%): "
            f"AUROC={roc_auc_score(y_t, y_s):.4f} [{cis['auroc'][0]:.4f}, {cis['auroc'][1]:.4f}] | "
            f"NAMUR M={np.mean(n_m)*100:.2f}% [{cis['namur_m'][0]*100:.2f}%, {cis['namur_m'][1]*100:.2f}%] | "
            f"FAR (O/F)={np.mean(n_of)*100:.2f}% [{cis['far_of'][0]*100:.2f}%, {cis['far_of'][1]*100:.2f}%] | "
            f"Recall={np.mean(f_of)*100:.2f}% [{cis['recall'][0]*100:.2f}%, {cis['recall'][1]*100:.2f}%]"
        )

    cis = _bootstrap_protocol3_cis(pooled_file_recs, n_boot=1000, seed=42)
    n_m = np.concatenate([r["is_m"] for r in pooled_file_recs if r["label"] == "normal"])
    n_of = np.concatenate([r["is_of"] for r in pooled_file_recs if r["label"] == "normal"])
    f_of = np.concatenate([r["is_of"] for r in pooled_file_recs if r["label"] != "normal"])
    y_t = np.concatenate([np.zeros(len(n_m)), np.ones(len(f_of))])
    y_s = np.concatenate(
        [r["anom"] for r in pooled_file_recs if r["label"] == "normal"]
        + [r["anom"] for r in pooled_file_recs if r["label"] != "normal"]
    )
    print(
        f"  POOLED 2-Load (prev={np.mean(y_t)*100:.1f}%): "
        f"AUROC={roc_auc_score(y_t, y_s):.4f} [{cis['auroc'][0]:.4f}, {cis['auroc'][1]:.4f}] | "
        f"NAMUR M={np.mean(n_m)*100:.2f}% [{cis['namur_m'][0]*100:.2f}%, {cis['namur_m'][1]*100:.2f}%] | "
        f"FAR (O/F)={np.mean(n_of)*100:.2f}% [{cis['far_of'][0]*100:.2f}%, {cis['far_of'][1]*100:.2f}%] | "
        f"Recall={np.mean(f_of)*100:.2f}% [{cis['recall'][0]*100:.2f}%, {cis['recall'][1]*100:.2f}%]"
    )


def step4_investigate_missed_outer(records: list[dict], feat_names: list[str]) -> None:
    print("\n" + "=" * 76)
    print("STEP 4: MISSED OUTER FILES INVESTIGATION (O602, O802, O800 vs Normal & O604/O804)")
    key_feats = ["rms", "kurtosis", "fft_band_4_10000-25600Hz", "env_band_1_100-300Hz", "env_band_2_300-800Hz"]
    idxs = [feat_names.index(f) for f in key_feats]

    targets = ["N600.mat", "N602.mat", "N604.mat", "O602.mat", "O604.mat",
               "N800.mat", "N802.mat", "N804.mat", "O800.mat", "O802.mat", "O804.mat"]
    by_name = {r["file"]: r for r in records}
    print(f"  {'File':10s} | " + " | ".join(f"{f[:14]:>14s}" for f in key_feats))
    for fn in targets:
        X = by_name[fn]["X"]
        means = [float(np.mean(X[:, idx])) for idx in idxs]
        print(f"  {fn:10s} | " + " | ".join(f"{m:14.4f}" for m in means))


def step5_bearing_frequencies() -> None:
    print("\n" + "=" * 76)
    print("STEP 5: THEORETICAL BEARING FAULT FREQUENCIES (BPFO, BPFI, BSF)")
    # Geometry from HUST paper (BMC Research Notes 2023, 10.1186/s13104-023-06400-4) & docs/data.md:
    # 6204: Nb=8, d=7.6mm, D=(20+47)/2=33.5mm
    # 6205: Nb=9, d=7.8mm, D=(25+52)/2=38.5mm
    # 6206: Nb=9, d=9.525mm, D=(30+62)/2=46.0mm
    # 6207: Nb=9, d=11.112mm, D=(35+72)/2=53.5mm
    # 6208: Nb=9, d=11.906mm, D=(40+80)/2=60.0mm
    # Documented HUST speed: ~1,500 RPM (25.0 Hz)
    geom = {
        "6204": (8, 7.6, 33.5),
        "6205": (9, 7.8, 38.5),
        "6206": (9, 9.525, 46.0),
        "6207": (9, 11.112, 53.5),
        "6208": (9, 11.906, 60.0),
    }
    fr = 25.0  # 1500 RPM
    print(f"  Assuming shaft frequency f_r = {fr:.1f} Hz (1,500 RPM), contact angle alpha = 0 deg:")
    for model, (nb, d, D) in geom.items():
        ratio = d / D
        bpfo = 0.5 * nb * fr * (1.0 - ratio)
        bpfi = 0.5 * nb * fr * (1.0 + ratio)
        bsf = (D / (2.0 * d)) * fr * (1.0 - ratio ** 2)
        print(f"    {model}: BPFO={bpfo:6.2f} Hz | BPFI={bpfi:6.2f} Hz | BSF={bsf:6.2f} Hz")


def main() -> None:
    records, meta = load_file_records()
    feat_names = list(meta["feature_names"])
    step2_benchmark_133_pipeline(records, feat_names)
    step3_two_load_protocol(records, feat_names)
    step4_investigate_missed_outer(records, feat_names)
    step5_bearing_frequencies()


if __name__ == "__main__":
    main()
