# FORGE ML Extras — Phase 16: Database Reliability Report

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Status:** `PASS`

---

## 1. Root Cause & Implemented Remediation

Prior to Phase 16, `retention_service._downsample_pass()` ran an unindexed full-table `AVG(value) OVER (PARTITION BY ...)` window scan across all `telemetry` rows on startup and every `60 s`, while `_prune_raw()` ran an unbounded `DELETE`. At `~1.0 GB` (`446 MB` DB + `569 MB` WAL), this stalled concurrent SQLite writes.

**Implemented Fixes ([db.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/core/db.py), [retention_service.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/services/retention_service.py)):**
1. Added `idx_tel_inserted_at` index on `telemetry(inserted_at)` and `retention_state` watermark table.
2. Replaced the window scan with incremental `id`-watermarked `GROUP BY` batches (`BATCH_ROWS = 10,000`) and `executemany()` upserts (`ON CONFLICT DO NOTHING` idempotency).
3. Bounded `_prune_raw()` deletes to `PRUNE_BATCH_ROWS = 10,000` per chunk.
4. Added `checkpoint_wal("PASSIVE")` observability and thread `join(timeout=5.0)` in `stop()`.

## 2. 10-Minute Isolated Temporary DB Sustained Test ([phase16_10min_db_metrics.json](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase16_10min_db_metrics.json))

- **Duration:** `600.92 s` (`10.0` minutes) in `tempfile.TemporaryDirectory()` (`retention_raw_hours ≈ 120 s`).
- **Ingestion:** `535,428` raw rows (`29,746` packets @ `49.5 pps`), avg latency `0.185 ms`, p95 `0.392 ms`, max `53.785 ms`, **`0` lock errors**.
- **Retention:** `21,600` `telemetry_1s` buckets downsampled, `428,940` expired raw rows deleted, `106,488` recent rows preserved.
- **Storage & Timing:** Max DB size `18.16 MB`, max WAL size `5.36 MB`, max retention cycle duration `117.47 ms`, `wal_busy = 0`.
