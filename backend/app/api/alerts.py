"""app/api/alerts.py — Read persisted NAMUR O/F alerts from SQLite."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.csv_export import csv_response, iso
from app.core.db import fetchall, fetchone
from app.core.security import actor_name, auth_guard
from app.services import alert_service

router = APIRouter()

_STATES = {"N", "C", "M", "O", "F"}


def _filters(
    machine_id: str | None,
    part_id: str | None,
    state: str | None,
    since: float | None,
    until: float | None,
    status: str | None = None,
) -> tuple[str, list]:
    clauses: list[str] = []
    params: list = []
    if status:
        wanted = [x.strip().lower() for x in status.split(",") if x.strip()]
        bad = [x for x in wanted if x not in alert_service.STATUSES]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown status(es): {bad}; use {list(alert_service.STATUSES)}")
        clauses.append(f"COALESCE(status, 'open') IN ({','.join('?' * len(wanted))})")
        params.extend(wanted)
    if machine_id:
        clauses.append("machine_id = ?")
        params.append(machine_id)
    if part_id:
        clauses.append("part_id = ?")
        params.append(part_id)
    if state:
        codes = [c.strip().upper() for c in state.split(",") if c.strip()]
        bad = [c for c in codes if c not in _STATES]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown NAMUR state(s): {bad}")
        clauses.append(f"namur_state IN ({','.join('?' * len(codes))})")
        params.extend(codes)
    if since is not None:
        # An episode is "in range" if it was still active after `since`.
        clauses.append("COALESCE(last_ts, ts) >= ?")
        params.append(since)
    if until is not None:
        clauses.append("ts <= ?")
        params.append(until)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


@router.get("", summary="List persisted NAMUR O/F alerts (newest first) with filters and paging")
def list_alerts(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    machine_id: str | None = Query(default=None),
    part_id: str | None = Query(default=None),
    state: str | None = Query(default=None, description="Comma-separated NAMUR codes, e.g. O,F"),
    since: float | None = Query(default=None, description="Unix seconds"),
    until: float | None = Query(default=None, description="Unix seconds"),
    status: str | None = Query(default=None, description="Comma-separated: open, acknowledged, resolved"),
) -> dict:
    where, params = _filters(machine_id, part_id, state, since, until, status)
    total = fetchone(f"SELECT COUNT(*) AS n FROM alerts{where}", tuple(params))["n"]
    rows = fetchall(
        f"SELECT * FROM alerts{where} ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
        tuple(params + [limit, offset]),
    )
    return {"alerts": [dict(r) for r in rows], "total": int(total), "limit": limit, "offset": offset}


EXPORT_LIMIT = 50_000


@router.get("/export.csv", summary="Download alerts as CSV (same filters as the list)")
def export_alerts(
    machine_id: str | None = None,
    part_id: str | None = None,
    state: str | None = None,
    since: float | None = None,
    until: float | None = None,
    status: str | None = None,
):
    where, params = _filters(machine_id, part_id, state, since, until, status)
    rows = fetchall(f"SELECT * FROM alerts{where} ORDER BY ts DESC, id DESC LIMIT ?", tuple(params + [EXPORT_LIMIT]))
    header = ["id", "machine_id", "part_id", "started_utc", "last_seen_utc", "namur_state", "status", "alarms",
              "peak_risk", "top_sensor", "explanation", "acknowledged_by", "resolved_by", "resolution_note"]
    return csv_response("forge-alerts.csv", header, (
        [r["id"], r["machine_id"], r["part_id"], iso(r["ts"]), iso(r["last_ts"] or r["ts"]), r["namur_state"],
         r["status"], r["occurrences"], r["peak_risk"] or r["risk_score"], r["top_sensor"], r["explanation"],
         r["acked_by"], r["resolved_by"], r["resolution_note"]]
        for r in rows
    ))


@router.get("/summary", summary="Counts of unresolved alert episodes (for badges)")
def alert_summary() -> dict:
    rows = fetchall(
        """
        SELECT machine_id, namur_state, COALESCE(status, 'open') AS status, COUNT(*) AS n
        FROM alerts WHERE COALESCE(status, 'open') != 'resolved'
        GROUP BY machine_id, namur_state, status
        """
    )
    by_machine: dict[str, dict] = {}
    totals = {"open": 0, "acknowledged": 0}
    by_state: dict[str, int] = {}
    for r in rows:
        n = int(r["n"])
        totals[r["status"]] = totals.get(r["status"], 0) + n
        by_state[r["namur_state"]] = by_state.get(r["namur_state"], 0) + n
        m = by_machine.setdefault(r["machine_id"], {"open": 0, "acknowledged": 0, "worst": "N"})
        m[r["status"]] = m.get(r["status"], 0) + n
        if "NCMOF".index(r["namur_state"]) > "NCMOF".index(m["worst"]):
            m["worst"] = r["namur_state"]
    return {**totals, "unresolved": sum(totals.values()), "by_state": by_state, "by_machine": by_machine}


class AlertActionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


def _apply(action, alert_id: int, req: AlertActionRequest | None, claims: dict | None) -> dict:
    try:
        return action(alert_id, actor_name(claims), (req.note.strip() or None) if req and req.note else None)
    except LookupError:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/{alert_id}/ack", summary="Acknowledge an alert episode")
def acknowledge_alert(alert_id: int, req: AlertActionRequest | None = None, claims: dict | None = Depends(auth_guard)) -> dict:
    return _apply(alert_service.acknowledge, alert_id, req, claims)


@router.post("/{alert_id}/resolve", summary="Resolve (close) an alert episode")
def resolve_alert(alert_id: int, req: AlertActionRequest | None = None, claims: dict | None = Depends(auth_guard)) -> dict:
    return _apply(alert_service.resolve, alert_id, req, claims)
