"""
app/ml/baseline.py — Per-machine, per-part baseline learning and live anomaly scoring.

Lifecycle per machine:
  1. collecting: buffers time-based rolling feature windows per part until
     warmup samples reach BASELINE_WARMUP_SAMPLES (and min_windows >= 5).
  2. active: fits each part's PartIsolationForest on healthy windows only,
     then scores incoming packets with EMA smoothing (alpha = 0.25),
     Z-score attribution, and NAMUR NE 107 mapping.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from app.core.config import settings
from app.features.extractors import extract_part_features, feature_names_for_sensors
from app.features.windows import TimeRollingBuffer
from app.ml.attribution import AttributionResult, compute_attribution
from app.ml import model_store
from app.ml.isolation_forest import PartIsolationForest
from app.ml.namur import NamurStatus, NAMUR_DEFINITIONS, map_namur, worst_namur
from app.ml.registry import PartSpec, load_machine_spec
from app.explain.chain import generate_explanation
from app.services import alert_service, history_service

log = logging.getLogger("forge.ml.baseline")

EMA_ALPHA = 0.25  # default; the live value comes from RISK_EMA_ALPHA via _ema_alpha()


# Human names for the per-window statistics in app/features/extractors.py
_STAT_LABELS = {
    "mean": "level",
    "std": "variability",
    "min": "minimum",
    "max": "maximum",
    "rms": "RMS level",
    "roc": "rate of change",
    "crest": "crest factor",
}


def _ema_alpha() -> float:
    return float(settings.risk_ema_alpha)
ALERT_COOLDOWN_S = 60.0
MIN_TRAIN_WINDOWS = 150


def _auto_learn_enabled() -> bool:
    return os.getenv("FORGE_AUTO_LEARN_OPERATING_POINTS", "0").strip() == "1"


MAX_PENDING_WINDOWS = 6000


@dataclass
class OperatingRegime:
    """A baseline learned at one region of operating points (e.g. speed and load)."""

    detector: PartIsolationForest
    train_windows: list[np.ndarray]
    op_lo: dict[str, float]  # empty = no envelope (matches every operating point)
    op_hi: dict[str, float]

    def contains(self, op: dict[str, float], tol: dict[str, float]) -> bool:
        for ch, x in op.items():
            if ch not in self.op_lo:
                continue
            if not (self.op_lo[ch] - tol[ch] <= x <= self.op_hi[ch] + tol[ch]):
                return False
        return True

    def envelope(self) -> dict[str, list[float]]:
        return {ch: [round(self.op_lo[ch], 2), round(self.op_hi[ch], 2)] for ch in self.op_lo}


def _envelope(op_means: list[dict[str, float]]) -> tuple[dict[str, float], dict[str, float]]:
    lo: dict[str, float] = {}
    hi: dict[str, float] = {}
    for op in op_means:
        for ch, x in op.items():
            lo[ch] = min(lo.get(ch, x), x)
            hi[ch] = max(hi.get(ch, x), x)
    return lo, hi


@dataclass
class PartRuntime:
    """In-memory ML state for a single machine part."""

    spec: PartSpec
    buffer: TimeRollingBuffer = field(default_factory=lambda: TimeRollingBuffer(window_seconds=2.0, min_samples=3))
    detector: PartIsolationForest = field(default_factory=PartIsolationForest)
    train_windows: list[np.ndarray] = field(default_factory=list)
    feature_names: list[str] = field(default_factory=list)
    latest_sensors: dict[str, float] = field(default_factory=dict)
    risk_raw: float = 0.0
    risk_ema: float = 0.0
    namur: NamurStatus = field(default_factory=lambda: NAMUR_DEFINITIONS["C"])
    attribution: AttributionResult | None = None
    last_ts: float = 0.0
    last_dt: float | None = None
    last_alert_ts: float = 0.0
    hust_override: bool = False
    replay_override_kind: str | None = None  # "real_replay" | "published_synthetic" | None
    active_fault_mode: str | None = None
    replay_meta: dict | None = None
    fault_type_hint: dict | None = None
    explanation_cache_key: str = ""
    explanation_cache: dict | None = None
    # Set after a saved baseline is loaded: do not score until the rolling window has refilled.
    refilling: bool = False
    refill_start_ts: float | None = None
    # (detector, train_windows, feature_names) learned from live data, parked while a replay runs.
    live_snapshot: tuple | None = None
    # Operating-point baselines. rt.detector / rt.train_windows always point at the regime in use.
    regimes: list[OperatingRegime] = field(default_factory=list)
    train_op: list[dict[str, float]] = field(default_factory=list)  # operating point of each warmup window
    operating_state: str | None = None  # None (not tracked) | "learned" | "unlearned" | "transition"
    pending_windows: list[np.ndarray] = field(default_factory=list)  # windows at an unlearned operating point
    pending_op: list[dict[str, float]] = field(default_factory=list)


class MachineBaselineEngine:
    """Thread-safe manager for all machines' per-part ML pipelines."""

    def __init__(self) -> None:
        self._registry_lock = threading.Lock()
        self._machine_locks: dict[str, threading.RLock] = {}
        self._machines: dict[str, dict[str, PartRuntime]] = {}
        # machine_id -> (cache key, coverage dict); coverage only changes when a part is (re)fitted
        self._coverage_cache: dict[str, tuple[tuple, dict]] = {}
        # machine_id -> rolling window of operating-point channels, and its latest (mean, span)
        self._op_buffers: dict[str, TimeRollingBuffer] = {}
        self._op_state: dict[str, tuple[dict[str, float], dict[str, float]] | None] = {}
        self._op_tol: dict[str, dict[str, float]] = {}

    def _lock_for(self, machine_id: str) -> threading.RLock:
        with self._registry_lock:
            lk = self._machine_locks.get(machine_id)
            if lk is None:
                lk = threading.RLock()
                self._machine_locks[machine_id] = lk
            return lk

    def _ensure_machine(self, machine_id: str, machine_type: str = "cnc_mill") -> dict[str, PartRuntime]:
        parts = self._machines.get(machine_id)
        if parts is not None:
            return parts
        spec = load_machine_spec(machine_type)
        parts = {}
        for p in spec.parts:
            rt = PartRuntime(spec=p)
            if p.data_source == "hust_bearing" and len(p.sensors) == 19:
                rt.feature_names = list(p.sensors)
            else:
                rt.feature_names = feature_names_for_sensors(p.sensors)
            parts[p.id] = rt
        with self._registry_lock:
            return self._machines.setdefault(machine_id, parts)

    def process_packet(
        self,
        machine_id: str,
        ts: float,
        channels: dict[str, float],
        baseline_state: str,
        machine_type: str = "cnc_mill",
    ) -> None:
        """
        Update per-part buffers/vectors, then collect or score.

        Deliberately does not build a machine summary: this runs once per ingested
        packet, and building the summary (explanations, coverage percentiles) used
        to take ~40% of ingest time only to be discarded. Readers call
        get_machine_summary() instead.

        For parts with data_source == 'hust_bearing' and 19 precomputed HUST
        features, uses the exact 19-feature vector directly (matching the
        benchmarked model; no 7-stat rolling expansion).
        """
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, machine_type)
            op = self._update_operating_point(machine_id, machine_type, ts, channels)
            tol = self._op_tol.get(machine_id, {})
            for part_id, rt in parts.items():
                if rt.hust_override or rt.replay_override_kind is not None:
                    continue

                part_channels = {s: channels[s] for s in rt.spec.sensors if s in channels}
                if not part_channels:
                    continue

                rt.latest_sensors.update(part_channels)
                use_direct_19 = (
                    rt.spec.data_source == "hust_bearing"
                    and len(rt.spec.sensors) == 19
                    and len(part_channels) == 19
                )

                if use_direct_19:
                    dt = (ts - rt.last_ts) if rt.last_ts > 0.0 else None
                    rt.last_ts = ts
                    rt.last_dt = dt
                    feat_vec = np.array([part_channels[s] for s in rt.spec.sensors], dtype=np.float32)
                    feat_names = list(rt.spec.sensors)
                else:
                    dt = rt.buffer.push(ts, part_channels)
                    rt.last_ts = ts
                    rt.last_dt = dt
                    if not rt.buffer.ready:
                        continue
                    if rt.refilling:
                        # A window holding only a few samples has very different std/crest/slope
                        # from the full windows the model learned, and would score as anomalous.
                        if rt.refill_start_ts is None:
                            rt.refill_start_ts = ts
                        if ts - rt.refill_start_ts < rt.buffer.window_seconds:
                            continue
                        rt.refilling = False
                    feat_vec, feat_names = extract_part_features(rt.buffer.samples, rt.spec.sensors)

                rt.feature_names = feat_names

                min_windows = min(MIN_TRAIN_WINDOWS, max(5, settings.baseline_warmup_samples - 5))
                if baseline_state == "collecting" or not rt.detector.fitted:
                    rt.train_windows.append(feat_vec)
                    if op is not None:
                        rt.train_op.append(dict(op[0]))
                    rt.namur = NAMUR_DEFINITIONS["C"]
                    if baseline_state != "collecting" and len(rt.train_windows) >= min_windows:
                        self._fit_initial_regime(machine_id, machine_type, part_id, rt)
                elif rt.detector.fitted:
                    if op is not None and rt.regimes and not self._select_regime(rt, op, tol, feat_vec, machine_id, machine_type, part_id):
                        continue
                    score = rt.detector.score(feat_vec)
                    rt.risk_raw = score.risk_raw
                    if rt.risk_ema == 0.0:
                        rt.risk_ema = score.risk_raw
                    else:
                        alpha = _ema_alpha()
                        rt.risk_ema = round(alpha * score.risk_raw + (1.0 - alpha) * rt.risk_ema, 2)
                    rt.namur = map_namur(rt.risk_ema, baseline_state="active")
                    history_service.record(machine_id, part_id, ts, rt.risk_ema, rt.namur.code)
                    rt.attribution = compute_attribution(
                        feat_vec,
                        rt.feature_names,
                        rt.detector.scaler.mean_,
                        rt.detector.scaler.scale_,
                    )
                    if rt.namur.code in ("O", "F") and (ts - rt.last_alert_ts) >= ALERT_COOLDOWN_S:
                        rt.last_alert_ts = ts
                        self._persist_alert(machine_id, part_id, ts, rt)

    def fit_machine_baselines(self, machine_id: str, machine_type: str = "cnc_mill") -> bool:
        """
        Fit eligible parts on healthy windows.
        Returns True only when every active part (that has received data) has a fitted detector.
        """
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, machine_type)
            min_windows = min(MIN_TRAIN_WINDOWS, max(5, settings.baseline_warmup_samples - 5))

            for part_id, rt in parts.items():
                if rt.detector.fitted:
                    continue

                if rt.hust_override or rt.replay_override_kind is not None:
                    continue

                if len(rt.train_windows) >= min_windows:
                    self._fit_initial_regime(machine_id, machine_type, part_id, rt)
                    log.info(
                        "Fitted IsolationForest for %s/%s on %d healthy windows",
                        machine_id, part_id, len(rt.train_windows),
                    )
                else:
                    log.warning(
                        "Part %s/%s has only %d windows (<%d); waiting for more healthy data",
                        machine_id, part_id, len(rt.train_windows), min_windows,
                    )

            active_parts = [
                rt for rt in parts.values()
                if rt.last_ts > 0.0 or rt.train_windows or rt.hust_override or rt.replay_override_kind is not None
            ]
            return bool(active_parts) and all(rt.detector.fitted for rt in active_parts)

    def reset_machine(self, machine_id: str, machine_type: str = "cnc_mill") -> None:
        """Clear models and buffers so the machine re-learns baseline from scratch."""
        with self._lock_for(machine_id):
            with self._registry_lock:
                self._machines.pop(machine_id, None)
            self._op_buffers.pop(machine_id, None)
            self._op_state.pop(machine_id, None)
            self._ensure_machine(machine_id, machine_type)

    # ── Operating points ──────────────────────────────────────────────────────

    def _update_operating_point(
        self, machine_id: str, machine_type: str, ts: float, channels: dict[str, float]
    ) -> tuple[dict[str, float], dict[str, float]] | None:
        """Push this packet's operating channels; return (mean, span) over the window, or None."""
        tol = self._op_tol.get(machine_id)
        if tol is None:
            try:
                tol = dict(load_machine_spec(machine_type).operating_channels)
            except FileNotFoundError:
                tol = {}
            self._op_tol[machine_id] = tol
        present = {ch: channels[ch] for ch in tol if ch in channels}
        if not present:
            self._op_state[machine_id] = None
            return None
        buf = self._op_buffers.get(machine_id)
        if buf is None:
            buf = self._op_buffers[machine_id] = TimeRollingBuffer(window_seconds=2.0, min_samples=1)
        buf.push(ts, present)
        mean: dict[str, float] = {}
        span: dict[str, float] = {}
        for ch in present:
            vals = [smp.channels[ch] for smp in buf.samples if ch in smp.channels]
            mean[ch] = float(np.mean(vals))
            span[ch] = float(max(vals) - min(vals))
        self._op_state[machine_id] = (mean, span)
        return mean, span

    def _fit_initial_regime(self, machine_id: str, machine_type: str, part_id: str, rt: PartRuntime) -> None:
        X_h = np.stack(rt.train_windows, axis=0)
        rt.detector.fit(X_h, feature_names=rt.feature_names)
        lo, hi = _envelope(rt.train_op) if len(rt.train_op) == len(rt.train_windows) else ({}, {})
        rt.regimes = [OperatingRegime(rt.detector, rt.train_windows, lo, hi)]
        rt.train_op = []
        rt.operating_state = "learned" if lo else None
        self._save_part(machine_id, machine_type, part_id, rt)
        rt.risk_raw = 10.0
        rt.risk_ema = 10.0
        rt.namur = map_namur(10.0, baseline_state="active")

    def _select_regime(
        self,
        rt: PartRuntime,
        op: tuple[dict[str, float], dict[str, float]],
        tol: dict[str, float],
        feat_vec: np.ndarray,
        machine_id: str,
        machine_type: str,
        part_id: str,
    ) -> bool:
        """
        Point rt.detector at the baseline learned for the current operating point.
        Returns False when this window must not be scored (operating point changing, or not learned yet).
        """
        mean, span = op
        if any(span[ch] > tol[ch] for ch in span):
            # Mid-transition windows mix two operating points; their spread and slope would score
            # as anomalies against either baseline. Hold the last state until it settles.
            rt.operating_state = "transition"
            return False
        for regime in rt.regimes:
            if regime.contains(mean, tol):
                if regime.detector is not rt.detector:
                    rt.detector, rt.train_windows = regime.detector, regime.train_windows
                    rt.risk_raw = rt.risk_ema = 10.0  # do not carry another operating point's risk across
                rt.operating_state = "learned"
                rt.pending_windows, rt.pending_op = [], []
                return True

        # Not learned yet: report it instead of scoring against a baseline from elsewhere.
        if rt.operating_state != "unlearned":
            rt.pending_windows, rt.pending_op = [], []
        rt.operating_state = "unlearned"
        rt.namur = NAMUR_DEFINITIONS["C"]
        rt.risk_raw = rt.risk_ema = 0.0
        rt.attribution = None
        if rt.pending_op:
            first = rt.pending_op[0]
            if any(abs(mean[ch] - first.get(ch, mean[ch])) > tol[ch] for ch in mean):
                rt.pending_windows, rt.pending_op = [], []  # moved again: start collecting afresh
        if len(rt.pending_windows) < MAX_PENDING_WINDOWS:
            rt.pending_windows.append(feat_vec)
            rt.pending_op.append(dict(mean))
        if _auto_learn_enabled() and len(rt.pending_windows) >= self._windows_for_new_point():
            self._learn_pending(machine_id, machine_type, part_id, rt)
        return False

    @staticmethod
    def _min_windows() -> int:
        return min(MIN_TRAIN_WINDOWS, max(5, settings.baseline_warmup_samples - 5))

    @staticmethod
    def _windows_for_new_point() -> int:
        """
        A new operating point needs as much healthy data as the first baseline did: a baseline
        learned from less than the machine's normal slow variation (e.g. the simulator's 60 s
        drift) raises false alarms as soon as that variation shows up.
        """
        return max(5, settings.baseline_warmup_samples - 5)

    def _learn_pending(self, machine_id: str, machine_type: str, part_id: str, rt: PartRuntime) -> None:
        detector = PartIsolationForest()
        detector.fit(np.stack(rt.pending_windows, axis=0), feature_names=rt.feature_names)
        lo, hi = _envelope(rt.pending_op)
        regime = OperatingRegime(detector, list(rt.pending_windows), lo, hi)
        rt.regimes.append(regime)
        rt.detector, rt.train_windows = regime.detector, regime.train_windows
        rt.pending_windows, rt.pending_op = [], []
        rt.operating_state = "learned"
        rt.risk_raw = rt.risk_ema = 10.0
        rt.namur = map_namur(10.0, baseline_state="active")
        self._save_part(machine_id, machine_type, part_id, rt)
        log.info("Learned operating point %s for %s/%s (%d baselines)", regime.envelope(), machine_id, part_id, len(rt.regimes))

    def learn_operating_point(self, machine_id: str, machine_type: str = "cnc_mill") -> dict:
        """Learn the current operating point for every part waiting on it (call while the machine runs normally)."""
        need = self._windows_for_new_point()
        learned: list[str] = []
        waiting: dict[str, int] = {}
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, machine_type)
            for part_id, rt in parts.items():
                if rt.operating_state != "unlearned":
                    continue
                if len(rt.pending_windows) >= need:
                    self._learn_pending(machine_id, machine_type, part_id, rt)
                    learned.append(part_id)
                else:
                    waiting[part_id] = need - len(rt.pending_windows)
        return {"learned": learned, "waiting": waiting}

    @staticmethod
    def _save_part(machine_id: str, machine_type: str, part_id: str, rt: PartRuntime) -> None:
        # Only baselines learned from ingest are durable; replay-fitted demo parts are temporary.
        if rt.hust_override or rt.replay_override_kind is not None:
            return
        model_store.save_part(
            machine_id, machine_type, part_id, rt.detector, rt.feature_names, rt.train_windows,
            regimes=[(r.detector, r.train_windows, r.op_lo, r.op_hi) for r in rt.regimes],
        )

    def restore_machine(self, machine_id: str, machine_type: str = "cnc_mill") -> int:
        """Load saved part baselines after a restart. Returns how many parts were restored."""
        restored = 0
        with self._lock_for(machine_id):
            with self._registry_lock:
                self._machines.pop(machine_id, None)
            parts = self._ensure_machine(machine_id, machine_type)
            for part_id, rt in parts.items():
                payload = model_store.load_part(machine_id, machine_type, part_id, rt.feature_names)
                if payload is None:
                    continue
                rt.detector = payload["detector"]
                rt.train_windows = [row for row in payload["train_windows"]]
                rt.regimes = [
                    OperatingRegime(det, [row for row in windows], dict(lo), dict(hi))
                    for det, windows, lo, hi in payload.get("regimes") or []
                ] or [OperatingRegime(rt.detector, rt.train_windows, {}, {})]
                rt.detector, rt.train_windows = rt.regimes[0].detector, rt.regimes[0].train_windows
                rt.operating_state = "learned" if rt.regimes[0].op_lo else None
                rt.refilling = True
                rt.refill_start_ts = None
                rt.risk_raw = 10.0
                rt.risk_ema = 10.0
                rt.namur = map_namur(10.0, baseline_state="active")
                restored += 1
        return restored

    def drop_machine(self, machine_id: str) -> None:
        """Forget every in-memory model and buffer for a deleted machine."""
        with self._lock_for(machine_id):
            with self._registry_lock:
                self._machines.pop(machine_id, None)
            self._coverage_cache.pop(machine_id, None)
            self._op_buffers.pop(machine_id, None)
            self._op_state.pop(machine_id, None)
            self._op_tol.pop(machine_id, None)
        with self._registry_lock:
            self._machine_locks.pop(machine_id, None)

    def fit_hust_spindle(self, machine_id: str, X_healthy: np.ndarray, feature_names: list[str]) -> None:
        """Fit a machine's 'spindle' part directly on 19-feature HUST healthy windows."""
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, "cnc_mill")
            rt = parts.get("spindle")
            if rt is None:
                return
            self._park_live_model(rt)
            rt.hust_override = True
            rt.feature_names = list(feature_names)
            rt.train_windows = [row.astype(np.float32) for row in X_healthy]
            rt.detector = PartIsolationForest()
            rt.detector.fit(X_healthy, feature_names=feature_names)
            rt.risk_raw = 10.0
            rt.risk_ema = 10.0
            rt.namur = map_namur(10.0, baseline_state="active")

    def score_hust_spindle_window(
        self,
        machine_id: str,
        ts: float,
        row: np.ndarray,
        feature_names: list[str],
        replay_meta: dict,
        raw_window: np.ndarray | None = None,
    ) -> None:
        """Score one 19-feature HUST window on a machine's 'spindle' part."""
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, "cnc_mill")
            rt = parts.get("spindle")
            if rt is None or not rt.detector.fitted:
                return
            rt.hust_override = True
            rt.last_ts = ts
            rt.last_dt = 0.05
            rt.replay_meta = replay_meta
            rt.latest_sensors = {name: float(row[j]) for j, name in enumerate(feature_names)}
            score = rt.detector.score(row)
            rt.risk_raw = score.risk_raw
            alpha = _ema_alpha()
            rt.risk_ema = round(alpha * score.risk_raw + (1.0 - alpha) * rt.risk_ema, 2)
            rt.namur = map_namur(rt.risk_ema, baseline_state="active")
            history_service.record(machine_id, "spindle", ts, rt.risk_ema, rt.namur.code)
            rt.attribution = compute_attribution(
                row,
                feature_names,
                rt.detector.scaler.mean_,
                rt.detector.scaler.scale_,
            )
            # Experimental hint is computed only after the existing detector has raised O/F.
            # It does not affect risk, detector state, or the NAMUR mapping above.
            rt.fault_type_hint = None
            if raw_window is not None and rt.namur.code in ("O", "F"):
                try:
                    from app.ml.cnn_hint import predict_hint
                    rt.fault_type_hint = predict_hint(raw_window)
                except Exception:
                    rt.fault_type_hint = None
            if rt.namur.code in ("O", "F") and (ts - rt.last_alert_ts) >= ALERT_COOLDOWN_S:
                rt.last_alert_ts = ts
                self._persist_alert(machine_id, "spindle", ts, rt)

    def fit_part_replay(
        self,
        machine_id: str,
        part_id: str,
        X_healthy: np.ndarray,
        feature_names: list[str],
        kind: str = "real_replay",
    ) -> None:
        """Fit a machine's part directly on healthy replay windows (HUST, MaFaulDa, or AI4I)."""
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, "cnc_mill")
            rt = parts.get(part_id)
            if rt is None:
                return
            self._park_live_model(rt)
            rt.hust_override = part_id == "spindle" and kind == "real_replay"
            rt.replay_override_kind = kind
            rt.feature_names = list(feature_names)
            rt.train_windows = [row.astype(np.float32) for row in X_healthy]
            rt.detector = PartIsolationForest()
            rt.detector.fit(X_healthy, feature_names=feature_names)
            rt.risk_raw = 10.0
            rt.risk_ema = 10.0
            rt.namur = map_namur(10.0, baseline_state="active")

    def score_part_replay_window(
        self,
        machine_id: str,
        part_id: str,
        ts: float,
        row: np.ndarray,
        feature_names: list[str],
        replay_meta: dict,
        kind: str = "real_replay",
        raw_window: np.ndarray | None = None,
        fault_mode: str | None = None,
    ) -> None:
        """Score one replay window on a machine's part."""
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, "cnc_mill")
            rt = parts.get(part_id)
            if rt is None or not rt.detector.fitted:
                return
            rt.hust_override = part_id == "spindle" and kind == "real_replay"
            rt.replay_override_kind = kind
            rt.active_fault_mode = fault_mode
            rt.last_ts = ts
            rt.last_dt = 0.05
            rt.replay_meta = replay_meta
            rt.latest_sensors = {name: float(row[j]) for j, name in enumerate(feature_names)}
            score = rt.detector.score(row)
            rt.risk_raw = score.risk_raw
            alpha = _ema_alpha()
            rt.risk_ema = round(alpha * score.risk_raw + (1.0 - alpha) * rt.risk_ema, 2)
            rt.namur = map_namur(rt.risk_ema, baseline_state="active")
            history_service.record(machine_id, part_id, ts, rt.risk_ema, rt.namur.code)
            rt.attribution = compute_attribution(
                row,
                feature_names,
                rt.detector.scaler.mean_,
                rt.detector.scaler.scale_,
            )
            rt.fault_type_hint = None
            if part_id == "spindle" and raw_window is not None and rt.namur.code in ("O", "F"):
                try:
                    from app.ml.cnn_hint import predict_hint
                    rt.fault_type_hint = predict_hint(raw_window)
                except Exception:
                    rt.fault_type_hint = None
            if rt.namur.code in ("O", "F") and (ts - rt.last_alert_ts) >= ALERT_COOLDOWN_S:
                rt.last_alert_ts = ts
                self._persist_alert(machine_id, part_id, ts, rt)

    @staticmethod
    def _park_live_model(rt: PartRuntime) -> None:
        """Keep the live-data baseline aside before a replay replaces the part's model."""
        if rt.hust_override or rt.replay_override_kind is not None:
            return  # already replaying; the parked model is still the live one
        rt.live_snapshot = (rt.detector, rt.train_windows, rt.feature_names) if rt.detector.fitted else None

    def clear_part_replay(self, machine_id: str, part_id: str) -> None:
        """
        End a replay on a part and put its live baseline back. A part that is not
        replaying is left untouched: discarding its model would make it re-learn from
        whatever is arriving now, including an injected or real fault.
        """
        with self._lock_for(machine_id):
            parts = self._machines.get(machine_id, {})
            rt = parts.get(part_id)
            if rt is None or not (rt.hust_override or rt.replay_override_kind is not None):
                return
            rt.hust_override = False
            rt.replay_override_kind = None
            rt.active_fault_mode = None
            rt.replay_meta = None
            rt.latest_sensors = {}
            rt.buffer = TimeRollingBuffer(window_seconds=2.0, min_samples=3)
            rt.attribution = None
            rt.fault_type_hint = None
            if rt.live_snapshot is not None:
                rt.detector, rt.train_windows, rt.feature_names = rt.live_snapshot
                rt.live_snapshot = None
                rt.refilling = True
                rt.refill_start_ts = None
                rt.risk_raw = rt.risk_ema = 10.0
                rt.namur = map_namur(10.0, baseline_state="active")
            else:
                rt.feature_names = feature_names_for_sensors(rt.spec.sensors)
                rt.detector = PartIsolationForest()
                rt.train_windows = []
                rt.risk_raw = rt.risk_ema = 0.0
                rt.namur = NAMUR_DEFINITIONS["C"]

    def set_machine_fault_mode(self, machine_id: str, part_faults: dict[str, str | None]) -> None:
        """Annotate active fault_mode per part for recommendation lookup."""
        with self._lock_for(machine_id):
            parts = self._machines.get(machine_id, {})
            for pid, rt in parts.items():
                if pid in part_faults:
                    rt.active_fault_mode = part_faults[pid]

    def clear_hust_spindle(self, machine_id: str) -> None:
        """Release HUST override on 'spindle' so it returns to simulated telemetry."""
        self.clear_part_replay(machine_id, "spindle")

    def get_machine_summary(self, machine_id: str, baseline_state: str, machine_type: str | None = None) -> dict:
        with self._lock_for(machine_id):
            self._ensure_machine(machine_id, machine_type or "cnc_mill")
            return self._build_machine_summary_locked(machine_id, baseline_state)

    def get_part_detail(
        self, machine_id: str, part_id: str, baseline_state: str, machine_type: str | None = None
    ) -> dict | None:
        with self._lock_for(machine_id):
            parts = self._ensure_machine(machine_id, machine_type or "cnc_mill")
            rt = parts.get(part_id)
            if rt is None:
                return None
            return self._part_to_dict(rt, baseline_state, machine_id=machine_id)

    def _compute_baseline_coverage(self, parts: dict[str, PartRuntime], baseline_state: str) -> dict:
        """
        Estimate whether the learned baseline spans a narrow or broad operating range.
        Helps the UI warn when load/speed changes may trigger false NAMUR M alerts.
        """
        if baseline_state == "collecting":
            return {
                "status": "collecting",
                "train_windows": 0,
                "note": "Baseline collecting healthy windows",
            }
        fitted_parts = [rt for rt in parts.values() if rt.detector.fitted]
        if not fitted_parts:
            return {
                "status": "narrow",
                "train_windows": 0,
                "note": "No fitted part baselines yet",
            }
        min_win = min(len(rt.train_windows) for rt in fitted_parts)
        # Check relative spread across training windows on the first non-zero feature
        spreads = []
        for rt in fitted_parts:
            X = np.stack(rt.train_windows, axis=0)
            med = np.median(np.abs(X), axis=0)
            iqr = np.percentile(X, 95, axis=0) - np.percentile(X, 5, axis=0)
            rel = iqr / np.maximum(med, 1e-6)
            spreads.append(float(np.median(rel)))
        med_spread = float(np.median(spreads)) if spreads else 0.0

        if min_win < 60 or med_spread < 0.05:
            return {
                "status": "narrow",
                "train_windows": min_win,
                "note": "Baseline saw a narrow operating range; load shifts may raise NAMUR M",
            }
        if min_win < 250:
            return {
                "status": "partial",
                "train_windows": min_win,
                "note": "Partial operating-range coverage; verify across all loads",
            }
        return {
            "status": "broad",
            "train_windows": min_win,
            "note": "Baseline spans multiple operating windows/loads",
        }

    def _cached_baseline_coverage(self, machine_id: str, parts: dict[str, PartRuntime], baseline_state: str) -> dict:
        key = (
            baseline_state,
            tuple((pid, id(rt.detector), rt.detector.fitted, len(rt.train_windows)) for pid, rt in parts.items()),
        )
        cached = self._coverage_cache.get(machine_id)
        if cached is not None and cached[0] == key:
            return dict(cached[1])
        coverage = self._compute_baseline_coverage(parts, baseline_state)
        self._coverage_cache[machine_id] = (key, coverage)
        return dict(coverage)

    def _build_machine_summary_locked(self, machine_id: str, baseline_state: str) -> dict:
        parts = self._machines.get(machine_id, {})
        part_dicts = [self._part_to_dict(rt, baseline_state, machine_id=machine_id) for rt in parts.values()]
        overall_risk = max((p["risk_ema"] for p in part_dicts), default=0.0)
        overall_namur = worst_namur([rt.namur for rt in parts.values()])
        coverage = self._cached_baseline_coverage(machine_id, parts, baseline_state)
        data_source = part_dicts[0]["data_source"] if part_dicts else "simulated"
        op_state = self._op_state.get(machine_id)
        return {
            "operating_point": {k: round(v, 2) for k, v in op_state[0].items()} if op_state else None,
            "operating_unlearned_parts": [p["part_id"] for p in part_dicts if p.get("operating_state") == "unlearned"],
            "auto_learn_operating_points": _auto_learn_enabled(),
            "machine_id": machine_id,
            "overall_risk": round(overall_risk, 2),
            "namur_code": overall_namur.code,
            "namur_label": overall_namur.label,
            "baseline_coverage": coverage,
            "data_source": data_source,
            "parts": part_dicts,
        }

    def _feature_group(self, sensor_name: str) -> str:
        if sensor_name.startswith("env_"):
            return "envelope"
        if sensor_name.startswith("fft_band_"):
            return "fft_band"
        return "time_domain"

    def _template_explanation(self, rt: PartRuntime, baseline_state: str) -> str:
        """
        Deterministic template explanation from attribution + NAMUR state.
        Never claims a confirmed fault type; for fft_band_4 deviations, uses the
        prescribed housing-inspection wording.
        """
        if getattr(rt, "operating_state", None) == "unlearned" and not rt.hust_override and rt.replay_override_kind is None:
            return (
                f"Operating point not learned yet; not scored. {len(rt.pending_windows)} windows collected here. "
                "Once the machine has run normally here for the warmup period, use 'Learn this operating point'."
            )
        if not rt.detector.fitted or (baseline_state == "collecting" and not rt.hust_override and rt.replay_override_kind is None):
            return f"Collecting healthy baseline windows ({len(rt.train_windows)} windows collected)."
        if rt.namur.code == "N":
            return f"Operating within learned healthy baseline (risk index {rt.risk_ema:.1f}/100)."
        if rt.attribution is None:
            return f"{rt.spec.label} {rt.namur.label} (risk index {rt.risk_ema:.1f}/100)."

        top_s = rt.attribution.top_sensor
        top_z = rt.attribution.top_z
        direction = rt.attribution.direction
        if top_s.startswith("fft_band_4"):
            return (
                f"High-frequency vibration deviating from baseline (z={top_z:+.2f}); "
                "inspect bearing housing."
            )
        if top_s.startswith("env_"):
            return (
                f"Envelope-spectrum energy deviating {direction} from baseline "
                f"({top_s}, z={top_z:+.2f}); inspect {rt.spec.label.lower()}."
            )
        # Name the statistic, not just the sensor: e.g. a temperature *rise* lowers its
        # crest factor, and "coolant_temp deviating low" read as the opposite of reality.
        stat = rt.attribution.top_feature.split("__", 1)[1] if "__" in rt.attribution.top_feature else ""
        what = f"{top_s} {_STAT_LABELS.get(stat, stat)}".strip() if stat and stat != "mean" else top_s
        return (
            f"{rt.spec.label}: {what} deviating {direction} from baseline "
            f"(z={top_z:+.2f}); inspect {rt.spec.label.lower()}."
        )

    def _infer_data_source(self, machine_id: str, rt: PartRuntime) -> str:
        if rt.replay_override_kind == "published_synthetic":
            return "published synthetic"
        if rt.hust_override or rt.replay_override_kind == "real_replay":
            return "replay"
        # A part fed directly with the 19 precomputed HUST features is a replay testbench.
        # The cnc_mill spindle only *can* be replayed; while the simulator feeds it, it is simulated.
        if rt.spec.data_source == "hust_bearing" and len(rt.spec.sensors) == 19:
            return "replay"
        mid = machine_id.lower()
        if "replay" in mid or "hust" in mid:
            return "replay"
        if "edge" in mid or "live" in mid or "esp32" in mid:
            return "live node"
        return "simulated"

    def _infer_data_source_label(self, machine_id: str, rt: PartRuntime) -> str:
        src = self._infer_data_source(machine_id, rt)
        if src == "replay":
            return "real replay"
        return src

    def _explanation_state(self, rt: PartRuntime, baseline_state: str, machine_id: str) -> dict:
        data_source = self._infer_data_source(machine_id, rt)
        top = []
        if rt.attribution:
            top = [{"group": self._feature_group(c.sensor), "feature": c.sensor,
                    "z_score": c.z_score, "direction": c.direction}
                   for c in rt.attribution.contributions]
        evidence = {
            "part": {"id": rt.spec.id, "label": rt.spec.label},
            "namur": {"state": rt.namur.code if rt.detector.fitted else "C",
                      "label": rt.namur.label if rt.detector.fitted else "Check Function"},
            "risk_index": f"{rt.risk_ema:.1f}/100",
            "top_feature_groups": top,
            "trend": {"status": "not_available", "note": "no computed trend supplied"},
            "data_source": data_source,
            "simulated": data_source == "simulated",
            "fault_type_hint": rt.fault_type_hint,
        }
        template = self._template_explanation(rt, baseline_state)

        # Healthy or still-collecting parts need no LLM call.
        if (
            not rt.detector.fitted
            or (baseline_state == "collecting" and not rt.hust_override and rt.replay_override_kind is None)
            or rt.namur.code in ("N", "C")
        ):
            rt.explanation_cache = {"text": template, "source": "template"}
            rt.explanation_cache_key = ""
            return dict(rt.explanation_cache)

        # Cache by diagnosis, not continuously changing risk/z-score values.
        diagnosis = {
            "part_id": rt.spec.id,
            "namur_state": rt.namur.code,
            "data_source": data_source,
            "features": [
                {
                    "group": item["group"],
                    "feature": item["feature"],
                    "direction": item["direction"],
                }
                for item in top
            ],
            "fault_type_hint": rt.fault_type_hint,
        }
        key = json.dumps(diagnosis, sort_keys=True, default=str)

        if key != rt.explanation_cache_key or rt.explanation_cache is None:
            rt.explanation_cache = {"text": template, "source": "template"}
            rt.explanation_cache_key = key
            if generate_explanation is not None and os.getenv("FORGE_EXPLAIN_LLM", "0").strip() == "1":
                _sem = getattr(self, "_explain_sem", None)
                if _sem is None:
                    _sem = threading.Semaphore(2)
                    self._explain_sem = _sem

                def _bg_explain(ev=evidence, tmpl=template, k=key, runtime=rt) -> None:
                    if not _sem.acquire(blocking=False):
                        return
                    try:
                        out = generate_explanation(ev, template_text=tmpl)
                        if runtime.explanation_cache_key == k and out.source != "template":
                            runtime.explanation_cache = {"text": out.text, "source": out.source}
                    except Exception:
                        pass
                    finally:
                        _sem.release()

                threading.Thread(target=_bg_explain, daemon=True, name="bg-explain").start()

        return dict(rt.explanation_cache)

    def _part_to_dict(self, rt: PartRuntime, baseline_state: str, machine_id: str = "") -> dict:
        missing = [s for s in rt.spec.sensors if s not in rt.latest_sensors]
        sensor_health = {
            "healthy": len(missing) == 0 and rt.last_ts > 0,
            "missing_channels": missing,
            "stale": rt.last_ts == 0,
        }
        top_groups: list[str] = []
        if rt.attribution:
            for c in rt.attribution.contributions:
                grp = self._feature_group(c.sensor)
                if grp not in top_groups:
                    top_groups.append(grp)

        is_part_active = rt.detector.fitted or baseline_state != "collecting"
        explanation = self._explanation_state(rt, baseline_state, machine_id)
        namur_code = rt.namur.code if is_part_active else "C"

        baseline_bands: list[dict] = []
        if rt.detector.fitted and rt.detector.scaler is not None:
            means = rt.detector.scaler.mean_
            scales = rt.detector.scaler.scale_
            name_to_idx = {fn: i for i, fn in enumerate(rt.feature_names)}
            for s_name, s_val in list(rt.latest_sensors.items())[:8]:
                idx = name_to_idx.get(f"{s_name}__mean")
                if idx is None:
                    idx = name_to_idx.get(f"{s_name}_mean")
                if idx is None:
                    idx = name_to_idx.get(s_name)
                if idx is not None and idx < len(means):
                    m_val = float(means[idx])
                    sd_val = float(scales[idx]) if float(scales[idx]) > 1e-9 else 1e-9
                    z_val = (float(s_val) - m_val) / sd_val
                    baseline_bands.append(
                        {
                            "sensor": s_name,
                            "value": round(float(s_val), 4),
                            "mean": round(m_val, 4),
                            "std": round(sd_val, 4),
                            "z_score": round(z_val, 2),
                        }
                    )

        if namur_code == "N":
            recommendation = "No action needed — operating within learned healthy baseline."
        elif namur_code == "C" and rt.operating_state == "unlearned":
            recommendation = "Confirm the machine is running normally at this speed/load, then learn the operating point."
        elif namur_code == "C":
            recommendation = "Wait for baseline collection or sensor check to complete."
        else:
            recs = rt.spec.recommendations or {}
            mode_key = rt.active_fault_mode or ""
            recommendation = recs.get(mode_key) or recs.get("default") or f"Inspect {rt.spec.label.lower()}."

        n_win = len(rt.train_windows)
        if not rt.detector.fitted:
            part_cov = {"status": "collecting", "train_windows": n_win, "note": "Collecting healthy baseline windows"}
        elif n_win < 60:
            part_cov = {"status": "narrow", "train_windows": n_win, "note": "Narrow operating range"}
        elif n_win < 250:
            part_cov = {"status": "partial", "train_windows": n_win, "note": "Partial operating range"}
        else:
            part_cov = {"status": "broad", "train_windows": n_win, "note": "Broad operating range"}

        result = {
            "part_id": rt.spec.id,
            "label": rt.spec.label,
            "mesh": rt.spec.mesh,
            "data_source": self._infer_data_source(machine_id, rt),
            "data_source_label": self._infer_data_source_label(machine_id, rt),
            "raw_data_source": rt.spec.data_source,
            "fault_modes": list(rt.spec.fault_modes),
            "recommendation": recommendation,
            "baseline_bands": baseline_bands,
            "baseline_coverage": part_cov,
            "camera": rt.spec.camera,
            "fitted": rt.detector.fitted,
            "baseline_windows": n_win,
            "risk_raw": rt.risk_raw,
            "risk_ema": rt.risk_ema,
            "namur_code": namur_code,
            "namur_label": rt.namur.label if is_part_active else "Check Function",
            "namur_color": rt.namur.color if is_part_active else NAMUR_DEFINITIONS["C"].color,
            "sensors": dict(rt.latest_sensors),
            "sensor_health": sensor_health,
            "top_feature_groups": top_groups,
            "attribution": rt.attribution.to_dict() if rt.attribution else None,
            "explanation": explanation["text"],
            "explanation_source": explanation["source"],
            "replay_meta": rt.replay_meta,
            "last_ts": rt.last_ts,
            "last_dt": rt.last_dt,
            "operating_state": rt.operating_state,
            "operating_baselines": [r.envelope() for r in rt.regimes if r.op_lo],
            "pending_windows": len(rt.pending_windows),
            "pending_needed": self._windows_for_new_point(),
        }
        if rt.fault_type_hint is not None:
            result["fault_type_hint"] = dict(rt.fault_type_hint)
        return result

    def _persist_alert(self, machine_id: str, part_id: str, ts: float, rt: PartRuntime) -> None:
        attr_dict = rt.attribution.to_dict() if rt.attribution else {}
        top_sensor = rt.attribution.top_sensor if rt.attribution else None
        explanation = self._template_explanation(rt, "active")
        try:
            alert_service.record_alarm(
                machine_id,
                part_id,
                ts,
                rt.namur.code,
                rt.risk_ema,
                top_sensor,
                json.dumps(attr_dict),
                explanation,
            )
        except Exception as exc:
            log.warning("Failed to persist alert for %s/%s: %s", machine_id, part_id, exc)


baseline_engine = MachineBaselineEngine()
