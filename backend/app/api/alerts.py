"""app/api/alerts.py — Read persisted NAMUR O/F alerts from SQLite."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.core.db import fetchall

router = APIRouter()


@router.get("", summary="List recent persisted NAMUR O/F alerts")
def list_alerts(
    limit: int = Query(default=100, ge=1, le=500),
    machine_id: str | None = Query(default=None),
) -> dict:
    if machine_id:
        rows = fetchall(
            "SELECT * FROM alerts WHERE machine_id = ? ORDER BY ts DESC LIMIT ?",
            (machine_id, limit),
        )
    else:
        rows = fetchall("SELECT * FROM alerts ORDER BY ts DESC LIMIT ?", (limit,))
    return {"alerts": [dict(r) for r in rows]}
