"""app/api/alerts.py — Read persisted NAMUR O/F alerts from SQLite."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core.db import fetchall, fetchone

router = APIRouter()

_STATES = {"N", "C", "M", "O", "F"}


def _filters(
    machine_id: str | None,
    part_id: str | None,
    state: str | None,
    since: float | None,
    until: float | None,
) -> tuple[str, list]:
    clauses: list[str] = []
    params: list = []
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
        clauses.append("ts >= ?")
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
) -> dict:
    where, params = _filters(machine_id, part_id, state, since, until)
    total = fetchone(f"SELECT COUNT(*) AS n FROM alerts{where}", tuple(params))["n"]
    rows = fetchall(
        f"SELECT * FROM alerts{where} ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
        tuple(params + [limit, offset]),
    )
    return {"alerts": [dict(r) for r in rows], "total": int(total), "limit": limit, "offset": offset}
