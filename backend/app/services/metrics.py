"""Process counters exposed at /metrics (reset on restart, as Prometheus expects)."""
from __future__ import annotations

import threading

_lock = threading.Lock()
_ingest = {"accepted": 0, "duplicate": 0, "out_of_order": 0}
_latency_sum = 0.0


def count_ingest(result: str, seconds: float | None = None) -> None:
    global _latency_sum
    with _lock:
        _ingest[result] += 1
        if seconds is not None:
            _latency_sum += seconds


def snapshot() -> tuple[dict[str, int], float]:
    with _lock:
        return dict(_ingest), _latency_sum
