"""Reusable Virtual Sensor Laboratory scenarios (Scenarios A-G)."""

from __future__ import annotations

from app.virtual_lab.models import (
    FaultConfig,
    OperatingTransition,
    SensorFailureConfig,
    VirtualMachineConfig,
)

SCENARIOS: tuple[str, ...] = (
    "healthy_baseline",
    "load_transition",
    "rpm_transition",
    "bearing_fault",
    "multi_machine",
    "sensor_disconnect",
    "combined_robustness",
)


def build_scenario(
    name: str,
    *,
    seed: int = 42,
    rpm: float = 3200.0,
    load: float = 0.4,
    sample_hz: float = 10.0,
    duration_s: float = 12.0,
    machines: int = 1,
    fault_type: str = "inner_race",
    machine_ids: list[str] | None = None,
) -> list[VirtualMachineConfig]:
    """Build deterministic VirtualMachineConfig list for a named scenario."""
    if name not in SCENARIOS:
        raise ValueError(f"Unknown scenario '{name}'. Available: {SCENARIOS}")

    def mid(idx: int, default_name: str) -> str:
        if machine_ids and idx < len(machine_ids):
            return machine_ids[idx]
        return default_name

    if name == "healthy_baseline":
        return [
            VirtualMachineConfig(
                machine_id=mid(i, f"vlab_healthy_{i+1:02d}"),
                machine_name=f"Virtual Healthy Mill {i+1}",
                device_id=f"vlab_dev_{i+1:02d}",
                rpm=rpm,
                load=load,
                sample_hz=sample_hz,
                seed=seed + i,
            )
            for i in range(max(1, machines))
        ]

    if name == "load_transition":
        return [
            VirtualMachineConfig(
                machine_id=mid(0, "vlab_load_01"),
                machine_name="Virtual Load-Transition Mill",
                device_id="vlab_dev_01",
                rpm=rpm,
                load=0.25,
                sample_hz=sample_hz,
                seed=seed,
                transitions=[
                    OperatingTransition(
                        start_s=duration_s * 0.3,
                        end_s=duration_s * 0.55,
                        target_load=0.95,
                        restore_after_s=duration_s * 0.75,
                        restore_duration_s=max(1.0, duration_s * 0.15),
                    )
                ],
            )
        ]

    if name == "rpm_transition":
        return [
            VirtualMachineConfig(
                machine_id=mid(0, "vlab_rpm_01"),
                machine_name="Virtual RPM-Transition Mill",
                device_id="vlab_dev_01",
                rpm=1000.0,
                load=load,
                sample_hz=sample_hz,
                seed=seed,
                transitions=[
                    OperatingTransition(
                        start_s=duration_s * 0.25,
                        end_s=duration_s * 0.50,
                        target_rpm=2400.0,
                        restore_after_s=duration_s * 0.70,
                        restore_duration_s=max(1.0, duration_s * 0.15),
                    )
                ],
            )
        ]

    if name == "bearing_fault":
        ftype = fault_type if fault_type != "healthy" else "inner_race"
        return [
            VirtualMachineConfig(
                machine_id=mid(0, "vlab_fault_01"),
                machine_name="Virtual Faulted Mill",
                device_id="vlab_dev_01",
                rpm=rpm,
                load=load,
                sample_hz=sample_hz,
                seed=seed,
                faults=[
                    FaultConfig(
                        fault_type=ftype,
                        onset_s=duration_s * 0.35,
                        duration_s=duration_s * 0.45,
                        severity=0.85,
                        ramp_s=max(0.5, duration_s * 0.15),
                        seed=seed + 100,
                    )
                ],
            )
        ]

    if name == "multi_machine":
        n_m = max(3, machines)
        configs = [
            VirtualMachineConfig(
                machine_id=mid(0, "vlab_multi_healthy_01"),
                machine_name="Multi-1 Healthy",
                device_id="vlab_dev_01",
                rpm=rpm,
                load=0.35,
                sample_hz=sample_hz,
                seed=seed,
            ),
            VirtualMachineConfig(
                machine_id=mid(1, "vlab_multi_fault_02"),
                machine_name="Multi-2 Faulted",
                device_id="vlab_dev_02",
                rpm=rpm * 0.9,
                load=0.50,
                sample_hz=sample_hz,
                seed=seed + 1,
                faults=[
                    FaultConfig(
                        fault_type=fault_type if fault_type != "healthy" else "outer_race",
                        onset_s=duration_s * 0.4,
                        duration_s=duration_s * 0.5,
                        severity=0.90,
                        ramp_s=max(0.5, duration_s * 0.1),
                        seed=seed + 101,
                    )
                ],
            ),
            VirtualMachineConfig(
                machine_id=mid(2, "vlab_multi_load_03"),
                machine_name="Multi-3 Load Shift",
                device_id="vlab_dev_03",
                rpm=rpm * 1.1,
                load=0.25,
                sample_hz=sample_hz,
                seed=seed + 2,
                transitions=[
                    OperatingTransition(
                        start_s=duration_s * 0.3,
                        end_s=duration_s * 0.6,
                        target_load=0.90,
                        restore_after_s=duration_s * 0.8,
                        restore_duration_s=max(0.5, duration_s * 0.1),
                    )
                ],
            ),
        ]
        for extra in range(3, n_m):
            configs.append(
                VirtualMachineConfig(
                    machine_id=mid(extra, f"vlab_multi_extra_{extra+1:02d}"),
                    machine_name=f"Multi-{extra+1} Healthy",
                    device_id=f"vlab_dev_{extra+1:02d}",
                    rpm=rpm,
                    load=load,
                    sample_hz=sample_hz,
                    seed=seed + extra,
                )
            )
        return configs

    if name == "sensor_disconnect":
        return [
            VirtualMachineConfig(
                machine_id=mid(0, "vlab_disc_01"),
                machine_name="Virtual Disconnect Mill",
                device_id="vlab_dev_01",
                rpm=rpm,
                load=load,
                sample_hz=sample_hz,
                seed=seed,
                sensor_failures=[
                    SensorFailureConfig(
                        failure_type="disconnect",
                        start_s=duration_s * 0.35,
                        duration_s=max(1.0, duration_s * 0.25),
                    )
                ],
            )
        ]

    # combined_robustness
    return [
        VirtualMachineConfig(
            machine_id=mid(0, "vlab_comb_fault_01"),
            machine_name="Combined-1 Fault",
            device_id="vlab_dev_01",
            rpm=rpm,
            load=0.45,
            sample_hz=sample_hz,
            seed=seed,
            faults=[
                FaultConfig(
                    fault_type=fault_type if fault_type != "healthy" else "inner_race",
                    onset_s=duration_s * 0.4,
                    duration_s=duration_s * 0.4,
                    severity=0.85,
                    ramp_s=max(0.5, duration_s * 0.1),
                    seed=seed + 201,
                )
            ],
        ),
        VirtualMachineConfig(
            machine_id=mid(1, "vlab_comb_fail_02"),
            machine_name="Combined-2 Sensor Failure",
            device_id="vlab_dev_02",
            rpm=2800.0,
            load=0.40,
            sample_hz=sample_hz,
            seed=seed + 1,
            sensor_failures=[
                SensorFailureConfig(
                    failure_type="non_finite",
                    start_s=duration_s * 0.3,
                    duration_s=max(0.5, duration_s * 0.15),
                    affected_channels=("spindle_vib_rms",),
                    non_finite_value="nan",
                )
            ],
        ),
        VirtualMachineConfig(
            machine_id=mid(2, "vlab_comb_load_03"),
            machine_name="Combined-3 Load Shift",
            device_id="vlab_dev_03",
            rpm=3400.0,
            load=0.25,
            sample_hz=sample_hz,
            seed=seed + 2,
            transitions=[
                OperatingTransition(
                    start_s=duration_s * 0.3,
                    end_s=duration_s * 0.6,
                    target_load=0.90,
                )
            ],
        ),
    ]
