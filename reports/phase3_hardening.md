# FORGE ML Extras — Phase 3: Safety Hardening Report

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras` (branch `ml-extras`)  
**Verdict:** `PASS`

---

## 1. Original Defects

1. **Silent Non-Finite Coercion in `PartIsolationForest.score()` and `score_batch()` (`backend/app/ml/isolation_forest.py`):**
   - Both `score()` and `score_batch()` called `np.nan_to_num(..., nan=0.0, posinf=0.0, neginf=0.0)`, silently replacing `NaN`, `+inf`, and `-inf` with `0.0` instead of failing closed. Although `/api/ingest` rejects non-finite values via Pydantic (`math.isfinite`), direct callers of `PartIsolationForest` could silently score invalid vectors as healthy if baseline means were near `0.0`.
   - Additionally, `score_batch()` called `_calibrate_risk(float(s))` without `x_scaled=X_scaled[i]`, causing a discrepancy between single-sample `score()` and batch `score_batch()` on high-`rms_z` inputs.
2. **Inaccurate `local_llm_loaded` in `/health` (`backend/app/api/health.py`):**
   - `/health` returned `local_llm_loaded=bool(settings.local_llm_model_path)`, which neither reflected whether `FORGE_EXPLAIN_ENDPOINT` was configured nor whether `llama-server` / `ollama` was actually reachable.

---

## 2. Code Changes

1. **`backend/app/ml/isolation_forest.py`:**
   - Added `PartIsolationForest._validate_input_array(arr, batch=...)` to validate numeric conversion, dimensionality/shape (`(D,)` or `(1, D)` for `score()`, `(N, D)` with `N >= 1` for `score_batch()`), and finiteness (`np.isfinite(x).all()`), raising a descriptive `ValueError` before any scaling or scoring.
   - Updated `score()` and `score_batch()` to call `_validate_input_array()` and aligned `score_batch()` to pass `x_scaled=X_scaled[i]` into `_calibrate_risk()`.
2. **`backend/app/api/health.py`:**
   - Added `check_local_llm_health(use_cache=True)` probing the lightweight metadata endpoint (`/v1/models` for `llama.cpp`, `/api/tags` for `ollama`) via `GET` with a `0.5s` timeout (`_PROBE_TIMEOUT_S = 0.5`) so `/health` never stalls or interferes with `/v1/chat/completions`.
   - Added a `5.0s` TTL cache (`_PROBE_TTL_S = 5.0`) protected by `_probe_lock` so repeated `/health` polls do not hammer the LLM server while preventing indefinite stale success.
   - Extended `HealthResponse` (backward-compatibly) with `llm_endpoint_configured`, `local_llm_reachable`, and `local_llm_status` (`reachable`, `unreachable`, `timeout`, `http_<code>`, `disabled`, `unconfigured`, `error`), and set `local_llm_loaded = llm_reachable`.

---

## 3. Regression Tests Added

- **`backend/tests/test_ml.py` (`TestNonFiniteAndBatchConsistency`):**
  - `test_rejects_nan_and_inf_in_single_sample` (`nan`, `+inf`, `-inf` raise `ValueError`)
  - `test_rejects_nan_and_inf_in_batch` (`nan`, `+inf`, `-inf` raise `ValueError`)
  - `test_rejects_invalid_shape_and_dimension` (wrong feature dimension raises `ValueError`)
  - `test_valid_single_and_batch_scoring_are_consistent` (verifies `score()` and `score_batch()` match)
- **`backend/tests/test_health.py`:**
  - `test_health_llm_endpoint_reachable` (mocked HTTP 200)
  - `test_health_llm_endpoint_unreachable` (mocked `URLError`)
  - `test_health_llm_endpoint_timeout` (mocked `TimeoutError`)
  - `test_health_llm_endpoint_missing_even_with_model_path` (verifies `local_llm_loaded=False` when endpoint is empty even if `settings.local_llm_model_path` is set)

---

## 4. Full Test-Suite Result

- Command: `backend/venv/bin/pytest -q backend/tests`
- Result: **103 passed, 0 failed, 4 warnings in 55.89s**

---

## 5. Remaining Limitations

- `PartIsolationForest.fit()` still applies `np.nan_to_num` during baseline fitting (unchanged per Phase 3 constraint: *"Do not change model training or feature extraction"*).
- The `/health` probe checks metadata reachability (`/v1/models` or `/api/tags`) rather than running a full token-generation request, which avoids interfering with explanation requests but does not measure completion latency.
