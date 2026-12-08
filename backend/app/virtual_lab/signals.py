"""
Deterministic physics-inspired vibration & machine telemetry signal generator.

Important: These are synthetic signals for software validation, NOT validated
physical bearing or machine simulations.
"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np

from app.virtual_lab.models import (
    FaultConfig,
    GeneratedPacket,
    OperatingTransition,
    SensorFailureConfig,
    VirtualMachineConfig,
)


class VirtualMachineGenerator:
    """
    Generates deterministic multi-channel telemetry for one virtual machine.

    Two instances with identical VirtualMachineConfig and seed produce
    bit-for-bit identical signal sequences.
    """

    def __init__(self, config: VirtualMachineConfig, start_ts: float = 1764000000.0) -> None:
        self.config = config
        self.start_ts = float(start_ts)
        eff_phase_seed = config.seed if config.phase_seed is None else config.phase_seed
        eff_noise_seed = config.seed if config.noise_seed is None else config.noise_seed
        self._phase_rng = np.random.default_rng(np.random.SeedSequence([abs(int(eff_phase_seed)), 101]))
        self._noise_rng = np.random.default_rng(np.random.SeedSequence([abs(int(eff_noise_seed)), 202]))
        self._rng = self._noise_rng  # backward-compatible alias for noise stream
        self._fault_timing_rngs: dict[int, np.random.Generator] = {}
        self._fault_amp_rngs: dict[int, np.random.Generator] = {}
        for i, f in enumerate(config.faults):
            f_master = f.seed if (config.fault_seed is None or f.seed != 42) else config.fault_seed
            self._fault_timing_rngs[i] = np.random.default_rng(np.random.SeedSequence([abs(int(f_master)), i, 301]))
            self._fault_amp_rngs[i] = np.random.default_rng(np.random.SeedSequence([abs(int(f_master)), i, 302]))
        self._seq = 0
        self._last_ts: float | None = None
        self._stuck_values: dict[str, float] = {}
        self._phases = self._phase_rng.uniform(0.0, 2.0 * math.pi, size=6)

    def _operating_point(self, elapsed_s: float) -> tuple[float, float]:
        """Compute (rpm, load) at elapsed_s applying configured transitions."""
        rpm = self.config.rpm
        load = self.config.load
        if self.config.operating_state == "stopped":
            return 0.0, 0.0
        if self.config.operating_state == "idle":
            rpm = min(rpm, 600.0)
            load = min(load, 0.1)

        for tr in self.config.transitions:
            if elapsed_s < tr.start_s:
                continue
            span = max(1e-6, tr.end_s - tr.start_s)
            if elapsed_s <= tr.end_s:
                alpha = (elapsed_s - tr.start_s) / span
            elif tr.restore_after_s is not None and elapsed_s >= tr.restore_after_s:
                r_span = max(1e-6, tr.restore_duration_s)
                r_alpha = min(1.0, (elapsed_s - tr.restore_after_s) / r_span)
                alpha = 1.0 - r_alpha
            else:
                alpha = 1.0

            if tr.target_rpm is not None:
                rpm = rpm + alpha * (tr.target_rpm - rpm)
            if tr.target_load is not None:
                load = load + alpha * (tr.target_load - load)
        return max(0.0, rpm), max(0.0, load)

    def _active_faults(self, elapsed_s: float) -> list[tuple[int, FaultConfig, float]]:
        """Return active faults as (index, config, effective_severity)."""
        active: list[tuple[int, FaultConfig, float]] = []
        for idx, fc in enumerate(self.config.faults):
            if fc.fault_type == "healthy" or fc.severity <= 0.0:
                continue
            if elapsed_s < fc.onset_s:
                continue
            if fc.duration_s is not None and elapsed_s > (fc.onset_s + fc.duration_s):
                continue
            dt_on = elapsed_s - fc.onset_s
            if fc.ramp_s > 0.0 and dt_on < fc.ramp_s:
                eff = fc.severity * (dt_on / fc.ramp_s)
            else:
                eff = fc.severity
            if eff > 0.0:
                active.append((idx, fc, eff))
        return active

    def _active_failures(self, elapsed_s: float) -> list[SensorFailureConfig]:
        out: list[SensorFailureConfig] = []
        for sf in self.config.sensor_failures:
            if sf.start_s <= elapsed_s <= (sf.start_s + sf.duration_s):
                out.append(sf)
        return out

    def _synthesize_waveform(
        self,
        elapsed_s: float,
        rpm: float,
        load: float,
        active_faults: list[tuple[int, FaultConfig, float]],
        noise_mult: float,
    ) -> np.ndarray:
        """Synthesize a short vibration waveform window to derive RMS & crest factor."""
        fs = self.config.internal_fs_hz
        n_samples = max(64, int(round(fs / max(1.0, self.config.sample_hz))))
        t = elapsed_s + np.arange(n_samples, dtype=np.float64) / fs
        f_rot = rpm / 60.0

        # Baseline: rotational fundamental + 2x/3x harmonics + load scaling + slow drift + noise
        drift = 1.0 + (self.config.drift_per_min * (elapsed_s / 60.0))
        load_gain = 1.0 + 0.35 * load
        base_amp = self.config.baseline_amplitude * load_gain * drift

        sig = (
            base_amp * 0.75 * np.sin(2.0 * math.pi * f_rot * t + self._phases[0])
            + base_amp * 0.25 * np.sin(2.0 * math.pi * (2.0 * f_rot) * t + self._phases[1])
            + base_amp * 0.10 * np.sin(2.0 * math.pi * (3.0 * f_rot) * t + self._phases[2])
        )
        # Optional subtle amplitude modulation from load
        if load > 0.0:
            sig *= 1.0 + 0.05 * load * np.sin(2.0 * math.pi * 0.5 * f_rot * t)

        # Background broadband noise (isolated noise stream)
        sig += self._noise_rng.normal(0.0, self.config.noise_level * noise_mult * (1.0 + 0.2 * load), size=n_samples)

        # Apply documented synthetic fault transformations (isolated timing + amplitude streams)
        for idx, fc, sev in active_faults:
            trng = self._fault_timing_rngs[idx]
            arng = self._fault_amp_rngs[idx]
            if fc.fault_type == "inner_race":
                # Periodic impulse train at ~5.4x f_rot modulated at 1x f_rot (load-zone passage)
                bpfi = max(1.0, 5.4 * f_rot)
                jitter = float(trng.uniform(-0.015, 0.015))
                amp_mod = float(np.clip(arng.normal(1.0, 0.04), 0.85, 1.15))
                phase = (t * bpfi + jitter) % 1.0
                impulses = np.exp(-phase * 18.0) * (1.0 + 0.6 * np.sin(2.0 * math.pi * f_rot * t))
                sig += sev * amp_mod * 2.4 * impulses * np.sin(2.0 * math.pi * 620.0 * t)
            elif fc.fault_type == "outer_race":
                # Stationary periodic impulse train at ~3.6x f_rot
                bpfo = max(1.0, 3.6 * f_rot)
                jitter = float(trng.uniform(-0.015, 0.015))
                amp_mod = float(np.clip(arng.normal(1.0, 0.04), 0.85, 1.15))
                phase = (t * bpfo + jitter) % 1.0
                impulses = np.exp(-phase * 16.0)
                sig += sev * amp_mod * 2.2 * impulses * np.sin(2.0 * math.pi * 540.0 * t)
            elif fc.fault_type == "ball_defect":
                # Ball spin impulses at ~2.3x f_rot with cage modulation (~0.4x f_rot)
                bsf = max(1.0, 2.3 * f_rot)
                jitter = float(trng.uniform(-0.015, 0.015))
                amp_mod = float(np.clip(arng.normal(1.0, 0.04), 0.85, 1.15))
                phase = (t * bsf + jitter) % 1.0
                impulses = np.exp(-phase * 15.0) * (1.0 + 0.4 * np.sin(2.0 * math.pi * 0.4 * f_rot * t))
                sig += sev * amp_mod * 2.0 * impulses * np.sin(2.0 * math.pi * 480.0 * t)
            elif fc.fault_type == "shaft_imbalance":
                # 1x rotational frequency growth proportional to severity * (f_rot / 50)^2
                speed_scale = max(0.2, (f_rot / 53.33) ** 2)
                phase_jit = float(trng.uniform(-0.02, 0.02))
                amp_mod = float(np.clip(arng.normal(1.0, 0.02), 0.90, 1.10))
                sig += sev * amp_mod * 1.4 * speed_scale * np.sin(2.0 * math.pi * f_rot * t + 0.3 + phase_jit)
            elif fc.fault_type == "misalignment":
                # Elevated 2x and 3x harmonics
                phase_jit = float(trng.uniform(-0.02, 0.02))
                amp_mod = float(np.clip(arng.normal(1.0, 0.02), 0.90, 1.10))
                sig += sev * amp_mod * 1.1 * np.sin(2.0 * math.pi * (2.0 * f_rot) * t + 0.7 + phase_jit)
                sig += sev * amp_mod * 0.7 * np.sin(2.0 * math.pi * (3.0 * f_rot) * t + 1.1 + phase_jit)
            elif fc.fault_type == "mechanical_looseness":
                # Sub-harmonic (0.5x) + harmonic comb + elevated variance
                phase_jit = float(trng.uniform(-0.02, 0.02))
                sig += sev * 0.8 * np.sin(2.0 * math.pi * (0.5 * f_rot) * t + phase_jit)
                for h in (1.0, 2.0, 3.0, 4.0):
                    sig += sev * (0.5 / h) * np.sin(2.0 * math.pi * (h * f_rot) * t + phase_jit)
                sig += arng.normal(0.0, sev * 0.25, size=n_samples)
            elif fc.fault_type == "transient_shock":
                # High-amplitude damped impulse near window start
                tau = max(0.002, n_samples / fs * 0.08)
                t_jit = float(trng.uniform(0.0, 0.002))
                amp_mod = float(np.clip(arng.normal(1.0, 0.05), 0.85, 1.15))
                t_rel = np.maximum(0.0, (t - t[0]) - t_jit)
                sig += sev * amp_mod * 4.0 * np.exp(-t_rel / tau) * np.sin(2.0 * math.pi * 750.0 * t_rel)

        return sig

    def next_packet(self) -> GeneratedPacket | None:
        """
        Advance one sample period (1 / sample_hz) and return a GeneratedPacket,
        or None if a 'disconnect' sensor failure is currently active.
        """
        dt = 1.0 / max(0.1, self.config.sample_hz)
        elapsed_s = self._seq * dt
        ts = round(self.start_ts + elapsed_s, 6)
        self._seq += 1

        failures = self._active_failures(elapsed_s)
        failure_names = [f.failure_type for f in failures]
        if any(f.failure_type == "disconnect" for f in failures):
            return None

        rpm, load = self._operating_point(elapsed_s)
        active_faults = self._active_faults(elapsed_s)
        noise_mult = max((f.noise_multiplier for f in failures if f.failure_type == "excessive_noise"), default=1.0)

        sig = self._synthesize_waveform(elapsed_s, rpm, load, active_faults, noise_mult)
        rms = float(np.sqrt(np.mean(sig ** 2)))
        peak = float(np.max(np.abs(sig)))
        crest = peak / max(rms, 1e-9)

        # Coupled machine channels within cnc_mill.json & CHANNEL_RANGES
        motor_vib = float(rms * 0.70 + abs(self._rng.normal(0.0, self.config.noise_level * 0.4)))
        axis_vib = float(rms * 0.50 + abs(self._rng.normal(0.0, self.config.noise_level * 0.3)))
        tool_vib = float(rms * 0.60 + abs(self._rng.normal(0.0, self.config.noise_level * 0.4)))
        for _, fc, sev in active_faults:
            if fc.fault_type == "misalignment":
                motor_vib += sev * 0.45
                axis_vib += sev * 0.30

        channels: dict[str, float] = {
            "spindle_vib_rms": round(min(99.9, max(0.0, rms)), 5),
            "spindle_vib_crest": round(min(49.9, max(0.0, crest)), 4),
            "rpm": round(min(29999.0, max(0.0, rpm + float(self._rng.normal(0.0, 5.0)))), 2),
            "load_pct": round(min(199.0, max(0.0, 100.0 * load + float(self._rng.normal(0.0, 0.3)))), 2),
            "motor_current": round(max(0.0, 7.5 + 8.0 * load + float(self._rng.normal(0.0, 0.15))), 3),
            "motor_temp": round(52.0 + 18.0 * load + float(self._rng.normal(0.0, 0.25)), 2),
            "motor_vib_rms": round(min(99.9, max(0.0, motor_vib)), 5),
            "feed_force": round(max(0.0, 320.0 + 300.0 * load + float(self._rng.normal(0.0, 8.0))), 2),
            "axis_vib_rms": round(min(99.9, max(0.0, axis_vib)), 5),
            "position_error": round(0.01 + 0.005 * load + abs(float(self._rng.normal(0.0, 0.002))), 5),
            "coolant_flow": round(max(0.0, 12.5 - 0.5 * load + float(self._rng.normal(0.0, 0.1))), 3),
            "coolant_temp": round(22.0 + 3.0 * load + float(self._rng.normal(0.0, 0.1)), 2),
            "coolant_pressure": round(max(0.0, 3.2 + float(self._rng.normal(0.0, 0.05))), 3),
            "cutting_force": round(max(0.0, 220.0 + 250.0 * load + float(self._rng.normal(0.0, 6.0))), 2),
            "tool_vib_rms": round(min(99.9, max(0.0, tool_vib)), 5),
            "tool_temp": round(65.0 + 35.0 * load + float(self._rng.normal(0.0, 1.0)), 2),
            "power_draw": round(max(0.0, 4.5 + 5.5 * load + float(self._rng.normal(0.0, 0.1))), 3),
            "cabinet_temp": round(35.0 + 5.0 * load + float(self._rng.normal(0.0, 0.2)), 2),
            "voltage_ripple": round(max(0.0, 0.12 + 0.05 * load + float(self._rng.normal(0.0, 0.01))), 4),
        }

        if self.config.axes >= 2:
            channels["spindle_vib_y"] = round(min(99.9, max(0.0, rms * 0.92 + float(self._rng.normal(0.0, 0.01)))), 5)
        if self.config.axes >= 3:
            channels["spindle_vib_z"] = round(min(99.9, max(0.0, rms * 0.85 + float(self._rng.normal(0.0, 0.01)))), 5)

        # Apply sensor-level failures
        for sf in failures:
            if sf.failure_type == "missing_samples":
                for ch in sf.affected_channels:
                    channels.pop(ch, None)
            elif sf.failure_type == "stuck_sensor":
                for ch in sf.affected_channels:
                    if ch in channels:
                        if ch not in self._stuck_values:
                            self._stuck_values[ch] = channels[ch]
                        channels[ch] = self._stuck_values[ch]
            elif sf.failure_type == "non_finite":
                val = {"nan": float("nan"), "inf": float("inf"), "-inf": float("-inf")}.get(
                    sf.non_finite_value, float("nan")
                )
                for ch in sf.affected_channels:
                    channels[ch] = val
            elif sf.failure_type == "delayed_packet":
                ts = round(ts - sf.delay_s, 6)
            elif sf.failure_type == "out_of_order":
                ts = round(ts - sf.hard_ooo_lag_s, 6)
            elif sf.failure_type == "duplicate_ts" and self._last_ts is not None:
                ts = self._last_ts

        if "duplicate_ts" not in failure_names:
            self._last_ts = ts

        if active_faults:
            top_fault = max(active_faults, key=lambda x: x[2])
            gt_fault = top_fault[1].fault_type
            gt_sev = round(top_fault[2], 4)
        else:
            gt_fault = "healthy"
            gt_sev = 0.0

        return GeneratedPacket(
            machine_id=self.config.machine_id,
            device_id=self.config.device_id,
            ts=ts,
            seq=self._seq - 1,
            elapsed_s=round(elapsed_s, 4),
            channels=channels,
            ground_truth_fault=gt_fault,
            ground_truth_severity=gt_sev,
            active_failures=failure_names,
            rpm=round(rpm, 2),
            load=round(load, 4),
        )

    def generate_steps(self, n_steps: int) -> Iterable[GeneratedPacket | None]:
        for _ in range(n_steps):
            yield self.next_packet()
