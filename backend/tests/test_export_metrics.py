"""CSV export and Prometheus metrics."""

from __future__ import annotations

import csv
import io
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.db import execute
from app.main import app
from app.services import alert_service, metrics

HEADERS = {"X-Device-Key": "devkey-sim-001"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_alert_export_filters_and_neutralises_formulas(client):
    mid = f"ex_{uuid.uuid4().hex[:6]}"
    alert_service.record_alarm(mid, "coolant", time.time(), "O", 61.5, "coolant_flow", "{}", '=HYPERLINK("http://x")')
    alert_service.record_alarm(mid, "spindle", time.time(), "F", 90.0, "rpm", "{}", 'has, comma and "quote"')
    r = client.get("/api/alerts/export.csv", params={"machine_id": mid})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    rows = {x["part_id"]: x for x in _rows(r.text)}
    assert rows["coolant"]["explanation"].startswith("'=")
    assert rows["spindle"]["explanation"] == 'has, comma and "quote"'
    assert rows["coolant"]["started_utc"].endswith("+00:00")
    assert [x["part_id"] for x in _rows(client.get("/api/alerts/export.csv", params={"machine_id": mid, "state": "F"}).text)] == ["spindle"]


def test_risk_export(client):
    mid = f"ex_{uuid.uuid4().hex[:6]}"
    execute("INSERT INTO machine_registry (machine_id) VALUES (?)", (mid,), commit=True)
    execute("INSERT INTO risk_history (machine_id, part_id, ts, risk, namur) VALUES (?, 'coolant', ?, 42.0, 'M')", (mid, time.time()), commit=True)
    rows = _rows(client.get(f"/api/history/{mid}/risk.csv").text)
    assert len(rows) == 1 and rows[0]["risk_index"] == "42.0" and rows[0]["namur_state"] == "M"
    assert client.get("/api/history/nope/risk.csv").status_code == 404


def test_metrics_counts_ingest(client):
    before, _ = metrics.snapshot()
    mid = f"ex_{uuid.uuid4().hex[:6]}"
    body = {"machine_id": mid, "device_id": "t", "ts": time.time(), "channels": {"coolant_flow": 12.0}}
    assert client.post("/api/ingest", json=body, headers=HEADERS).status_code == 200
    assert client.post("/api/ingest", json=body, headers=HEADERS).status_code == 409
    after, _ = metrics.snapshot()
    assert after["accepted"] == before["accepted"] + 1 and after["duplicate"] == before["duplicate"] + 1
    text = client.get("/metrics").text
    assert f'forge_machine_active{{machine_id="{mid}"}} 0' in text
    assert "# TYPE forge_ingest_packets_total counter" in text and "forge_ingest_seconds_count" in text


def test_metrics_and_export_require_auth_when_enabled(client, monkeypatch):
    monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
    assert client.get("/metrics").status_code == 401
    assert client.get("/api/alerts/export.csv").status_code == 401
