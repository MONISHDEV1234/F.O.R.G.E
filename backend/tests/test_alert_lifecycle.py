"""Alert episodes, acknowledge/resolve lifecycle, summary counts, maintenance work orders."""

from __future__ import annotations

import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.auth import reset_login_rate_limiter
from app.core.config import settings
from app.core.db import _migrate_schema, execute, fetchall, fetchone, init_db
from app.core.security import create_token
from app.main import app
from app.services import alert_service


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _mid() -> str:
    return f"al_{uuid.uuid4().hex[:8]}"


def _alarm(mid, part="spindle", ts=1000.0, state="O", risk=60.0, sensor="rpm"):
    return alert_service.record_alarm(mid, part, ts, state, risk, sensor, "{}", f"{sensor} deviating")


# ── Episodes ──────────────────────────────────────────────────────────────────

def test_repeated_alarms_fold_into_one_episode():
    init_db()
    mid = _mid()
    first = _alarm(mid, ts=1000.0, risk=60.0)
    assert first.kind == "opened"
    second = _alarm(mid, ts=1060.0, risk=58.0)
    third = _alarm(mid, ts=1120.0, state="F", risk=85.0, sensor="spindle_vib_rms")
    assert second.kind == "updated" and third.kind == "escalated"
    assert first.alert_id == second.alert_id == third.alert_id
    row = alert_service.get(first.alert_id)
    assert row["occurrences"] == 3
    assert row["ts"] == 1000.0 and row["last_ts"] == 1120.0
    assert row["namur_state"] == "F" and row["peak_risk"] == 85.0
    assert row["top_sensor"] == "spindle_vib_rms"  # evidence follows the peak
    assert row["status"] == "open"


def test_gap_or_resolution_starts_a_new_episode():
    init_db()
    mid = _mid()
    a = _alarm(mid, ts=1000.0)
    b = _alarm(mid, ts=1000.0 + alert_service.EPISODE_GAP_S + 1)
    assert b.kind == "opened" and b.alert_id != a.alert_id
    alert_service.resolve(b.alert_id, "tester")
    c = _alarm(mid, ts=1000.0 + alert_service.EPISODE_GAP_S + 30)
    assert c.kind == "opened" and c.alert_id != b.alert_id


def test_parts_have_separate_episodes():
    init_db()
    mid = _mid()
    assert _alarm(mid, part="spindle").alert_id != _alarm(mid, part="coolant").alert_id


def test_engine_alarm_storm_produces_one_row(monkeypatch):
    """A sustained simulated fault re-alarms every cooldown but stays one episode."""
    import random

    from app.connectors.simulator import DEFAULT_PROFILE, MachineSimulator
    from app.ml.baseline import MachineBaselineEngine

    init_db()
    monkeypatch.setattr(settings, "baseline_warmup_samples", 60)
    random.seed(11)
    eng, mid = MachineBaselineEngine(), _mid()
    sim, state = MachineSimulator(mid, DEFAULT_PROFILE, "k"), "collecting"
    for i in range(3_000):  # 5 minutes at 10 Hz; coolant loss injected after warmup
        ts = 3_000_000.0 + i * 0.1
        if i == 200:
            sim.set_fault("coolant_loss")
        eng.process_packet(mid, ts, sim.tick(ts), state)
        if state == "collecting" and i + 1 >= 60:
            state = "trained"
        if state == "trained" and eng.fit_machine_baselines(mid):
            state = "active"
    rows = fetchall("SELECT occurrences FROM alerts WHERE machine_id = ? AND part_id = 'coolant'", (mid,))
    assert len(rows) == 1 and rows[0]["occurrences"] >= 4


# ── Lifecycle API ─────────────────────────────────────────────────────────────

def test_ack_and_resolve_via_api(client):
    a = _alarm(_mid())
    r = client.post(f"/api/alerts/{a.alert_id}/ack", json={"note": "looking"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged" and r.json()["acked_by"] == "local"
    r = client.post(f"/api/alerts/{a.alert_id}/resolve", json={"note": "replaced bearing"})
    body = r.json()
    assert body["status"] == "resolved" and body["resolution_note"] == "replaced bearing"
    assert client.post(f"/api/alerts/{a.alert_id}/resolve").status_code == 409
    assert client.post(f"/api/alerts/{a.alert_id}/ack").status_code == 409
    assert client.post("/api/alerts/999999999/ack").status_code == 404


def test_status_filter_and_summary(client):
    mid = _mid()
    a = _alarm(mid, part="spindle", state="F")
    b = _alarm(mid, part="coolant", state="O")
    c = _alarm(mid, part="tool_holder", state="O")
    client.post(f"/api/alerts/{b.alert_id}/ack")
    client.post(f"/api/alerts/{c.alert_id}/resolve")
    open_only = client.get("/api/alerts", params={"machine_id": mid, "status": "open"}).json()
    assert [x["id"] for x in open_only["alerts"]] == [a.alert_id]
    unresolved = client.get("/api/alerts", params={"machine_id": mid, "status": "open,acknowledged"}).json()
    assert unresolved["total"] == 2
    assert client.get("/api/alerts", params={"status": "bogus"}).status_code == 422

    summary = client.get("/api/alerts/summary").json()
    m = summary["by_machine"][mid]
    assert m == {"open": 1, "acknowledged": 1, "worst": "F"}
    assert summary["unresolved"] >= 2


def test_lifecycle_records_username_when_auth_on(monkeypatch):
    reset_login_rate_limiter()
    monkeypatch.setattr(settings, "secret_key", "alert-lifecycle-test-secret-0123456789")
    monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
    a = _alarm(_mid())
    with TestClient(app) as c:
        assert c.post(f"/api/alerts/{a.alert_id}/ack").status_code == 401
        hdr = {"Authorization": f"Bearer {create_token('olga', 'operator')}"}
        assert c.post(f"/api/alerts/{a.alert_id}/ack", headers=hdr).json()["acked_by"] == "olga"


def test_migration_adds_columns_to_legacy_alerts_table(tmp_path):
    conn = sqlite3.connect(tmp_path / "legacy.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """CREATE TABLE alerts (id INTEGER PRIMARY KEY, machine_id TEXT, part_id TEXT, ts REAL,
               namur_state TEXT, risk_score REAL, top_sensor TEXT, attribution TEXT, explanation TEXT, explain_src TEXT);
           INSERT INTO alerts (machine_id, part_id, ts, namur_state, risk_score) VALUES ('m', 'p', 1, 'O', 60);
           CREATE TABLE maintenance_log (id INTEGER PRIMARY KEY, alert_id INTEGER, machine_id TEXT, part_id TEXT,
               created_at REAL, suggested TEXT, approved_by TEXT, approved_at REAL, notes TEXT, status TEXT);
           CREATE TABLE telemetry_1s (id INTEGER PRIMARY KEY);
           CREATE TABLE retention_state (key TEXT PRIMARY KEY, value INTEGER);"""
    )
    _migrate_schema(conn)
    _migrate_schema(conn)  # idempotent
    row = conn.execute("SELECT status, occurrences, resolution_note FROM alerts").fetchone()
    # pre-lifecycle rows are imported as closed history, not as hundreds of open alerts
    assert (row["status"], row["occurrences"]) == ("resolved", 1)
    assert "before alert lifecycle" in row["resolution_note"]
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(maintenance_log)")}
    assert {"title", "priority", "created_by", "completed_at"} <= cols


# ── Work orders ───────────────────────────────────────────────────────────────

def test_work_order_from_alert_and_full_flow(client):
    mid = _mid()
    execute("INSERT INTO machine_registry (machine_id, machine_type) VALUES (?, 'cnc_mill')", (mid,), commit=True)
    a = _alarm(mid, part="coolant", sensor="coolant_flow")
    r = client.post("/api/maintenance", json={"alert_id": a.alert_id, "priority": "high"})
    assert r.status_code == 201
    wo = r.json()
    assert wo["machine_id"] == mid and wo["part_id"] == "coolant" and wo["status"] == "pending"
    assert wo["suggested"]  # recommendation pulled from config/machines/cnc_mill.json
    assert wo["created_by"] == "local" and wo["priority"] == "high"

    assert client.patch(f"/api/maintenance/{wo['id']}", json={"status": "done"}).status_code == 409
    assert client.patch(f"/api/maintenance/{wo['id']}", json={"status": "approved"}).json()["approved_by"] == "local"
    done = client.patch(f"/api/maintenance/{wo['id']}", json={"status": "done", "notes": "seal replaced"}).json()
    assert done["status"] == "done" and done["notes"] == "seal replaced" and done["completed_at"]
    assert alert_service.get(a.alert_id)["status"] == "resolved"
    assert "Work order" in alert_service.get(a.alert_id)["resolution_note"]

    listed = client.get("/api/maintenance", params={"machine_id": mid, "status": "done"}).json()["work_orders"]
    assert [w["id"] for w in listed] == [wo["id"]]


def test_work_order_validation(client):
    assert client.post("/api/maintenance", json={"machine_id": "x"}).status_code == 422
    assert client.post("/api/maintenance", json={"alert_id": 999999999}).status_code == 404
    assert client.post("/api/maintenance", json={"machine_id": "x", "part_id": "y", "priority": "asap"}).status_code == 422
    wo = client.post("/api/maintenance", json={"machine_id": "x", "part_id": "y"}).json()
    assert client.patch(f"/api/maintenance/{wo['id']}", json={"status": "teleported"}).status_code == 422
    assert client.patch("/api/maintenance/999999999", json={"status": "approved"}).status_code == 404


def test_operator_cannot_approve_but_can_complete(monkeypatch):
    reset_login_rate_limiter()
    monkeypatch.setattr(settings, "secret_key", "work-order-role-test-secret-0123456789ab")
    monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
    op = {"Authorization": f"Bearer {create_token('op1', 'operator')}"}
    eng = {"Authorization": f"Bearer {create_token('eng1', 'engineer')}"}
    with TestClient(app) as c:
        wo = c.post("/api/maintenance", json={"machine_id": "m", "part_id": "p"}, headers=op).json()
        assert wo["created_by"] == "op1"
        assert c.patch(f"/api/maintenance/{wo['id']}", json={"status": "approved"}, headers=op).status_code == 403
        assert c.patch(f"/api/maintenance/{wo['id']}", json={"status": "approved"}, headers=eng).status_code == 200
        r = c.patch(f"/api/maintenance/{wo['id']}", json={"status": "done"}, headers=op)
        assert r.status_code == 200 and r.json()["completed_by"] == "op1"
        assert fetchone("SELECT status FROM maintenance_log WHERE id = ?", (wo["id"],))["status"] == "done"


def test_template_names_the_deviating_statistic():
    from types import SimpleNamespace

    from app.ml.baseline import MachineBaselineEngine
    from app.ml.namur import NAMUR_DEFINITIONS

    rt = SimpleNamespace(
        detector=SimpleNamespace(fitted=True), hust_override=False, replay_override_kind=None,
        namur=NAMUR_DEFINITIONS["O"], risk_ema=60.0,
        spec=SimpleNamespace(label="Coolant System"),
        attribution=SimpleNamespace(top_sensor="coolant_temp", top_feature="coolant_temp__crest", top_z=-17.7, direction="low"),
    )
    text = MachineBaselineEngine()._template_explanation(rt, "active")
    assert text.startswith("Coolant System: coolant_temp crest factor deviating low")
    rt.attribution = SimpleNamespace(top_sensor="coolant_temp", top_feature="coolant_temp__mean", top_z=9.0, direction="high")
    assert MachineBaselineEngine()._template_explanation(rt, "active").startswith("Coolant System: coolant_temp deviating high")
