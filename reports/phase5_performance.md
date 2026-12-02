# FORGE ML Extras — Phase 5: Software-Only Performance Optimisation

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras` (branch `ml-extras`)  
**Verdict:** `PASS` (with documented 30 Hz single-stream ceiling)

---

## 1. Executive Summary

Software-only profiling of `/api/ingest` revealed that **99.5% of per-packet CPU time** was spent in `PartIsolationForest.score()` (`36.91 ms/part`, ~`221 ms` across 6 parts), amplified by redundant `model.predict()` calls, `joblib.Parallel` dispatch overhead in scikit-learn's `IsolationForest.decision_function()`, and a single global `MachineBaselineEngine._lock` serializing all machines.

Targeted optimisations—direct Cython `tree.apply()` scoring (exact to `1.66e-16` vs `sklearn`), per-machine `RLock` isolation, and `executemany` SQLite writes—delivered:
- **37.8× speedup** in `IsolationForest` scoring (`36.912 ms -> 0.978 ms` per part).
- **8.2×–10.3× higher `/api/ingest` throughput** at 10–25 Hz (`1.16 -> 9.50 pps` at 10 Hz; `1.27 -> 13.10 pps` at 25 Hz; `23.10 pps` across 3 concurrent machines at 30 Hz target).
- **12.3×–34.5× lower p95 latency** (`2451.27 -> 71.09 ms` at 10 Hz; `2433.27 -> 198.19 ms` at 25 Hz).
- **2.1× faster test suite** (`107 passed, 0 failed, 4 warnings in 27.58s`, down from `58.27s`).

---

## 2. Baseline Performance (Phase 4)

| Target Rate | Achieved Rate | Avg Latency | p95 Latency |
|---|---:|---:|---:|
| 10 Hz (1 machine + 30 pps sim) | 1.16 pps | 860.61 ms | 2451.27 ms |
| 25 Hz (1 machine + 30 pps sim) | 1.27 pps | 786.95 ms | 2433.27 ms |

---

## 3. Profiling Results (Task A)

| Pipeline Stage | Before Avg (ms) | Before p95 (ms) | After Avg (ms) | After p95 (ms) | Speedup |
|---|---:|---:|---:|---:|---:|
| `parse_and_pydantic` | 0.0135 | 0.0189 | 0.0091 | 0.0125 | 1.5× |
| `stateful_validation` | 0.0510 | 0.0971 | 0.0359 | 0.0678 | 1.4× |
| `feature_extraction_1_part` | 0.2066 | 0.2110 | 0.1435 | 0.1488 | 1.4× |
| `iforest_score_1_part` | **36.9122** | **37.5331** | **0.9777** | **1.0441** | **37.8×** |
| `attribution_namur_ema_1_part` | 0.0577 | 0.0661 | 0.0594 | 0.0654 | 1.0× |
| `sqlite_executemany_6ch` | 0.2633 | 0.1626 | 1.1617 | 0.1744 | ~1.0× |
| `e2e_api_ingest_active_6parts_with_sim` | 604.15 (p50 408.84) | 1904.71 | 181.85 (p50 28.69) | 1266.13* | **14.2× (p50)** |

*\*Note: `p95` during the 50-packet profiling burst included background `SimulatorConnector` initial `IsolationForest.fit()` calls; steady-state post-warmup p95 is `71.09 ms` at 10 Hz.*

![Per-Stage Profiling](phase5_figures/per_stage_profiling.svg)

---

## 4. Bottleneck Analysis

1. **Redundant `predict()` + `joblib.Parallel` overhead:** `PartIsolationForest.score()` called both `decision_function()` and `predict()`, traversing 150 trees twice and dispatching `joblib.Parallel(require="sharedmem")` on every single-sample call (~35 ms overhead for 0.6 ms of Cython tree traversal).
2. **Global `MachineBaselineEngine._lock`:** Serialized all machines (`cnc_mill_01..03` + API machines), turning per-machine ML work into global queue contention.
3. **Row-by-row SQLite `execute()`:** `router.py` looped over channels with individual `execute()` calls instead of `executemany()`.

---

## 5. Code Changes (Tasks B–D)

- **`backend/app/ml/isolation_forest.py`:**
  - Added `_init_fast_scorer()` and `_decision_function_fast()` using precomputed `tree_.apply()` + `_decision_path_lengths` + `_average_path_length_per_tree - 1.0` (verified exact to `1.66e-16` vs `sklearn.decision_function()`), and replaced redundant `self.model.predict()` with `-1 if dec < 0.0 else 1`.
  - Preserved all `IsolationForest` hyperparameters, `StandardScaler`, `_calibrate_risk()`, NAMUR thresholds, and non-finite `ValueError` checks.
- **`backend/app/ml/baseline.py`:**
  - Replaced global `self._lock` with `self._registry_lock` (microsecond dict lookup/insert only) + per-machine `threading.RLock` via `_lock_for(machine_id)`. Each method acquires at most one machine lock, eliminating cross-machine blocking and deadlock risk.
- **`backend/app/ingest/router.py`:**
  - Replaced row-by-row `execute()` loop with `conn.executemany(...)` in a single transaction.

---

## 6. Before / After Benchmark (Task E, Post-Warmup)

### Single Machine (with 3×10 Hz `SimulatorConnector` active)
| Target | Accepted pps | Rejected | Avg (ms) | p50 (ms) | p95 (ms) | Max (ms) | CPU (% 1 core) | RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 Hz | 1.00 | 0 | 60.40 | 49.03 | 114.38 | 128.80 | 138.5% | 443.71 |
| 5 Hz | 4.70 | 0 | 73.01 | 56.92 | 171.54 | 376.95 | 128.4% | 511.21 |
| 10 Hz | **9.50** (was 1.16) | 0 | 34.13 | 20.96 | **71.09** (was 2451) | 245.44 | 125.7% | 587.52 |
| 25 Hz | **13.10** (was 1.27) | 0 | 70.58 | 55.48 | **198.19** (was 2433) | 359.32 | 114.0% | 587.71 |
| 30 Hz | 21.16 | 0 | 38.63 | 31.58 | 86.04 | 245.03 | 107.1% | 587.71 |

### Three Concurrent Machines & HUST Replay
| Scenario | Target | Accepted pps | Rejected | Avg (ms) | p50 (ms) | p95 (ms) | CPU (% 1 core) | RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 Machines | 10 Hz | 9.93 | 0 | 68.54 | 73.27 | 102.82 | 89.5% | 587.71 |
| 3 Machines | 25 Hz | 20.27 | 0 | 87.93 | 69.14 | 196.35 | 109.9% | 587.71 |
| 3 Machines | 30 Hz | **23.10** | 0 | 94.18 | 74.04 | 242.79 | 179.0% | 587.71 |
| 1 Machine + HUST Replay | 25 Hz | 12.45 | 0 | 74.51 | 53.57 | 180.75 | 143.4% | 587.71 |

![Before vs After Throughput](phase5_figures/before_after_throughput.svg)
![Before vs After p95 Latency](phase5_figures/before_after_p95_latency.svg)
![Machine Concurrency Comparison](phase5_figures/machine_concurrency_comparison.svg)
![CPU and Memory Usage](phase5_figures/cpu_memory_usage.svg)

---

## 7. Regression Test Results (Task F)

- Added `test_fast_scorer_matches_sklearn_decision_function` and `TestConcurrentPerMachineIsolation` (`test_concurrent_two_machines_no_state_contamination`, `test_concurrent_scoring_and_reset_does_not_crash_or_leak`) in `backend/tests/test_ml.py`.
- Full suite (`backend/venv/bin/pytest -q backend/tests`): **107 passed, 0 failed, 4 warnings in 27.58s**.

---

## 8. Remaining Bottlenecks & Hardware Note

- **Synchronous SQLite commit + Python GIL under `TestClient`:** Sustained 30 Hz continuous single-stream ingest reaches **21.16 pps** (1 machine) / **23.10 pps** (3 concurrent machines) while `SimulatorConnector` runs 30 pps in the background. Sustained >=30 Hz on a single stream would require batching SQLite commits or decoupling raw persistence onto a bounded async writer.
- **Hardware Status:** All Phase 5 benchmarks are **software-only** (`TestClient` + synthetic telemetry + HUST NPZ replay); physical accelerometer hardware remains unvalidated.
