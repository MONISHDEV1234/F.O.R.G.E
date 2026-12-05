"""History: risk_history recording/flush, trend APIs, retention of summaries, alert filters."""

from __future__ import annotations

import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.db import execute, fetchone, get_conn, init_db
from app.main import app
from app.services import history_service, retention_service


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _machine() -> str:
    mid = f"hist_{uuid.uuid4().hex[:8]}"
    execute("INSERT INTO machine_registry (machine_id) VALUES (?)", (mid,), commit=True)
    return mid


def test_record_is_throttled_per_part(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "risk_history_interval_s", 5.0)
    mid = f"thr_{uuid.uuid4().hex[:6]}"
    history_service.flush()
    for i in range(50):  # 10 s of 5 Hz samples -> 2 rows per part at a 5 s interval
        history_service.record(mid, "spindle", 1000.0 + i * 0.2, 10.0 + i, "N")
        history_service.record(mid, "coolant", 1000.0 + i * 0.2, 20.0, "M")
    history_service.flush()
    n = {r: fetchone("SELECT COUNT(*) AS n FROM risk_history WHERE machine_id=? AND part_id=?", (mid, r))["n"] for r in ("spindle", "coolant")}
    assert n == {"spindle": 2, "coolant": 2}


def test_record_accepts_clock_going_backwards(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "risk_history_interval_s", 5.0)
    mid = f"back_{uuid.uuid4().hex[:6]}"
    history_service.record(mid, "spindle", 5000.0, 1.0, "N")
    history_service.record(mid, "spindle", 100.0, 2.0, "N")  # replay restarted
    history_service.flush()
    assert fetchone("SELECT COUNT(*) AS n FROM risk_history WHERE machine_id=?", (mid,))["n"] == 2


def test_scoring_records_risk_history(monkeypatch):
    import random

    from app.connectors.simulator import DEFAULT_PROFILE, MachineSimulator
    from app.ml.baseline import MachineBaselineEngine

    init_db()
    monkeypatch.setattr(settings, "baseline_warmup_samples", 40)
    monkeypatch.setattr(settings, "risk_history_interval_s", 1.0)
    random.seed(3)
    eng, mid = MachineBaselineEngine(), f"score_{uuid.uuid4().hex[:6]}"
    sim, state = MachineSimulator(mid, DEFAULT_PROFILE, "k"), "collecting"
    for i in range(120):
        ts = 2_000_000.0 + i * 0.1
        eng.process_packet(mid, ts, sim.tick(ts), state)
        if state == "collecting" and i + 1 >= 40:
            state = "trained"
        if state == "trained" and eng.fit_machine_baselines(mid):
            state = "active"
    history_service.flush()
    parts = {r["part_id"] for r in get_conn().execute("SELECT DISTINCT part_id FROM risk_history WHERE machine_id=?", (mid,))}
    assert parts == {"spindle", "drive_motor", "ball_screw", "coolant", "tool_holder", "electrical_cabinet"}


def test_risk_history_api_buckets_and_worst_state(client):
    mid = _machine()
    now = time.time()
    rows = [(mid, "spindle", now - 600 + i * 5, float(i % 10), "N") for i in range(120)]
    rows.append((mid, "spindle", now - 300.5, 90.0, "F"))
    rows.append((mid, "coolant", now - 100, 40.0, "M"))
    get_conn().executemany("INSERT INTO risk_history (machine_id, part_id, ts, risk, namur) VALUES (?,?,?,?,?)", rows)
    get_conn().commit()

    r = client.get(f"/api/history/{mid}/risk", params={"minutes": 15, "max_points": 20})
    assert r.status_code == 200
    body = r.json()
    assert set(body["series"]) == {"spindle", "coolant"}
    spindle = body["series"]["spindle"]
    assert len(spindle) <= 21
    assert any(p["namur"] == "F" and p["risk_max"] == 90.0 for p in spindle)
    assert [p["ts"] for p in spindle] == sorted(p["ts"] for p in spindle)

    only = client.get(f"/api/history/{mid}/risk", params={"minutes": 15, "part_id": "coolant"}).json()
    assert set(only["series"]) == {"coolant"}


def test_history_unknown_machine_404(client):
    assert client.get("/api/history/does_not_exist/risk").status_code == 404
    assert client.get("/api/history/does_not_exist/telemetry", params={"channel": "rpm"}).status_code == 404


def test_telemetry_history_merges_summaries_and_raw_tail(client):
    mid = _machine()
    now = int(time.time())
    conn = get_conn()
    # Older seconds already summarised...
    conn.executemany(
        "INSERT INTO telemetry_1s (machine_id, part_id, bucket_ts, channel, mean, std, min, max, sample_count, value_sum, value_sq_sum) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(mid, "spindle", now - 120 + s, "rpm", 3000.0, 0.0, 2990.0, 3010.0, 10, 30000.0, 0.0) for s in range(60)],
    )
    # ...and a raw tail the retention job has not processed yet.
    conn.executemany(
        "INSERT INTO telemetry (machine_id, part_id, ts, channel, value) VALUES (?,?,?,?,?)",
        [(mid, "spindle", now - 30 + i * 0.1, "rpm", 3200.0) for i in range(100)],
    )
    conn.commit()
    body = client.get(f"/api/history/{mid}/telemetry", params={"channel": "rpm", "minutes": 5, "max_points": 1000}).json()
    means = [p["mean"] for p in body["points"]]
    assert 3000.0 in means and 3200.0 in means
    assert len(body["points"]) == 60 + 10

    chans = client.get(f"/api/history/{mid}/channels").json()["channels"]
    assert {"channel": "rpm", "part_id": "spindle"} in chans


def test_retention_prunes_old_summaries_and_risk_history(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "retention_1s_days", 1)
    monkeypatch.setattr(settings, "risk_history_days", 1)
    mid = f"ret_{uuid.uuid4().hex[:6]}"
    old, fresh = time.time() - 3 * 86400, time.time() - 60
    conn = get_conn()
    for ts in (old, fresh):
        conn.execute(
            "INSERT INTO telemetry_1s (machine_id, part_id, bucket_ts, channel, mean, std, min, max, sample_count, value_sum, value_sq_sum) VALUES (?,?,?,?,1,0,1,1,1,1,1)",
            (mid, "p", int(ts), "c"),
        )
        conn.execute("INSERT INTO risk_history (machine_id, part_id, ts, risk, namur) VALUES (?,?,?,?,?)", (mid, "p", ts, 1.0, "N"))
    conn.commit()
    out = retention_service.run_retention_cycle()
    assert out["pruned_1s_rows"] >= 1 and out["pruned_risk_history_rows"] >= 1
    assert fetchone("SELECT COUNT(*) AS n FROM telemetry_1s WHERE machine_id=?", (mid,))["n"] == 1
    assert fetchone("SELECT COUNT(*) AS n FROM risk_history WHERE machine_id=?", (mid,))["n"] == 1


def test_alert_filters_and_paging(client):
    mid = _machine()
    now = time.time()
    for i, (part, st) in enumerate([("spindle", "O"), ("spindle", "F"), ("coolant", "O"), ("coolant", "F"), ("coolant", "F")]):
        execute(
            "INSERT INTO alerts (machine_id, part_id, ts, namur_state, risk_score) VALUES (?,?,?,?,?)",
            (mid, part, now - 100 + i, st, 60.0 + i),
            commit=True,
        )
    body = client.get("/api/alerts", params={"machine_id": mid}).json()
    assert body["total"] == 5 and len(body["alerts"]) == 5
    assert body["alerts"][0]["ts"] > body["alerts"][-1]["ts"]

    f_only = client.get("/api/alerts", params={"machine_id": mid, "state": "F"}).json()
    assert f_only["total"] == 3 and {a["namur_state"] for a in f_only["alerts"]} == {"F"}

    cool = client.get("/api/alerts", params={"machine_id": mid, "part_id": "coolant", "state": "O,F"}).json()
    assert cool["total"] == 3

    page2 = client.get("/api/alerts", params={"machine_id": mid, "limit": 2, "offset": 2}).json()
    assert len(page2["alerts"]) == 2 and page2["total"] == 5

    recent = client.get("/api/alerts", params={"machine_id": mid, "since": now - 97.5}).json()
    assert recent["total"] == 2

    assert client.get("/api/alerts", params={"state": "X"}).status_code == 422
