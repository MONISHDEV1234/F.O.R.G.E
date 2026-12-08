"""Phase 12: Complete System Integration Tests (Scenarios A–L)."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.db import fetchall, fetchone
from app.explain.chain import generate_explanation
from app.main import app
from app.ml.baseline import baseline_engine
from app.services import retention_service
from app.services.health_service import reset_baselines_after_restart
from app.virtual_lab.models import FaultConfig, OperatingTransition, SensorFailureConfig, VirtualMachineConfig
from app.virtual_lab.runner import VirtualLabRunner


def _uid(prefix: str) -> str:
    return f"{prefix}_{int(time.time() * 1000)}_{threading.get_ident()}"


class TestPhase12Integration:
    """End-to-end integration tests across Scenarios A–L through real API & DB interfaces."""

    @pytest.fixture(autouse=True)
    def _fast_warmup(self, monkeypatch):
        monkeypatch.setattr(settings, "baseline_warmup_samples", 30)

    def test_scenario_a_one_healthy_machine(self):
        mid = _uid("p12_a")
        baseline_engine.reset_machine(mid)
        cfg = VirtualMachineConfig(machine_id=mid, rpm=3200.0, load=0.40, sample_hz=10.0, seed=42)
        with TestClient(app) as client:
            summary = VirtualLabRunner([cfg], scenario_name="p12_a", seed=42, client=client, start_ts=time.time()).run(duration_s=5.5, realtime=False)
            assert summary.accepted_packets == 55
            assert summary.rejected_packets == 0
            r_m = client.get(f"/api/machines/{mid}")
            assert r_m.status_code == 200
            data = r_m.json()
            assert data["baseline_state"] == "active"
            assert data["namur_code"] == "N"
            row = fetchone("SELECT COUNT(*) AS cnt FROM telemetry WHERE machine_id = ?", (mid,))
            assert row["cnt"] == 55 * 19  # 18 sensor channels + load_pct (operating point)

    def test_scenario_b_bearing_fault_and_alert_ownership(self):
        mid = _uid("p12_b")
        baseline_engine.reset_machine(mid)
        cfg = VirtualMachineConfig(
            machine_id=mid, rpm=3200.0, load=0.40, sample_hz=10.0, seed=42,
            faults=[FaultConfig(fault_type="inner_race", onset_s=4.5, severity=0.90, seed=142)],
        )
        with TestClient(app) as client:
            summary = VirtualLabRunner([cfg], scenario_name="p12_b", seed=42, client=client, start_ts=time.time()).run(duration_s=8.0, realtime=False)
            assert summary.accepted_packets == 80
            m_data = client.get(f"/api/machines/{mid}").json()
            assert m_data["namur_code"] in ("O", "F")
            alerts = client.get(f"/api/alerts?machine_id={mid}").json()["alerts"]
            assert len(alerts) >= 1
            assert all(a["machine_id"] == mid for a in alerts)

    def test_scenario_c_three_machines_mixed_conditions(self):
        m0, m1, m2 = _uid("p12_c0"), _uid("p12_c1"), _uid("p12_c2")
        for m in (m0, m1, m2):
            baseline_engine.reset_machine(m)
        cfgs = [
            VirtualMachineConfig(machine_id=m0, rpm=3200.0, load=0.40, sample_hz=10.0, seed=42),
            VirtualMachineConfig(
                machine_id=m1, rpm=2600.0, load=0.50, sample_hz=10.0, seed=43,
                faults=[FaultConfig(fault_type="outer_race", onset_s=4.5, severity=0.90, seed=143)],
            ),
            VirtualMachineConfig(
                machine_id=m2, rpm=1200.0, load=0.25, sample_hz=10.0, seed=44,
                transitions=[OperatingTransition(start_s=4.5, end_s=6.5, target_load=0.90)],
            ),
        ]
        with TestClient(app) as client:
            summary = VirtualLabRunner(cfgs, scenario_name="p12_c", seed=42, client=client, start_ts=time.time()).run(duration_s=7.0, realtime=False)
            assert summary.accepted_packets == 210
            assert client.get(f"/api/machines/{m0}").json()["namur_code"] == "N"
            assert client.get(f"/api/machines/{m1}").json()["namur_code"] in ("O", "F")
            # m2 is healthy and only changes load. That used to raise an alarm; it is now reported as a
            # changing/unlearned operating point instead (see test_operating_points.py).
            m2_state = client.get(f"/api/machines/{m2}").json()
            assert m2_state["namur_code"] not in ("O", "F")
            assert {p["operating_state"] for p in m2_state["parts"] if p["last_ts"]} <= {"transition", "unlearned"}

    def test_scenario_d_five_machines_independent_faults(self):
        mids = [_uid(f"p12_d{i}") for i in range(5)]
        for m in mids:
            baseline_engine.reset_machine(m)
        faults = ["healthy", "inner_race", "outer_race", "ball_defect", "misalignment"]
        cfgs = [
            VirtualMachineConfig(
                machine_id=mids[i], rpm=3200.0, load=0.40, sample_hz=10.0, seed=42 + i,
                faults=[] if faults[i] == "healthy" else [FaultConfig(fault_type=faults[i], onset_s=4.5, severity=0.90, seed=100 + i)],
            )
            for i in range(5)
        ]
        with TestClient(app) as client:
            summary = VirtualLabRunner(cfgs, scenario_name="p12_d", seed=42, client=client, start_ts=time.time()).run(duration_s=7.0, realtime=False)
            assert summary.accepted_packets == 350
            assert client.get(f"/api/machines/{mids[0]}").json()["namur_code"] == "N"
            for m in mids[1:]:
                assert client.get(f"/api/machines/{m}").json()["namur_code"] in ("O", "F")

    def test_scenario_e_healthy_load_transition(self):
        mid = _uid("p12_e")
        baseline_engine.reset_machine(mid)
        cfg = VirtualMachineConfig(
            machine_id=mid, rpm=3200.0, load=0.25, sample_hz=10.0, seed=42,
            transitions=[OperatingTransition(start_s=4.5, end_s=6.0, target_load=0.90)],
        )
        with TestClient(app) as client:
            summary = VirtualLabRunner([cfg], scenario_name="p12_e", seed=42, client=client, start_ts=time.time()).run(duration_s=6.5, realtime=False)
            assert summary.accepted_packets == 65
            # A healthy load change used to score as an anomaly (risk >= 35). With operating-point
            # tracking it is reported as "not learned yet" instead of raising M/O/F.
            m = client.get(f"/api/machines/{mid}").json()
            assert m["namur_code"] not in ("M", "O", "F")
            states = {p["operating_state"] for p in m["parts"] if p["last_ts"]}
            assert states and states <= {"unlearned", "transition"}  # run ends 0.5 s after the change

    def test_scenario_f_sensor_disconnect_and_reconnect(self):
        mid = _uid("p12_f")
        baseline_engine.reset_machine(mid)
        cfg = VirtualMachineConfig(
            machine_id=mid, rpm=3200.0, load=0.40, sample_hz=10.0, seed=42,
            sensor_failures=[SensorFailureConfig(failure_type="disconnect", start_s=2.0, duration_s=1.0)],
        )
        with TestClient(app) as client:
            summary = VirtualLabRunner([cfg], scenario_name="p12_f", seed=42, client=client, start_ts=time.time()).run(duration_s=6.5, realtime=False)
            assert 53 <= summary.accepted_packets <= 56
            assert client.get(f"/api/machines/{mid}").json()["baseline_state"] == "active"

    def test_scenario_g_h_machine_and_backend_restart_isolation(self, monkeypatch):
        m_a, m_b = _uid("p12_ga"), _uid("p12_gb")
        for m in (m_a, m_b):
            baseline_engine.reset_machine(m)
        cfgs = [
            VirtualMachineConfig(machine_id=m_a, sample_hz=10.0, seed=42),
            VirtualMachineConfig(machine_id=m_b, sample_hz=10.0, seed=43),
        ]
        with TestClient(app) as client:
            VirtualLabRunner(cfgs, scenario_name="p12_g", seed=42, client=client, start_ts=time.time()).run(duration_s=5.0, realtime=False)
            baseline_engine.reset_machine(m_a)
            assert client.get(f"/api/machines/{m_a}").json()["namur_code"] == "C"
            assert client.get(f"/api/machines/{m_b}").json()["baseline_state"] == "active"
        # Scenario H: a backend restart restores the saved baseline (app/ml/model_store.py)...
        with TestClient(app) as client2:
            assert client2.get(f"/api/machines/{m_b}").json()["baseline_state"] == "active"
        # ...and with persistence disabled, stale in-memory baselines are reset instead.
        monkeypatch.setenv("FORGE_PERSIST_MODELS", "0")
        with TestClient(app) as client3:
            assert client3.get(f"/api/machines/{m_b}").json()["baseline_state"] == "collecting"

    def test_scenario_i_db_persistence_and_retention_downsampling(self):
        mid = _uid("p12_i")
        baseline_engine.reset_machine(mid)
        cfg = VirtualMachineConfig(machine_id=mid, sample_hz=10.0, seed=42)
        with TestClient(app) as client:
            VirtualLabRunner([cfg], scenario_name="p12_i", seed=42, client=client, start_ts=time.time() - 10.0).run(duration_s=1.5, realtime=False)
        # Age inserted_at by > 2s so retention_service._downsample_pass() picks it up
        from app.core.db import execute
        execute("UPDATE telemetry SET inserted_at = inserted_at - 10.0 WHERE machine_id = ?", (mid,), commit=True)
        retention_service._downsample_pass()
        rows_1s = fetchall("SELECT * FROM telemetry_1s WHERE machine_id = ?", (mid,))
        assert len(rows_1s) >= 18

    def test_scenario_j_k_llm_unavailable_and_available(self, monkeypatch):
        evidence = {
            "machine_id": "cnc_mill_01",
            "part_id": "spindle",
            "part_label": "Spindle & Bearings",
            "namur_code": "O",
            "namur_label": "Out of Specification",
            "risk_ema": 64.5,
            "top_sensor": "spindle_vib_rms__mean",
            "top_z": 4.2,
            "direction": "high",
            "baseline_windows": 40,
        }
        # Scenario J: unreachable local LLM falls back to template cleanly
        monkeypatch.setenv("FORGE_EXPLAIN_LLM", "1")
        monkeypatch.setenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp")
        monkeypatch.setenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:59998/v1/chat/completions")
        with TestClient(app) as client:
            h = client.get("/health").json()
            assert h["local_llm_reachable"] is False
        out_j = generate_explanation(evidence)
        assert out_j.source == "template"

        # Scenario K: available local LLM endpoint (ephemeral local HTTP server)
        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"data":[{"id":"qwen"}]}')

            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                payload = {
                    "choices": [{
                        "message": {
                            "content": json.dumps({
                                "summary": "Spindle & Bearings risk_ema=64.5 (NAMUR O).",
                                "likely_cause": "spindle_vib_rms__mean elevated (Z=+4.2).",
                                "recommended_action": "Inspect spindle bearing housing.",
                                "confidence_note": "Based on 40 baseline windows.",
                            })
                        }
                    }]
                }
                self.wfile.write(json.dumps(payload).encode())

            def log_message(self, *args):
                pass

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            monkeypatch.setenv("FORGE_EXPLAIN_ENDPOINT", f"http://127.0.0.1:{port}/v1/chat/completions")
            from app.api import health as health_mod
            health_mod._probe_cache.clear()
            with TestClient(app) as client:
                h = client.get("/health").json()
                assert h["local_llm_reachable"] is True
            out_k = generate_explanation(evidence)
            assert out_k.source == "local_llm"
        finally:
            srv.shutdown()
            srv.server_close()

    def test_scenario_l_simultaneous_alerts_isolated_ownership(self):
        mids = [_uid(f"p12_l{i}") for i in range(3)]
        for m in mids:
            baseline_engine.reset_machine(m)
        cfgs = [
            VirtualMachineConfig(
                machine_id=mids[i], rpm=3200.0, load=0.40, sample_hz=10.0, seed=50 + i,
                faults=[FaultConfig(fault_type="inner_race", onset_s=4.5, severity=0.95, seed=200 + i)],
            )
            for i in range(3)
        ]
        with TestClient(app) as client:
            VirtualLabRunner(cfgs, scenario_name="p12_l", seed=50, client=client, start_ts=time.time()).run(duration_s=7.5, realtime=False)
            for m in mids:
                alerts = client.get(f"/api/alerts?machine_id={m}").json()["alerts"]
                assert len(alerts) >= 1
                assert all(a["machine_id"] == m for a in alerts)
