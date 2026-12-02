# FORGE ML Extras — Phase 16: Final Reliability & Release Closure Design

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`

---

## 1. Task 1 — SQLite Retention & WAL Root-Cause Diagnosis

Inspection of `backend/app/services/retention_service.py` and `backend/app/core/db.py` identified four root causes behind the 1 GB DB/WAL stall:
1. **Unindexed Full-Table Window Scan:** `telemetry` lacked an index on `inserted_at`, and `_downsample_pass()` executed `AVG(value) OVER (PARTITION BY ...)` across *every* historical row (`WHERE t.inserted_at < ?`) on every pass, re-aggregating already-summarized rows.
2. **Unbounded Single Transaction:** All upserts into `telemetry_1s` ran via row-by-row `conn.execute(...)` in one transaction, and `_prune_raw()` executed an unbounded `DELETE FROM telemetry WHERE inserted_at < ?`.
3. **No WAL Checkpoint Observability:** No `PRAGMA wal_checkpoint(PASSIVE)` telemetry was recorded.
4. **No Thread Join on Shutdown:** `retention_service.stop()` set `_stop` without joining `_thread`.

### Remediation Design
- Add `CREATE INDEX IF NOT EXISTS idx_tel_inserted_at ON telemetry(inserted_at);` and `retention_state` watermark table in `db.py`.
- Replace the window function with bounded single-pass `GROUP BY` (`AVG(value*value) - AVG(value)*AVG(value)`), scanning only `id > last_id AND id <= max_safe_id` in `BATCH_ROWS = 10_000` increments using `executemany()` and per-batch commits.
- Bound `_prune_raw()` deletes to `10,000` rows per chunk (`DELETE FROM telemetry WHERE id IN (SELECT id FROM telemetry WHERE inserted_at < ? LIMIT 10000)`).
- Run `PRAGMA wal_checkpoint(PASSIVE)` after retention passes and log `(busy, log_frames, checkpointed_frames)`.
- Join `_thread` on `stop(timeout=5.0)`.

---

## 2. Task 2 — Throughput & Queue Accounting

Expose generation duration vs queue-drain duration and final queue depth in `VirtualLabRunner.run()`, and run a `>=60 s` per-machine sustained benchmark (`1, 3, 5` machines × `10 Hz` & `30 Hz` each) through full queue drainage.

---

## 3. Task 3 & 4 — Security Closure & Warning Resolution

- Enforce `>=32`-byte `SECRET_KEY` policy when `FORGE_REQUIRE_AUTH=1` (rejecting missing/default/weak secrets).
- Add bounded in-memory sliding-window rate limiting on `POST /api/auth/login` (`10` attempts / `60 s` per client/username) + `429 Too Many Requests`.
- Resolve all `7` pytest warnings (`pytest.ini` `asyncio_default_fixture_loop_scope = function`, `@classmethod` fixtures in `test_data_tools.py`, `HTTP_422_UNPROCESSABLE_CONTENT`, and `>=32`-byte test JWT secret).
