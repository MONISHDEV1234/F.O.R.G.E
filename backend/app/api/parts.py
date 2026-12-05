"""app/api/parts.py — Per-part health, attribution, NAMUR, and sensor details."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.ml.baseline import baseline_engine
from app.services.health_service import list_machines

router = APIRouter()


@router.get(
    "/{machine_id}",
    summary="List all parts and their live health, NAMUR status, and attribution",
)
def list_parts(machine_id: str) -> dict:
    machines = {m["machine_id"]: m for m in list_machines()}
    if machine_id not in machines:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine '{machine_id}' not found",
        )
    m = machines[machine_id]
    summary = baseline_engine.get_machine_summary(machine_id, m["baseline_state"], m.get("machine_type"))
    return {
        "machine_id": machine_id,
        "baseline_state": m["baseline_state"],
        "baseline_pct": m["baseline_pct"],
        "baseline_coverage": summary.get("baseline_coverage"),
        "data_source": summary.get("data_source", "simulated"),
        "parts": summary["parts"],
    }


@router.get(
    "/{machine_id}/{part_id}",
    summary="Get live health, NAMUR status, and Z-score attribution for a part",
)
def get_part(machine_id: str, part_id: str) -> dict:
    machines = {m["machine_id"]: m for m in list_machines()}
    if machine_id not in machines:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine '{machine_id}' not found",
        )
    m = machines[machine_id]
    detail = baseline_engine.get_part_detail(machine_id, part_id, m["baseline_state"], m.get("machine_type"))
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Part '{part_id}' not found on machine '{machine_id}'",
        )
    return {"machine_id": machine_id, "baseline_state": m["baseline_state"], **detail}
