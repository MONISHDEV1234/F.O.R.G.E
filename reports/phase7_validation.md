# FORGE ML Extras — Phase 7: Fault Detection & System Robustness Validation

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras` (branch `ml-extras`)  
**Verdict:** `CONDITIONAL PASS`

---

## 1. Executive Summary

Phase 7 evaluated the unmodified FORGE monitoring pipeline end-to-end through `POST /api/ingest` using the Phase 6 Virtual Sensor Laboratory across **5 deterministic seeds (`42, 0, 1, 7, 99`)**, **8 healthy operating conditions** (40 runs), **7 injected fault types** (35 runs), **5-machine concurrent isolation**, and **lifecycle/failure recovery sequences**.

- **Fault Detection (7 faults × 5 seeds):** **98.0%–99.0%** mean TPR at NAMUR `M+` (`>=35`) and **91.0%–95.5%** at `O+` (`>=55`), with **0.4–0.8 packets (`0.04–0.08 s`)** latency to `M` and **24.8–26.2 packets (`2.48–2.62 s`)** recovery to `N` after fault removal.
- **Multi-Machine Isolation (5 concurrent machines):** `434` generated = `434` accepted (`0` rejected, `0` errors); healthy (`N`), inner/outer faults (`F`), disconnect/reconnect (`N`), and single-machine reset (`C`) remained strictly isolated.
- **Measurable Limitations:** With a single-operating-point `40`-sample (`4.0 s`) warmup, steady-state healthy FPR averaged **6.59%–11.53%**, slow baseline drift (`0.15/min`) reached **52.0%** FPR, and large load/RPM transitions (`0.25 -> 0.90` load, `1000 -> 2400` RPM) triggered **93.44%–97.70%** `M+` FPR.

> **Epistemic Boundary:** Software-only validation using synthetic telemetry. Production `PartIsolationForest`, NAMUR thresholds, and EMA alpha were **not** modified.

---

## 2. Healthy-Operation Robustness (5 Seeds: `42, 0, 1, 7, 99`)

| Condition | Steady `M+` FPR Mean (Std) | EMA Mean Avg | Transition `M+` FPR Mean |
|---|---:|---:|---:|
| `nominal_3200_0_4` | 6.59% (10.03%) | 22.51 | — |
| `low_rpm_1200` | 9.41% (15.54%) | 23.18 | — |
| `high_load_0_85` | 7.29% (11.39%) | 22.94 | — |
| `elevated_noise_2x` | 11.53% (13.52%) | 24.36 | — |
| `slow_drift` (`0.15/min`) | **52.00%** (20.10%) | 38.94 | — |
| `gradual_load_shift` (`0.25->0.90->0.25`) | 0.00% (0.00%) | 78.26 | **93.44%** |
| `sudden_load_step` (`0.25->0.90->0.25`) | 0.00% (0.00%) | 74.94 | **97.70%** |
| `rpm_ramp` (`1000->2400->1000`) | 0.00% (0.00%) | 71.57 | **96.72%** |

![Healthy Load Transition](phase7_figures/healthy_load_transition.svg)

---

## 3. Per-Fault Detection Results (5 Seeds: `42, 0, 1, 7, 99`, Onset `8.5s`)

| Fault Type | `M+` TPR Mean (Med / Std / Min–Max) | `O+` TPR Mean | Peak EMA Mean | Lat to `M` (pkts) | Recovery `<M` (pkts) |
|---|---|---:|---:|---:|---:|
| `inner_race` | **99.0%** (100.0 / 1.22 / 97.5–100.0) | 95.5% | 98.16 | 0.4 | 25.6 |
| `outer_race` | **99.0%** (100.0 / 1.22 / 97.5–100.0) | 95.5% | 97.14 | 0.4 | 25.6 |
| `ball_defect` | **99.0%** (100.0 / 1.22 / 97.5–100.0) | 95.5% | 97.85 | 0.4 | 25.6 |
| `shaft_imbalance` | **98.5%** (97.5 / 1.22 / 97.5–100.0) | 94.5% | 94.26 | 0.6 | 25.4 |
| `misalignment` | **98.5%** (97.5 / 1.22 / 97.5–100.0) | 93.0% | 89.25 | 0.6 | 24.8 |
| `mechanical_looseness` | **98.0%** (97.5 / 1.00 / 97.5–100.0) | 94.5% | 96.90 | 0.8 | 25.2 |
| `transient_shock` (0.5s) | **98.0%** (100.0 / 2.45 / 95.0–100.0) | 91.0% | 94.32 | 0.4 | 26.2 |

![Per-Fault Detection Rates](phase7_figures/per_fault_detection_rates.svg)
![Fault Detection and Recovery Timeline](phase7_figures/fault_detection_and_recovery_timeline.svg)

---

## 4. Multi-Machine Isolation & Lifecycle Recovery

- **5-Machine Concurrent Run:** `434` generated = `434` submitted = `434` accepted (`0` rejected, `0` errors):
  - `M0` (healthy): `risk=20.54`, `NAMUR=N`
  - `M1` (`inner_race`): `risk=98.02`, `NAMUR=F`
  - `M2` (`outer_race`, 2600 RPM): `risk=96.96`, `NAMUR=F`
  - `M3` (disconnect 1.5s -> reconnect): `risk=15.94`, `NAMUR=N`
  - `M4` (reset mid-run): `risk=0.0`, `NAMUR=C` (unaffecting `M0–M3`)
- **Lifecycle & Unavailability:**
  - `reset_baselines_after_restart()`: `active` → `collecting`, `risk=0.0`, `NAMUR=C` (zero cross-session contamination).
  - Temporary unavailable server (`127.0.0.1:59999`): `5` generated, `5` `transmission_errors` recorded cleanly.

![5-Machine Isolation](phase7_figures/multi_machine_isolation.svg)

---

## 5. Regression Suite & Modified Files

- **Full pytest suite (`backend/venv/bin/pytest -q backend/tests`):** **123 passed, 0 failed, 5 warnings in 38.04s**.
- **Production Code Files Modified in Phase 7:** **None**.

---

## 6. Unresolved Limitations

1. **Single-operating-point baseline sensitivity:** Healthy load/RPM transitions (`93.44%–97.70%` transition FPR) and slow drift (`52.00%` FPR) trigger alarms when the baseline is fitted at a single static RPM/load.
2. **Short-warmup variance:** A `40`-sample warmup (`~38` windows) yields `6.59%–11.53%` steady-state FPR variance across seeds (whereas production `200`-sample warmup provides tighter `StandardScaler` estimates).
3. **Hardware:** Software-only validation; physical machine/sensor validation remains blocked.
