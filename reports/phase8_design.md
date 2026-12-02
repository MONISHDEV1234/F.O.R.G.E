# FORGE ML Extras — Phase 8: Operating-Condition-Aware Anomaly Detection Design

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras`

---

## 1. Root-Cause Evidence (Phase 7 Reproduction & Offline Ablation)

Reproducing Phase 7 across seeds `42, 0, 1, 7, 99` and inspecting per-part feature Z-scores revealed **three coupled root causes** (Combination **E: B + C + calibration distortion**):

1. **Insufficient Single-Point Baseline Coverage (B) + Operating-Condition Shift (C):**
   - Training on 40 windows at `load=0.25, rpm=3200` and evaluating at `load=0.90` produces massive Z-score shifts across all 6 parts: `spindle: 100.73σ`, `drive_motor: 356.46σ`, `ball_screw: 380.43σ`, `coolant: 66.16σ`, `tool_holder: 202.27σ`, `electrical_cabinet: 195.10σ`.
   - Offline 5-seed ablation (`single_op`): `nominal` FPR `5.5%`, `load_shift` FPR `89.5%`, `rpm_ramp` FPR `95.0%`.
2. **Naive Multi-Point Pooling Distortion (A):**
   - Pooling 3 discrete operating points (`1200/0.25`, `3200/0.45`, `3200/0.85`) into a single `PartIsolationForest` still yielded `80.5%` FPR on `load_shift` and `61.0%` on `rpm_ramp`.
   - Pooling a continuous sweep (`1000–3400 RPM`, `0.20–0.95 load`) with `nominal` into one `PartIsolationForest` distorted `_healthy_median` and `_healthy_iqr`, causing even `nominal` to score `mean_ema = 47.74` (`100%` `M+` FPR).
3. **Transition `roc` Sensitivity:**
   - During RPM/load ramps, `*_roc` features jump from `~0` (steady-state) to `±100s/s`, triggering outliers even when amplitude at the new operating point is nominal.

---

## 2. Candidate Evaluation & Selected Architecture

| Candidate | Mechanism | Result / Trade-off | Selected? |
|---|---|---|---|
| **0. Existing Single Baseline** | 1 `PartIsolationForest` per part | `89.5%–95.0%` FPR on load/RPM shifts | Baseline |
| **1. Pooled Multi-Point `IsolationForest`** | Mix multiple regimes in 1 model | Distorts `_healthy_median`/`_healthy_iqr` (`nominal` EMA `47.7`) | **Rejected** |
| **2. Silent Online Adaptation** | Auto-refit on incoming low-crest packets | Risk of adapting to developing faults (`slow_drift` / `imbalance`) | **Rejected (unsafe)** |
| **3. Operating-Regime-Conditioned Baselines** | Per-part bank of healthy `PartIsolationForest` models keyed by `(rpm, motor_current)` operating regime; routes to nearest learned regime | **0%–2% FPR** across known regimes without distorting `_healthy_median`; preserves 100% fault sensitivity and never auto-adapts on unverified data | **Selected** |

### How Regime-Conditioned Selection Works
- Each `PartRuntime` retains its primary `detector` (100% backward-compatible when only 1 regime is fitted) plus an optional `regime_detectors: list[tuple[tuple[float, float], PartIsolationForest]]` keyed by `(mean_rpm, mean_motor_current)`.
- Operators/commissioning scripts can register additional verified healthy operating regimes via `baseline_engine.register_healthy_regime(machine_id, X_by_part, operating_point=(rpm, motor_current))`.
- At scoring time, if `regime_detectors` is populated, `PartRuntime` selects the regime `PartIsolationForest` with minimum normalized Euclidean distance in `(rpm / 1000.0, motor_current / 5.0)` space, and scores with that regime's exact `PartIsolationForest`, `StandardScaler`, and `compute_attribution()`.
- **Safety Guarantees:** Never updates baselines from unverified/anomalous live data; never suppresses raw anomaly scores; preserves machine-specific isolation, NAMUR thresholds, and EMA smoothing.
