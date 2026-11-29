"""
Rigorous train / validation / test evaluation of HUST bearing anomaly detection.

Implements:
  1. PRIMARY (per-bearing, cross-load) with all 3 load rotations:
       Rotation 1: train N@00 -> val @02 -> test @04
       Rotation 2: train N@02 -> val @04 -> test @00
       Rotation 3: train N@04 -> val @00 -> test @02
     In each rotation, every bearing (6204-6208) trains on its normal file at
     train_load, calibrates threshold & persistence (k, n) on val (normal + faults
     at val_load), and evaluates once on test (normal + faults at test_load).
     Reports per-rotation and pooled results (covering all 15 normal files = 150.0 s
     and all 84 fault files) with 1,000-iteration file-level bootstrap 95% CIs.
  2. SECONDARY (cross-bearing stress test):
       train N@{6204, 6205} -> val @{6206} -> test @{6207, 6208}.
  3. Event counts reported directly with normal duration (no hourly extrapolation).
  4. Weakest class and per-file misses reported explicitly.

Run:
    cd /home/dark/Documents/FORGE/forge
    backend/venv/bin/python data_tools/evaluate_hust.py
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
NPZ_PATH = ROOT / "data" / "processed" / "hust_features.npz"

FAULT_CLASSES = ["inner", "outer", "ball", "inner_ball", "inner_outer", "outer_ball"]


def load_file_records(npz_path: Path = NPZ_PATH) -> tuple[list[dict], dict]:
    """Reconstruct per-file feature matrices from hust_features.npz."""
    d = np.load(str(npz_path), allow_pickle=True)
    meta = d["metadata"][0]
    records = []
    for entry in meta["file_registry"]:
        lbl = entry["fault_type"]
        X_cls = d[f"X_{lbl}"]
        s, e = entry["class_row_start"], entry["class_row_end"]
        records.append({
            "file": entry["source_file"],
            "label": lbl,
            "bearing": entry["bearing_code"],
            "load": entry["load_code"],
            "duration_s": float(entry["duration_s"]),
            "X": X_cls[s:e],
        })
    return records, meta


def apply_persistence(binary_preds: np.ndarray, k: int, n: int) -> tuple[np.ndarray, int]:
    """
    Sliding persistence filter: alarm is active at index i iff >= k of
    binary_preds[max(0, i-n+1) : i+1] are 1.
    Returns (alarm_state_array, n_alarm_episodes) where an episode is a 0->1 transition.
    """
    if k == 1 and n == 1:
        state = binary_preds.astype(int)
    else:
        state = np.zeros(len(binary_preds), dtype=int)
        for i in range(len(binary_preds)):
            win = binary_preds[max(0, i - n + 1) : i + 1]
            if int(np.sum(win)) >= k:
                state[i] = 1
    episodes = 0
    prev = 0
    for val in state:
        if val == 1 and prev == 0:
            episodes += 1
        prev = int(val)
    return state, episodes


def score_primary_rotation(
    records: list[dict],
    train_load: str,
    val_load: str,
    test_load: str,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Score one load rotation of the per-bearing primary protocol."""
    train_recs: list[dict] = []
    val_scored: list[dict] = []
    test_scored: list[dict] = []

    for b_code in sorted({r["bearing"] for r in records}):
        b_recs = [r for r in records if r["bearing"] == b_code]
        tr = [r for r in b_recs if r["label"] == "normal" and r["load"] == train_load]
        va = [r for r in b_recs if r["load"] == val_load]
        te = [r for r in b_recs if r["load"] == test_load]

        tr_files = {r["file"] for r in tr}
        va_files = {r["file"] for r in va}
        te_files = {r["file"] for r in te}
        assert not (tr_files & va_files) and not (tr_files & te_files) and not (va_files & te_files)

        X_tr = np.concatenate([r["X"] for r in tr], axis=0)
        scaler = StandardScaler()
        X_tr_s = scaler.fit_transform(X_tr)
        clf = IsolationForest(n_estimators=200, random_state=42, n_jobs=-1)
        clf.fit(X_tr_s)

        train_recs.extend(tr)
        for r in va:
            sc = -clf.decision_function(scaler.transform(r["X"]))
            val_scored.append({**r, "scores": sc})
        for r in te:
            sc = -clf.decision_function(scaler.transform(r["X"]))
            test_scored.append({**r, "scores": sc})

    return train_recs, val_scored, test_scored


def score_secondary(records: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Cross-bearing stress test: train N@{6204,6205} -> val @{6206} -> test @{6207,6208}."""
    tr = [r for r in records if r["label"] == "normal" and r["bearing"] in {"4", "5"}]
    va = [r for r in records if r["bearing"] == "6"]
    te = [r for r in records if r["bearing"] in {"7", "8"}]

    tr_files = {r["file"] for r in tr}
    va_files = {r["file"] for r in va}
    te_files = {r["file"] for r in te}
    assert not (tr_files & va_files) and not (tr_files & te_files) and not (va_files & te_files)

    X_tr = np.concatenate([r["X"] for r in tr], axis=0)
    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_tr)
    clf = IsolationForest(n_estimators=200, random_state=42, n_jobs=-1)
    clf.fit(X_tr_s)

    val_scored = [{**r, "scores": -clf.decision_function(scaler.transform(r["X"]))} for r in va]
    test_scored = [{**r, "scores": -clf.decision_function(scaler.transform(r["X"]))} for r in te]
    return tr, val_scored, test_scored


def evaluate_scored(
    scored_records: list[dict],
    k: int,
    n: int,
    default_threshold: float | None = None,
) -> dict:
    """
    Evaluate scored_records. Each record may carry its own 'threshold' (e.g. when
    pooling rotations) or use default_threshold.
    """
    y_true_w: list[int] = []
    y_score_w: list[float] = []
    by_label_w: dict[str, list[int]] = defaultdict(list)

    normal_files = 0
    normal_seconds = 0.0
    normal_episodes = 0
    fault_files_total = 0
    fault_files_detected = 0
    per_file_misses: list[dict] = []

    for rec in scored_records:
        thresh = rec["threshold"] if "threshold" in rec else default_threshold
        assert thresh is not None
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
            rec_rate = float(np.mean(raw_bin))
            if rec_rate < 1.0:
                per_file_misses.append({
                    "file": rec["file"],
                    "label": lbl,
                    "recall": rec_rate,
                    "missed_windows": int(np.sum(raw_bin == 0)),
                    "total_windows": len(raw_bin),
                    "episodes": episodes,
                })

    auroc = float(roc_auc_score(y_true_w, y_score_w))
    n_norm_w = len(by_label_w["normal"])
    far_w = float(np.mean(by_label_w["normal"]))

    fault_w_all: list[int] = []
    per_class: dict[str, tuple[float, int]] = {}
    for cls in FAULT_CLASSES:
        arr = by_label_w.get(cls, [])
        if arr:
            per_class[cls] = (float(np.mean(arr)), len(arr))
            fault_w_all.extend(arr)

    return {
        "auroc": auroc,
        "far_window": far_w,
        "n_normal_files": normal_files,
        "n_normal_windows": n_norm_w,
        "normal_seconds": normal_seconds,
        "normal_episodes": normal_episodes,
        "fault_recall_window": float(np.mean(fault_w_all)),
        "n_fault_windows": len(fault_w_all),
        "fault_files_detected": fault_files_detected,
        "fault_files_total": fault_files_total,
        "per_class": per_class,
        "per_file_misses": sorted(per_file_misses, key=lambda x: x["recall"]),
    }


def select_on_validation(val_scored: list[dict]) -> tuple[float, float, int, int]:
    """
    Sweep percentile q on validation normal scores and persistence (k, n).
    Choose (q, k, n) minimizing validation normal episodes, then window FAR,
    then maximizing fault recall (subject to detecting all validation fault files).
    """
    val_norm_scores = np.concatenate([r["scores"] for r in val_scored if r["label"] == "normal"])
    candidates = []
    for q in [90.0, 95.0, 97.5, 99.0]:
        thresh = float(np.percentile(val_norm_scores, q))
        for k, n in [(1, 1), (2, 3), (3, 5), (5, 8)]:
            m = evaluate_scored(val_scored, k, n, default_threshold=thresh)
            candidates.append({"q": q, "threshold": thresh, "k": k, "n": n, **m})

    feasible = [c for c in candidates if c["fault_files_detected"] == c["fault_files_total"]]
    pool = feasible if feasible else candidates
    best = min(
        pool,
        key=lambda c: (c["normal_episodes"], c["far_window"], -c["fault_recall_window"]),
    )
    return best["q"], best["threshold"], best["k"], best["n"]


def bootstrap_file_cis(
    test_scored: list[dict],
    default_threshold: float | None = None,
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, tuple[float, float]]:
    """1,000-iteration bootstrap 95% CIs computed over FILES (not windows)."""
    rng = np.random.default_rng(seed)
    by_lbl_recs: dict[str, list[dict]] = defaultdict(list)
    for r in test_scored:
        by_lbl_recs[r["label"]].append(r)

    norm_recs = by_lbl_recs["normal"]
    fault_classes_present = [c for c in FAULT_CLASSES if c in by_lbl_recs]

    def bin_preds(r: dict) -> np.ndarray:
        t = r["threshold"] if "threshold" in r else default_threshold
        assert t is not None
        return (r["scores"] > t).astype(int)

    boot_auroc: list[float] = []
    boot_far: list[float] = []
    boot_frec: list[float] = []
    boot_cls: dict[str, list[float]] = {c: [] for c in fault_classes_present}

    for _ in range(n_boot):
        n_idx = rng.integers(0, len(norm_recs), size=len(norm_recs))
        s_norm = [norm_recs[i] for i in n_idx]
        norm_bin = np.concatenate([bin_preds(r) for r in s_norm])
        boot_far.append(float(np.mean(norm_bin)))

        y_t = [0] * len(norm_bin)
        y_s = np.concatenate([r["scores"] for r in s_norm]).tolist()
        f_bins: list[np.ndarray] = []

        for c in fault_classes_present:
            recs_c = by_lbl_recs[c]
            c_idx = rng.integers(0, len(recs_c), size=len(recs_c))
            s_c = [recs_c[i] for i in c_idx]
            c_bin = np.concatenate([bin_preds(r) for r in s_c])
            boot_cls[c].append(float(np.mean(c_bin)))
            f_bins.append(c_bin)
            y_t.extend([1] * len(c_bin))
            y_s.extend(np.concatenate([r["scores"] for r in s_c]).tolist())

        boot_frec.append(float(np.mean(np.concatenate(f_bins))))
        boot_auroc.append(float(roc_auc_score(y_t, y_s)))

    def ci(arr: list[float]) -> tuple[float, float]:
        return float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))

    out = {
        "auroc": ci(boot_auroc),
        "far_window": ci(boot_far),
        "fault_recall_window": ci(boot_frec),
    }
    for c in fault_classes_present:
        out[f"recall_{c}"] = ci(boot_cls[c])
    return out


def print_test_summary(
    title: str,
    res: dict,
    cis: dict[str, tuple[float, float]],
    k: int,
    n: int,
) -> None:
    tot_w = res["n_normal_windows"] + res["n_fault_windows"]
    prev = res["n_fault_windows"] / tot_w
    print(f"\n  [{title}]")
    print(f"    Prevalence (fault):  {prev*100:.1f}% ({res['n_fault_windows']}/{tot_w}; "
          f"normal={res['n_normal_files']} files, {res['n_normal_windows']} windows, {res['normal_seconds']:.1f} s)")
    print(f"    AUROC:               {res['auroc']:.4f}  (95% file-bootstrap CI: [{cis['auroc'][0]:.4f}, {cis['auroc'][1]:.4f}])")
    print(f"    Window FAR (normal): {res['far_window']*100:.2f}%  (95% CI: [{cis['far_window'][0]*100:.2f}%, {cis['far_window'][1]*100:.2f}%])")
    print(f"    Event false alarms:  {res['normal_episodes']} false episodes in {res['normal_seconds']:.1f} s of held-out normal data (k={k}, n={n})")
    print(f"    Fault Recall (win):  {res['fault_recall_window']*100:.2f}%  (95% CI: [{cis['fault_recall_window'][0]*100:.2f}%, {cis['fault_recall_window'][1]*100:.2f}%])")
    print(f"    Fault Files Detected:{res['fault_files_detected']}/{res['fault_files_total']} (k={k}, n={n})")
    print("    Per-class recall (95% file-bootstrap CI):")
    for cls, (rec_val, n_w) in res["per_class"].items():
        lo, hi = cis[f"recall_{cls}"]
        print(f"      {cls:12s}: {rec_val*100:6.2f}% [{lo*100:6.2f}%, {hi*100:6.2f}%] (n={n_w} windows)")
    weakest_cls = min(res["per_class"].items(), key=lambda kv: kv[1][0])
    print(f"    Weakest class:       {weakest_cls[0]} ({weakest_cls[1][0]*100:.2f}%)")
    if res["per_file_misses"]:
        print("    Files with missed windows (<100% recall):")
        for m in res["per_file_misses"]:
            print(f"      {m['file']:10s} ({m['label']:11s}): {m['recall']*100:6.2f}% "
                  f"({m['missed_windows']}/{m['total_windows']} missed, episodes={m['episodes']})")


def main() -> None:
    records, _ = load_file_records()

    # 1. PRIMARY: all 3 load rotations
    print("=" * 76)
    print("PROTOCOL 1: PRIMARY (per-bearing, cross-load, 3-load rotation)")
    rotations = [
        ("00", "02", "04"),
        ("02", "04", "00"),
        ("04", "00", "02"),
    ]
    pooled_test: list[dict] = []

    for idx, (tr_l, va_l, te_l) in enumerate(rotations, start=1):
        tr_recs, va_sc, te_sc = score_primary_rotation(records, tr_l, va_l, te_l)
        q, thresh, k, n = select_on_validation(va_sc)
        va_res = evaluate_scored(va_sc, k, n, default_threshold=thresh)
        te_tagged = [{**r, "threshold": thresh} for r in te_sc]
        pooled_test.extend(te_tagged)

        te_res = evaluate_scored(te_tagged, k, n)
        te_cis = bootstrap_file_cis(te_tagged, n_boot=1000, seed=42 + idx)
        print(f"\n  --- Rotation {idx}: train N@{tr_l} -> val @{va_l} -> test @{te_l} ---")
        print(f"    Train: {len(tr_recs)} normal files ({sum(len(r['X']) for r in tr_recs)} windows)")
        print(f"    Val selected: p{q:g} (thresh={thresh:.5f}), k={k}, n={n} | "
              f"Val FAR={va_res['far_window']*100:.2f}%, {va_res['normal_episodes']} ep/{va_res['normal_seconds']:.1f}s, "
              f"Val Recall={va_res['fault_recall_window']*100:.2f}%")
        print_test_summary(f"Rotation {idx} Test (@{te_l})", te_res, te_cis, k, n)

    pooled_res = evaluate_scored(pooled_test, k=3, n=5)
    pooled_cis = bootstrap_file_cis(pooled_test, n_boot=1000, seed=42)
    print_test_summary("PRIMARY POOLED across all 3 rotations (15 normal files, 84 fault files)", pooled_res, pooled_cis, k=3, n=5)

    # 2. SECONDARY: cross-bearing stress test
    print("\n" + "=" * 76)
    print("PROTOCOL 2: SECONDARY (cross-bearing stress test: N@6204+6205 -> val@6206 -> test@6207+6208)")
    sec_tr, sec_va, sec_te = score_secondary(records)
    q, thresh, k, n = select_on_validation(sec_va)
    sec_va_res = evaluate_scored(sec_va, k, n, default_threshold=thresh)
    sec_te_res = evaluate_scored(sec_te, k, n, default_threshold=thresh)
    sec_te_cis = bootstrap_file_cis(sec_te, default_threshold=thresh, n_boot=1000, seed=42)
    print(f"    Train: {len(sec_tr)} normal files ({sum(len(r['X']) for r in sec_tr)} windows)")
    print(f"    Val selected: p{q:g} (thresh={thresh:.5f}), k={k}, n={n} | "
          f"Val FAR={sec_va_res['far_window']*100:.2f}%, {sec_va_res['normal_episodes']} ep/{sec_va_res['normal_seconds']:.1f}s, "
          f"Val Recall={sec_va_res['fault_recall_window']*100:.2f}%")
    print_test_summary("SECONDARY Held-out Test (@6207+6208)", sec_te_res, sec_te_cis, k, n)


if __name__ == "__main__":
    main()
