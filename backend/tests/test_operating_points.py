"""Operating-point baselines: no false alarms on healthy load/speed changes, faults still caught."""

from __future__ import annotations

import pickle
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.auth import reset_login_rate_limiter
from app.core.config import settings
from app.core.db import init_db
from app.core.security import create_token
from app.main import app
from app.ml.baseline import MachineBaselineEngine
from app.virtual_lab.models import FaultConfig, OperatingTransition, VirtualMachineConfig
from app.virtual_lab.signals import VirtualMachineGenerator

HZ = 10.0
WARM_S = 60.0  # the warmup the evaluation uses; shorter baselines flicker into M


@pytest.fixture(autouse=True)
def _setup(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "baseline_warmup_samples", int(WARM_S * HZ))
    monkeypatch.setenv("FORGE_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.delenv("FORGE_AUTO_LEARN_OPERATING_POINTS", raising=False)
    init_db()


class Run:
    """Drive a virtual machine through an engine with synthetic time."""

    def __init__(self, eng, transitions=(), faults=(), seed=1):
        self.eng, self.mid = eng, f"op_{uuid.uuid4().hex[:6]}"
        cfg = VirtualMachineConfig(machine_id=self.mid, rpm=3200, load=0.4, sample_hz=HZ, seed=seed,
                                   transitions=list(transitions), faults=list(faults))
        self.gen, self.state, self.i = VirtualMachineGenerator(cfg, start_ts=1_800_000_000.0), "collecting", 0

    def until(self, seconds: float) -> list[dict[str, tuple[str, str | None]]]:
        snaps = []
        while self.i < seconds * HZ:
            pkt = self.gen.next_packet()
            self.i += 1
            if pkt is None:
                continue
            self.eng.process_packet(self.mid, pkt.ts, pkt.channels, self.state)
            if self.state == "collecting" and self.i >= WARM_S * HZ:
                self.state = "trained"
            if self.state == "trained" and self.eng.fit_machine_baselines(self.mid):
                self.state = "active"
            if self.state == "active" and self.i % 5 == 0:
                snaps.append({p: (rt.namur.code, rt.operating_state) for p, rt in self.eng._machines[self.mid].items()})
        return snaps

    def parts(self):
        return self.eng._machines[self.mid]


def _codes(snaps, part=None):
    return [c for s in snaps for p, (c, _) in s.items() if part in (None, p)]


def test_steady_machine_is_learned_and_scored():
    r = Run(MachineBaselineEngine())
    snaps = r.until(WARM_S + 30)
    assert set(_codes(snaps)) == {"N"}
    assert {st for s in snaps for _, st in s.values()} == {"learned"}
    env = r.parts()["coolant"].regimes[0].envelope()
    assert env["load_pct"][0] == pytest.approx(40, abs=2) and env["rpm"][0] == pytest.approx(3200, abs=20)


def test_load_step_does_not_alarm_and_can_be_learned():
    r = Run(MachineBaselineEngine(), transitions=[OperatingTransition(start_s=WARM_S + 10, end_s=WARM_S + 12, target_load=0.85)])
    before = r.until(WARM_S + 10)
    after = r.until(WARM_S + 80)
    assert set(_codes(before)) == {"N"}
    assert not {"M", "O", "F"} & set(_codes(after)), "healthy load change raised an alarm"
    assert after[-1]["coolant"] == ("C", "unlearned")
    assert any(st == "transition" for s in after for _, st in s.values())

    out = r.eng.learn_operating_point(r.mid)
    assert set(out["learned"]) >= {"coolant", "drive_motor", "spindle"} and out["waiting"] == {}
    learned = r.until(WARM_S + 110)
    assert set(_codes(learned)) == {"N"}
    assert all(len(rt.regimes) == 2 for rt in r.parts().values() if rt.regimes)
    assert r.eng.learn_operating_point(r.mid) == {"learned": [], "waiting": {}}


def test_learn_waits_for_enough_windows():
    r = Run(MachineBaselineEngine(), transitions=[OperatingTransition(start_s=WARM_S + 10, end_s=WARM_S + 11, target_load=0.85)])
    r.until(WARM_S + 50)  # 39 s at the new point: less than the 60 s warmup
    out = r.eng.learn_operating_point(r.mid)
    assert out["learned"] == [] and all(n > 0 for n in out["waiting"].values())


def test_fault_at_a_learned_new_point_is_detected():
    r = Run(
        MachineBaselineEngine(),
        transitions=[OperatingTransition(start_s=WARM_S + 10, end_s=WARM_S + 12, target_load=0.85)],
        faults=[FaultConfig(fault_type="inner_race", onset_s=WARM_S + 100, severity=0.8, ramp_s=3, seed=7)],
    )
    r.until(WARM_S + 80)
    assert r.eng.learn_operating_point(r.mid)["learned"]
    snaps = r.until(WARM_S + 130)
    late = snaps[-20:]
    assert {"O", "F"} & set(_codes(late, "spindle")), "fault at the new operating point was missed"


def test_returning_to_the_original_point_uses_its_baseline():
    r = Run(MachineBaselineEngine(), transitions=[
        OperatingTransition(start_s=WARM_S + 10, end_s=WARM_S + 12, target_load=0.85, restore_after_s=WARM_S + 30, restore_duration_s=2),
    ])
    snaps = r.until(WARM_S + 60)
    assert not {"M", "O", "F"} & set(_codes(snaps))
    assert snaps[-1]["coolant"] == ("N", "learned")


def test_auto_learn(monkeypatch):
    monkeypatch.setenv("FORGE_AUTO_LEARN_OPERATING_POINTS", "1")
    r = Run(MachineBaselineEngine(), transitions=[OperatingTransition(start_s=WARM_S + 10, end_s=WARM_S + 12, target_load=0.85)])
    snaps = r.until(WARM_S + 90)
    assert snaps[-1]["coolant"] == ("N", "learned") and len(r.parts()["coolant"].regimes) == 2


def test_machine_without_operating_channels_behaves_as_before():
    eng = MachineBaselineEngine()
    mid = f"op_{uuid.uuid4().hex[:6]}"
    for i in range(int((WARM_S + 10) * HZ)):
        eng.process_packet(mid, 1000 + i / HZ, {"coolant_flow": 12.0 + (i % 7) * 0.01, "coolant_temp": 23.0, "coolant_pressure": 3.2},
                           "collecting" if i < WARM_S * HZ else "trained")
        eng.fit_machine_baselines(mid)
    rt = eng._machines[mid]["coolant"]
    assert rt.detector.fitted and rt.operating_state is None and rt.regimes[0].op_lo == {}


def test_operating_baselines_survive_restart():
    r = Run(MachineBaselineEngine(), transitions=[OperatingTransition(start_s=WARM_S + 10, end_s=WARM_S + 12, target_load=0.85)])
    r.until(WARM_S + 80)
    r.eng.learn_operating_point(r.mid)
    fresh = MachineBaselineEngine()
    assert fresh.restore_machine(r.mid) == 6
    assert len(fresh._machines[r.mid]["coolant"].regimes) == 2


def test_version_1_model_files_still_load(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_MODEL_DIR", str(tmp_path / "v1"))
    r = Run(MachineBaselineEngine())
    r.until(WARM_S + 5)
    path = tmp_path / "v1" / r.mid / "coolant.pkl"
    payload = pickle.loads(path.read_bytes())
    payload["version"] = 1
    payload.pop("regimes")
    path.write_bytes(pickle.dumps(payload))
    fresh = MachineBaselineEngine()
    fresh.restore_machine(r.mid)
    rt = fresh._machines[r.mid]["coolant"]
    assert rt.detector.fitted and len(rt.regimes) == 1 and rt.regimes[0].op_lo == {}


def test_learn_api_and_roles(monkeypatch):
    reset_login_rate_limiter()
    with TestClient(app) as c:
        mid = f"opapi_{uuid.uuid4().hex[:6]}"
        ts = time.time() - 100
        body = lambda i, load: {"machine_id": mid, "device_id": "t", "ts": ts + i / HZ,  # noqa: E731
                                "channels": {"rpm": 3200 + (i % 3), "load_pct": load, "coolant_flow": 12 + (i % 5) * 0.02,
                                             "coolant_temp": 23.0 + (i % 4) * 0.01, "coolant_pressure": 3.2}}
        hdr = {"X-Device-Key": "devkey-sim-001"}
        n = int(WARM_S * HZ) + 50
        for i in range(n):
            assert c.post("/api/ingest", json=body(i, 40.0), headers=hdr).status_code == 200
        assert c.post(f"/api/machines/{mid}/learn-operating-point").status_code == 409  # nothing to learn
        for i in range(n, n + int(WARM_S * HZ) + 30):
            c.post("/api/ingest", json=body(i, 80.0), headers=hdr)
        m = c.get(f"/api/machines/{mid}").json()
        # rpm feeds the spindle part, so it is waiting on the new operating point too
        assert set(m["operating_unlearned_parts"]) == {"spindle", "coolant"} and m["operating_point"]["load_pct"] == 80.0
        coolant = next(p for p in m["parts"] if p["part_id"] == "coolant")
        assert coolant["namur_code"] == "C" and "not learned" in coolant["explanation"]

        monkeypatch.setattr(settings, "secret_key", "operating-point-test-secret-0123456789ab")
        monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
        op = {"Authorization": f"Bearer {create_token('op', 'operator')}"}
        eng = {"Authorization": f"Bearer {create_token('eng', 'engineer')}"}
        assert c.post(f"/api/machines/{mid}/learn-operating-point", headers=op).status_code == 403
        r = c.post(f"/api/machines/{mid}/learn-operating-point", headers=eng)
        assert r.status_code == 200 and set(r.json()["learned"]) == {"spindle", "coolant"}
        coolant = next(p for p in c.get(f"/api/machines/{mid}", headers=eng).json()["parts"] if p["part_id"] == "coolant")
        assert len(coolant["operating_baselines"]) == 2
