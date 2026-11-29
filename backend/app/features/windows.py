"""
app/features/windows.py — Time-based rolling window buffer per (machine_id, part_id).

Uses sensor timestamps (ts, float seconds) rather than fixed sample counts,
so irregular sampling rates and timestamp jitter are handled naturally.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class TimedSample:
    """Single timestamped sensor reading for a part."""

    ts: float
    channels: dict[str, float]


class TimeRollingBuffer:
    """
    Maintains a time-bounded sliding window of TimedSample objects.

    Samples older than (latest_ts - window_seconds) are evicted on push.
    """

    def __init__(self, window_seconds: float = 5.0, min_samples: int = 3) -> None:
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.window_seconds = window_seconds
        self.min_samples = min_samples
        self._buf: deque[TimedSample] = deque()
        self._last_ts: float | None = None

    def push(self, ts: float, channels: dict[str, float]) -> float | None:
        """
        Append a new reading and evict samples outside [ts - window_seconds, ts].

        Returns Δt in seconds since the previous sample (or None for the first sample).
        """
        dt = (ts - self._last_ts) if self._last_ts is not None else None
        if self._last_ts is None or ts >= self._last_ts:
            self._last_ts = ts
            self._buf.append(TimedSample(ts=ts, channels=channels))
        else:
            # Small soft-OOO packet: insert in sorted position
            inserted = False
            items = list(self._buf)
            for idx in range(len(items) - 1, -1, -1):
                if items[idx].ts <= ts:
                    items.insert(idx + 1, TimedSample(ts=ts, channels=channels))
                    inserted = True
                    break
            if not inserted:
                items.insert(0, TimedSample(ts=ts, channels=channels))
            self._buf = deque(items)

        cutoff = self._last_ts - self.window_seconds
        while self._buf and self._buf[0].ts < cutoff:
            self._buf.popleft()

        return dt

    @property
    def ready(self) -> bool:
        """True when enough samples exist in the window to extract features."""
        return len(self._buf) >= self.min_samples

    @property
    def samples(self) -> list[TimedSample]:
        """Snapshot of samples currently inside the time window."""
        return list(self._buf)

    def __len__(self) -> int:
        return len(self._buf)
