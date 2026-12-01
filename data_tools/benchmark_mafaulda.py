"""
File-level benchmark for MaFaulDa (normal, imbalance, horizontal_misalignment)
comparing:
  - Feature sets:
      (a) base_19: 19 bearing-oriented features (X_{cls})
      (b) sync_30: 19 base + 11 shaft-synchronous & <500 Hz features (X_sync_{cls})
  - Split protocols (strictly by FILE, never by window):
      Protocol 1 (Speed Extrapolation): train on lower normal speeds, val on mid
        normal speeds + low fault speeds, test on high normal + high fault speeds.
      Protocol 2 (Interleaved Same-Speed-Range): train/val/test interleaved by
        idx % 3 across the same speed range so speed extrapolation is not confounded.

Uses StandardScaler + IsolationForest(n_estimators=200, random_state=42),
percentile q calibration on validation normal, (k, n) persistence sweep, and
1,000-iteration file-level bootstrap 95% CIs (matching data_tools/evaluate_hust.py).

Run:
    backend/venv/bin/python -m data_tools.benchmark_mafaulda
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import pearsonr, spearmanr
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


def load_mafaulda_records(npz_path: Path = NPZ_PATH, use_sync: bool = False) -> tuple[list[dict], dict]:
    d = np.load(str(npz_path), allow_pickle=True)
    meta = d["metadata"][0]
    prefix = "X_sync_" if use_sync else "X_"
    records = []
    for entry in meta["file_registry"]:
        lbl = entry["fault_type"]
        X_cls = d[f"{prefix}{lbl}"]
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


def split_extrapolation(records: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Protocol 1: disjoint speed bands (train low, val mid, test high)."""
    norm = sorted([r for r in records if r["label"] == "normal"], key=lambda r: (r["speed_hz"], r["archive_member"]))
    n1 = len(norm) // 3
    n2 = (2 * len(norm)) // 3
    train, val, test = norm[:n1], norm[n1:n2], norm[n2:]
    for cls in FAULT_CLASSES:
        cls_recs = sorted([r for r in records if r["label"] == cls], key=lambda r: (r["speed_hz"], r["archive_member"]))
        nv = max(1, len(cls_recs) // 3)
        val.extend(cls_recs[:nv])
        test.extend(cls_recs[nv:])
    return train, val, test


def split_interleaved(records: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Protocol 2: interleaved across the exact same speed range."""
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
        for idx, r in enumerate(cls_recs):
            if idx % 3 == 0:
                val.append(r)
            else:
                test.append(r)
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


def run_one(proto_name: str, split_fn, use_sync: bool) -> dict:
    records, _ = load_mafaulda_records(NPZ_PATH, use_sync=use_sync)
    train, val, test = split_fn(records)

    tr_set = {r["archive_member"] for r in train}
    va_set = {r["archive_member"] for r in val}
    te_set = {r["archive_member"] for r in test}
    assert not (tr_set & va_set) and not (tr_set & te_set) and not (va_set & te_set)

    X_tr = np.concatenate([r["X"] for r in train], axis=0)
    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_tr)
    clf = IsolationForest(n_estimators=200, random_state=42, n_jobs=-1)
    clf.fit(X_tr_s)

    val_scored = [{**r, "scores": -clf.decision_function(scaler.transform(r["X"]))} for r in val]
    test_scored = [{**r, "scores": -clf.decision_function(scaler.transform(r["X"]))} for r in test]

    val_norm = np.concatenate([r["scores"] for r in val_scored if r["label"] == "normal"])
    val_norm_secs = sum(r["duration_s"] for r in val_scored if r["label"] == "normal")
    max_val_eps = int(val_norm_secs // 60.0)  # <= 1 false episode per validation normal minute

    candidates = []
    for q in [90.0, 95.0, 97.5, 99.0]:
        thresh = float(np.percentile(val_norm, q))
        for k, n in [(1, 1), (2, 3), (3, 5), (5, 8)]:
            m = evaluate_scored(val_scored, thresh, k, n)
            candidates.append({"q": q, "threshold": thresh, "k": k, "n": n, **m})

    feasible = [c for c in candidates if c["normal_episodes"] <= max_val_eps]
    feat_label = "sync_30" if use_sync else "base_19"
    print(f"\n=== {proto_name} | {feat_label} ===")
    print(
        f"Train normal: {len(train)}f ({len(X_tr)}w) | "
        f"Val: {sum(r['label']=='normal' for r in val)}n ({val_norm_secs:.1f}s, constraint <= {max_val_eps} ep/min) + {sum(r['label']!='normal' for r in val)}f"
    )

    # Speed-confound check on held-out normal files
    test_norm = [r for r in test_scored if r["label"] == "normal"]
    norm_speeds = np.array([r["speed_hz"] for r in test_norm], dtype=float)
    norm_mean_scores = np.array([float(np.mean(r["scores"])) for r in test_norm], dtype=float)
    r_val, r_p = pearsonr(norm_speeds, norm_mean_scores)
    rho_val, rho_p = spearmanr(norm_speeds, norm_mean_scores)
    med_spd = float(np.median(norm_speeds))
    y_spd = np.concatenate([np.full(len(r["scores"]), int(r["speed_hz"] > med_spd)) for r in test_norm])
    s_spd = np.concatenate([r["scores"] for r in test_norm])
    spd_auroc = float(roc_auc_score(y_spd, s_spd)) if len(np.unique(y_spd)) > 1 else float("nan")
    print(
        f"Speed-confound (held-out normal {len(test_norm)}f): "
        f"Pearson r={r_val:+.3f} (p={r_p:.3g}), Spearman rho={rho_val:+.3f} (p={rho_p:.3g}), "
        f"AUROC(score vs speed>{med_spd:.1f}Hz)={spd_auroc:.4f}"
    )

    if not feasible:
        print(f"Val selection: NO DEPLOYABLE OPERATING POINT (min val normal episodes = {min(c['normal_episodes'] for c in candidates)} > {max_val_eps} in {val_norm_secs:.1f}s)")
        # Threshold-free AUROC on test
        y_t = np.concatenate([np.zeros(len(r["scores"])) if r["label"] == "normal" else np.ones(len(r["scores"])) for r in test_scored])
        y_s = np.concatenate([r["scores"] for r in test_scored])
        n_n_w = int(np.sum(y_t == 0))
        n_f_w = int(np.sum(y_t == 1))
        prev = n_f_w / (n_n_w + n_f_w)
        cis = bootstrap_file_cis(test_scored, float(np.percentile(val_norm, 99.0)))
        print(f"Test (threshold-free): {len(test_norm)}n ({sum(r['duration_s'] for r in test_norm):.1f}s) + {len(test)-len(test_norm)}f ({n_f_w}w), prev={prev*100:.1f}%")
        print(f"AUROC={roc_auc_score(y_t, y_s):.4f} [{cis['auroc'][0]:.4f}, {cis['auroc'][1]:.4f}]")
        best = None
        res = None
    else:
        best = max(feasible, key=lambda c: (c["fault_files_detected"], c["fault_recall_window"], -c["normal_episodes"], -c["far_window"]))
        res = evaluate_scored(test_scored, best["threshold"], best["k"], best["n"])
        cis = bootstrap_file_cis(test_scored, best["threshold"])
        prevalence = res["n_fault_windows"] / (res["n_fault_windows"] + res["n_normal_windows"])
        print(
            f"Val selection: p{best['q']:g} ({best['threshold']:.5f}), k={best['k']}, n={best['n']} "
            f"(val eps={best['normal_episodes']} in {val_norm_secs:.1f}s, val FAR={best['far_window']*100:.2f}%, val recall={best['fault_recall_window']*100:.2f}%)"
        )
        print(f"Test: {res['n_normal_files']}n ({res['normal_seconds']:.1f}s) + {res['fault_files_total']}f ({res['n_fault_windows']}w), prev={prevalence*100:.1f}%")
        print(f"AUROC={res['auroc']:.4f} [{cis['auroc'][0]:.4f}, {cis['auroc'][1]:.4f}] | FAR={res['far_window']*100:.2f}% [{cis['far_window'][0]*100:.2f}%, {cis['far_window'][1]*100:.2f}%] | eps={res['normal_episodes']} in {res['normal_seconds']:.1f}s")
        print(f"FaultRecall={res['fault_recall_window']*100:.2f}% [{cis['fault_recall'][0]*100:.2f}%, {cis['fault_recall'][1]*100:.2f}%] | files={res['fault_files_detected']}/{res['fault_files_total']}")
        for c, (rec_w, nw, nf) in res["per_class"].items():
            print(f"  {c}: {nf}f ({nw}w) recall={rec_w*100:.2f}% [{cis[c][0]*100:.2f}%, {cis[c][1]*100:.2f}%]")

    print("  Exploratory / test-informed sweep (not for operating-point selection):")
    for q_op in [90.0, 95.0, 97.5, 99.0]:
        th_op = float(np.percentile(val_norm, q_op))
        for k_op, n_op in [(3, 5), (5, 8)]:
            m_op = evaluate_scored(test_scored, th_op, k_op, n_op)
            print(f"    p{q_op:g} k={k_op},n={n_op}: eps={m_op['normal_episodes']} in {m_op['normal_seconds']:.1f}s | FAR={m_op['far_window']*100:.2f}% | Recall={m_op['fault_recall_window']*100:.2f}% ({m_op['fault_files_detected']}/{m_op['fault_files_total']})")
    return {"res": res, "cis": cis, "best": best}


def main() -> None:
    if not NPZ_PATH.exists():
        raise FileNotFoundError(f"{NPZ_PATH} not found")
    _, meta = load_mafaulda_records(NPZ_PATH, use_sync=False)
    print(f"tach_failures={len(meta.get('tach_failures', []))}")
    for proto_name, fn in [
        ("Protocol 1 (Disjoint Speed Bands)", split_extrapolation),
        ("Protocol 2 (Interleaved Same-Speed-Range)", split_interleaved),
    ]:
        run_one(proto_name, fn, use_sync=False)
        run_one(proto_name, fn, use_sync=True)


if __name__ == "__main__":
    main()
