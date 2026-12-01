"""
File-level benchmark for MaFaulDa (normal, imbalance, horizontal_misalignment)
from data/processed/mafaulda_features.npz.

Split strictly by FILE and rotation speed (Hz in filename, e.g. 12.288.csv):
  - normal files (49): sorted by speed, assigned deterministically by speed index:
      idx % 3 == 0 -> train (healthy only)
      idx % 3 == 1 -> val
      idx % 3 == 2 -> test (held-out speeds)
  - fault files (imbalance, horizontal_misalignment):
      first ~1/3 by speed -> val (for threshold/persistence calibration)
      remaining ~2/3 -> test (strictly disjoint from val)

Uses the exact same detector (StandardScaler + IsolationForest(n_estimators=200,
random_state=42)), percentile q threshold calibration, (k, n) persistence sweep,
and 1,000-iteration file-level bootstrap 95% CIs as data_tools/evaluate_hust.py.
Note: The 19-feature set was designed for rolling-element bearings (HUST), not
shaft imbalance/misalignment.

Run:
    backend/venv/bin/python -m data_tools.benchmark_mafaulda
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

from data_tools.evaluate_hust import apply_persistence

ROOT = Path(__file__).resolve().parents[1]
NPZ_PATH = ROOT / "data" / "processed" / "mafaulda_features.npz"
FAULT_CLASSES = ["imbalance", "horizontal_misalignment"]


def _parse_speed_hz(source_file: str) -> float:
    try:
        return float(Path(source_file).stem)
    except ValueError:
        return 0.0


def load_mafaulda_records(npz_path: Path = NPZ_PATH) -> tuple[list[dict], dict]:
    d = np.load(str(npz_path), allow_pickle=True)
    meta = d["metadata"][0]
    records = []
    for entry in meta["file_registry"]:
        lbl = entry["fault_type"]
        X_cls = d[f"X_{lbl}"]
        s, e = entry["class_row_start"], entry["class_row_end"]
        records.append({
            "file": entry["source_file"],
            "archive_member": entry.get("archive_member", entry["source_file"]),
            "label": lbl,
            "speed_hz": _parse_speed_hz(entry["source_file"]),
            "duration_s": 5.0,
            "X": X_cls[s:e],
        })
    return records, meta


def split_by_rotation_speed(records: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    norm = sorted([r for r in records if r["label"] == "normal"], key=lambda r: (r["speed_hz"], r["archive_member"]))
    train, val, test = [], [], []
    for idx, r in enumerate(norm):
        if idx % 3 == 0:
            train.append(r)
        elif idx % 3 == 1:
            val.append(r)
        else:
            test.append(r)

    for cls in FAULT_CLASSES:
        cls_recs = sorted([r for r in records if r["label"] == cls], key=lambda r: (r["speed_hz"], r["archive_member"]))
        n_val = max(1, len(cls_recs) // 3)
        val.extend(cls_recs[:n_val])
        test.extend(cls_recs[n_val:])

    tr_set = {r["archive_member"] for r in train}
    va_set = {r["archive_member"] for r in val}
    te_set = {r["archive_member"] for r in test}
    assert not (tr_set & va_set) and not (tr_set & te_set) and not (va_set & te_set)
    return train, val, test


def evaluate_scored(scored: list[dict], thresh: float, k: int, n: int) -> dict:
    y_true_w: list[int] = []
    y_score_w: list[float] = []
    by_label_w: dict[str, list[int]] = defaultdict(list)

    normal_files = 0
    normal_seconds = 0.0
    normal_episodes = 0
    fault_files_total = 0
    fault_files_detected = 0

    for rec in scored:
        raw_bin = (rec["scores"] > thresh).astype(int)
        _, episodes = apply_persistence(raw_bin, k, n)
        lbl = rec["label"]
        is_fault = 0 if lbl == "normal" else 1
        y_true_w.extend([is_fault] * len(raw_bin))
        y_score_w.extend(rec["scores"].tolist())
        by_label_w[lbl].extend(raw_bin.tolist())

        if lbl == "normal":
            normal_files += 1
            normal_seconds += rec["duration_s"]
            normal_episodes += episodes
        else:
            fault_files_total += 1
            if episodes > 0:
                fault_files_detected += 1

    auroc = float(roc_auc_score(y_true_w, y_score_w))
    far_w = float(np.mean(by_label_w["normal"]))
    fault_w_all: list[int] = []
    per_class: dict[str, tuple[float, int, int]] = {}
    for cls in FAULT_CLASSES:
        arr = by_label_w.get(cls, [])
        n_files = sum(1 for r in scored if r["label"] == cls)
        if arr:
            per_class[cls] = (float(np.mean(arr)), len(arr), n_files)
            fault_w_all.extend(arr)

    return {
        "auroc": auroc,
        "far_window": far_w,
        "n_normal_files": normal_files,
        "n_normal_windows": len(by_label_w["normal"]),
        "normal_seconds": normal_seconds,
        "normal_episodes": normal_episodes,
        "fault_recall_window": float(np.mean(fault_w_all)),
        "n_fault_windows": len(fault_w_all),
        "fault_files_detected": fault_files_detected,
        "fault_files_total": fault_files_total,
        "per_class": per_class,
    }


def bootstrap_file_cis(test_scored: list[dict], thresh: float, n_boot: int = 1000, seed: int = 42) -> dict[str, tuple[float, float]]:
    rng = np.random.default_rng(seed)
    by_lbl = defaultdict(list)
    for r in test_scored:
        by_lbl[r["label"]].append(r)
    norm_recs = by_lbl["normal"]
    fault_recs = [r for c in FAULT_CLASSES for r in by_lbl[c]]

    aurocs, fars, recalls = [], [], []
    cls_recalls: dict[str, list[float]] = defaultdict(list)

    for _ in range(n_boot):
        n_samp = [norm_recs[i] for i in rng.integers(0, len(norm_recs), size=len(norm_recs))]
        f_samp = [fault_recs[i] for i in rng.integers(0, len(fault_recs), size=len(fault_recs))]
        n_bin = np.concatenate([(r["scores"] > thresh).astype(int) for r in n_samp])
        f_bin = np.concatenate([(r["scores"] > thresh).astype(int) for r in f_samp])
        n_sc = np.concatenate([r["scores"] for r in n_samp])
        f_sc = np.concatenate([r["scores"] for r in f_samp])
        y_t = np.concatenate([np.zeros(len(n_sc)), np.ones(len(f_sc))])
        y_s = np.concatenate([n_sc, f_sc])
        aurocs.append(float(roc_auc_score(y_t, y_s)))
        fars.append(float(np.mean(n_bin)))
        recalls.append(float(np.mean(f_bin)))
        for c in FAULT_CLASSES:
            c_recs = by_lbl[c]
            c_samp = [c_recs[i] for i in rng.integers(0, len(c_recs), size=len(c_recs))]
            c_bin = np.concatenate([(r["scores"] > thresh).astype(int) for r in c_samp])
            cls_recalls[c].append(float(np.mean(c_bin)))

    out = {
        "auroc": (float(np.percentile(aurocs, 2.5)), float(np.percentile(aurocs, 97.5))),
        "far_window": (float(np.percentile(fars, 2.5)), float(np.percentile(fars, 97.5))),
        "fault_recall": (float(np.percentile(recalls, 2.5)), float(np.percentile(recalls, 97.5))),
    }
    for c in FAULT_CLASSES:
        out[c] = (float(np.percentile(cls_recalls[c], 2.5)), float(np.percentile(cls_recalls[c], 97.5)))
    return out


def main() -> None:
    if not NPZ_PATH.exists():
        raise FileNotFoundError(f"{NPZ_PATH} not found")
    records, _ = load_mafaulda_records(NPZ_PATH)
    train, val, test = split_by_rotation_speed(records)

    X_tr = np.concatenate([r["X"] for r in train], axis=0)
    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_tr)
    clf = IsolationForest(n_estimators=200, random_state=42, n_jobs=-1)
    clf.fit(X_tr_s)

    val_scored = [{**r, "scores": -clf.decision_function(scaler.transform(r["X"]))} for r in val]
    test_scored = [{**r, "scores": -clf.decision_function(scaler.transform(r["X"]))} for r in test]

    val_norm = np.concatenate([r["scores"] for r in val_scored if r["label"] == "normal"])
    candidates = []
    for q in [90.0, 95.0, 97.5, 99.0]:
        thresh = float(np.percentile(val_norm, q))
        for k, n in [(1, 1), (2, 3), (3, 5), (5, 8)]:
            m = evaluate_scored(val_scored, thresh, k, n)
            candidates.append({"q": q, "threshold": thresh, "k": k, "n": n, **m})
    feasible = [c for c in candidates if c["fault_files_detected"] == c["fault_files_total"]]
    pool = feasible if feasible else candidates
    best = min(pool, key=lambda c: (c["normal_episodes"], c["far_window"], -c["fault_recall_window"]))

    res = evaluate_scored(test_scored, best["threshold"], best["k"], best["n"])
    cis = bootstrap_file_cis(test_scored, best["threshold"])
    prevalence = res["n_fault_windows"] / (res["n_fault_windows"] + res["n_normal_windows"])

    print(f"Train normal: {len(train)} files ({len(X_tr)} windows)")
    print(f"Val: {sum(r['label']=='normal' for r in val)} normal + {sum(r['label']!='normal' for r in val)} fault files")
    print(f"Selected on val: q=p{best['q']:g} (thresh={best['threshold']:.5f}), k={best['k']}, n={best['n']}")
    print(f"Test normal: {res['n_normal_files']} files ({res['n_normal_windows']} windows, {res['normal_seconds']:.1f} s)")
    print(f"Test fault:  {res['fault_files_total']} files ({res['n_fault_windows']} windows), prevalence={prevalence*100:.1f}%")
    print(f"AUROC:       {res['auroc']:.4f} 95% CI [{cis['auroc'][0]:.4f}, {cis['auroc'][1]:.4f}]")
    print(f"Window FAR:  {res['far_window']*100:.2f}% 95% CI [{cis['far_window'][0]*100:.2f}%, {cis['far_window'][1]*100:.2f}%]")
    print(f"Normal eps:  {res['normal_episodes']} episodes in {res['normal_seconds']:.1f} s")
    print(f"Fault recall:{res['fault_recall_window']*100:.2f}% 95% CI [{cis['fault_recall'][0]*100:.2f}%, {cis['fault_recall'][1]*100:.2f}%]")
    print(f"Files det:   {res['fault_files_detected']}/{res['fault_files_total']}")
    for c, (rec_w, nw, nf) in res["per_class"].items():
        print(f"  {c}: {nf} files ({nw} w) recall={rec_w*100:.2f}% 95% CI [{cis[c][0]*100:.2f}%, {cis[c][1]*100:.2f}%]")


if __name__ == "__main__":
    main()
