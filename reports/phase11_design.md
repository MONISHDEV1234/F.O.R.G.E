# FORGE ML Extras — Phase 11: Evidence-Based Detection Improvements Design

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`

---

## 1. Objective & Safety Constraints

Using Phase 7–10 evidence (including the Phase 10 independent-RNG `VirtualMachineGenerator`), Phase 11 evaluates whether an operating-condition-aware enhancement can reduce healthy operating-condition false positives without:
- Contaminating healthy baselines with faulted samples;
- Marking unfamiliar `(rpm, load)` conditions as healthy;
- Suppressing raw anomaly scores, EMA risk, or NAMUR states;
- Degrading fault TPR or detection/recovery latency across the `7` fault types.

## 2. Offline Candidates Evaluated

1. **Retained Production Baseline (`PartIsolationForest` + `EMA_ALPHA=0.25` + NAMUR `35/55/80`):**  
   Single-machine `40`-sample (`4.0 s`) healthy warmup, no cross-machine sharing, raw scores and EMA/NAMUR preserved.
2. **Offline Operating-Condition-Normalized Residual IsolationForest + Out-of-Envelope Flag:**  
   Conditioned on a `9`-point healthy `(rpm, load)` envelope (`RPM ∈ {600, 1800, 3200} × Load ∈ {0.10, 0.40, 0.90}`), computing IDW expected feature vectors and scoring residuals when inside the envelope, while explicitly flagging out-of-envelope conditions (`nearest_ref_dist > 0.35` or outside `[600, 3200] × [0.10, 0.90]`) without suppressing raw scores.

## 3. Revalidation Matrix (`5` Seeds: `42, 0, 1, 7, 99`)

- **Healthy Conditions:** `nominal_3200_0.40`, `low_rpm_1200_0.40`, `high_load_3200_0.85`, `gradual_load_shift` (`0.25 -> 0.90 -> 0.25`), `rpm_ramp` (`1000 -> 2400 -> 1000`).
- **All `7` Fault Types:** `inner_race`, `outer_race`, `ball_defect`, `shaft_imbalance`, `misalignment`, `mechanical_looseness`, `transient_shock` across `(3200, 0.40)`, `(1200, 0.25)`, and `(3200, 0.85)`.
- **Metrics:** Healthy `M+` FPR, Fault `M+` & `O+` TPR, `M+` detection latency (packets), recovery latency to `N` (packets), per-seed std, and out-of-envelope reporting.
