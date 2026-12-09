"""Running or stopping a scenario must not discard baselines learned from live data."""

from __future__ import annotations

import random

import numpy as np

from app.connectors.simulator import DEFAULT_PROFILE, MachineSimulator
from app.core.config import settings
from app.core.db import init_db
from app.ml.baseline import MachineBaselineEngine

MID = "replay_keep"


def _trained(monkeypatch):
    monkeypatch.setattr(settings, "baseline_warmup_samples", 600)  # one full simulator drift cycle
    init_db()
    random.seed(21)
    eng, sim = MachineBaselineEngine(), MachineSimulator(MID, DEFAULT_PROFILE, "k")
    for i in range(630):
        ts = 1000 + i * 0.1
        eng.process_packet(MID, ts, sim.tick(ts), "collecting" if i < 600 else "trained")
    assert eng.fit_machine_baselines(MID)
    return eng, sim


def test_clearing_a_part_that_is_not_replaying_changes_nothing(monkeypatch):
    eng, _ = _trained(monkeypatch)
    rt = eng._machines[MID]["drive_motor"]
    detector, windows = rt.detector, len(rt.train_windows)
    eng.clear_part_replay(MID, "drive_motor")
    assert rt.detector is detector and rt.detector.fitted and len(rt.train_windows) == windows


def test_live_baseline_comes_back_after_replay(monkeypatch):
    eng, sim = _trained(monkeypatch)
    rt = eng._machines[MID]["tool_holder"]
    live_detector, live_names = rt.detector, list(rt.feature_names)
    X = np.random.default_rng(0).normal(size=(60, 5))
    names = [f"f{i}" for i in range(5)]
    for _ in range(2):  # a second replay must not overwrite the parked live model with a replay one
        eng.fit_part_replay(MID, "tool_holder", X, names, kind="published_synthetic")
        eng.score_part_replay_window(MID, "tool_holder", 2000.0, X[0], names, {"active": True}, kind="published_synthetic")
    assert rt.detector is not live_detector
    eng.clear_part_replay(MID, "tool_holder")
    assert rt.detector is live_detector and rt.feature_names == live_names and rt.replay_meta is None

    for i in range(60):
        ts = 3000 + i * 0.1
        eng.process_packet(MID, ts, sim.tick(ts), "active")
    assert rt.namur.code == "N" and rt.attribution is not None


def test_injected_fault_is_detected_not_learned(monkeypatch):
    eng, sim = _trained(monkeypatch)
    eng.clear_part_replay(MID, "drive_motor")  # what every scenario click does
    sim.set_fault("overheating")
    for i in range(200):
        ts = 4000 + i * 0.1
        eng.process_packet(MID, ts, sim.tick(ts), "active")
    assert eng._machines[MID]["drive_motor"].namur.code in ("O", "F")


def test_replay_during_warmup_just_relearns_afterwards(monkeypatch):
    monkeypatch.setattr(settings, "baseline_warmup_samples", 100)
    eng = MachineBaselineEngine()
    X = np.random.default_rng(1).normal(size=(60, 5))
    eng.fit_part_replay(MID, "tool_holder", X, [f"f{i}" for i in range(5)], kind="published_synthetic")
    eng.clear_part_replay(MID, "tool_holder")
    rt = eng._machines[MID]["tool_holder"]
    assert not rt.detector.fitted and rt.namur.code == "C" and rt.train_windows == []
