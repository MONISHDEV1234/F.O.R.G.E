"""
Benchmark script for F.O.R.G.E. v4.0 PartIsolationForest detector.

Evaluates on:
  1. HUST Bearing Dataset (real lab vibration, 51,200 Hz, 19 features/window):
     - PRIMARY protocol: per bearing model, train on Normal at loads {00, 02},
       test on held-out Normal at load {04} + all faults of that same bearing.
     - SECONDARY protocol: cross-bearing stress test, train on Normal of {6204, 6205},
       test on held-out Normal of {6206, 6207, 6208} + all faults.
  2. AI4I 2020 Predictive Maintenance Dataset (published synthetic benchmark, CC BY 4.0):
     - Train on 80% of X_healthy only; test on held-out 20% X_healthy + all X_failure.
     - Explicitly notes RNF (Random Failure, 19 samples) which are non-deterministic.

Writes real measured numbers to docs/benchmark.md.

Reproduce:
    cd /home/dark/Documents/FORGE/forge
    backend/venv/bin/python data_tools/benchmark.py
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.ml.isolation_forest import PartIsolationForest

HUST_NPZ = ROOT / "data" / "processed" / "hust_features.npz"
AI4I_NPZ = ROOT / "data" / "processed" / "ai4i_features.npz"
OUT_MD = ROOT / "docs" / "benchmark.md"


def _slice_by_files(npz: np.lib.npyio.NpzFile, registry: list[dict], filenames: set[str]) -> list[tuple[str, np.ndarray]]:
    """Return list of (fault_type, X_slice) for the given set of filenames."""
    out = []
    for entry in registry:
        if entry["source_file"] in filenames:
            lbl = entry["fault_type"]
            X_cls = npz[f"X_{lbl}"]
            out.append((lbl, X_cls[entry["class_row_start"] : entry["class_row_end"]]))
    return out


def _evaluate_hust_primary(npz: np.lib.npyio.NpzFile, meta: dict) -> dict:
    registry = meta["file_registry"]
    primary_splits = meta["primary_splits"]
    feature_names = meta["feature_names"]

    all_y_true: list[int] = []
    all_scores: list[float] = []
    by_label: dict[str, list[int]] = {}

    for bearing, split_info in sorted(primary_splits.items()):
        train_set = set(split_info["train_files"])
        test_set = set(split_info["test_files"])
        assert not (train_set & test_set), f"Overlap in primary split for {bearing}"

        train_slices = _slice_by_files(npz, registry, train_set)
        X_train = np.concatenate([x for _, x in train_slices], axis=0)

        clf = PartIsolationForest(n_estimators=200, contamination=0.01, random_state=42)
        clf.fit(X_train, feature_names=feature_names)

        for lbl, X_te in _slice_by_files(npz, registry, test_set):
            preds = (clf.model.predict((X_te.astype(np.float64) - clf.scaler.mean_) / clf.scaler.scale_) == -1).astype(int)
            _, anom_scores = clf.score_batch(X_te)
            by_label.setdefault(lbl, []).extend(preds.tolist())
            all_y_true.extend([0 if lbl == "normal" else 1] * len(preds))
            all_scores.extend(anom_scores.tolist())

    return _summarize_hust(by_label, all_y_true, all_scores)


def _evaluate_hust_secondary(npz: np.lib.npyio.NpzFile, meta: dict) -> dict:
    registry = meta["file_registry"]
    feature_names = meta["feature_names"]
    train_set = set(meta["train_files"])
    test_set = set(meta["test_files"])
    assert not (train_set & test_set), "Overlap in secondary split"

    X_train = np.concatenate([x for _, x in _slice_by_files(npz, registry, train_set)], axis=0)
    clf = PartIsolationForest(n_estimators=200, contamination=0.01, random_state=42)
    clf.fit(X_train, feature_names=feature_names)

    all_y_true: list[int] = []
    all_scores: list[float] = []
    by_label: dict[str, list[int]] = {}

    for lbl, X_te in _slice_by_files(npz, registry, test_set):
        preds = (clf.model.predict((X_te.astype(np.float64) - clf.scaler.mean_) / clf.scaler.scale_) == -1).astype(int)
        _, anom_scores = clf.score_batch(X_te)
        by_label.setdefault(lbl, []).extend(preds.tolist())
        all_y_true.extend([0 if lbl == "normal" else 1] * len(preds))
        all_scores.extend(anom_scores.tolist())

    return _summarize_hust(by_label, all_y_true, all_scores)


def _summarize_hust(by_label: dict[str, list[int]], y_true: list[int], scores: list[float]) -> dict:
    normal_preds = by_label.get("normal", [])
    fault_classes = ["inner", "outer", "ball", "inner_ball", "inner_outer", "outer_ball"]
    per_class = {}
    fault_preds = []
    for lbl in fault_classes:
        arr = by_label.get(lbl, [])
        if arr:
            per_class[lbl] = (float(np.mean(arr)), len(arr))
            fault_preds.extend(arr)
    n_norm = len(normal_preds)
    n_fault = len(fault_preds)
    return {
        "auroc": float(roc_auc_score(y_true, scores)),
        "far": float(np.mean(normal_preds)),
        "n_normal": n_norm,
        "fault_recall": float(np.mean(fault_preds)),
        "n_fault": n_fault,
        "prevalence": n_fault / (n_norm + n_fault),
        "per_class": per_class,
    }


def _evaluate_ai4i(npz: np.lib.npyio.NpzFile) -> dict:
    meta = npz["metadata"].item()
    X_healthy = npz["X_healthy"]
    X_failure = npz["X_failure"]
    rng = np.random.default_rng(42)
    perm = rng.permutation(len(X_healthy))
    split = int(0.8 * len(X_healthy))
    X_tr = X_healthy[perm[:split]]
    X_te_norm = X_healthy[perm[split:]]

    clf = PartIsolationForest(n_estimators=200, contamination=0.02, random_state=42)
    clf.fit(X_tr, feature_names=meta["feature_names"])

    p_norm = (clf.model.predict((X_te_norm.astype(np.float64) - clf.scaler.mean_) / clf.scaler.scale_) == -1).astype(int)
    p_fail = (clf.model.predict((X_failure.astype(np.float64) - clf.scaler.mean_) / clf.scaler.scale_) == -1).astype(int)
    _, s_norm = clf.score_batch(X_te_norm)
    _, s_fail = clf.score_batch(X_failure)

    y_true = np.concatenate([np.zeros(len(X_te_norm)), np.ones(len(X_failure))])
    scores = np.concatenate([s_norm, s_fail])

    return {
        "auroc": float(roc_auc_score(y_true, scores)),
        "far": float(np.mean(p_norm)),
        "n_normal": len(X_te_norm),
        "fault_recall": float(np.mean(p_fail)),
        "n_fault": len(X_failure),
        "prevalence": len(X_failure) / (len(X_te_norm) + len(X_failure)),
    }


def main() -> None:
    hust = np.load(str(HUST_NPZ), allow_pickle=True)
    hust_meta = hust["metadata"].item()
    primary = _evaluate_hust_primary(hust, hust_meta)
    secondary = _evaluate_hust_secondary(hust, hust_meta)

    ai4i = np.load(str(AI4I_NPZ), allow_pickle=True)
    ai4i_res = _evaluate_ai4i(ai4i)

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# F.O.R.G.E. v4.0 — Detection Benchmark",
        "",
        f"Generated: {now_str}",
        "",
        "Reproduce all numbers in this document with:",
        "```bash",
        "backend/venv/bin/python data_tools/benchmark.py",
        "```",
        "",
        "## 1. HUST Bearing Dataset (Real Lab Vibration, 51,200 Hz, 19 Features)",
        "",
        "Source: *HUST bearing: a practical dataset for ball bearing fault diagnosis* "
        "(Nguyen Thuan & Hoang Si Hong, *BMC Research Notes* 2023, "
        "DOI: `10.1186/s13104-023-06400-4`; Dataset DOI: `10.17632/cbv7jyx4p9`, CC BY 4.0).",
        "",
        "Windowing: `5,120` samples (`0.100 s`), `50%` overlap (`2,560` hop), `19` features "
        "(7 time-domain + 5 FFT bands + 7 Hilbert envelope-spectrum features). "
        "Model: `PartIsolationForest` trained on **healthy (`normal`) files only**.",
        "",
        "### 1.1 PRIMARY Protocol (Per-Bearing Baseline — Matches Product)",
        "",
        "For each bearing model (`6204`–`6208`) separately: train on `normal` at loads `0W` + `200W`, "
        "test on held-out `normal` at `400W` + all fault files of that same bearing.",
        "",
        f"- **Fault prevalence in test set:** `{primary['prevalence']*100:.1f}%` "
        f"(`{primary['n_fault']}` fault windows / `{primary['n_normal'] + primary['n_fault']}` total; "
        f"`{primary['n_normal']}` held-out normal windows)",
        f"- **AUROC:** `{primary['auroc']:.4f}`",
        f"- **False-Alarm Rate (held-out normal):** `{primary['far']*100:.2f}%` (`n={primary['n_normal']}`)",
        f"- **Overall Fault Recall:** `{primary['fault_recall']*100:.2f}%` (`n={primary['n_fault']}`)",
        "",
        "| Fault Class | Recall | Test Windows (n) |",
        "|---|---|---|",
    ]
    for lbl, (rec, cnt) in primary["per_class"].items():
        lines.append(f"| `{lbl}` | {rec*100:.2f}% | {cnt} |")

    lines.extend([
        "",
        "### 1.2 SECONDARY Protocol (Cross-Bearing Stress Test)",
        "",
        "Train on `normal` of bearings `6204` + `6205`; test on held-out `normal` of `6206`–`6208` + all fault files.",
        "",
        f"- **Fault prevalence in test set:** `{secondary['prevalence']*100:.1f}%` "
        f"(`{secondary['n_fault']}` fault windows / `{secondary['n_normal'] + secondary['n_fault']}` total; "
        f"`{secondary['n_normal']}` held-out normal windows)",
        f"- **AUROC:** `{secondary['auroc']:.4f}`",
        f"- **False-Alarm Rate (held-out normal):** `{secondary['far']*100:.2f}%` (`n={secondary['n_normal']}`)",
        f"- **Overall Fault Recall:** `{secondary['fault_recall']*100:.2f}%` (`n={secondary['n_fault']}`)",
        "",
        "| Fault Class | Recall | Test Windows (n) |",
        "|---|---|---|",
    ])
    for lbl, (rec, cnt) in secondary["per_class"].items():
        lines.append(f"| `{lbl}` | {rec*100:.2f}% | {cnt} |")

    lines.extend([
        "",
        "## 2. AI4I 2020 (Published Synthetic Benchmark, CC BY 4.0)",
        "",
        "> **Disclosure:** AI4I 2020 is a **published synthetic dataset** (UCI ML Repository ID 601), "
        "not real factory telemetry, and has no time axis.",
        "",
        "Protocol: train `PartIsolationForest` on 80% of `X_healthy` (`7,728` rows); "
        "evaluate on held-out 20% `X_healthy` (`1,933` rows) + all `X_failure` (`339` rows, including 19 random RNF failures).",
        "",
        f"- **Fault prevalence in test set:** `{ai4i_res['prevalence']*100:.1f}%` "
        f"(`{ai4i_res['n_fault']}` failure / `{ai4i_res['n_normal'] + ai4i_res['n_fault']}` total)",
        f"- **AUROC:** `{ai4i_res['auroc']:.4f}`",
        f"- **False-Alarm Rate (held-out normal):** `{ai4i_res['far']*100:.2f}%` (`n={ai4i_res['n_normal']}`)",
        f"- **Failure Recall (all failure types incl. RNF):** `{ai4i_res['fault_recall']*100:.2f}%` (`n={ai4i_res['n_fault']}`)",
        "",
    ])

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT_MD}")
    print(f"HUST PRIMARY:   AUROC={primary['auroc']:.4f}, FAR={primary['far']*100:.2f}%, Recall={primary['fault_recall']*100:.2f}%")
    print(f"HUST SECONDARY: AUROC={secondary['auroc']:.4f}, FAR={secondary['far']*100:.2f}%, Recall={secondary['fault_recall']*100:.2f}%")
    print(f"AI4I SYNTHETIC: AUROC={ai4i_res['auroc']:.4f}, FAR={ai4i_res['far']*100:.2f}%, Recall={ai4i_res['fault_recall']*100:.2f}%")


if __name__ == "__main__":
    main()
