"""app/api/machines.py — Machine list and per-machine health + part summary endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.ml.baseline import baseline_engine
from app.services.health_service import list_machines

router = APIRouter()


@router.get("", summary="List all registered machines with live health summary")
def get_machines() -> dict:
    machines = list_machines()
    enriched = []
    for m in machines:
        summary = baseline_engine.get_machine_summary(m["machine_id"], m["baseline_state"], m.get("machine_type"))
        enriched.append({**m, **summary})
    return {"machines": enriched}


@router.get("/{machine_id}", summary="Get machine details and per-part health")
def get_machine(machine_id: str) -> dict:
    machines = {m["machine_id"]: m for m in list_machines()}
    if machine_id not in machines:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine '{machine_id}' not found",
        )
    m = machines[machine_id]
    summary = baseline_engine.get_machine_summary(machine_id, m["baseline_state"], m.get("machine_type"))
    return {**m, **summary}
