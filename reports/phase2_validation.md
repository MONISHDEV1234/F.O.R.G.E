# FORGE ML Extras — Phase 2: Independent Model Validation

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras` (branch `ml-extras`)  
**Verdict:** `CONDITIONAL PASS`

---

## 1. Executive Summary

Independent Phase 2 validation reproduced the Phase 1 HUST 6206 benchmark (`95 passed, 4 warnings` in `pytest`, `1.0000` raw AUROC, `0.9997–0.9998` EMA AUROC, `2.01%` EMA `M+` FPR on `N604`), audited raw-to-NPZ data lineage, and stress-tested cross-load generalisation, raw-vs-EMA trade-offs, detection latency, recovery, repeatability, runtime stability, and LLM explanation safety.

While the multi-load baseline (`N600 + N602`) separates held-out `N604` from `I604`, `O604`, and `B604`, **single-load baselines (`N600` 0W alone or `N602` 200W alone) suffer 50.25%–97.99% healthy false-positive rates on unseen loads**, demonstrating that the unsupervised `IsolationForest` is sensitive to load-induced spectral shifts and requires multi-load baseline coverage.

---

## 2. Final Verdict

**`CONDITIONAL PASS`** — Core detection, attribution, NAMUR mapping, and guarded LLM explanations work reproducibly on multi-load HUST 6206 data, but cross-load generalisation from a single load is unreliable, Experiment 4 (400W-only baseline) is `BLOCKED` by dataset availability, and MAFAULDA is unavailable.

---

## 3. Phase A — Reproduction Results

- **Backend Test Suite:** `backend/venv/bin/pytest -q backend/tests` → **95 passed, 0 failed, 4 warnings** (`62.81s`).
- **Model Configuration:** `PartIsolationForest(n_estimators=150, contamination=0.02, random_state=42)`, `StandardScaler`, `EMA_ALPHA=0.25` (initialized at `10.0`).
- **Training Data:** `N600.mat` (199) + `N602.mat` (199) = **398 windows × 19 features** (fit time `335.38 ms`).
- **Evaluation Data:** `N604.mat` (199), `I604.mat` (199), `O604.mat` (199), `B604.mat` (148).
- **Reproduced Metrics (exact match to Phase 1):**
  - `N604.mat`: Raw mean `20.14` (med `16.82`), EMA mean `20.00` (med `18.47`), NAMUR EMA `N:195 / M:4 / O:0 / F:0` (`2.01%` `M+` FPR, `0.0%` `O+` FPR), raw `is_anomaly` `25.63%`.
  - `I604.mat`: Raw mean `99.55`, EMA mean `98.20`, NAMUR EMA `N:1 / M:1 / O:3 / F:194` (`99.50%` `M+` TPR, raw AUROC `1.0000`, EMA AUROC `0.9998`).
  - `O604.mat`: Raw mean `96.13`, EMA mean `94.83`, NAMUR EMA `N:1 / M:1 / O:3 / F:194` (`99.50%` `M+` TPR, raw AUROC `1.0000`, EMA AUROC `0.9998`).
  - `B604.mat`: Raw mean `99.56`, EMA mean `97.75`, NAMUR EMA `N:1 / M:1 / O:3 / F:143` (`99.32%` `M+` TPR, raw AUROC `1.0000`, EMA AUROC `0.9997`).
  - **Confusion Matrix (EMA `M+` >= 35, `N604` vs `I604+O604+B604`):** `TP=543, FN=3, FP=4, TN=195` (Accuracy `99.06%`).

---

## 4. Phase B — Data Leakage & Independence Audit

Inspected `data_tools/preprocess_hust.py` and `data/processed/hust_features.npz`:
- **Windowing & Overlap:** Raw `.mat` files (`51,200 Hz`) are segmented into `5,120`-sample (`0.100 s`) windows with `50%` overlap (`hop = 2,560` samples = `0.050 s`). **Neighboring windows within the same file share 2,560 raw signal samples.**
- **Recording Independence & Splits:** `build_primary_splits()` splits strictly by **file**, never by window. `N600.mat`, `N602.mat`, and `N604.mat` are separate physical recordings (at 0W, 200W, 400W) of bearing `6206` with **0** exact duplicate feature rows between training and evaluation.
- **Preprocessing & Scaling:** `_extract_features_segment()` computes all 19 features per individual 5,120-sample window with no cross-window or cross-file statistics. `StandardScaler` is fitted solely on training windows inside `PartIsolationForest.fit()`.
- **Label/Metadata Isolation:** `metadata["file_registry"]` is used only by `_load_hust_windows()` for replay/evaluation; labels and filenames are never passed to `PartIsolationForest.fit()` or `score()`.
- **Caveat:** Because `N600`, `N602`, and `N604` come from the same bearing `6206` testbench, this validates within-bearing cross-load generalisation, not cross-bearing or field-machine generalisation.

---

## 5. Phase C — Cross-Load Generalisation

| Experiment | Train Baseline | Eval File (Load, n) | Healthy FPR (`M+` / `O+`) | Fault TPR (`M+` / `O+`) | Raw AUROC | EMA AUROC |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: |
| **Exp 1** | `N600+N602` (0+200W, n=398) | `N604` (400W, 199) | 2.01% / 0.00% | — | — | — |
| Exp 1 | `N600+N602` | `I604` / `O604` / `B604` (400W) | — | 99.50% / 99.50% / 99.32% (`M+`) | 1.0000 | 0.9997–0.9998 |
| **Exp 2** | `N600` (0W, n=199) | `N602` (200W, 199) | **52.26%** / 0.00% | — | — | — |
| Exp 2 | `N600` | `N604` (400W, 199) | **50.25%** / 6.03% | — | — | — |
| Exp 2 | `N600` | 0W/200W/400W Faults (9 files) | — | 99.19–99.50% (`M+`) | 1.0000 | 0.9937–0.9964 |
| **Exp 3** | `N602` (200W, n=199) | `N600` (0W, 199) | **97.99%** / **87.94%** | — | — | — |
| Exp 3 | `N602` | `N604` (400W, 199) | **71.86%** / **35.68%** | — | — | — |
| Exp 3 | `N602` | 0W/200W/400W Faults (9 files) | — | 99.19–99.50% (`M+`) | 1.0000 | 0.9663–0.9926 |
| **Exp 4** | `N604` (400W) | **BLOCKED** | — | — | — | — |

- **Exp 4 Status:** `BLOCKED` — No independent healthy 400W recording exists for bearing `6206` (`N604.mat` is the sole healthy 400W file).
- **Load Effect:** Operating load shifts vibration RMS and spectral band energy. A single-load baseline treats healthy operation at other loads as an anomaly (`50.25%–97.99%` FPR). Combining `0W + 200W` in Exp 1 spans enough variance to generalise to `400W`.

![Cross-Load Comparison](phase2_figures/cross_load_comparison.svg)
![Exp 1 Risk Distributions](phase2_figures/risk_distributions.svg)
![Exp 1 NAMUR State Distributions](phase2_figures/namur_state_distributions.svg)

---

## 6. Phase D — Raw vs. EMA Investigation

On held-out `N604.mat` (Exp 1, 199 windows):
- **Raw `is_anomaly` (`pred == -1 or risk >= 60.0`):** `25.63%` (51/199 windows, **25 episodes**, max duration **5 windows** = `0.25 s`).
- **Raw `M+` (`risk_raw >= 35.0`):** `9.55%` (19/199 windows, max `71.03`).
- **EMA `M+` (`risk_ema >= 35.0`, `alpha=0.25`):** `2.01%` (4/199 windows, **3 episodes**, max duration **2 windows** = `0.10 s`).
- **Short-Fault Burst Test (1, 2, 3, 5 windows of `I604` embedded in `N604`):**
  - 1 window (`0.05 s`): max raw `99.55`, max EMA `35.03` (barely crosses `M`, **does not cross `O` or `F`**).
  - 2 windows (`0.10 s`): max EMA `51.15` (crosses `M`, **suppressed below `O` and `F`**).
  - 3 windows (`0.15 s`): max EMA `63.25` (crosses `O`, **suppressed below `F`**).
  - 5 windows (`0.25 s`): max EMA `79.14` (crosses `O`, **suppressed below `F`**).
- **Trade-off:** EMA (`alpha=0.25`) suppresses isolated 400W load-shift spikes from `25.63%` raw anomaly flags down to `2.01%` `M+`, at the cost of suppressing `O`/`F` alarms on transient bursts `< 0.25 s` and adding `1–5` windows (`0.05–0.25 s`) of detection latency.

![Raw vs EMA Timeseries](phase2_figures/raw_vs_ema_timeseries.svg)

---

## 7. Phase E — Detection Latency & Recovery

- **Fault Detection Latency (Exp 1, `hop = 0.05 s/window`, EMA initialized at `10.0`):**
  - Raw risk crosses `M`, `O`, `F` at **window 0** (`0.00 s`) for `I604`, `O604`, and `B604`.
  - EMA crosses `M` (`>=35`) at **window 1** (`0.05 s`), `O` (`>=55`) at **window 2** (`0.10 s`), and `F` (`>=80`) at **window 5** (`0.25 s`) for all three faults (0 missed fault files; 1st window of each file is below `35` due to EMA warmup from `10.0`).
- **Synthetic Transition Recovery (`20 windows I604 -> 40 windows N604`):**
  - *Note: Software-level synthetic sequence, not a physical machine run-down.*
  - EMA at end of fault: `99.31` → drops below `O` (`<55`) after **2 windows** (`0.10 s`) and below `M` (`<35`) after **6 windows** (`0.30 s`), settling at `17.56` after 20 healthy windows.
- **Replay Reset & State Isolation:** Verified `POST /api/stream/replay/stop` and `MachineBaselineEngine.reset_machine()` clear `hust_override`, `replay_override_kind`, `risk_raw`, `risk_ema`, and `explanation_cache`, preventing prior fault state from contaminating subsequent replays.

![Detection Latency and Recovery](phase2_figures/detection_latency.svg)

---

## 8. Phase F — Repeatability

- **Across Random Seeds (`42, 0, 1, 7, 99` on Exp 1):**
  - `O604.mat`: EMA mean `94.83`, `M+` TPR `99.50%` across **all 5 seeds**.
  - `N604.mat`: EMA mean `19.82–22.71`, `M+` FPR `1.51%–4.52%` (seed `42`: `2.01%`, seed `7`: `4.52%`).
- **Input Ordering (`N602+N600` reversed):** `N604` EMA mean `18.67`, `M+` FPR `2.01%`.
- **Feature Order:** Fixed 19-feature list from `hust_features.npz` `metadata["feature_names"]` verified identical across baseline and replay.

---

## 9. Phase G — Runtime & Stability

- **Feature Extraction:** HUST 19-feature `_extract_features_segment()` = `1.048 ms/window`; telemetry 21-feature `extract_part_features()` = `0.157 ms/window`.
- **Model Scoring (`PartIsolationForest.score()`):** `35.1–36.5 ms/window` (single-sample `IsolationForest.decision_function` overhead; `199` windows in `7.0–7.3 s`).
- **Explanation Latency:** Live `Qwen2.5-3B-Instruct` via `llama-server` = `2.21–4.88 s` per call; deterministic template fallback = `< 1 ms`.
- **Invalid Sensor Handling:**
  - `/api/ingest` (`schemas.py`): rejects `NaN` / `Inf` with HTTP `422` and flags flatlined channels as `sensor_fault` → NAMUR `M`.
  - Direct `PartIsolationForest.score()` on all-`NaN` or all-`Inf` vectors: `nan_to_num(..., nan=0.0)` produces `risk_raw=92.42, is_anomaly=True` on HUST (because healthy `rms`/`std` > 0), **but could silently score near-zero-mean channels as healthy** if called outside `/api/ingest`.

---

## 10. Phase H — Physical Diagnosis & Explanation Safety (10 Cases)

| Case | Provider Used | Validated | Outcome / Rejection Reason |
| :--- | :--- | :--- | :--- |
| 1. Healthy (`N`, `18.4/100`) | `local_llm` → `template` | Rejected → Fallback | `risk_described_as_probability` |
| 2. Inner Fault (`F`, `99.5/100`) | `local_llm` | **Accepted** | `High envelope envelope_band_1_100-300Hz risk index at 99.5/100...` |
| 3. Outer Fault (`F`, `96.1/100`) | `local_llm` → `template` | Rejected → Fallback | `unsupported_number:-10000` |
| 4. Ball Fault (`F`, `99.6/100`) | `local_llm` | **Accepted** | `High envelope envelope_band_2_300-800Hz risk index at 99.6/100...` |
| 5. High-risk Coolant (`O`, `68.4/100`, `low`) | `local_llm` | **Accepted** | `Coolant flow is significantly low...` |
| 6. Borderline `M` (`38.5/100`, `z=-3.25 low`) | `local_llm` | **Accepted** | `...negative z-score of -3.25 in the fft_band_4_10000-25600Hz feature.` |
| 7. Missing Attribution (`O`, `61.2/100`) | `local_llm` | **Accepted** | `Spindle & Bearings are out of specification... risk index is 61.2 out of 100.` |
| 8. Malformed LLM JSON | Mock → `template` | Rejected → Fallback | `invalid_json` |
| 9. Unsupported Diagnosis (`Confirmed outer-race fault`) | Mock → `template` | Rejected → Fallback | `unsupported_fault_claim` |
| 10. LLM Server Unavailable | `None` → `template` | Safe Fallback | `Part Failure (risk index 90.0/100).` |

---

## 11. Phase I — Engineering Quality & Identified Risks

- **No additional source files modified in Phase 2** (all Phase 1 fixes remained intact and verified).
- **Remaining Engineering Risks:**
  1. `PartIsolationForest.score()` coerces `NaN`/`Inf` to `0.0` instead of failing closed if invoked directly without `/api/ingest` schema validation.
  2. `/health` `local_llm_loaded` checks `settings.local_llm_model_path` rather than live `llama-server` HTTP reachability.
  3. `PartIsolationForest.score_batch()` omits `x_scaled=` when calling `_calibrate_risk()`, creating a minor divergence from single-window `score()`.

---

## 12. Limitations & Recommended Next Steps

- **Limitations:** MAFAULDA unavailable; Exp 4 (400W baseline) blocked; HUST 6206 validation is single-bearing across 3 loads; `25.63%` raw anomaly rate on `N604` relies on EMA smoothing.
- **Next Steps:**
  1. Collect multi-load, multi-unit healthy baseline recordings (including 400W+ independent held-out healthy runs) before any field deployment.
  2. Fail closed (`ValueError`) on non-finite inputs in `PartIsolationForest.score()` and align `score_batch()` with `score(..., x_scaled=...)`.
  3. Update `/health` to probe the configured `FORGE_EXPLAIN_ENDPOINT` (with short timeout) so `local_llm_loaded` reflects actual `llama-server` connectivity.
