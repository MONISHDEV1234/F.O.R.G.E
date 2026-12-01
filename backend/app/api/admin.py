"""api/admin.py — Simulator override & engineer control endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.connectors.simulator import get_simulator

router = APIRouter()


class SimulatorOverrideRequest(BaseModel):
    machine_id: str = "cnc_mill_01"
    overrides: dict[str, float]


@router.post("/simulator/override", summary="Override simulator sensor channels (Engineer drawer)")
def set_simulator_override(req: SimulatorOverrideRequest) -> dict:
    sim = get_simulator()
    sim.set_overrides(req.machine_id, req.overrides)
    return {"status": "ok", "machine_id": req.machine_id, "overrides": req.overrides}


@router.post("/simulator/clear", summary="Clear manual simulator overrides")
def clear_simulator_override(machine_id: str = "cnc_mill_01") -> dict:
    sim = get_simulator()
    sim.clear_overrides(machine_id)
    sim.set_fault(machine_id, "nominal")
    return {"status": "ok", "machine_id": machine_id}
