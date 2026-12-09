"""
app/ingest/validation.py — Stateful per-machine validation layer.

Responsibilities (all independent of which connector sent the packet):
1. Duplicate timestamp detection (exact same ts for same machine → reject)
2. Out-of-order detection (ts < last ts by more than OOO_TOLERANCE_S → reject;
   small reordering within tolerance → accept + flag)
3. Flat-line / sensor-stuck detection (zero or near-zero variance over a
   sliding window → sensor_fault flag, NOT a machine fault)

Design:  one ValidationState per machine, held in-memory, initialised lazily.
The state is intentionally NOT persisted across restarts (a few seconds of
state loss on restart is acceptable; it only delays flat-line detection).
"""
from __future__ import annotations
import collections
import logging
import threading
from dataclasses import dataclass, field

log = logging.getLogger("forge.validation")

# Timestamps within this many seconds of the last one are accepted but flagged
OOO_TOLERANCE_S: float = 2.0
# Timestamps older than this relative to the last seen are hard-rejected
OOO_HARD_REJECT_S: float = 30.0
# Window of recent values to compute variance for flat-line detection
FLATLINE_WINDOW: int = 50
# If std of a channel's recent values is below this, flag sensor_fault
FLATLINE_STD_THRESHOLD: float = 1e-6


@dataclass
class ChannelWindow:
    values: collections.deque = field(default_factory=lambda: collections.deque(maxlen=FLATLINE_WINDOW))

    def push(self, v: float) -> None:
        self.values.append(v)

    def is_flatlined(self) -> bool:
        if len(self.values) < FLATLINE_WINDOW:
            return False
        total = sum(self.values)
        mean = total / len(self.values)
        variance = sum((x - mean) ** 2 for x in self.values) / len(self.values)
        return variance < FLATLINE_STD_THRESHOLD ** 2


# How many recent timestamps per machine are remembered for duplicate detection
SEEN_TS_LIMIT: int = 10_000


@dataclass
class ValidationState:
    last_ts: float = -1.0
    seen_ts: set = field(default_factory=set)        # For exact duplicate detection
    seen_order: collections.deque = field(default_factory=collections.deque)  # insertion order of seen_ts
    channel_windows: dict[str, ChannelWindow] = field(default_factory=dict)
    # Ingest runs in FastAPI's threadpool and the simulator threads, so two packets for
    # the same machine can be validated concurrently.
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def _window(self, ch: str) -> ChannelWindow:
        if ch not in self.channel_windows:
            self.channel_windows[ch] = ChannelWindow()
        return self.channel_windows[ch]

    def check(
        self,
        ts: float,
        channels: dict[str, float],
    ) -> tuple[bool, bool, bool, list[str]]:
        """
        Returns (is_duplicate, is_hard_rejected, is_out_of_order, flatlined_channels).
        Caller should:
          - is_duplicate → reject
          - is_hard_rejected → reject
          - is_out_of_order (but not rejected) → accept + flag
        Updates internal state only when the packet is accepted.
        """
        with self.lock:
            return self._check_locked(ts, channels)

    def _check_locked(
        self,
        ts: float,
        channels: dict[str, float],
    ) -> tuple[bool, bool, bool, list[str]]:
        # 1. Exact duplicate
        if ts in self.seen_ts:
            return True, False, False, []

        # 2. Hard out-of-order (too old)
        if self.last_ts >= 0 and ts < self.last_ts - OOO_HARD_REJECT_S:
            log.warning("Hard OOO: ts=%.3f vs last=%.3f (diff=%.1fs)", ts, self.last_ts, self.last_ts - ts)
            return False, True, False, []

        # 3. Soft out-of-order (small lag — accept + flag)
        is_ooo = self.last_ts >= 0 and ts < self.last_ts

        # Update state
        self.last_ts = max(self.last_ts, ts)
        self.seen_ts.add(ts)
        self.seen_order.append(ts)
        # Keep only the most recent timestamps to avoid unbounded growth
        while len(self.seen_order) > SEEN_TS_LIMIT:
            self.seen_ts.discard(self.seen_order.popleft())

        # 4. Flat-line detection
        flatlined: list[str] = []
        for ch, val in channels.items():
            w = self._window(ch)
            w.push(val)
            if w.is_flatlined():
                flatlined.append(ch)

        return False, False, is_ooo, flatlined


# Global registry: machine_id → ValidationState
_states: dict[str, ValidationState] = {}
_states_lock = threading.Lock()


def forget(machine_id: str) -> None:
    """Drop duplicate/out-of-order/flat-line state, e.g. after a machine is deleted or re-learned."""
    with _states_lock:
        _states.pop(machine_id, None)


def get_state(machine_id: str) -> ValidationState:
    state = _states.get(machine_id)
    if state is None:
        with _states_lock:
            state = _states.setdefault(machine_id, ValidationState())
    return state


def validate_packet(
    machine_id: str,
    ts: float,
    channels: dict[str, float],
) -> tuple[bool, bool, bool, list[str]]:
    """
    Thin wrapper over ValidationState.check() for use by the ingest router.
    Returns (is_duplicate, is_hard_rejected, is_out_of_order, flatlined_channels).
    """
    return get_state(machine_id).check(ts, channels)
