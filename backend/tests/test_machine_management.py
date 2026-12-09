"""Machine management: rename, re-learn baseline, delete (with/without purge), role checks."""

from __future__ import annotations

import random
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.auth import reset_login_rate_limiter
from app.core.config import settings
from app.core.db import execute, fetchone
from app.core.security import create_token
from app.main import app
from app.ml.baseline import baseline_engine
from app.services import alert_service

HEADERS = {"X-Device-Key": "devkey-sim-001"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _feed(client, mid: str, n: int, t0: float | None = None) -> float:
    t0 = t0 if t0 is not None else time.time() - n * 0.1
    for i in range(n):
        ch = {"coolant_flow": 12.0 + random.gauss(0, 0.2), "coolant_temp": 23.0 + random.gauss(0, 0.2), "coolant_pressure": 3.2 + random.gauss(0, 0.05)}
        r = client.post("/api/ingest", json={"machine_id": mid, "device_id": "t", "ts": t0 + i * 0.1, "channels": ch}, headers=HEADERS)
        assert r.status_code == 200, r.text
    return t0 + n * 0.1


def test_rename(client):
    mid = f"mm_{uuid.uuid4().hex[:6]}"
    _feed(client, mid, 3)
    r = client.patch(f"/api/machines/{mid}", json={"display_name": "  Lathe by the door  "})
    assert r.status_code == 200 and r.json()["display_name"] == "Lathe by the door"
    assert client.get("/api/machines").json()["machines"]
    assert client.patch(f"/api/machines/{mid}", json={"display_name": ""}).status_code == 422
    assert client.patch("/api/machines/nope_nope", json={"display_name": "x"}).status_code == 404


def test_relearn_resets_baseline_and_learns_again(client, monkeypatch):
    monkeypatch.setattr(settings, "baseline_warmup_samples", 30)
    random.seed(5)
    mid = f"mm_{uuid.uuid4().hex[:6]}"
    t = _feed(client, mid, 80)
    assert client.get(f"/api/machines/{mid}").json()["baseline_state"] == "active"

    r = client.post(f"/api/machines/{mid}/relearn")
    assert r.status_code == 200 and r.json()["status"] == "collecting"
    m = client.get(f"/api/machines/{mid}").json()
    assert m["baseline_state"] == "collecting" and m["baseline_pct"] == 0.0
    coolant = next(p for p in m["parts"] if p["part_id"] == "coolant")
    assert coolant["fitted"] is False and coolant["baseline_windows"] == 0

    # Earlier timestamps are accepted again (validation state was cleared) and it re-learns.
    _feed(client, mid, 80, t0=t - 5)
    assert client.get(f"/api/machines/{mid}").json()["baseline_state"] == "active"
    assert client.post("/api/machines/nope_nope/relearn").status_code == 404


def test_delete_keeps_data_unless_purged(client):
    mid = f"mm_{uuid.uuid4().hex[:6]}"
    _feed(client, mid, 5)
    alert_service.record_alarm(mid, "coolant", time.time(), "O", 60.0, "coolant_flow", "{}", "x")
    r = client.delete(f"/api/machines/{mid}")
    assert r.status_code == 200 and r.json()["purged_rows"] == {}
    assert client.get(f"/api/machines/{mid}").status_code == 404
    assert mid not in baseline_engine._machines
    assert fetchone("SELECT COUNT(*) AS n FROM telemetry WHERE machine_id = ?", (mid,))["n"] == 5 * 3
    assert fetchone("SELECT COUNT(*) AS n FROM alerts WHERE machine_id = ?", (mid,))["n"] == 1
    assert client.delete(f"/api/machines/{mid}").status_code == 404


def test_delete_with_purge_removes_everything(client):
    mid = f"mm_{uuid.uuid4().hex[:6]}"
    _feed(client, mid, 5)
    a = alert_service.record_alarm(mid, "coolant", time.time(), "O", 60.0, "coolant_flow", "{}", "x")
    client.post("/api/maintenance", json={"alert_id": a.alert_id})
    r = client.delete(f"/api/machines/{mid}", params={"purge_data": "true"})
    body = r.json()
    assert r.status_code == 200
    assert body["purged_rows"]["telemetry"] == 15 and body["purged_rows"]["alerts"] == 1
    assert body["purged_rows"]["maintenance_log"] == 1
    for table in ("telemetry", "alerts", "maintenance_log", "risk_history", "telemetry_1s"):
        assert fetchone(f"SELECT COUNT(*) AS n FROM {table} WHERE machine_id = ?", (mid,))["n"] == 0


def test_deleted_machine_can_register_again(client):
    mid = f"mm_{uuid.uuid4().hex[:6]}"
    t = _feed(client, mid, 3)
    client.delete(f"/api/machines/{mid}")
    _feed(client, mid, 3, t0=t - 1)  # older ts would be a duplicate/OOO if validation state survived
    assert client.get(f"/api/machines/{mid}").json()["baseline_state"] == "collecting"


def test_cannot_delete_machine_fed_by_running_simulator(client, monkeypatch):
    from app.connectors.simulator import get_simulator

    sim = get_simulator()
    monkeypatch.setattr(type(sim), "running", property(lambda self: True))
    execute("INSERT OR IGNORE INTO machine_registry (machine_id) VALUES ('cnc_mill_02')", commit=True)
    r = client.delete("/api/machines/cnc_mill_02")
    assert r.status_code == 409 and "FORGE_SIMULATOR=0" in r.text


def test_roles(monkeypatch):
    reset_login_rate_limiter()
    monkeypatch.setattr(settings, "secret_key", "machine-management-test-secret-0123456789")
    monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
    mid = f"mm_{uuid.uuid4().hex[:6]}"
    execute("INSERT INTO machine_registry (machine_id) VALUES (?)", (mid,), commit=True)
    h = lambda role: {"Authorization": f"Bearer {create_token(role, role)}"}  # noqa: E731
    with TestClient(app) as c:
        assert c.patch(f"/api/machines/{mid}", json={"display_name": "x"}, headers=h("operator")).status_code == 403
        assert c.patch(f"/api/machines/{mid}", json={"display_name": "x"}, headers=h("engineer")).status_code == 200
        assert c.post(f"/api/machines/{mid}/relearn", headers=h("operator")).status_code == 403
        assert c.post(f"/api/machines/{mid}/relearn", headers=h("engineer")).status_code == 200
        assert c.delete(f"/api/machines/{mid}", headers=h("engineer")).status_code == 403
        assert c.delete(f"/api/machines/{mid}", headers=h("admin")).status_code == 200
