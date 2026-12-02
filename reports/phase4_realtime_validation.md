# FORGE ML Extras — Phase 4: Independent Dataset & Real-Time Integration Validation

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras` (branch `ml-extras`)  
**Verdict:** `CONDITIONAL PASS`

---

## 1. Executive Summary

Phase 4 validated real-time ingestion, streaming continuity, load-change versus fault discrimination, sustained runtime throughput, SQLite persistence/retention, and health/explanation integration. During sustained concurrent load testing (`SimulatorConnector` + API `/api/ingest` + `RetentionService`), a real SQLite `database is locked` defect was uncovered and fixed in `backend/app/core/db.py` (`timeout=30.0`, `PRAGMA busy_timeout=30000;`), bringing the full regression suite to **104 passed, 0 failed, 4 warnings** (`58.27s`).

Under concurrent 30 pps simulator activity, `/api/ingest` achieves **1.16–1.27 packets/s** (`avg 787–861 ms`, `p95 2,433–2,451 ms`) due to global lock contention on `MachineBaselineEngine._lock` and per-window `IsolationForest.decision_function()` latency (~35 ms/part). Physical hardware validation remains **BLOCKED** (no physical sensors connected).

---

## 2. Final Verdict

**`CONDITIONAL PASS`** — Real-time ingestion contracts, persistence/retention, replay reset isolation, multi-load HUST discrimination, and health/explanation integration pass software-level validation, but sustained throughput is limited to ~1.2 pps under concurrent simulator load, MAFAULDA and independent 400W healthy data are unavailable, and physical hardware testing is blocked.

---

## 3. Phase A — Repository & Data Inventory

- **Ingestion:** `POST /api/ingest` (`IngestPacket`), `GET /api/ingest/status` (`X-Device-Key` auth, Pydantic `CHANNEL_RANGES` + `math.isfinite`, stateful duplicate/OOO/flatline checks).
- **Streaming:** Server-Sent Events (`GET /api/stream/{machine_id}`), `GET /api/stream/scenarios`, `GET /api/stream/replay/files`, `POST /api/stream/replay/stop`, `POST /api/stream/replay/{preset}`. (No WebSockets; uses SSE.)
- **Persistence & Retention:** SQLite WAL (`telemetry`, `telemetry_1s`, `alerts`, `machine_registry`), `RetentionService` every 60s.

| Dataset / Source | Origin & Nature | Identity / Conditions | Sample Rate & Features | Independence | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `data/processed/hust_features.npz` | Real lab accelerometer (HUST, CC BY 4.0) | Bearings `6204`–`6208`, 0W/200W/400W, 99 `.mat` files | 51,200 Hz, 19 features/window (50% overlap) | Separate files; within-file windows overlap 50% | **Available** |
| `data/processed/ai4i_features.npz` | Published synthetic (UCI ID 601) | 10,000 rows (`9,661` healthy, `339` fail) | No time axis, 5 features | Synthetic rows | **Available** |
| `mafaulda_features.npz` | Real lab rotating machinery | — | — | — | **UNAVAILABLE** |
| Physical hardware sensors | Live machine / edge node | — | — | — | **BLOCKED** |

---

## 4. Phase B — Real-Time Ingestion Validation

Tested via `TestClient(app)` against `POST /api/ingest`:
- **Accepted (`HTTP 200`):** Valid telemetry (`1_valid_telemetry`), partial/missing sensor fields (`2_missing_sensor_fields`), delayed soft OOO packet (`-0.1s`, `out_of_order=True`), unknown sensor identifier (`12_unknown_sensor`), 12 identical packets (`13_repeated_identical_flatline`; `FLATLINE_WINDOW=50`, confirmed triggering `sensor_fault=True` at 50 packets in Phase E).
- **Rejected (`HTTP 422`):** Missing `ts`, empty payload `{}`, malformed JSON, >64 channels (`9_wrong_feature_dim_gt64`), `NaN` (`10_nan_raw`), `+inf` (`10b_inf_raw`), extreme value `999999.0` (`11_extreme_value`), hard OOO (`-35.0s`, `5_hard_ooo_ts`).
- **Rejected (`HTTP 409`):** Duplicate timestamp (`4_duplicate_ts`).
- **Post-test operational check:** `GET /health` returned `HTTP 200`, `db_ok=True`, `local_llm_reachable=False` (`local_llm_status="unreachable"`).

---

## 5. Phase C — Streaming Continuity & Fault Recovery

- **Replay Lifecycle (`cnc_mill_01`):** `nominal` (`N604`) → `risk_ema=24.19`, `namur=N` → `inner` (`I604`) → `stop` reset (`risk_ema=10.0`, `namur=N`, `replay_meta=null`) → fresh `nominal` (`risk_ema=10.0`, `namur=N`, zero contamination).
- **Sensor Disconnection / Reconnection (Synthetic):** Disconnecting `spindle_vib_rms` for 5 packets (`1.0s`) while `rpm` continued kept the part at `namur=N` without crashing; reconnecting restored normal scoring (`risk_ema=6.2`, `namur=N`).

---

## 6. Phase D — Load-Change vs. Fault Discrimination

Evaluated multi-load baseline (`N600 + N602`, 0W + 200W) across all 12 bearing `6206` files:
- **Healthy (`N600` 0W, `N602` 200W, `N604` 400W):** EMA mean `7.77` / `4.96` / `20.00`; `M+` (`>=35`) = **0.0% / 0.0% / 2.01%**; `O+` (`>=55`) = **0.0%** across all loads.
- **Faults across 0W, 200W, 400W (`I600/O600/B600`, `I602/O602/B602`, `I604/O604/B604`):** EMA mean `94.83–98.22`; `M+` = **99.19%–99.50%**; `O+` = **98.37%–98.99%**.
- **Load Transition vs. Fault Timeline:** Stepping `N600 -> N602 -> N604` keeps EMA risk below `35` (except 2.01% transient `M`), whereas `N604 -> I604` drives EMA risk to `~99.5` within 5 windows (`0.25 s`).
- **Architectural Recommendations (not silently implemented):** Operating-condition-aware baseline selection or load-conditioned scoring (e.g., conditioning on RPM/load) with strict safeguards against adapting to slowly developing faults.

![Load-Change vs Fault Timeline](phase4_figures/load_change_vs_fault_timeline.svg)

---

## 7. Phase E — Sustained Runtime & Performance

Measured under concurrent `SimulatorConnector` (3 machines × 10 Hz):
- **10 Hz Target (`n=100`):** Achieved **1.16 pps**, `0` rejected, API latency avg **860.61 ms**, p95 **2,451.27 ms**, max **9,190.85 ms**, RSS `481.5 -> 492.1 MB`.
- **25 Hz Target (`n=150`):** Achieved **1.27 pps**, `0` rejected, API latency avg **786.95 ms**, p95 **2,433.27 ms**, max **7,774.07 ms**, RSS `495.0 -> 536.6 MB`.
- **Bottleneck:** Single global `MachineBaselineEngine._lock` + ~35 ms/part `IsolationForest.decision_function()` calls across 6 parts per packet.

![Ingestion vs Processing Rate](phase4_figures/ingestion_vs_processing_rate.svg)
![API Latency Distribution](phase4_figures/api_latency_distribution.svg)
![Memory Usage Over Time](phase4_figures/memory_usage_over_time.svg)

---

## 8. Phase F — Persistence & Retention (Temp DB)

Tested on an isolated temporary SQLite database (`/tmp/.../phase4_retention.db`) with `retention_raw_hours=1`:
- Inserted 20 raw rows (10 recent at `-5s`, 10 expired at `-7200s`).
- `_downsample_pass()` created **2** `1s` summary buckets in `telemetry_1s`.
- `_prune_raw()` deleted the **10** expired raw rows and preserved all **10** recent raw rows.

---

## 9. Phase G — Explanation & Health Integration

- Verified `/health` accurately distinguishes `db_ok`, `llm_endpoint_configured`, `local_llm_reachable`, `local_llm_loaded`, and `local_llm_status` (`reachable`, `unreachable`, `timeout`, `unconfigured`).
- Verified full pipeline from `/api/ingest` through feature extraction, `PartIsolationForest`, Z-score attribution, NAMUR mapping, and guarded explanation/template fallback.

---

## 10. Phase H — Independent Dataset Readiness Specification

To validate physical generalisation beyond HUST `6206`, future data collection must record:
- Bearing manufacturer/model, unique bearing unit ID, machine ID, sensor type & mounting axis/location, sampling rate (`Hz`), physical units (`g` or `mm/s`), RPM, operating load (`W`/`Nm`), temperature (`°C`), verified ground-truth healthy/fault label with maintenance/tear-down evidence, recording duration, date/session ID, and replacement history across **>= 3 bearing units × >= 3 loads × >= 3 independent sessions**.

---

## 11. Bugs Fixed & Regression Tests

- **Defect:** `backend/app/core/db.py` `get_conn()` used default 5s SQLite timeout without `PRAGMA busy_timeout`, causing `sqlite3.OperationalError: database is locked` under concurrent simulator + retention + API ingest writes.
- **Fix:** Set `timeout=30.0` in `sqlite3.connect()` and `PRAGMA busy_timeout=30000;` in `get_conn()`.
- **Regression Test:** Added `test_sqlite_busy_timeout_configured()` in `backend/tests/test_ingest.py`.
- **Full Suite:** `backend/venv/bin/pytest -q backend/tests` → **104 passed, 0 failed, 4 warnings in 58.27s**.

---

## 12. Hardware Tests Blocked

- Live physical machine / accelerometer / edge-node hardware validation is **BLOCKED** (no physical sensors connected).
- MAFAULDA cross-machine validation is **BLOCKED** (`mafaulda_features.npz` unavailable).
- Independent healthy 400W baseline validation is **BLOCKED** (`N604.mat` is the sole healthy 400W HUST `6206` file).

---

## 13. Risks & Limitations

1. Sustained `/api/ingest` throughput is ~1.2 pps under concurrent 30 pps simulator load due to global `_lock` and per-sample `IsolationForest` overhead.
2. Within-file HUST windows overlap 50% (`2,560` samples).
3. Software-only validation cannot establish physical sensor or field-machine reliability.

---

## 14. Recommended Next Actions

1. Replace `MachineBaselineEngine`'s single global lock with per-machine locks and batch/decimate `IsolationForest` scoring to eliminate the ~1.2 pps throughput bottleneck.
2. Acquire independent multi-unit, multi-load physical bearing recordings per the Phase H specification.
3. Connect and validate a real edge accelerometer node against `/api/ingest` before any production deployment.
