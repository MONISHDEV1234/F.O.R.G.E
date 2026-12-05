"""Regression tests: a healthy simulated machine must not raise NAMUR alarms.

The built-in simulator adds a slow 60 s sinusoidal drift to every channel. With the
old 200-packet (20 s) warmup the baseline only saw a third of that cycle, so healthy
drift later scored as an anomaly (Maintenance/Out-of-Spec on every machine within
minutes of startup).
"""

from __future__ import annotations

import random

from app.connectors.simulator import DEFAULT_PROFILE, MachineSimulator
from app.core.config import Settings, settings
from app.ml.baseline import MachineBaselineEngine


def _run_healthy(engine: MachineBaselineEngine, machine_id: str, seconds: float, hz: float = 10.0) -> dict[str, list[str]]:
    sim = MachineSimulator(machine_id, DEFAULT_PROFILE, "devkey-test")
    warmup = settings.baseline_warmup_samples
    state = "collecting"
    codes: dict[str, list[str]] = {}
    t0 = 1_800_000_000.0
    for i in range(int(seconds * hz)):
        ts = t0 + i / hz
        engine.process_packet(machine_id, ts, sim.tick(ts), state)
        if state == "collecting" and i + 1 >= warmup:
            state = "trained"
        if state == "trained" and engine.fit_machine_baselines(machine_id):
            state = "active"
        if state == "active" and i % 10 == 0:
            for pid, rt in engine._machines[machine_id].items():
                codes.setdefault(pid, []).append(rt.namur.code)
    return codes


DEFAULT_WARMUP = Settings.model_fields["baseline_warmup_samples"].default


def test_default_warmup_covers_simulator_drift_cycle():
    # 10 Hz simulator, 60 s drift period: the default warmup must span a full cycle.
    assert DEFAULT_WARMUP >= 600


def test_healthy_simulator_raises_no_alarms_after_default_warmup(monkeypatch):
    monkeypatch.setattr(settings, "baseline_warmup_samples", DEFAULT_WARMUP)
    random.seed(7)
    engine = MachineBaselineEngine()
    codes = _run_healthy(engine, "healthy_sim_regression", seconds=180)

    assert set(codes) == {"spindle", "drive_motor", "ball_screw", "coolant", "tool_holder", "electrical_cabinet"}
    for pid, seq in codes.items():
        assert len(seq) >= 100, pid
        assert not any(c in ("O", "F") for c in seq), f"{pid} raised O/F on healthy data: {seq}"
        m_rate = sum(c == "M" for c in seq) / len(seq)
        assert m_rate <= 0.05, f"{pid} spent {m_rate:.0%} of healthy time in M"


def test_simulated_spindle_is_not_labelled_real_replay(monkeypatch):
    monkeypatch.setattr(settings, "baseline_warmup_samples", 30)
    engine = MachineBaselineEngine()
    _run_healthy(engine, "label_regression", seconds=5)
    summary = engine.get_machine_summary("label_regression", "active")
    spindle = next(p for p in summary["parts"] if p["part_id"] == "spindle")
    assert spindle["data_source"] == "simulated"
    assert spindle["data_source_label"] == "simulated"
