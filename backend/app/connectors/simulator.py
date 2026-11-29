"""
app/connectors/simulator.py — Physics-based CNC mill simulator connector.

Generates realistic telemetry for each machine profile at STREAM_HZ.
Fault injection modes (toggled at runtime via /api/admin):
  - 'nominal'       : all healthy
  - 'bearing_fault' : spindle vibration drifts up, crest factor spikes
  - 'thermal_fault' : motor / cabinet temps climb
  - 'tool_wear'     : cutting force + tool vibration increase slowly

Each machine runs in its own thread so they drift independently.
The simulator feeds the SAME ingest() function as a real edge node — no special path.
"""
from __future__ import annotations
import json
import logging
import math
import random
import threading
import time
from pathlib import Path
from app.connectors.base import BaseConnector
from app.core.config import settings

log = logging.getLogger("forge.simulator")

# ── Machine profile ────────────────────────────────────────────────────────────

DEFAULT_PROFILE = {
    "spindle_vib_rms":   {"base": 0.30, "noise": 0.02},
    "spindle_vib_crest": {"base": 2.80, "noise": 0.10},
    "rpm":               {"base": 3200, "noise": 20.0},
    "motor_current":     {"base": 11.5, "noise": 0.3},
    "motor_temp":        {"base": 62.0, "noise": 0.5},
    "motor_vib_rms":     {"base": 0.25, "noise": 0.02},
    "feed_force":        {"base": 480.0, "noise": 15.0},
    "axis_vib_rms":      {"base": 0.18, "noise": 0.01},
    "position_error":    {"base": 0.012, "noise": 0.003},
    "coolant_flow":      {"base": 12.5, "noise": 0.3},
    "coolant_temp":      {"base": 23.0, "noise": 0.2},
    "coolant_pressure":  {"base": 3.2,  "noise": 0.1},
    "cutting_force":     {"base": 320.0,"noise": 10.0},
    "tool_vib_rms":      {"base": 0.22, "noise": 0.02},
    "tool_temp":         {"base": 85.0, "noise": 2.0},
    "power_draw":        {"base": 7.2,  "noise": 0.2},
    "cabinet_temp":      {"base": 38.0, "noise": 0.5},
    "voltage_ripple":    {"base": 0.15, "noise": 0.02},
}


class MachineSimulator:
    """
    Single machine simulation state.
    Keeps per-channel phase/drift so each machine drifts independently.
    """

    def __init__(self, machine_id: str, profile: dict, device_key: str):
        self.machine_id = machine_id
        self.profile = profile
        self.device_key = device_key
        self.fault_mode: str = "nominal"
        self._fault_progress: float = 0.0  # 0→1 over time for gradual faults
        self._phases: dict[str, float] = {ch: random.uniform(0, 2 * math.pi) for ch in profile}

    def set_fault(self, mode: str) -> None:
        """Toggle fault injection mode: nominal | bearing_fault | thermal_fault | tool_wear"""
        if mode not in ("nominal", "bearing_fault", "thermal_fault", "tool_wear"):
            raise ValueError(f"Unknown fault mode: {mode}")
        self.fault_mode = mode
        self._fault_progress = 0.0
        log.info("[%s] Fault mode → %s", self.machine_id, mode)

    def _channel_value(self, ch: str, t: float) -> float:
        cfg = self.profile[ch]
        base = cfg["base"]
        noise = cfg["noise"]
        phase = self._phases[ch]
        # Slow sinusoidal drift + white noise
        drift = math.sin(2 * math.pi * t / 60.0 + phase) * noise * 0.5
        value = base + drift + random.gauss(0, noise * 0.3)

        # ── Fault injection ────────────────────────────────────────────────────
        p = self._fault_progress  # 0..1
        if self.fault_mode == "bearing_fault":
            if ch == "spindle_vib_rms":
                value += p * base * 2.5          # vib climbs to 3.5× baseline
            elif ch == "spindle_vib_crest":
                value += p * 6.0                  # crest spikes
        elif self.fault_mode == "thermal_fault":
            if ch in ("motor_temp", "cabinet_temp"):
                value += p * 80.0                 # temp climbs significantly
            if ch == "motor_current":
                value += p * 5.0
        elif self.fault_mode == "tool_wear":
            if ch == "cutting_force":
                value += p * 200.0
            elif ch == "tool_vib_rms":
                value += p * 0.4
            elif ch == "tool_temp":
                value += p * 100.0

        return max(0.0, value)  # never below 0

    def tick(self, t: float) -> dict[str, float]:
        """Generate one sample at time t, advancing fault progress."""
        if self.fault_mode != "nominal":
            self._fault_progress = min(1.0, self._fault_progress + 0.001)  # ~16 min to full fault
        return {ch: self._channel_value(ch, t) for ch in self.profile}


# ── Connector ──────────────────────────────────────────────────────────────────

MACHINES: dict[str, dict] = {
    "cnc_mill_01": DEFAULT_PROFILE,
    "cnc_mill_02": {k: {**v, "base": v["base"] * random.uniform(0.92, 1.08)} for k, v in DEFAULT_PROFILE.items()},
    "cnc_mill_03": {k: {**v, "base": v["base"] * random.uniform(0.90, 1.10)} for k, v in DEFAULT_PROFILE.items()},
}


class SimulatorConnector(BaseConnector):
    """
    Runs one thread per machine, calling ingest() at STREAM_HZ.
    Uses the first env device key for authentication.
    """

    def __init__(self):
        self._threads: list[threading.Thread] = []
        self._stop_event = threading.Event()
        # Pick the first device key from env
        keys = settings.parsed_device_keys()
        self._device_key = next(iter(keys)) if keys else "devkey-sim-001"
        self._simulators: dict[str, MachineSimulator] = {
            mid: MachineSimulator(mid, profile, self._device_key)
            for mid, profile in MACHINES.items()
        }

    @property
    def name(self) -> str:
        return "simulator"

    def set_fault(self, machine_id: str, mode: str) -> None:
        if machine_id in self._simulators:
            self._simulators[machine_id].set_fault(mode)

    def start(self) -> None:
        self._stop_event.clear()
        for mid, sim in self._simulators.items():
            t = threading.Thread(target=self._run_machine, args=(sim,), daemon=True, name=f"sim-{mid}")
            t.start()
            self._threads.append(t)
        log.info("SimulatorConnector started (%d machines at %d Hz)", len(self._simulators), settings.stream_hz)

    def stop(self) -> None:
        self._stop_event.set()
        log.info("SimulatorConnector stopping...")

    def _run_machine(self, sim: MachineSimulator) -> None:
        """Thread body: tick the simulator and call ingest() at STREAM_HZ."""
        from app.ingest.router import ingest as _ingest_fn
        from app.ingest.schemas import IngestPacket
        from app.ingest.device_keys import _hash_key, _valid_hashes

        # Register this key in the in-memory set for this thread
        _valid_hashes.add(_hash_key(sim.device_key))

        interval = 1.0 / settings.stream_hz
        next_tick = time.monotonic()

        while not self._stop_event.is_set():
            now = time.monotonic()
            if now >= next_tick:
                ts = time.time()
                channels = sim.tick(ts)
                try:
                    packet = IngestPacket(
                        machine_id=sim.machine_id,
                        device_id="simulator",
                        ts=ts,
                        channels=channels,
                    )
                    _ingest_fn(packet, _key=sim.device_key)
                except Exception as e:
                    log.debug("Simulator ingest error for %s: %s", sim.machine_id, e)
                next_tick += interval
            else:
                time.sleep(max(0, next_tick - now) * 0.9)


# Singleton
_connector: SimulatorConnector | None = None


def get_simulator() -> SimulatorConnector:
    global _connector
    if _connector is None:
        _connector = SimulatorConnector()
    return _connector
