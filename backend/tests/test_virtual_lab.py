"""Automated tests for Phase 6 Virtual Sensor Laboratory."""

from __future__ import annotations

import math
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.ml.baseline import baseline_engine
from app.virtual_lab import (
    FAULT_TYPES,
    SCENARIOS,
    FaultConfig,
    OperatingTransition,
    SensorFailureConfig,
    VirtualLabRunner,
    VirtualMachineConfig,
    VirtualMachineGenerator,
    build_scenario,
)
from app.virtual_lab.__main__ import main as vlab_cli_main


class TestSignalGeneration:
    def test_deterministic_with_fixed_seed_and_differs_with_new_seed(self):
        cfg1 = VirtualMachineConfig(machine_id="m_det", seed=42, sample_hz=10.0)
        cfg2 = VirtualMachineConfig(machine_id="m_det", seed=42, sample_hz=10.0)
        cfg3 = VirtualMachineConfig(machine_id="m_det", seed=99, sample_hz=10.0)

        p1 = [p.channels for p in VirtualMachineGenerator(cfg1).generate_steps(15)]
        p2 = [p.channels for p in VirtualMachineGenerator(cfg2).generate_steps(15)]
        p3 = [p.channels for p in VirtualMachineGenerator(cfg3).generate_steps(15)]

        assert p1 == p2
        assert p1 != p3

    def test_rpm_and_load_affect_signals_without_nan_inf(self):
        low_cfg = VirtualMachineConfig(machine_id="m_low", rpm=1000.0, load=0.2, seed=7)
        high_cfg = VirtualMachineConfig(machine_id="m_high", rpm=3000.0, load=0.9, seed=7)
        pkts_low = list(VirtualMachineGenerator(low_cfg).generate_steps(10))
        pkts_high = list(VirtualMachineGenerator(high_cfg).generate_steps(10))

        for p in pkts_low + pkts_high:
            assert all(math.isfinite(v) for v in p.channels.values())

        assert np.mean([p.channels["rpm"] for p in pkts_high]) > np.mean([p.channels["rpm"] for p in pkts_low])
        assert np.mean([p.channels["motor_current"] for p in pkts_high]) > np.mean([p.channels["motor_current"] for p in pkts_low])
        assert np.mean([p.channels["spindle_vib_rms"] for p in pkts_high]) > np.mean([p.channels["spindle_vib_rms"] for p in pkts_low])


class TestFaultInjectionAndTransitions:
    @pytest.mark.parametrize("fault_type", [f for f in FAULT_TYPES if f != "healthy"])
    def test_each_fault_type_alters_signal_after_onset_and_respects_duration(self, fault_type):
        base_cfg = VirtualMachineConfig(machine_id="m_base", seed=42, sample_hz=10.0)
        fault_cfg = VirtualMachineConfig(
            machine_id="m_fault",
            seed=42,
            sample_hz=10.0,
            faults=[FaultConfig(fault_type=fault_type, onset_s=1.0, duration_s=1.0, severity=0.9, seed=42)],
        )
        base_pkts = list(VirtualMachineGenerator(base_cfg).generate_steps(30))
        fault_pkts = list(VirtualMachineGenerator(fault_cfg).generate_steps(30))

        # Before onset (< 1.0s): healthy ground truth and identical RMS
        assert fault_pkts[0].ground_truth_fault == "healthy"
        assert fault_pkts[0].channels["spindle_vib_rms"] == base_pkts[0].channels["spindle_vib_rms"]

        # During fault (1.0s..2.0s): ground truth reflects fault & RMS/crest elevated
        during = fault_pkts[10:20]
        assert all(p.ground_truth_fault == fault_type for p in during)
        rms_fault = np.mean([p.channels["spindle_vib_rms"] for p in during])
        rms_base = np.mean([p.channels["spindle_vib_rms"] for p in base_pkts[10:20]])
        assert rms_fault > rms_base * 1.2

        # After duration (> 2.0s): returns to healthy
        assert fault_pkts[25].ground_truth_fault == "healthy"

    def test_severity_scales_fault_magnitude(self):
        mild = VirtualMachineConfig(
            machine_id="m_mild", seed=42, sample_hz=10.0,
            faults=[FaultConfig(fault_type="inner_race", onset_s=0.0, severity=0.3)],
        )
        sev = VirtualMachineConfig(
            machine_id="m_sev", seed=42, sample_hz=10.0,
            faults=[FaultConfig(fault_type="inner_race", onset_s=0.0, severity=1.2)],
        )
        rms_mild = np.mean([p.channels["spindle_vib_rms"] for p in VirtualMachineGenerator(mild).generate_steps(10)])
        rms_sev = np.mean([p.channels["spindle_vib_rms"] for p in VirtualMachineGenerator(sev).generate_steps(10)])
        assert rms_sev > rms_mild * 1.5

    def test_operating_transitions_ramp_and_restore(self):
        cfg = VirtualMachineConfig(
            machine_id="m_tr", rpm=1000.0, load=0.2, sample_hz=10.0, seed=42,
            transitions=[OperatingTransition(start_s=1.0, end_s=2.0, target_rpm=2200.0, target_load=0.8, restore_after_s=3.0, restore_duration_s=1.0)],
        )
        pkts = list(VirtualMachineGenerator(cfg).generate_steps(45))
        assert pkts[0].rpm == 1000.0 and pkts[0].load == 0.2
        assert pkts[25].rpm == 2200.0 and pkts[25].load == 0.8
        assert pkts[42].rpm == 1000.0 and pkts[42].load == 0.2


class TestMultiMachineIsolationAndFailures:
    def test_multi_machine_signals_do_not_leak_state(self):
        cfgs = build_scenario("multi_machine", duration_s=5.0, sample_hz=10.0, seed=42)
        g_healthy = VirtualMachineGenerator(cfgs[0])
        g_fault = VirtualMachineGenerator(cfgs[1])
        pkts_h = list(g_healthy.generate_steps(50))
        pkts_f = list(g_fault.generate_steps(50))

        assert all(p.ground_truth_fault == "healthy" for p in pkts_h)
        assert any(p.ground_truth_fault != "healthy" for p in pkts_f)
        assert cfgs[0].machine_id != cfgs[1].machine_id

    def test_disconnect_stops_and_reconnect_resumes(self):
        cfg = VirtualMachineConfig(
            machine_id="m_disc", sample_hz=10.0, seed=42,
            sensor_failures=[SensorFailureConfig(failure_type="disconnect", start_s=1.0, duration_s=1.0)],
        )
        pkts = list(VirtualMachineGenerator(cfg).generate_steps(30))
        assert all(p is not None for p in pkts[:10])
        assert all(p is None for p in pkts[10:21])
        assert all(p is not None for p in pkts[21:])


class TestRealIngestIntegrationAndCLI:
    def test_runner_submits_through_real_api_ingest_and_reconciles(self, monkeypatch):
        monkeypatch.setattr(settings, "baseline_warmup_samples", 25)
        mid = f"vlab_int_{int(time.time() * 1000)}"
        baseline_engine.reset_machine(mid)

        cfgs = build_scenario("healthy_baseline", sample_hz=10.0, duration_s=3.5, seed=42, machine_ids=[mid])
        with TestClient(app) as client:
            runner = VirtualLabRunner(cfgs, scenario_name="healthy_baseline", seed=42, client=client, start_ts=time.time())
            summary = runner.run(duration_s=3.5, realtime=False)

        assert summary.generated_packets == 35
        assert summary.submitted_packets == 35
        assert summary.accepted_packets == 35
        assert summary.rejected_packets == 0
        assert summary.transmission_errors == 0
        assert summary.model_outputs[mid]["baseline_state"] == "active"

    def test_non_finite_and_duplicate_ooo_rejected_by_real_api(self):
        mid = f"vlab_fail_{int(time.time() * 1000)}"
        baseline_engine.reset_machine(mid)
        cfg = VirtualMachineConfig(
            machine_id=mid, sample_hz=10.0, seed=42,
            sensor_failures=[
                SensorFailureConfig(failure_type="non_finite", start_s=0.3, duration_s=0.2, non_finite_value="nan"),
                SensorFailureConfig(failure_type="duplicate_ts", start_s=0.6, duration_s=0.1),
                SensorFailureConfig(failure_type="out_of_order", start_s=0.9, duration_s=0.1, hard_ooo_lag_s=35.0),
            ],
        )
        with TestClient(app) as client:
            runner = VirtualLabRunner([cfg], scenario_name="failure_check", seed=42, client=client, start_ts=time.time())
            summary = runner.run(duration_s=1.2, realtime=False)

        assert summary.generated_packets == summary.submitted_packets == 12
        assert summary.accepted_packets + summary.rejected_packets == 12
        assert summary.rejected_packets >= 4
        assert summary.status_code_counts.get("422", 0) >= 3

    def test_cli_list_commands_and_all_scenarios_build(self):
        assert vlab_cli_main(["--list-scenarios"]) == 0
        assert vlab_cli_main(["--list-faults"]) == 0
        for sc in SCENARIOS:
            cfgs = build_scenario(sc, duration_s=5.0, sample_hz=10.0, seed=42)
            assert len(cfgs) >= 1


class TestIndependentRngStreams:
    """Phase 10 regression tests for isolated phase, noise, and fault RNG streams."""

    def test_master_seed_reproducibility(self):
        cfg1 = VirtualMachineConfig(
            machine_id="m_rep", rpm=3200.0, load=0.40, seed=42,
            faults=[FaultConfig(fault_type="inner_race", onset_s=0.2, severity=0.85, seed=7)],
        )
        cfg2 = VirtualMachineConfig(
            machine_id="m_rep", rpm=3200.0, load=0.40, seed=42,
            faults=[FaultConfig(fault_type="inner_race", onset_s=0.2, severity=0.85, seed=7)],
        )
        g1 = VirtualMachineGenerator(cfg1, start_ts=1764000000.0)
        g2 = VirtualMachineGenerator(cfg2, start_ts=1764000000.0)
        for _ in range(15):
            assert g1.next_packet().channels == g2.next_packet().channels

    def test_noise_seed_does_not_alter_harmonic_phases(self):
        g_a = VirtualMachineGenerator(VirtualMachineConfig(machine_id="m", seed=42, noise_seed=1))
        g_b = VirtualMachineGenerator(VirtualMachineConfig(machine_id="m", seed=42, noise_seed=999))
        assert (g_a._phases == g_b._phases).all()

    def test_phase_seed_does_not_alter_noise_sequence(self):
        cfg_a = VirtualMachineConfig(machine_id="m", seed=42, phase_seed=1, baseline_amplitude=0.0, noise_level=0.05)
        cfg_b = VirtualMachineConfig(machine_id="m", seed=42, phase_seed=999, baseline_amplitude=0.0, noise_level=0.05)
        g_a = VirtualMachineGenerator(cfg_a, start_ts=1764000000.0)
        g_b = VirtualMachineGenerator(cfg_b, start_ts=1764000000.0)
        for _ in range(10):
            assert g_a.next_packet().channels == g_b.next_packet().channels

    def test_fault_seed_does_not_alter_healthy_components(self):
        cfg_h = VirtualMachineConfig(machine_id="m", seed=42, noise_seed=42, phase_seed=42)
        cfg_f = VirtualMachineConfig(
            machine_id="m", seed=42, noise_seed=42, phase_seed=42, fault_seed=999,
            faults=[FaultConfig(fault_type="inner_race", onset_s=0.5, severity=0.85, seed=999)],
        )
        g_h = VirtualMachineGenerator(cfg_h, start_ts=1764000000.0)
        g_f = VirtualMachineGenerator(cfg_f, start_ts=1764000000.0)
        for _ in range(5):  # before onset_s=0.5
            assert g_h.next_packet().channels == g_f.next_packet().channels
        assert (g_h._phases == g_f._phases).all()


def test_multi_machine_runner_keeps_each_machines_packets_in_order(monkeypatch):
    """A shared queue used to let two consumers ingest one machine's packets concurrently and out of order."""
    import time as _time
    import uuid as _uuid

    from fastapi.testclient import TestClient

    from app.ingest import validation
    from app.main import app
    from app.virtual_lab.models import VirtualMachineConfig
    from app.virtual_lab.runner import VirtualLabRunner

    seen: list[bool] = []
    orig = validation.ValidationState._check_locked

    def spy(self, ts, ch):
        out = orig(self, ts, ch)
        seen.append(out[2])
        return out

    monkeypatch.setattr(validation.ValidationState, "_check_locked", spy)
    cfgs = [VirtualMachineConfig(machine_id=f"order_{_uuid.uuid4().hex[:6]}", sample_hz=10.0, seed=i) for i in range(5)]
    with TestClient(app) as client:
        summary = VirtualLabRunner(cfgs, scenario_name="order", seed=1, client=client, start_ts=_time.time()).run(duration_s=6.0, realtime=False)
    assert summary.accepted_packets == 5 * 60
    assert len(seen) == 300 and not any(seen), f"{sum(seen)} packets arrived out of order"
