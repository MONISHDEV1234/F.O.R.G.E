"""Fitted baselines survive a backend restart; stale/incompatible files are ignored."""

from __future__ import annotations

import pickle
import random
import time
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.db import execute, fetchone, init_db
from app.main import app
from app.ml import model_store
from app.ml.baseline import MachineBaselineEngine, baseline_engine
from app.services import health_service

HEADERS = {"X-Device-Key": "devkey-sim-001"}


def _feed(client, mid: str, n: int) -> None:
    t0 = time.time() - n * 0.1
    for i in range(n):
        ch = {"coolant_flow": 12.0 + random.gauss(0, 0.2), "coolant_temp": 23.0 + random.gauss(0, 0.2), "coolant_pressure": 3.2 + random.gauss(0, 0.05)}
        assert client.post("/api/ingest", json={"machine_id": mid, "device_id": "t", "ts": t0 + i * 0.1, "channels": ch}, headers=HEADERS).status_code == 200


@pytest.fixture
def warm(monkeypatch):
    monkeypatch.setattr(settings, "baseline_warmup_samples", 30)
    random.seed(9)


def test_fit_saves_and_restart_restores(warm):
    mid = f"pm_{uuid.uuid4().hex[:6]}"
    with TestClient(app) as client:
        _feed(client, mid, 80)
        assert client.get(f"/api/machines/{mid}").json()["baseline_state"] == "active"
    assert model_store.has_models(mid)
    before = baseline_engine._machines[mid]["coolant"]
    x = np.stack(before.train_windows[-1:], axis=0)[0]
    expected = before.detector.score(x).risk_raw

    # Simulate a restart: wipe in-memory state, then run the startup path again.
    baseline_engine.drop_machine(mid)
    health_service.reset_baselines_after_restart()

    row = fetchone("SELECT baseline_state FROM machine_registry WHERE machine_id = ?", (mid,))
    assert row["baseline_state"] == "active"
    after = baseline_engine._machines[mid]["coolant"]
    assert after.detector.fitted and len(after.train_windows) == len(before.train_windows)
    assert after.detector.score(x).risk_raw == pytest.approx(expected)
    with TestClient(app) as client:
        part = next(p for p in client.get(f"/api/machines/{mid}").json()["parts"] if p["part_id"] == "coolant")
        assert part["fitted"] is True and part["namur_code"] != "C"


def test_machine_without_models_resets_to_collecting():
    init_db()
    mid = f"pm_{uuid.uuid4().hex[:6]}"
    execute("INSERT INTO machine_registry (machine_id, baseline_state, baseline_pct) VALUES (?, 'active', 100)", (mid,), commit=True)
    health_service.reset_baselines_after_restart()
    row = fetchone("SELECT baseline_state, baseline_pct FROM machine_registry WHERE machine_id = ?", (mid,))
    assert (row["baseline_state"], row["baseline_pct"]) == ("collecting", 0.0)


def test_relearn_and_delete_remove_saved_models(warm):
    with TestClient(app) as client:
        a, b = f"pm_{uuid.uuid4().hex[:6]}", f"pm_{uuid.uuid4().hex[:6]}"
        _feed(client, a, 80)
        _feed(client, b, 80)
        assert model_store.has_models(a) and model_store.has_models(b)
        client.post(f"/api/machines/{a}/relearn")
        client.delete(f"/api/machines/{b}")
        assert not model_store.has_models(a) and not model_store.has_models(b)


def test_incompatible_or_corrupt_files_are_ignored(warm, tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_MODEL_DIR", str(tmp_path))
    eng = MachineBaselineEngine()
    mid = "pm_compat"
    for i in range(60):
        eng.process_packet(mid, 1000 + i * 0.1, {"coolant_flow": 12 + random.gauss(0, 0.2), "coolant_temp": 23.0, "coolant_pressure": 3.2}, "collecting" if i < 40 else "trained")
    eng.fit_machine_baselines(mid)
    path = tmp_path / mid / "coolant.pkl"
    assert path.is_file()

    assert MachineBaselineEngine().restore_machine(mid) == 1
    assert MachineBaselineEngine().restore_machine(mid, "hust_bearing") == 0  # machine type changed

    payload = pickle.loads(path.read_bytes())
    payload["feature_names"] = payload["feature_names"][:-1]  # config changed
    path.write_bytes(pickle.dumps(payload))
    assert MachineBaselineEngine().restore_machine(mid) == 0

    path.write_bytes(b"not a pickle")
    assert MachineBaselineEngine().restore_machine(mid) == 0


def test_replay_fitted_parts_are_not_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_MODEL_DIR", str(tmp_path))
    eng = MachineBaselineEngine()
    eng.fit_part_replay("pm_replay", "tool_holder", np.random.default_rng(0).normal(size=(50, 5)), [f"f{i}" for i in range(5)], kind="published_synthetic")
    eng.fit_machine_baselines("pm_replay")
    assert not (tmp_path / "pm_replay").exists()


def test_persistence_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("FORGE_PERSIST_MODELS", "0")
    assert model_store.save_part("m", "cnc_mill", "p", object(), [], []) is False
    assert not any(tmp_path.iterdir())


def test_unsafe_ids_never_touch_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_MODEL_DIR", str(tmp_path))
    assert model_store.save_part("../evil", "cnc_mill", "p", object(), [], []) is False
    assert model_store.load_part("../evil", "cnc_mill", "p", []) is None
    assert not model_store.has_models("../evil")


def test_simulated_machines_keep_their_operating_point_across_processes():
    import subprocess
    import sys

    code = "from app.connectors.simulator import MACHINES; print([MACHINES[m]['rpm']['base'] for m in sorted(MACHINES)])"
    runs = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout for _ in range(2)}
    assert len(runs) == 1


def test_restored_baseline_waits_for_a_full_window(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "baseline_warmup_samples", 100)
    random.seed(4)

    def packet():
        return {"coolant_flow": 12 + random.gauss(0, 0.2), "coolant_temp": 23 + random.gauss(0, 0.2), "coolant_pressure": 3.2 + random.gauss(0, 0.05)}

    eng = MachineBaselineEngine()
    for i in range(200):
        eng.process_packet("pm_refill", 1000 + i * 0.1, packet(), "collecting" if i < 100 else "trained")
    eng.fit_machine_baselines("pm_refill")
    fresh = MachineBaselineEngine()
    assert fresh.restore_machine("pm_refill") == 1
    rt = fresh._machines["pm_refill"]["coolant"]
    codes = []
    for i in range(100):
        fresh.process_packet("pm_refill", 5000 + i * 0.1, packet(), "active")
        codes.append(rt.namur.code)
        if i < 19:
            assert rt.attribution is None  # window not refilled yet: nothing scored
    assert rt.attribution is not None
    assert set(codes) == {"N"}
