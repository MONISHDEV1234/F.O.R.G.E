"""
app/virtual_lab — Deterministic software-only Virtual Sensor Laboratory.

Generates physics-inspired synthetic machine telemetry and routes it through
FORGE's real /api/ingest pipeline without bypassing validation or ML scoring.
"""

from app.virtual_lab.models import (
    FAULT_TYPES,
    FAILURE_TYPES,
    FaultConfig,
    GeneratedPacket,
    OperatingTransition,
    RunSummary,
    SensorFailureConfig,
    VirtualMachineConfig,
)
from app.virtual_lab.runner import VirtualLabRunner
from app.virtual_lab.scenarios import SCENARIOS, build_scenario
from app.virtual_lab.signals import VirtualMachineGenerator

__all__ = [
    "FAULT_TYPES",
    "FAILURE_TYPES",
    "FaultConfig",
    "GeneratedPacket",
    "OperatingTransition",
    "RunSummary",
    "SCENARIOS",
    "SensorFailureConfig",
    "VirtualLabRunner",
    "VirtualMachineConfig",
    "VirtualMachineGenerator",
    "build_scenario",
]
