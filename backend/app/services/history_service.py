"""
app/services/history_service.py — Persisted per-part risk history for trend charts.

The scoring hot path calls record(), which only appends to an in-memory buffer
(throttled to one sample per part every RISK_HISTORY_INTERVAL_S of sensor time).
A background thread flushes the buffer to SQLite in one batch every couple of
seconds, so ingest never waits on an extra commit.
"""

from __future__ import annotations

import logging
import threading
from collections import deque

from app.core.config import settings
from app.core.db import get_conn

log = logging.getLogger("forge.history")

FLUSH_INTERVAL_S = 2.0
MAX_BUFFER = 50_000  # hard cap so a stalled DB cannot grow memory without bound

_lock = threading.Lock()
_buffer: deque[tuple[str, str, float, float, str]] = deque(maxlen=MAX_BUFFER)
_last_recorded: dict[tuple[str, str], float] = {}
_thread: threading.Thread | None = None
_stop = threading.Event()


def record(machine_id: str, part_id: str, ts: float, risk: float, namur: str) -> None:
    """Queue one risk sample (cheap; safe to call from the scoring path)."""
    key = (machine_id, part_id)
    interval = settings.risk_history_interval_s
    with _lock:
        last = _last_recorded.get(key)
        # Also accept a sample if the clock jumped backwards (e.g. a replay restarted).
        if last is not None and 0.0 <= ts - last < interval:
            return
        _last_recorded[key] = ts
        _buffer.append((machine_id, part_id, float(ts), round(float(risk), 2), namur))


def forget_machine(machine_id: str) -> None:
    with _lock:
        for key in [k for k in _last_recorded if k[0] == machine_id]:
            del _last_recorded[key]


def flush() -> int:
    """Write buffered samples to SQLite. Returns the number of rows written."""
    with _lock:
        if not _buffer:
            return 0
        rows = list(_buffer)
        _buffer.clear()
    conn = get_conn()
    conn.executemany(
        "INSERT INTO risk_history (machine_id, part_id, ts, risk, namur) VALUES (?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    return len(rows)


def _run() -> None:
    while not _stop.wait(timeout=FLUSH_INTERVAL_S):
        try:
            flush()
        except Exception as exc:  # keep the thread alive; the next cycle retries
            log.warning("Risk history flush failed: %s", exc)
    try:
        flush()
    except Exception:
        pass


def start() -> None:
    global _thread
    _stop.clear()
    _thread = threading.Thread(target=_run, daemon=True, name="risk-history")
    _thread.start()


def stop(timeout_s: float = 5.0) -> None:
    _stop.set()
    if _thread is not None and _thread.is_alive():
        _thread.join(timeout=timeout_s)
