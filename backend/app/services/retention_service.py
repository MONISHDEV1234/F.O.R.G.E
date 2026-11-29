"""
app/services/retention_service.py — Background downsampling job.

Raw telemetry at 10 Hz is downsampled to 1-second buckets stored in
telemetry_1s. Rows older than RETENTION_RAW_HOURS in the raw table
are deleted after they have been summarised.

This runs in a daemon thread started at app startup.
"""
from __future__ import annotations
import logging
import threading
import time
from app.core.config import settings
from app.core.db import execute, fetchall, get_conn

log = logging.getLogger("forge.retention")
_thread: threading.Thread | None = None
_stop = threading.Event()

DOWNSAMPLE_INTERVAL_S = 60.0   # run every 60 s


def _run() -> None:
    while not _stop.is_set():
        try:
            _downsample_pass()
            _prune_raw()
        except Exception as e:
            log.warning("Retention pass error: %s", e)
        _stop.wait(timeout=DOWNSAMPLE_INTERVAL_S)


def _downsample_pass() -> None:
    """
    For each (machine_id, part_id, floor(ts), channel) bucket in raw telemetry
    that has NOT already been summarised, compute mean/std/min/max and upsert.
    Only processes rows > 2 seconds old to avoid racing the ingest writer.
    """
    cutoff = time.time() - 2.0
    # Find unsummarised 1-second buckets
    rows = fetchall("""
        SELECT machine_id, part_id, CAST(ts AS INTEGER) AS bucket_ts, channel,
               AVG(value) AS mean, SUM((value - avg_val)*(value - avg_val)) AS _sq,
               MIN(value) AS min_val, MAX(value) AS max_val, COUNT(*) AS cnt
        FROM (
          SELECT t.*,
                 AVG(value) OVER (PARTITION BY machine_id, part_id, CAST(ts AS INTEGER), channel) AS avg_val
          FROM telemetry t
          WHERE t.inserted_at < ?
        )
        GROUP BY machine_id, part_id, bucket_ts, channel
    """, (cutoff,))

    if not rows:
        return

    conn = get_conn()
    upserted = 0
    for r in rows:
        std = (r["_sq"] / r["cnt"]) ** 0.5 if r["cnt"] > 1 else 0.0
        conn.execute("""
            INSERT INTO telemetry_1s (machine_id, part_id, bucket_ts, channel, mean, std, min, max)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(machine_id, part_id, bucket_ts, channel) DO NOTHING
        """, (r["machine_id"], r["part_id"], r["bucket_ts"], r["channel"],
              r["mean"], std, r["min_val"], r["max_val"]))
        upserted += 1
    conn.commit()
    if upserted:
        log.debug("Downsampled %d 1s buckets", upserted)


def _prune_raw() -> None:
    """Delete raw rows older than RETENTION_RAW_HOURS."""
    cutoff = time.time() - settings.retention_raw_hours * 3600
    cur = execute("DELETE FROM telemetry WHERE inserted_at < ?", (cutoff,), commit=True)
    if cur.rowcount:
        log.info("Pruned %d raw telemetry rows (older than %dh)", cur.rowcount, settings.retention_raw_hours)


def start() -> None:
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_run, daemon=True, name="retention")
    _thread.start()
    log.info("RetentionService started (interval=%ds)", DOWNSAMPLE_INTERVAL_S)


def stop() -> None:
    _stop.set()
