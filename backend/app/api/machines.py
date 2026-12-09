"""app/api/machines.py — Machine list and per-machine health + part summary endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.security import admin_guard, engineer_guard
from app.ml.baseline import baseline_engine
from app.services import health_service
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


class MachineUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)


def _not_found(machine_id: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Machine '{machine_id}' not found")


@router.patch("/{machine_id}", summary="Rename a machine (engineer)", dependencies=[Depends(engineer_guard)])
def update_machine(machine_id: str, req: MachineUpdate) -> dict:
    if machine_id not in {m["machine_id"] for m in list_machines()}:
        raise _not_found(machine_id)
    health_service.rename_machine(machine_id, req.display_name.strip())
    return get_machine(machine_id)


@router.post(
    "/{machine_id}/relearn",
    summary="Discard the learned baseline and learn a new one (engineer)",
    dependencies=[Depends(engineer_guard)],
)
def relearn_machine(machine_id: str) -> dict:
    from app.api.stream import invalidate_replay

    try:
        health_service.relearn_machine(machine_id)
    except LookupError:
        raise _not_found(machine_id)
    invalidate_replay(machine_id)
    return {"status": "collecting", "machine_id": machine_id}


@router.delete("/{machine_id}", summary="Unregister a machine (admin)", dependencies=[Depends(admin_guard)])
def delete_machine(
    machine_id: str,
    purge_data: bool = Query(default=False, description="Also delete its telemetry, risk history, alerts and work orders"),
) -> dict:
    from app.connectors.simulator import get_simulator

    if get_simulator().feeds(machine_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"'{machine_id}' is fed by the built-in simulator and would re-register at once; "
            "set FORGE_SIMULATOR=0 to remove it",
        )
    try:
        deleted = health_service.delete_machine(machine_id, purge_data=purge_data)
    except LookupError:
        raise _not_found(machine_id)
    from app.api.stream import invalidate_replay

    invalidate_replay(machine_id)
    return {"deleted": machine_id, "purged_rows": deleted}


@router.post(
    "/{machine_id}/learn-operating-point",
    summary="Learn the machine's current operating point (engineer; only while it runs normally)",
    dependencies=[Depends(engineer_guard)],
)
def learn_operating_point(machine_id: str) -> dict:
    machines = {m["machine_id"]: m for m in list_machines()}
    if machine_id not in machines:
        raise _not_found(machine_id)
    out = baseline_engine.learn_operating_point(machine_id, machines[machine_id].get("machine_type") or "cnc_mill")
    if not out["learned"] and not out["waiting"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No part is at an unlearned operating point")
    return {"machine_id": machine_id, **out}
