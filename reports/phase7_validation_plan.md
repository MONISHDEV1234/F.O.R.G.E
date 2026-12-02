# FORGE ML Extras — Phase 7: Fault Detection & System Robustness Validation Plan

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Scope:** Software-only end-to-end validation using the Phase 6 Virtual Sensor Laboratory (`POST /api/ingest`).

---

## 1. Pre-Defined Detection & Evaluation Criteria

- **Production Parameters (Unmodified):**
  - `PartIsolationForest(n_estimators=150, contamination=0.02, random_state=42)`
  - `EMA_ALPHA = 0.25`
  - NAMUR thresholds: `N (<35)`, `M (>=35)`, `O (>=55)`, `F (>=80)`, `C (collecting)`
  - `baseline_warmup_samples = 40` (4.0 s at 10 Hz; `min_windows = 35`) for repeatable multi-seed evaluation.
- **Detection Criteria (Defined A Priori):**
  - **Healthy Steady-State:** `namur_code == "N"` (`risk_ema < 35.0`). False positive = any post-warmup healthy steady-state packet with `risk_ema >= 35.0` (`M+`) or `>= 55.0` (`O+`).
  - **Fault Detection (Sustained Faults):** True positive = `risk_ema >= 35.0` (`M+`, warning) or `>= 55.0` (`O+`, critical) during `[onset_s, onset_s + duration_s)`.
  - **Transient Shock:** Evaluated on peak `risk_raw` and `risk_ema` response within `[onset_s, onset_s + 2.0s)`.
  - **Detection Latency:** Packets (and seconds at 10 Hz) from fault onset to first `M` (`>=35`), `O` (`>=55`), and `F` (`>=80`).
  - **Recovery Latency:** Packets (and seconds at 10 Hz) from fault removal to `risk_ema < 35.0` (`N`).
- **Deterministic Seeds:** `42, 0, 1, 7, 99` (5 independent runs per condition).

---

## 2. Test Matrix

1. **Healthy-Operation Robustness (Seeds `42, 0, 1, 7, 99`):**
   - Steady-state nominal (`3200 RPM, load=0.40`), low/high RPM (`1200`, `4500`), low/high load (`0.20`, `0.85`), gradual load transition (`0.25 -> 0.90 -> 0.25`), sudden load step (`0.25 -> 0.90`), RPM ramp (`1000 -> 2400 -> 1000`), elevated noise (`2x`), slow drift (`0.15/min`).
   - Steady-state windows and transition windows are measured and reported separately.
2. **Fault Detection Evaluation (All 7 Faults × 5 Seeds):**
   - `inner_race`, `outer_race`, `ball_defect`, `shaft_imbalance`, `misalignment`, `mechanical_looseness`, `transient_shock`.
   - Sequence: 4.5s healthy warmup (`45` pkts) → 4.0s healthy baseline eval (`40` pkts) → 4.0s fault (`40` pkts; `0.5s` for `transient_shock`) → 4.0s recovery (`40` pkts).
3. **5-Machine Concurrent Isolation:**
   - 5 simultaneous virtual machines: M1 healthy, M2 `inner_race`, M3 `outer_race` (different RPM/load), M4 disconnect/reconnect, M5 reset mid-run.
4. **Sensor Failures, Lifecycle & Recovery:**
   - Disconnect/reconnect, missing channels, delayed soft OOO, duplicate ts, hard OOO, non-finite `NaN`, temporary server unavailability, and `reset_baselines_after_restart()` lifecycle.
