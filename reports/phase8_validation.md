# FORGE ML Extras — Phase 8: Operating-Condition-Aware Anomaly Detection Validation Report

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Verdict:** `CONDITIONAL PASS` (Existing production implementation retained per Section 11 decision rule)

---

## 1. Executive Summary

Phase 8 investigated false positives observed during Phase 7 on healthy operating-condition changes (RPM/load transitions, off-nominal operating points, and slow baseline drift) using the Phase 6 Virtual Sensor Laboratory (`backend/app/virtual_lab/`) across the five standard validation seeds (`42, 0, 1, 7, 99`).

**Key Outcome:**  
Per the Phase 8 decision rule (*"If no safe improvement is found, retain the existing implementation and report the findings rather than forcing a change"*), **no production scoring, threshold, EMA, or API code was modified**. Instead, Phase 8 established the quantitative root causes of the false positives, evaluated four candidate mitigation strategies in controlled 5-seed ablations, and documented why simple non-contaminating baseline or regime-bank changes fail to eliminate continuous ramp false positives without distorting calibration or risking fault suppression.

All existing regression tests remain green: `123 passed, 4 warnings in 34.15s` (`backend/venv/bin/pytest -q backend/tests`).

---

## 2. Root-Cause Findings

As detailed in [phase8_design.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase8_design.md), Phase 8 identified a **combination of causes (Root Cause E)**:

1. **Insufficient Single-Point Baseline Coverage (B) & Operating-Condition Distribution Shift (C):**  
   When `PartIsolationForest` is trained on a single operating point (`load=0.25`), shifting to `load=0.90` produces massive mean $|Z|$-score shifts across all six `cnc_mill` parts:
   - `spindle`: `100.73σ`
   - `drive_motor`: `356.46σ`
   - `ball_screw`: `380.43σ`
   - `coolant`: `66.16σ`
   - `tool_holder`: `202.27σ`
   - `electrical_cabinet`: `195.1σ`

   ![Root-Cause Z-Score Shifts](phase8_figures/root_cause_z_shifts.svg)

2. **Rate-of-Change (`*_roc`) Sensitivity During Continuous Ramps:**  
   During `gradual_load_shift` and `rpm_ramp`, feature derivatives (`*_roc`) are non-zero, whereas steady-state baselines have near-zero `*_roc`. Even with multi-point or regime-bank coverage of steady operating points, transition packets fall outside steady-state manifolds.

3. **Calibration Distortion on Multi-Modal Manifolds (A):**  
   In `PartIsolationForest._calibrate_risk()`, pooling a broad continuous RPM/load sweep inflates `_healthy_median` / `_healthy_iqr` and fragments tree isolation boundaries across multi-modal distributions, causing even nominal steady-state windows to trigger elevated risk scores.

4. **Cross-Seed Harmonic Phase Sensitivity in the Virtual Sensor Lab:**  
   `VirtualMachineGenerator._synthesize_waveform` initializes random relative harmonic phases (`self._phases`), shifting `spindle_vib_crest__mean` from `2.0371` (`seed=42`, `sd=0.0085`) to `1.7441` (`seed=7`) — a `34.45σ` difference across generator seeds at the exact same `3200 RPM, load=0.40` operating point.

---

## 3. Candidate Strategy Ablation Results

Phase 8 evaluated four strategies against healthy operation, operating transitions, and injected faults:

| Strategy | Scope | Nominal FPR (`M+`) | High Load `0.85` FPR (`M+`) | `load_shift` FPR (`M+`) | `rpm_ramp` FPR (`M+`) | `inner_race` TPR (`M+`) | `misalignment` TPR (`M+`) |
|---|---|---:|---:|---:|---:|---:|---:|
| **`single_op`** (Phase 7 Baseline) | 5 seeds (`42,0,1,7,99`) | 5.5% | — | 89.5% | 95.0% | 99.5% | 98.5% |
| **`multi_op`** (Discrete 3-point pooled) | 5 seeds (`42,0,1,7,99`) | 0.0% | — | 80.5% | 61.0% | 98.0% | 95.5% |
| **`pooled_sweep`** (Continuous RPM/load sweep) | Seed `7` | 100.0% (mean EMA `47.74`) | — | 100.0% (mean EMA `47.77`) | 100.0% (mean EMA `46.82`) | 100.0% (mean EMA `92.63`) | 100.0% (mean EMA `86.22`) |
| **`regime_bank`** (Same-machine discrete bank) | Seed `42` | 0.0% (mean EMA `23.00`) | 27.9% (mean EMA `29.86`) | 96.7% (mean EMA `85.18`) | 98.4% (mean EMA `86.65`) | 97.5% (mean EMA `91.29`) | — |

![Candidate Strategy Ablation Comparison](phase8_figures/strategy_ablation_comparison.svg)

### Why No Candidate Was Promoted to Production

- **`multi_op` (Discrete 3-Point Pooled):** Eliminated nominal FPR (`0.0%`) in offline ablation, but left `load_shift` (`80.5%`) and `rpm_ramp` (`61.0%`) false positives unacceptably high while slightly reducing `misalignment` TPR (`98.5%` → `95.5%`).
- **`pooled_sweep` (Continuous Sweep):** Destroyed healthy calibration (`100.0%` `M+` rate on nominal, `mean_ema=47.74`, `max_ema=48.79`), confirming that a single Isolation Forest cannot cleanly bound a broad continuous operating manifold without miscalibrating `_healthy_median`/`_healthy_iqr`.
- **`regime_bank` (Discrete Operating-Regime Bank):** Kept nominal steady-state FPR at `0.0%` (`mean_ema=23.00`), but still produced `96.7%` FPR on `load_shift` (`mean_ema=85.18`), `98.4%` FPR on `rpm_ramp` (`mean_ema=86.65`), and `27.9%` FPR on `high_load_0_85` (`mean_ema=29.86`).

---

## 4. Phase 7 vs Phase 8 Comparison Table (5 Seeds: `42, 0, 1, 7, 99`)

Because the existing production implementation (`PartIsolationForest`, `MachineBaselineEngine` with `EMA_ALPHA = 0.25`, `MIN_TRAIN_WINDOWS = 150`, and NAMUR thresholds) was **retained unchanged**, Phase 8 production metrics match the Phase 7 5-seed baseline (`reports/phase7_validation.json`, `40`-sample warmup):

### Healthy Steady & Transition Scenarios (`M+` False Positive Rate)

| Scenario | Phase 7 Production (`M+` FPR) | Phase 8 Production (Retained) | Best Tested Offline Ablation (`multi_op` / `regime_bank`) |
|---|---:|---:|---|
| `nominal_3200_0_4` | `6.59%` (`std=10.03%`) | `6.59%` (`std=10.03%`) | `0.0%` (`multi_op` 5-seed / `regime_bank` seed 42) |
| `low_rpm_1200` | `9.41%` (`std=15.54%`) | `9.41%` (`std=15.54%`) | — |
| `high_load_0_85` | `7.29%` (`std=11.39%`) | `7.29%` (`std=11.39%`) | `27.9%` (`regime_bank` seed 42) |
| `elevated_noise_2x` | `11.53%` (`std=13.52%`) | `11.53%` (`std=13.52%`) | — |
| `slow_drift` | `52.0%` (`std=20.1%`) | `52.0%` (`std=20.1%`) | — |
| `gradual_load_shift` (transition) | `93.44%` (steady `0.0%`) | `93.44%` (steady `0.0%`) | `80.5%` (`multi_op` 5-seed) / `96.7%` (`regime_bank` seed 42) |
| `sudden_load_step` (transition) | `97.70%` (steady `0.0%`) | `97.70%` (steady `0.0%`) | — |
| `rpm_ramp` (transition) | `96.72%` (steady `0.0%`) | `96.72%` (steady `0.0%`) | `61.0%` (`multi_op` 5-seed) / `98.4%` (`regime_bank` seed 42) |

### Fault Detection Performance (`M+` TPR, `O+` TPR, Latency, Recovery)

| Fault Scenario | Phase 7 & Phase 8 Retained `M+` TPR | `O+` TPR | `M+` Latency (pkts) | Recovery (pkts) |
|---|---:|---:|---:|---:|
| `inner_race` | `99.0%` | `95.5%` | `0.4` | `25.6` |
| `outer_race` | `99.0%` | `95.5%` | `0.4` | `25.6` |
| `ball_defect` | `99.0%` | `95.5%` | `0.4` | `25.6` |
| `shaft_imbalance` | `98.5%` | `94.5%` | `0.6` | `25.4` |
| `misalignment` | `98.5%` | `93.0%` | `0.6` | `24.8` |
| `mechanical_looseness` | `98.0%` | `94.5%` | `0.8` | `25.2` |
| `transient_shock` | `98.0%` | `91.0%` | `0.4` | `26.2` |

---

## 5. Verification & Regression Test Results

- **Command:** `backend/venv/bin/pytest -q backend/tests`
- **Result:** `123 passed, 4 warnings in 34.15s` (exit code `0`)
- **Production Code Changes:** None (retained existing `PartIsolationForest`, `MachineBaselineEngine`, EMA smoothing, NAMUR thresholds, and API validation).

---

## 6. Limitations & Architectural Recommendations

1. **Operating-Condition Regression / Residual Normalization (Future Work):**  
   Because vibration features shift by `66σ–380σ` across load and RPM, and `*_roc` features spike during ramps, a viable future architecture should model expected feature baselines as a continuous function of `(rpm, load, d(rpm)/dt, d(load)/dt)` (e.g., per-feature regression or conditional normalizing flows) and run `PartIsolationForest` on the **residuals** rather than raw operating-condition-dependent features.
2. **Explicit Transition-Aware Holdoff / Regime Metadata:**  
   Rather than silently suppressing raw anomaly scores, downstream alerting or NAMUR transition logic could tag alerts occurring during measured `d(rpm)/dt` or `d(load)/dt` transients as operating-regime transitions when operating-condition telemetry confirms a commanded setpoint change.
3. **Virtual Sensor Lab Phase Normalization:**  
   `VirtualMachineGenerator._synthesize_waveform` introduces `34.45σ` cross-seed variance on `spindle_vib_crest__mean` due to randomized initial harmonic phases (`self._phases`). Future cross-seed evaluations should account for harmonic phase sensitivity or test phase-invariant features alongside crest factor.

---

## 7. Artifacts

- Design & Root-Cause Analysis: [phase8_design.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase8_design.md)
- Validation Report (Markdown): [phase8_validation.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase8_validation.md)
- Validation Report (JSON): [phase8_validation.json](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase8_validation.json)
- Figures:
  - [root_cause_z_shifts.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase8_figures/root_cause_z_shifts.svg)
  - [strategy_ablation_comparison.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase8_figures/strategy_ablation_comparison.svg)
