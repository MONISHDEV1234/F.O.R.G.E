# FORGE ML Extras — Final Model Validation & Audit Report

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras` (branch `ml-extras`)  
**Overall Verdict:** `CONDITIONAL PASS`

---

## 1. Executive Summary & Verdict

The FORGE ML Extras anomaly detection, feature attribution, NAMUR NE 107 mapping, and local LLM explanation pipeline is **ready with documented conditions (`CONDITIONAL PASS`)**:

- **HUST 6206 Bearing Anomaly Detection (Real Recorded Data):** Reliable. Fitted exclusively on healthy `N600.mat` + `N602.mat` (398 windows × 19 features), the detector achieves **1.0000 raw AUROC** (**0.9997–0.9998 EMA AUROC**) against held-out `N604.mat`, with a **2.0% healthy false-positive rate** at NAMUR `M+` (`>=35`, 4/199 windows) and **0.0%** at `O+` (`>=55`, 0/199), while detecting **99.3%–99.5%** of fault windows at `M+` and **98.6%–99.0%** at `O+` across `I604.mat`, `O604.mat`, and `B604.mat`.
- **Local Qwen2.5-3B-Instruct (`llama.cpp`):** Operational on `127.0.0.1:8080` (`models/qwen2.5-3b-instruct-q4_k_m.gguf`, model ID `qwen2.5-3b-instruct` accepted). Prompt and validator guardrails were strengthened to enforce attribution direction, heuristic risk-index phrasing, and rejection of unsupported physical causes; invalid outputs safely fall back to the deterministic template.
- **Conditions / Limitations:** MAFAULDA is unavailable (`data/processed/mafaulda_features.npz` absent); HUST baseline covers 0W/200W only while held-out `N604` is 400W (25.6% raw `is_anomaly` before EMA smoothing); and `/health`'s `local_llm_loaded` reflects `settings.local_llm_model_path` rather than live `llama-server` connectivity.

---

## 2. Environment & Service Audit (Stage A)

- **Python / Backend:** Python 3.14.8 (`backend/venv`), FastAPI `4.0.0` on `127.0.0.1:8000`.
- **Local LLM Server:** `llama.cpp/build/bin/llama-server` serving `models/qwen2.5-3b-instruct-q4_k_m.gguf` on `127.0.0.1:8080` (`/v1/models` reports `models/qwen2.5-3b-instruct-q4_k_m.gguf`; `/v1/chat/completions` accepts `model: "qwen2.5-3b-instruct"`).
- **Root `.env` Configuration:** `FORGE_EXPLAIN_LLM=1`, `FORGE_EXPLAIN_PROVIDER=llama.cpp`, `FORGE_EXPLAIN_MODEL=qwen2.5-3b-instruct`, `FORGE_EXPLAIN_ENDPOINT=http://127.0.0.1:8080/v1/chat/completions`, `FORGE_EXPLAIN_TIMEOUT=20`.
- **Defect Found & Fixed:** `backend/app/core/config.py` previously pointed `env_file` at `backend/.env` (missing) and never exported `FORGE_EXPLAIN_*` into `os.environ` for `explain/chain.py` and `explain/providers.py`. Fixed by resolving repo-root `.env` and calling `os.environ.setdefault(...)` at startup.

---

## 3. HUST Dataset Integrity (Stage B)

Inspected `data/processed/hust_features.npz` (real lab accelerometer recordings, 51.2 kHz, 5120-sample windows, 50% overlap):

| File | Fault Type | Load | Windows | Registry Slice | NaN / Inf |
| :--- | :--- | :--- | ---: | :--- | ---: |
| `N600.mat` | `normal` (baseline) | 0W | 199 | `X_normal[1194:1393]` | 0 / 0 |
| `N602.mat` | `normal` (baseline) | 200W | 199 | `X_normal[1393:1592]` | 0 / 0 |
| `N604.mat` | `normal` (held-out) | 400W | 199 | `X_normal[1592:1791]` | 0 / 0 |
| `I604.mat` | `inner` (test) | 400W | 199 | `X_inner[1592:1791]` | 0 / 0 |
| `O604.mat` | `outer` (test) | 400W | 199 | `X_outer[1592:1791]` | 0 / 0 |
| `B604.mat` | `ball` (test) | 400W | 148 | `X_ball[919:1067]` | 0 / 0 |

- **Feature Dimensions:** All 7 class arrays have 19 features matching `metadata["feature_names"]` order.
- **Split Integrity:** `primary_splits["6206"]["train_files"]` is exclusively `["N600.mat", "N602.mat"]`; disjoint from `test_files`; **0** exact duplicate rows between baseline and `N604.mat`.
- **Data Availability Note:** AI4I (`data/processed/ai4i_features.npz`, published synthetic) is present; MAFAULDA is unavailable.

---

## 4. Offline Model Validation (Stage C)

Fitted `PartIsolationForest` on `N600.mat + N602.mat` (398 × 19, fit time `443.77 ms`, `healthy_median=-0.10295`, `healthy_iqr=0.04114`) and evaluated sequentially with `EMA_ALPHA=0.25` (initialized at `10.0` per file) using live `PartIsolationForest.score()` and `map_namur()`:

| File | Condition | n | Raw Risk Mean / Med / Min–Max | EMA Risk Mean / Med / Min–Max | NAMUR (EMA) `N/M/O/F` | FPR / TPR at `M+` (`>=35`) | FPR / TPR at `O+` (`>=55`) | AUROC (Raw / EMA) | Time (ms) |
| :--- | :--- | ---: | :--- | :--- | :--- | ---: | ---: | :--- | ---: |
| `N604.mat` | Healthy (400W) | 199 | 20.14 / 16.82 / 6.20–71.03 | 20.00 / 18.47 / 11.09–43.30 | 195 / 4 / 0 / 0 | 2.0% (FPR) | 0.0% (FPR) | — | 6999.50 |
| `I604.mat` | Inner Fault | 199 | 99.55 / 99.55 / 99.42–99.64 | 98.20 / 99.55 / 32.39–99.58 | 1 / 1 / 3 / 194 | 99.5% (TPR) | 99.0% (TPR) | 1.0000 / 0.9998 | 7197.24 |
| `O604.mat` | Outer Fault | 199 | 96.13 / 96.15 / 93.74–99.55 | 94.83 / 96.10 / 31.49–97.61 | 1 / 1 / 3 / 194 | 99.5% (TPR) | 99.0% (TPR) | 1.0000 / 0.9998 | 7258.18 |
| `B604.mat` | Ball Fault | 148 | 99.56 / 99.62 / 98.91–99.71 | 97.75 / 99.59 / 32.38–99.67 | 1 / 1 / 3 / 143 | 99.3% (TPR) | 98.6% (TPR) | 1.0000 / 0.9997 | 5331.92 |

- **Confusion Matrix (EMA at NAMUR `M+` >= 35, `N604` vs `I604+O604+B604`):** TP = 543, FN = 3 (the first window of each fault file ramping from EMA=10.0), FP = 4, TN = 195 (Accuracy = **99.06%**, Precision = **99.27%**, Recall = **99.45%**).

---

## 5. Attribution Validation & `baseline_bands` Fix (Stage D)

- **Z-Score Signs & Direction:** Verified against manual `(x - mean) / safe_std` across `N604`, `I604`, `O604`, `B604` (e.g., `N604` row 0: `fft_band_4_10000-25600Hz` `z=-3.25`, `direction="low"`; `I604` row 0: `env_band_1_100-300Hz` `z=+14277.83`, `direction="high"`).
- **Root Cause of Empty `baseline_bands`:** `backend/app/features/extractors.py` uses double underscores (`<sensor>__mean`), whereas `backend/app/ml/baseline.py` checked `name_to_idx.get(f"{s_name}_mean")` (single underscore), causing `baseline_bands` to be `[]` for all engineered telemetry parts. Fixed to check `f"{s_name}__mean"` first.

---

## 6. LLM Explanation & Validator Audit (Stage E)

- **Live Qwen2.5-3B-Instruct Observations:** Before hardening, Qwen turned `risk_index` into percentages (`96.1%`, `38.5%`, `99.6%`) and invented physical causes (`wear`, `electrical faults`); `Coolant_flow_drop_low` was also falsely rejected on `"normal"` in `class_words`.
- **Hardening Applied:**
  - Updated `evidence_prompt()` in `backend/app/explain/providers.py` to require exact direction preservation, heuristic 0–100 risk-index phrasing (no `%`/probability), and no invented physical causes.
  - Updated `validate_explanation()` in `backend/app/explain/validator.py` to reject: attribution direction flips (`low` described as `high` or `high` described as `low`, or flipped Z-score signs), `risk_index` described as `%` or `probability`, unsupported physical causes in `summary`/`likely_cause`, and `N` described as failure / `O`/`F` described as normal; removed bare `"normal"` from `class_words` to avoid false rejections on `"below normal"`.
  - Live post-fix test on 4 cases: 3/4 accepted as `local_llm` (`HUST_N604_M_low`, `Coolant_flow_drop_low`, `HUST_I604_F_high` in 1.58–3.23s); 1/4 (`HUST_O604_F_high`) rejected for `unsupported_physical_cause:worn` and safely fell back to deterministic `template`.

---

## 7. Live API Integration Results (Stage F)

Tested against live `uvicorn` (`127.0.0.1:8000`) + `llama-server` (`127.0.0.1:8080`):
- `GET /health` -> `200`, `db_ok: true`
- `GET /api/stream/scenarios` -> `200` (10 scenarios)
- `GET /api/stream/replay/files` -> `200` (97 files)
- `POST /api/stream/replay/nominal` (`N604.mat`) -> `risk_raw=16.18`, `risk_ema=19.3`, `namur_code="N"`, `baseline_bands` len 8
- `POST /api/stream/replay/inner` (`I604.mat`) -> `risk_raw=99.56`, `risk_ema=96.72`, `namur_code="F"`, `source="template"`
- `POST /api/stream/replay/outer` (`O604.mat`) -> `risk_raw=96.37`, `risk_ema=84.71`, `namur_code="F"`, `source="local_llm"`
- `POST /api/stream/replay/ball` (`B604.mat`) -> `risk_raw=99.43`, `risk_ema=78.2`, `namur_code="O"`, `source="local_llm"`
- `POST /api/stream/replay/stop` -> `200`, restored healthy/collecting state.
- **Defect Found & Fixed during Stage F:** `_template_explanation()` and `_explanation_state()` in `backend/app/ml/baseline.py` previously returned `"Collecting healthy baseline windows..."` for HUST replay parts when the machine-level `baseline_state` was still `"collecting"`. Fixed to respect `rt.hust_override` / `rt.replay_override_kind`.

---

## 8. Regression Suite & Changed Files (Stage G)

- **Full Test Suite:** `backend/venv/bin/pytest -q backend/tests` -> **95 passed, 0 failed, 4 warnings** in `65.59s`.
- **Files Modified:**
  - `backend/app/core/config.py` — repo-root `.env` loading and `os.environ` export
  - `backend/app/ml/baseline.py` — `min_windows` warmup alignment, active-part fitting check, `baseline_bands` `__mean` lookup, HUST/replay override explanation state
  - `backend/app/explain/providers.py` — strengthened `evidence_prompt()`
  - `backend/app/explain/validator.py` — direction, risk-percentage/probability, physical-cause, and severity checks
  - `backend/app/explain/chain.py` — `namur.state` / `risk_index` fallback in `build_template_explanation()`
  - `backend/tests/test_explain.py` — adversarial validator regression tests
  - `backend/tests/test_ml.py` — `baseline_bands` and HUST override explanation regression tests

---

## 9. Reproducibility

```bash
cd /home/dark/Documents/FORGE/forge-ml-extras
# 1. Run full backend test & regression suite
backend/venv/bin/pytest -q backend/tests

# 2. Start llama.cpp server (in a separate terminal)
./llama.cpp/build/bin/llama-server -m models/qwen2.5-3b-instruct-q4_k_m.gguf --host 127.0.0.1 --port 8080 -c 2048

# 3. Start backend
cd backend && ./venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
