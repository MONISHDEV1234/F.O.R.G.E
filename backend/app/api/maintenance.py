"""
app/api/maintenance.py — Maintenance work orders (backed by the maintenance_log table).

Flow:  pending --(engineer approves)--> approved --(anyone marks done)--> done
       pending --(engineer rejects)---> rejected
Completing a work order that was raised from an alert resolves that alert episode.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.db import execute, fetchall, fetchone
from app.core.security import ROLE_RANK, actor_name, auth_enabled, auth_guard
from app.ml.registry import get_part_spec
from app.services import alert_service

router = APIRouter()

STATUSES = ("pending", "approved", "done", "rejected")
PRIORITIES = ("low", "normal", "high", "urgent")
# transition -> minimum role
TRANSITIONS: dict[tuple[str, str], str] = {
    ("pending", "approved"): "engineer",
    ("pending", "rejected"): "engineer",
    ("approved", "done"): "operator",
    ("approved", "rejected"): "engineer",
}


class CreateWorkOrder(BaseModel):
    alert_id: int | None = None
    machine_id: str | None = Field(default=None, max_length=64)
    part_id: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    suggested: str | None = Field(default=None, max_length=4000)
    priority: str = "normal"
    notes: str | None = Field(default=None, max_length=4000)


class UpdateWorkOrder(BaseModel):
    status: str | None = None
    notes: str | None = Field(default=None, max_length=4000)
    priority: str | None = None


def _row(wo_id: int) -> dict:
    row = fetchone("SELECT * FROM maintenance_log WHERE id = ?", (wo_id,))
    if row is None:
        raise HTTPException(status_code=404, detail=f"Work order {wo_id} not found")
    return dict(row)


def _role_ok(claims: dict | None, min_role: str) -> bool:
    if not auth_enabled():
        return True
    role = str((claims or {}).get("role", ""))
    return ROLE_RANK.get(role, -1) >= ROLE_RANK[min_role]


def _recommendation(machine_id: str, part_id: str) -> str | None:
    row = fetchone("SELECT machine_type FROM machine_registry WHERE machine_id = ?", (machine_id,))
    try:
        spec = get_part_spec((row["machine_type"] if row else None) or "cnc_mill", part_id)
    except FileNotFoundError:
        return None
    if spec is None:
        return None
    return spec.recommendations.get("default") or f"Inspect {spec.label.lower()}."


@router.get("", summary="List work orders (newest first)")
def list_work_orders(
    status: str | None = Query(default=None, description="Comma-separated statuses"),
    machine_id: str | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict:
    clauses, params = [], []
    if status:
        wanted = [x.strip() for x in status.split(",") if x.strip()]
        bad = [x for x in wanted if x not in STATUSES]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown status(es): {bad}")
        clauses.append(f"status IN ({','.join('?' * len(wanted))})")
        params.extend(wanted)
    if machine_id:
        clauses.append("machine_id = ?")
        params.append(machine_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = fetchall(f"SELECT * FROM maintenance_log{where} ORDER BY created_at DESC, id DESC LIMIT ?", tuple(params + [limit]))
    return {"work_orders": [dict(r) for r in rows]}


@router.post("", status_code=201, summary="Create a work order (optionally from an alert)")
def create_work_order(req: CreateWorkOrder, claims: dict | None = Depends(auth_guard)) -> dict:
    if req.priority not in PRIORITIES:
        raise HTTPException(status_code=422, detail=f"priority must be one of {list(PRIORITIES)}")
    machine_id, part_id, alert = req.machine_id, req.part_id, None
    if req.alert_id is not None:
        alert = fetchone("SELECT * FROM alerts WHERE id = ?", (req.alert_id,))
        if alert is None:
            raise HTTPException(status_code=404, detail=f"Alert {req.alert_id} not found")
        machine_id = machine_id or alert["machine_id"]
        part_id = part_id or alert["part_id"]
    if not machine_id or not part_id:
        raise HTTPException(status_code=422, detail="machine_id and part_id are required (or pass alert_id)")
    suggested = req.suggested or _recommendation(machine_id, part_id)
    title = req.title or (
        f"{part_id.replace('_', ' ').title()}: {alert['explanation']}" if alert is not None and alert["explanation"]
        else f"Inspect {part_id.replace('_', ' ')} on {machine_id}"
    )
    now = time.time()
    cur = execute(
        """INSERT INTO maintenance_log
           (alert_id, machine_id, part_id, created_at, updated_at, title, suggested, notes, priority, status, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
        (req.alert_id, machine_id, part_id, now, now, title[:200], suggested, req.notes, req.priority, actor_name(claims)),
        commit=True,
    )
    return _row(int(cur.lastrowid))


@router.patch("/{wo_id}", summary="Change status, notes or priority of a work order")
def update_work_order(wo_id: int, req: UpdateWorkOrder, claims: dict | None = Depends(auth_guard)) -> dict:
    wo = _row(wo_id)
    user = actor_name(claims)
    now = time.time()
    if req.priority is not None:
        if req.priority not in PRIORITIES:
            raise HTTPException(status_code=422, detail=f"priority must be one of {list(PRIORITIES)}")
        execute("UPDATE maintenance_log SET priority = ?, updated_at = ? WHERE id = ?", (req.priority, now, wo_id), commit=True)
    if req.notes is not None:
        execute("UPDATE maintenance_log SET notes = ?, updated_at = ? WHERE id = ?", (req.notes, now, wo_id), commit=True)
    if req.status is not None and req.status != wo["status"]:
        if req.status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(STATUSES)}")
        min_role = TRANSITIONS.get((wo["status"], req.status))
        if min_role is None:
            raise HTTPException(status_code=409, detail=f"Cannot move a work order from '{wo['status']}' to '{req.status}'")
        if not _role_ok(claims, min_role):
            raise HTTPException(status_code=403, detail=f"Moving to '{req.status}' requires the '{min_role}' role")
        if req.status == "approved":
            execute(
                "UPDATE maintenance_log SET status = 'approved', approved_by = ?, approved_at = ?, updated_at = ? WHERE id = ?",
                (user, now, now, wo_id), commit=True,
            )
        elif req.status == "done":
            execute(
                "UPDATE maintenance_log SET status = 'done', completed_by = ?, completed_at = ?, updated_at = ? WHERE id = ?",
                (user, now, now, wo_id), commit=True,
            )
            if wo["alert_id"] is not None:
                try:
                    alert_service.resolve(int(wo["alert_id"]), user, f"Work order #{wo_id} completed")
                except (LookupError, ValueError):
                    pass  # alert deleted or already resolved
        else:
            execute("UPDATE maintenance_log SET status = ?, updated_at = ? WHERE id = ?", (req.status, now, wo_id), commit=True)
    return _row(wo_id)
