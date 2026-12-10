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
    "load_pct":          {"base": 40.0, "noise": 0.5},   # commanded spindle load (operating point)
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

    def __init__(self, machine_id: str, profile: dict, device_key: str, machine_type: str = "cnc_mill"):
        self.machine_id = machine_id
        self.machine_type = machine_type
        self.profile = profile
        self.device_key = device_key
        self.fault_mode: str = "nominal"
        self.stopped = False
        self._fault_progress: float = 0.0  # 0→1 over time for gradual faults
        self._manual_overrides: dict[str, float] = {}
        self._phases: dict[str, float] = {ch: random.uniform(0, 2 * math.pi) for ch in profile}

    def set_fault(self, mode: str) -> None:
        """Toggle fault injection mode."""
        valid = (
            "nominal",
            "bearing_fault",
            "thermal_fault",
            "overheating",
            "electrical_overload",
            "coolant_loss",
            "tool_wear",
            "unbalance",
            "misalignment",
        )
        if mode not in valid:
            raise ValueError(f"Unknown fault mode: {mode}")
        self.fault_mode = mode
        self._fault_progress = 0.0
        log.info("[%s] Fault mode → %s", self.machine_id, mode)

    def set_overrides(self, overrides: dict[str, float]) -> None:
        """Apply manual sensor overrides (from Advanced/Engineer drawer)."""
        self._manual_overrides.update(overrides)

    def clear_overrides(self) -> None:
        self._manual_overrides.clear()

    def _channel_value(self, ch: str, t: float) -> float:
        if ch in self._manual_overrides:
            return max(0.0, float(self._manual_overrides[ch]))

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
        elif self.fault_mode in ("thermal_fault", "overheating"):
            if ch == "motor_temp":
                value += p * 45.0
            elif ch == "cabinet_temp":
                value += p * 35.0
            elif ch == "motor_current":
                value += p * 4.5
        elif self.fault_mode == "electrical_overload":
            if ch == "power_draw":
                value += p * 8.5
            elif ch == "voltage_ripple":
                value += p * 1.4
            elif ch == "motor_current":
                value += p * 7.5
        elif self.fault_mode == "coolant_loss":
            if ch == "coolant_flow":
                value = max(0.2, value - p * 10.5)
            elif ch == "coolant_pressure":
                value = max(0.1, value - p * 2.8)
            elif ch == "coolant_temp":
                value += p * 22.0
        elif self.fault_mode == "tool_wear":
            if ch == "cutting_force":
                value += p * 220.0
            elif ch == "tool_vib_rms":
                value += p * 0.55
            elif ch == "tool_temp":
                value += p * 95.0
        elif self.fault_mode in ("unbalance", "misalignment"):
            if ch == "motor_vib_rms":
                value += p * 1.2

        return max(0.0, value)  # never below 0

    def tick(self, t: float) -> dict[str, float]:
        """Generate one sample at time t, advancing fault progress."""
        if self.fault_mode != "nominal":
            self._fault_progress = min(1.0, self._fault_progress + 0.05)  # ~2 s to full fault at 10 Hz
        return {ch: self._channel_value(ch, t) for ch in self.profile}


# ── Connector ──────────────────────────────────────────────────────────────────

def _varied_profile(seed: int, spread: float) -> dict:
    """A machine's own operating point. Seeded so it is the same after every restart;
    otherwise a saved baseline would no longer match the machine it was learned on."""
    rng = random.Random(seed)
    return {k: {**v, "base": v["base"] * rng.uniform(1 - spread, 1 + spread)} for k, v in DEFAULT_PROFILE.items()}


# A heavier 5-axis machining center runs faster and draws more than the compact mill.
_CENTER_SCALE = {"rpm": 2.2, "motor_current": 1.5, "feed_force": 1.4, "cutting_force": 1.3, "power_draw": 2.0,
                 "coolant_flow": 1.6, "coolant_pressure": 1.4, "motor_temp": 1.05, "cabinet_temp": 1.05}


def profile_for(machine_type: str, seed: int) -> dict:
    """Operating point for a newly created simulated machine (seeded: stable across restarts)."""
    if machine_type == "machining_center_5ax":
        base = {k: {**v, "base": v["base"] * _CENTER_SCALE.get(k, 1.0), "noise": v["noise"] * _CENTER_SCALE.get(k, 1.0)}
                for k, v in DEFAULT_PROFILE.items()}
        rng = random.Random(seed)
        return {k: {**v, "base": v["base"] * rng.uniform(0.94, 1.06)} for k, v in base.items()}
    return _varied_profile(seed=seed, spread=0.08)


MACHINES: dict[str, dict] = {
    "cnc_mill_01": DEFAULT_PROFILE,
    "cnc_mill_02": _varied_profile(seed=2, spread=0.08),
    "cnc_mill_03": _varied_profile(seed=3, spread=0.10),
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

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads) and not self._stop_event.is_set()

    def feeds(self, machine_id: str) -> bool:
        """True if the running simulator is generating data for this machine."""
        return self.running and machine_id in self._simulators

    def set_fault(self, machine_id: str, mode: str) -> None:
        if machine_id in self._simulators:
            self._simulators[machine_id].set_fault(mode)

    def set_overrides(self, machine_id: str, overrides: dict[str, float]) -> None:
        if machine_id in self._simulators:
            self._simulators[machine_id].set_overrides(overrides)

    def clear_overrides(self, machine_id: str) -> None:
        if machine_id in self._simulators:
            self._simulators[machine_id].clear_overrides()

    def add_machine(self, machine_id: str, machine_type: str, seed: int = 0) -> bool:
        """Start simulating one more machine (a digital twin chosen in the UI). False if already fed."""
        if machine_id in self._simulators:
            return False
        sim = MachineSimulator(machine_id, profile_for(machine_type, seed), self._device_key, machine_type)
        self._simulators[machine_id] = sim
        self._stop_event.clear()
        t = threading.Thread(target=self._run_machine, args=(sim,), daemon=True, name=f"sim-{machine_id}")
        t.start()
        self._threads.append(t)
        return True

    def remove_machine(self, machine_id: str) -> bool:
        """Stop feeding a machine added with add_machine."""
        sim = self._simulators.pop(machine_id, None)
        if sim is None:
            return False
        sim.stopped = True
        return True

    def is_builtin(self, machine_id: str) -> bool:
        return machine_id in MACHINES

    def start(self) -> None:
        self._stop_event.clear()
        for mid, sim in list(self._simulators.items()):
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

        while not self._stop_event.is_set() and not sim.stopped:
            now = time.monotonic()
            if now >= next_tick:
                ts = time.time()
                channels = sim.tick(ts)
                try:
                    packet = IngestPacket(
                        machine_id=sim.machine_id,
                        device_id="simulator",
                        machine_type=sim.machine_type,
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
