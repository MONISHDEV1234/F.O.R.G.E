"""
app/api/history.py — Historical trends for charts.

  GET /api/history/{machine_id}/risk       per-part risk index over time (from risk_history)
  GET /api/history/{machine_id}/telemetry  one channel over time (1 s summaries + recent raw rows)
  GET /api/history/{machine_id}/channels   channels that machine has reported

Every series is bucketed server-side to at most `max_points` points so a
week-long range stays cheap to send and draw.
"""

from __future__ import annotations

import math
import time

from fastapi import APIRouter, HTTPException, Query, status

from app.core.csv_export import csv_response, iso
from app.core.db import fetchall, fetchone

router = APIRouter()

_SEVERITY = {"N": 0, "C": 1, "M": 2, "O": 3, "F": 4}
_CODE_BY_SEVERITY = {v: k for k, v in _SEVERITY.items()}
MAX_RANGE_MINUTES = 60 * 24 * 31


def _require_machine(machine_id: str) -> None:
    if fetchone("SELECT 1 FROM machine_registry WHERE machine_id = ?", (machine_id,)) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Machine '{machine_id}' not found")


def _window(minutes: float, until: float | None) -> tuple[float, float]:
    end = until if until is not None else time.time()
    return end - minutes * 60.0, end


def _bucket_seconds(start: float, end: float, max_points: int, floor_s: float) -> float:
    return max(floor_s, math.ceil((end - start) / max_points))


@router.get("/{machine_id}/risk", summary="Per-part risk index history")
def risk_history(
    machine_id: str,
    minutes: float = Query(default=60, gt=0, le=MAX_RANGE_MINUTES),
    until: float | None = Query(default=None, description="End of range (unix s); default now"),
    part_id: str | None = Query(default=None),
    max_points: int = Query(default=300, ge=10, le=2000),
) -> dict:
    _require_machine(machine_id)
    start, end = _window(minutes, until)
    bucket = _bucket_seconds(start, end, max_points, floor_s=1.0)
    severity_sql = "MAX(CASE namur " + " ".join(f"WHEN '{c}' THEN {s}" for c, s in _SEVERITY.items()) + " ELSE 0 END)"
    params: list = [bucket, machine_id, start, end]
    part_filter = ""
    if part_id:
        part_filter = " AND part_id = ?5"
        params.append(part_id)
    rows = fetchall(
        f"""
        SELECT part_id,
               CAST(ts / ?1 AS INTEGER) AS b,
               MIN(ts) AS ts,
               AVG(risk) AS risk_avg,
               MAX(risk) AS risk_max,
               {severity_sql} AS sev
        FROM risk_history
        WHERE machine_id = ?2 AND ts >= ?3 AND ts <= ?4{part_filter}
        GROUP BY part_id, b
        ORDER BY part_id, b
        """,
        tuple(params),
    )
    series: dict[str, list[dict]] = {}
    for r in rows:
        series.setdefault(r["part_id"], []).append(
            {
                "ts": round(float(r["ts"]), 3),
                "risk": round(float(r["risk_avg"]), 2),
                "risk_max": round(float(r["risk_max"]), 2),
                "namur": _CODE_BY_SEVERITY.get(int(r["sev"]), "N"),
            }
        )
    return {"machine_id": machine_id, "from": start, "to": end, "bucket_s": bucket, "series": series}


@router.get("/{machine_id}/risk.csv", summary="Download stored risk samples as CSV")
def risk_history_csv(
    machine_id: str,
    minutes: float = Query(default=60, gt=0, le=MAX_RANGE_MINUTES),
    part_id: str | None = Query(default=None),
):
    _require_machine(machine_id)
    start, end = _window(minutes, None)
    params: list = [machine_id, start, end]
    part_filter = ""
    if part_id:
        part_filter = " AND part_id = ?"
        params.append(part_id)
    rows = fetchall(
        f"SELECT ts, part_id, risk, namur FROM risk_history WHERE machine_id = ? AND ts >= ? AND ts <= ?{part_filter} "
        "ORDER BY ts, part_id LIMIT 200000",
        tuple(params),
    )
    safe_id = "".join(c for c in machine_id if c.isalnum() or c in "-_")
    return csv_response(f"forge-risk-{safe_id}.csv", ["time_utc", "part_id", "risk_index", "namur_state"],
                        ([iso(r["ts"]), r["part_id"], r["risk"], r["namur"]] for r in rows))


@router.get("/{machine_id}/channels", summary="Channels reported by a machine")
def machine_channels(machine_id: str) -> dict:
    _require_machine(machine_id)
    rows = fetchall(
        """
        SELECT channel, part_id FROM (
            SELECT DISTINCT channel, part_id FROM telemetry_1s WHERE machine_id = ?
            UNION
            SELECT DISTINCT channel, part_id FROM (
                SELECT channel, part_id FROM telemetry WHERE machine_id = ? ORDER BY ts DESC LIMIT 5000
            )
        ) ORDER BY part_id, channel
        """,
        (machine_id, machine_id),
    )
    return {"machine_id": machine_id, "channels": [{"channel": r["channel"], "part_id": r["part_id"]} for r in rows]}


@router.get("/{machine_id}/telemetry", summary="One channel's history (mean/min/max per bucket)")
def telemetry_history(
    machine_id: str,
    channel: str = Query(..., min_length=1, max_length=64),
    minutes: float = Query(default=60, gt=0, le=MAX_RANGE_MINUTES),
    until: float | None = Query(default=None),
    max_points: int = Query(default=300, ge=10, le=2000),
) -> dict:
    _require_machine(machine_id)
    start, end = _window(minutes, until)
    bucket = _bucket_seconds(start, end, max_points, floor_s=1.0)

    # Downsampled seconds first; raw rows only for the tail the retention job has not reached yet.
    summary_rows = fetchall(
        """
        SELECT bucket_ts, mean, min, max, sample_count FROM telemetry_1s
        WHERE machine_id = ? AND channel = ? AND bucket_ts >= ? AND bucket_ts <= ?
        """,
        (machine_id, channel, math.floor(start), end),
    )
    per_second: dict[int, tuple[float, float, float, int]] = {}
    for r in summary_rows:
        n = int(r["sample_count"] or 1)
        per_second[int(r["bucket_ts"])] = (float(r["mean"]) * n, float(r["min"]), float(r["max"]), n)
    last_summarised = max(per_second) if per_second else math.floor(start) - 1
    raw_rows = fetchall(
        """
        SELECT CAST(ts AS INTEGER) AS sec, SUM(value) AS s, MIN(value) AS lo, MAX(value) AS hi, COUNT(*) AS n
        FROM telemetry
        WHERE machine_id = ? AND channel = ? AND ts >= ? AND ts <= ?
        GROUP BY sec
        """,
        (machine_id, channel, max(start, last_summarised + 1), end),
    )
    for r in raw_rows:
        sec = int(r["sec"])
        if sec in per_second:
            continue
        per_second[sec] = (float(r["s"]), float(r["lo"]), float(r["hi"]), int(r["n"]))

    buckets: dict[int, list[float]] = {}
    for sec in sorted(per_second):
        total, lo, hi, n = per_second[sec]
        b = int(sec // bucket)
        acc = buckets.get(b)
        if acc is None:
            buckets[b] = [float(sec), total, lo, hi, n]
        else:
            acc[1] += total
            acc[2] = min(acc[2], lo)
            acc[3] = max(acc[3], hi)
            acc[4] += n
    points = [
        {"ts": acc[0], "mean": round(acc[1] / acc[4], 5), "min": round(acc[2], 5), "max": round(acc[3], 5)}
        for _, acc in sorted(buckets.items())
    ]
    return {"machine_id": machine_id, "channel": channel, "from": start, "to": end, "bucket_s": bucket, "points": points}
