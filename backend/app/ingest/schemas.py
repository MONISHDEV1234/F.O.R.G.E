"""
app/ingest/schemas.py — Pydantic v2 models for the ingest contract.

POST /api/ingest body:
{
  "machine_id": "cnc_mill_01",
  "device_id": "edge_node_1",
  "ts": 1764000000.250,
  "channels": { "spindle_vib_rms": 0.41, ... }
}
"""
from __future__ import annotations
import math
from typing import Annotated
from pydantic import BaseModel, Field, model_validator


# ── Channel value constraints ──────────────────────────────────────────────────
# Defined per physical channel.  Values outside range trigger a ValidationError
# and the packet is rejected (not silently clamped).
CHANNEL_RANGES: dict[str, tuple[float, float]] = {
    # Vibration (RMS, mm/s)
    "spindle_vib_rms": (0.0, 100.0),
    "motor_vib_rms":   (0.0, 100.0),
    "axis_vib_rms":    (0.0, 100.0),
    "tool_vib_rms":    (0.0, 100.0),
    # Crest factor (dimensionless)
    "spindle_vib_crest": (0.0, 50.0),
    # RPM
    "rpm": (0.0, 30_000.0),
    # Commanded/programmed spindle load (%), an operating-point channel
    "load_pct": (0.0, 200.0),
    # Current (A)
    "motor_current": (0.0, 500.0),
    # Temperatures (°C)
    "motor_temp":    (-20.0, 300.0),
    "coolant_temp":  (-10.0, 150.0),
    "tool_temp":     (-10.0, 800.0),
    "cabinet_temp":  (-10.0, 150.0),
    # Forces (N)
    "feed_force":    (0.0, 50_000.0),
    "cutting_force": (0.0, 50_000.0),
    # Position error (mm)
    "position_error": (-100.0, 100.0),
    # Coolant
    "coolant_flow":     (0.0, 500.0),   # L/min
    "coolant_pressure": (0.0, 100.0),   # bar
    # Electrical
    "power_draw":      (0.0, 500.0),    # kW
    "voltage_ripple":  (0.0, 50.0),     # V
}


class IngestPacket(BaseModel):
    """
    Exactly one ingest packet from any connector (simulator, edge node, CSV, MQTT).
    The ML layer must not know which connector produced a packet.
    """
    machine_id: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_\-]+$")]
    device_id:  Annotated[str, Field(min_length=1, max_length=64)]
    ts:         Annotated[float, Field(gt=0, description="Unix epoch seconds (sensor clock)")]
    channels:   Annotated[dict[str, float], Field(min_length=1, max_length=64)]
    # Optional: used only when this packet auto-registers a new machine
    # (must match a config/machines/<type>.json file). Defaults to cnc_mill.
    machine_type: Annotated[str | None, Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")] = None

    @model_validator(mode="after")
    def _validate_channels(self) -> "IngestPacket":
        if not math.isfinite(self.ts):
            raise ValueError("ts must be finite")
        bad: list[str] = []
        for name, value in self.channels.items():
            # Reject NaN / Inf
            if not math.isfinite(value):
                bad.append(f"{name}=non-finite({value})")
                continue
            # Reject known-bad ranges
            if name in CHANNEL_RANGES:
                lo, hi = CHANNEL_RANGES[name]
                if not (lo <= value <= hi):
                    bad.append(f"{name}={value} outside [{lo}, {hi}]")
        if bad:
            raise ValueError(f"Invalid channel values: {'; '.join(bad)}")
        return self


class IngestResponse(BaseModel):
    accepted: bool
    machine_id: str
    ts: float
    baseline_state: str          # 'collecting' | 'trained' | 'active'
    baseline_pct: float
    sensor_fault: bool           # True if flat-line detected on any channel
    sensor_fault_channels: list[str]
    out_of_order: bool           # True if ts arrived slightly out of order (accepted but logged)
    message: str
