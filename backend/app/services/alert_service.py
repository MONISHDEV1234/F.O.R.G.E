"""
app/services/alert_service.py — Alert episodes and their lifecycle.

An *episode* is one continuous O/F condition on a machine part. The detector
re-raises every ALERT_COOLDOWN_S while the condition lasts; instead of writing a
new row each time (a 10-minute fault used to create 10 alerts), repeats within
EPISODE_GAP_S of the episode's last sighting update the open row: last_ts,
occurrences, peak risk, and escalation O -> F.

Lifecycle: open -> acknowledged -> resolved. A resolved episode is closed; the
next alarm on that part opens a new one.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

from app.core.db import execute, fetchone
from app.services import notify_service

log = logging.getLogger("forge.alerts")

EPISODE_GAP_S = 300.0
STATUSES = ("open", "acknowledged", "resolved")
_SEVERITY = {"N": 0, "C": 1, "M": 2, "O": 3, "F": 4}
_lock = threading.Lock()


@dataclass(frozen=True)
class AlarmOutcome:
    alert_id: int
    kind: str  # "opened" | "updated" | "escalated"
    namur_state: str


def record_alarm(
    machine_id: str,
    part_id: str,
    ts: float,
    namur_state: str,
    risk: float,
    top_sensor: str | None,
    attribution_json: str,
    explanation: str,
    explain_src: str = "template",
) -> AlarmOutcome:
    """Open a new episode or fold this alarm into the part's current one."""
    outcome = _record(machine_id, part_id, ts, namur_state, risk, top_sensor, attribution_json, explanation, explain_src)
    # Repeats within an episode stay quiet; only a new episode or an O -> F escalation notifies.
    if outcome.kind in ("opened", "escalated"):
        notify_service.notify_alert(outcome.kind, get(outcome.alert_id))
    return outcome


def _record(machine_id, part_id, ts, namur_state, risk, top_sensor, attribution_json, explanation, explain_src) -> AlarmOutcome:
    with _lock:
        row = fetchone(
            """
            SELECT id, namur_state, COALESCE(peak_risk, risk_score) AS peak
            FROM alerts
            WHERE machine_id = ? AND part_id = ? AND COALESCE(status, 'open') != 'resolved'
              AND COALESCE(last_ts, ts) >= ?
            ORDER BY id DESC LIMIT 1
            """,
            (machine_id, part_id, ts - EPISODE_GAP_S),
        )
        if row is None:
            cur = execute(
                """INSERT INTO alerts
                   (machine_id, part_id, ts, last_ts, namur_state, risk_score, peak_risk, occurrences,
                    top_sensor, attribution, explanation, explain_src, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 'open')""",
                (machine_id, part_id, ts, ts, namur_state, risk, risk, top_sensor, attribution_json, explanation, explain_src),
                commit=True,
            )
            return AlarmOutcome(int(cur.lastrowid), "opened", namur_state)

        escalated = _SEVERITY.get(namur_state, 0) > _SEVERITY.get(row["namur_state"], 0)
        worst = namur_state if escalated else row["namur_state"]
        new_peak = risk > float(row["peak"] or 0.0)
        execute(
            """UPDATE alerts SET
                 last_ts = MAX(COALESCE(last_ts, ts), ?),
                 occurrences = COALESCE(occurrences, 1) + 1,
                 namur_state = ?,
                 peak_risk = MAX(COALESCE(peak_risk, risk_score), ?),
                 risk_score = MAX(risk_score, ?),
                 top_sensor = CASE WHEN ? THEN ? ELSE top_sensor END,
                 attribution = CASE WHEN ? THEN ? ELSE attribution END,
                 explanation = CASE WHEN ? THEN ? ELSE explanation END
               WHERE id = ?""",
            (ts, worst, risk, risk, new_peak, top_sensor, new_peak, attribution_json, new_peak, explanation, row["id"]),
            commit=True,
        )
        return AlarmOutcome(int(row["id"]), "escalated" if escalated else "updated", worst)


def acknowledge(alert_id: int, user: str, note: str | None = None) -> dict:
    row = fetchone("SELECT status FROM alerts WHERE id = ?", (alert_id,))
    if row is None:
        raise LookupError(alert_id)
    if (row["status"] or "open") == "resolved":
        raise ValueError("Alert is already resolved")
    execute(
        """UPDATE alerts SET status = 'acknowledged', acked_by = ?, acked_at = ?,
             resolution_note = COALESCE(?, resolution_note)
           WHERE id = ?""",
        (user, time.time(), note, alert_id),
        commit=True,
    )
    return get(alert_id)


def resolve(alert_id: int, user: str, note: str | None = None) -> dict:
    row = fetchone("SELECT status FROM alerts WHERE id = ?", (alert_id,))
    if row is None:
        raise LookupError(alert_id)
    if (row["status"] or "open") == "resolved":
        raise ValueError("Alert is already resolved")
    now = time.time()
    execute(
        """UPDATE alerts SET status = 'resolved', resolved_by = ?, resolved_at = ?,
             acked_by = COALESCE(acked_by, ?), acked_at = COALESCE(acked_at, ?),
             resolution_note = COALESCE(?, resolution_note)
           WHERE id = ?""",
        (user, now, user, now, note, alert_id),
        commit=True,
    )
    return get(alert_id)


def get(alert_id: int) -> dict:
    row = fetchone("SELECT * FROM alerts WHERE id = ?", (alert_id,))
    if row is None:
        raise LookupError(alert_id)
    return dict(row)
