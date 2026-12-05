"""
app/services/retention_service.py — Bounded, incremental background downsampling & pruning.

Raw telemetry is incrementally downsampled into 1-second buckets in `telemetry_1s`
using a persisted `id` watermark (`retention_state`) and bounded batches so API
ingestion is never starved. Expired raw rows are pruned in bounded chunks, and
WAL checkpointing is observable.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any

from app.core.config import settings
from app.core.db import execute, fetchall, fetchone, get_conn

log = logging.getLogger("forge.retention")
_thread: threading.Thread | None = None
_stop = threading.Event()

DOWNSAMPLE_INTERVAL_S = 60.0   # run every 60 s
BATCH_ROWS = 10_000
PRUNE_BATCH_ROWS = 10_000
_WATERMARK_KEY = "last_downsampled_telemetry_id"


def _get_watermark() -> int:
    row = fetchone("SELECT value FROM retention_state WHERE key = ?", (_WATERMARK_KEY,))
    return int(row["value"]) if row is not None else 0


def _set_watermark(last_id: int, *, commit: bool = True) -> None:
    execute(
        """
        INSERT INTO retention_state (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (_WATERMARK_KEY, int(last_id)),
        commit=commit,
    )


def checkpoint_wal(mode: str = "PASSIVE") -> tuple[int, int, int]:
    """Run SQLite WAL checkpoint and return (busy, log_frames, checkpointed_frames)."""
    safe_mode = mode if mode in ("PASSIVE", "FULL", "RESTART", "TRUNCATE") else "PASSIVE"
    row = get_conn().execute(f"PRAGMA wal_checkpoint({safe_mode});").fetchone()
    if row is None:
        return (0, 0, 0)
    return (int(row[0]), int(row[1]), int(row[2]))


def _run() -> None:
    while not _stop.is_set():
        # Wait first on startup so lifespan isn't competing with initial burst, or check stop
        if _stop.wait(timeout=DOWNSAMPLE_INTERVAL_S):
            break
        try:
            run_retention_cycle(check_stop=True)
        except Exception as e:
            log.warning("Retention pass error (recoverable on next cycle): %s", e)


def run_retention_cycle(max_batches: int = 20, check_stop: bool = False) -> dict[str, Any]:
    """Execute one bounded downsampling + pruning + WAL checkpoint cycle."""
    t0 = time.monotonic()
    downsampled = _downsample_pass(max_batches=max_batches, check_stop=check_stop)
    pruned = _prune_raw(max_batches=max_batches, check_stop=check_stop)
    pruned_summaries = _prune_summaries(max_batches=max_batches, check_stop=check_stop)
    busy, log_frames, ckpt_frames = checkpoint_wal("PASSIVE")
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    return {
        "downsampled_buckets": downsampled,
        "pruned_rows": pruned,
        "pruned_1s_rows": pruned_summaries["telemetry_1s"],
        "pruned_risk_history_rows": pruned_summaries["risk_history"],
        "wal_busy": busy,
        "wal_log_frames": log_frames,
        "wal_checkpointed_frames": ckpt_frames,
        "duration_ms": elapsed_ms,
    }


def _downsample_pass(max_batches: int = 20, check_stop: bool = False) -> int:
    """
    Incrementally downsample raw telemetry rows > 2s old in bounded `id` batches.
    Merges cross-batch aggregates using sufficient statistics (count, sum, sum_sq,
    min, max) and persists the integer watermark atomically in the same transaction.
    Legacy rows (sample_count IS NULL) are preserved without fabricating counts.
    """
    cutoff = time.time() - 2.0
    last_id = _get_watermark()
    total_upserted = 0
    conn = get_conn()

    for _ in range(max_batches):
        if check_stop and _stop.is_set():
            break
        max_row = fetchone(
            "SELECT MAX(id) AS max_id FROM (SELECT id FROM telemetry WHERE id > ? AND inserted_at < ? ORDER BY id ASC LIMIT ?)",
            (last_id, cutoff, BATCH_ROWS),
        )
        if max_row is None or max_row["max_id"] is None:
            break
        batch_end_id = int(max_row["max_id"])

        rows = fetchall(
            """
            SELECT machine_id, part_id, CAST(ts AS INTEGER) AS bucket_ts, channel,
                   SUM(value) AS value_sum,
                   SUM(value * value) AS value_sq_sum,
                   MIN(value) AS min_val,
                   MAX(value) AS max_val,
                   COUNT(*) AS cnt
            FROM telemetry
            WHERE id > ? AND id <= ? AND inserted_at < ?
            GROUP BY machine_id, part_id, bucket_ts, channel
            """,
            (last_id, batch_end_id, cutoff),
        )
        if rows:
            params = []
            for r in rows:
                cnt = int(r["cnt"])
                val_sum = float(r["value_sum"])
                val_sq_sum = float(r["value_sq_sum"])
                mean_v = val_sum / cnt
                var_v = max(0.0, (val_sq_sum / cnt) - (mean_v * mean_v))
                std_v = math.sqrt(var_v) if cnt > 1 else 0.0
                params.append((
                    r["machine_id"],
                    r["part_id"],
                    r["bucket_ts"],
                    r["channel"],
                    mean_v,
                    std_v,
                    float(r["min_val"]),
                    float(r["max_val"]),
                    cnt,
                    val_sum,
                    val_sq_sum,
                ))
            conn.executemany(
                """
                INSERT INTO telemetry_1s (
                    machine_id, part_id, bucket_ts, channel,
                    mean, std, min, max, sample_count, value_sum, value_sq_sum
                )
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(machine_id, part_id, bucket_ts, channel) DO UPDATE SET
                    mean = CASE
                        WHEN telemetry_1s.sample_count IS NULL THEN telemetry_1s.mean
                        ELSE (telemetry_1s.value_sum + excluded.value_sum)
                             / (telemetry_1s.sample_count + excluded.sample_count)
                    END,
                    std = CASE
                        WHEN telemetry_1s.sample_count IS NULL THEN telemetry_1s.std
                        ELSE SQRT(MAX(0.0,
                            ((telemetry_1s.value_sq_sum + excluded.value_sq_sum)
                             / (telemetry_1s.sample_count + excluded.sample_count))
                            - (((telemetry_1s.value_sum + excluded.value_sum)
                                / (telemetry_1s.sample_count + excluded.sample_count))
                               * ((telemetry_1s.value_sum + excluded.value_sum)
                                  / (telemetry_1s.sample_count + excluded.sample_count)))
                        ))
                    END,
                    min = CASE
                        WHEN telemetry_1s.sample_count IS NULL THEN telemetry_1s.min
                        ELSE MIN(telemetry_1s.min, excluded.min)
                    END,
                    max = CASE
                        WHEN telemetry_1s.sample_count IS NULL THEN telemetry_1s.max
                        ELSE MAX(telemetry_1s.max, excluded.max)
                    END,
                    sample_count = CASE
                        WHEN telemetry_1s.sample_count IS NULL THEN NULL
                        ELSE telemetry_1s.sample_count + excluded.sample_count
                    END,
                    value_sum = CASE
                        WHEN telemetry_1s.sample_count IS NULL THEN NULL
                        ELSE telemetry_1s.value_sum + excluded.value_sum
                    END,
                    value_sq_sum = CASE
                        WHEN telemetry_1s.sample_count IS NULL THEN NULL
                        ELSE telemetry_1s.value_sq_sum + excluded.value_sq_sum
                    END
                """,
                params,
            )
            total_upserted += len(params)

        _set_watermark(batch_end_id, commit=False)
        conn.commit()
        last_id = batch_end_id

    if total_upserted:
        log.debug("Downsampled %d 1s buckets (watermark=%d)", total_upserted, last_id)
    return total_upserted


def _prune_raw(max_batches: int = 20, check_stop: bool = False) -> int:
    """Delete expired raw rows older than RETENTION_RAW_HOURS in bounded chunks."""
    cutoff = time.time() - settings.retention_raw_hours * 3600
    total_deleted = 0
    for _ in range(max_batches):
        if check_stop and _stop.is_set():
            break
        cur = execute(
            "DELETE FROM telemetry WHERE id IN (SELECT id FROM telemetry WHERE inserted_at < ? LIMIT ?)",
            (cutoff, PRUNE_BATCH_ROWS),
            commit=True,
        )
        deleted = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        total_deleted += deleted
        if deleted < PRUNE_BATCH_ROWS:
            break
    if total_deleted:
        log.info("Pruned %d raw telemetry rows (older than %dh)", total_deleted, settings.retention_raw_hours)
    return total_deleted


def _prune_table(table: str, ts_column: str, cutoff: float, max_batches: int, check_stop: bool) -> int:
    total = 0
    for _ in range(max_batches):
        if check_stop and _stop.is_set():
            break
        cur = execute(
            f"DELETE FROM {table} WHERE id IN (SELECT id FROM {table} WHERE {ts_column} < ? LIMIT ?)",
            (cutoff, PRUNE_BATCH_ROWS),
            commit=True,
        )
        deleted = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        total += deleted
        if deleted < PRUNE_BATCH_ROWS:
            break
    return total


def _prune_summaries(max_batches: int = 20, check_stop: bool = False) -> dict[str, int]:
    """Expire 1-second summaries and risk-history samples (both grew without bound before)."""
    now = time.time()
    pruned = {
        "telemetry_1s": _prune_table("telemetry_1s", "bucket_ts", now - settings.retention_1s_days * 86400, max_batches, check_stop),
        "risk_history": _prune_table("risk_history", "ts", now - settings.risk_history_days * 86400, max_batches, check_stop),
    }
    if any(pruned.values()):
        log.info("Pruned expired summaries: %s", pruned)
    return pruned


def start() -> None:
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_run, daemon=True, name="retention")
    _thread.start()
    log.info("RetentionService started (interval=%ds)", DOWNSAMPLE_INTERVAL_S)


def stop(timeout_s: float = 5.0) -> None:
    _stop.set()
    if _thread is not None and _thread.is_alive():
        _thread.join(timeout=timeout_s)
