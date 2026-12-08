"""
app/ml/registry.py — Machine & part registry loaded from config/machines/<type>.json.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config" / "machines"


@dataclass(frozen=True)
class PartSpec:
    """Definition of a single machine part from config/machines/*.json."""

    id: str
    label: str
    mesh: str
    sensors: tuple[str, ...]
    fault_modes: tuple[str, ...]
    recommendations: dict[str, str]
    data_source: str
    camera: dict


@dataclass(frozen=True)
class MachineSpec:
    """Definition of a machine type and its parts."""

    machine_type: str
    display_name: str
    parts: tuple[PartSpec, ...]
    sensor_to_part: dict[str, str]
    # channel -> tolerance; empty = no operating-point tracking (single baseline per part)
    operating_channels: dict[str, float] = field(default_factory=dict)


@lru_cache(maxsize=16)
def load_machine_spec(machine_type: str = "cnc_mill") -> MachineSpec:
    """Load and cache a machine specification JSON."""
    cfg_path = CONFIG_DIR / f"{machine_type}.json"
    if not cfg_path.exists():
        raise FileNotFoundError(f"Machine config not found: {cfg_path}")

    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    parts: list[PartSpec] = []
    sensor_to_part: dict[str, str] = {}

    for p in raw.get("parts", []):
        sensors = tuple(p.get("sensors", []))
        part = PartSpec(
            id=p["id"],
            label=p["label"],
            mesh=p.get("mesh", p["id"]),
            sensors=sensors,
            fault_modes=tuple(p.get("fault_modes", [])),
            recommendations=dict(p.get("recommendations", {})),
            data_source=p.get("data_source", "simulated"),
            camera=p.get("camera", {}),
        )
        parts.append(part)
        for s in sensors:
            sensor_to_part[s] = part.id

    return MachineSpec(
        machine_type=raw.get("machine_type", machine_type),
        display_name=raw.get("display_name", machine_type),
        parts=tuple(parts),
        sensor_to_part=sensor_to_part,
        operating_channels={str(k): float(v) for k, v in (raw.get("operating_channels") or {}).items() if float(v) > 0},
    )


def available_machine_types() -> list[str]:
    """Machine types that have a config/machines/<type>.json definition."""
    return sorted(p.stem for p in CONFIG_DIR.glob("*.json"))


def get_part_spec(machine_type: str, part_id: str) -> PartSpec | None:
    """Return PartSpec for a part_id, or None if not found."""
    spec = load_machine_spec(machine_type)
    for p in spec.parts:
        if p.id == part_id:
            return p
    return None
