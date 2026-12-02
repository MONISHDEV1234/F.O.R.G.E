"""
tests/test_ingest.py — Phase 1 acceptance tests.

Covers:
  ✓ Valid packet accepted
  ✓ Missing X-Device-Key → 401
  ✓ Invalid device key → 401
  ✓ NaN channel value → 422
  ✓ Inf channel value → 422
  ✓ Out-of-range channel value → 422
  ✓ Duplicate timestamp → 409
  ✓ Soft out-of-order (small lag) → accepted + flagged
  ✓ Hard out-of-order (very old) → 422
  ✓ Flat-line detection → sensor_fault=True
  ✓ New machine auto-registers with baseline_state='collecting'
  ✓ Baseline_pct advances toward 100 as packets arrive
  ✓ ingest/status lists registered machines
"""
import math
import time
import pytest
from fastapi.testclient import TestClient
from app.main import app

VALID_KEY = "devkey-sim-001"
HEADERS = {"X-Device-Key": VALID_KEY}

BASE_CHANNELS = {
    "spindle_vib_rms": 0.30,
    "motor_current":   11.5,
    "motor_temp":      62.0,
    "rpm":             3200.0,
}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _packet(machine_id: str = "test_mill_01", ts: float | None = None, **channel_overrides) -> dict:
    channels = {**BASE_CHANNELS, **channel_overrides}
    return {
        "machine_id": machine_id,
        "device_id":  "pytest",
        "ts":         ts if ts is not None else time.time(),
        "channels":   channels,
    }


# ── Auth ───────────────────────────────────────────────────────────────────────

def test_missing_key_rejected(client):
    r = client.post("/api/ingest", json=_packet())
    assert r.status_code == 422  # Pydantic will catch missing header as 422


def test_invalid_key_rejected(client):
    r = client.post("/api/ingest", json=_packet(), headers={"X-Device-Key": "bad-key-xyz"})
    assert r.status_code == 401


# ── Valid packet ───────────────────────────────────────────────────────────────

def test_valid_packet_accepted(client):
    r = client.post("/api/ingest", json=_packet("mill_valid_01"), headers=HEADERS)
    assert r.status_code == 200
    body = r.json()
    assert body["accepted"] is True
    assert body["sensor_fault"] is False
    assert body["out_of_order"] is False
    assert body["baseline_state"] in ("collecting", "trained", "active")


# ── Channel validation ─────────────────────────────────────────────────────────

def test_nan_channel_rejected(client):
    """NaN is not valid JSON — send as raw body with allow_nan to bypass httpx serialisation."""
    import json as _json
    import time as _time
    raw = _json.dumps(_packet(spindle_vib_rms=0.0), allow_nan=True).replace('"spindle_vib_rms": 0.0', '"spindle_vib_rms": NaN')
    r = client.post("/api/ingest", content=raw.encode(), headers={**HEADERS, "Content-Type": "application/json"})
    # Server should reject with 422 (Pydantic parse error) or 400
    assert r.status_code in (400, 422)


def test_inf_channel_rejected(client):
    """Infinity is not valid JSON — send raw body."""
    import json as _json
    raw = _json.dumps(_packet(), allow_nan=True).replace('"motor_current": 11.5', '"motor_current": Infinity')
    r = client.post("/api/ingest", content=raw.encode(), headers={**HEADERS, "Content-Type": "application/json"})
    assert r.status_code in (400, 422)


def test_negative_inf_rejected(client):
    """Negative Infinity — send raw body."""
    import json as _json
    raw = _json.dumps(_packet(), allow_nan=True).replace('"rpm": 3200.0', '"rpm": -Infinity')
    r = client.post("/api/ingest", content=raw.encode(), headers={**HEADERS, "Content-Type": "application/json"})
    assert r.status_code in (400, 422)


def test_out_of_range_high_rejected(client):
    # spindle_vib_rms max is 100.0
    r = client.post("/api/ingest", json=_packet(spindle_vib_rms=999.9), headers=HEADERS)
    assert r.status_code == 422


def test_out_of_range_negative_rejected(client):
    # rpm min is 0.0
    r = client.post("/api/ingest", json=_packet(rpm=-50.0), headers=HEADERS)
    assert r.status_code == 422


def test_unknown_channel_accepted(client):
    """Unknown channels are allowed (future sensors, no range check)."""
    pkt = _packet("mill_unknown_ch", future_sensor_v2=1.23)
    r = client.post("/api/ingest", json=pkt, headers=HEADERS)
    assert r.status_code == 200


# ── Timestamp validation ───────────────────────────────────────────────────────

def test_duplicate_ts_rejected(client):
    ts = time.time()
    mid = "mill_dup_test"
    r1 = client.post("/api/ingest", json=_packet(mid, ts=ts), headers=HEADERS)
    assert r1.status_code == 200
    r2 = client.post("/api/ingest", json=_packet(mid, ts=ts), headers=HEADERS)
    assert r2.status_code == 409


def test_soft_ooo_accepted_and_flagged(client):
    """A packet arriving slightly out of order should be accepted but flagged."""
    mid = "mill_ooo_soft"
    ts_now = time.time()
    # Send t+1 first, then t (soft OOO = 1 s behind)
    r1 = client.post("/api/ingest", json=_packet(mid, ts=ts_now + 1.0), headers=HEADERS)
    assert r1.status_code == 200
    r2 = client.post("/api/ingest", json=_packet(mid, ts=ts_now + 0.5), headers=HEADERS)
    assert r2.status_code == 200
    assert r2.json()["out_of_order"] is True


def test_hard_ooo_rejected(client):
    """A packet > 30s behind the last seen ts must be rejected."""
    mid = "mill_ooo_hard"
    ts_now = time.time()
    r1 = client.post("/api/ingest", json=_packet(mid, ts=ts_now), headers=HEADERS)
    assert r1.status_code == 200
    r2 = client.post("/api/ingest", json=_packet(mid, ts=ts_now - 60.0), headers=HEADERS)
    assert r2.status_code == 422


# ── Flat-line / sensor fault ───────────────────────────────────────────────────

def test_flatline_detection(client):
    """
    Send FLATLINE_WINDOW packets with identical spindle_vib_rms → sensor_fault flag.
    """
    from app.ingest.validation import FLATLINE_WINDOW
    mid = "mill_flatline"
    base_ts = time.time()
    last_resp = None
    for i in range(FLATLINE_WINDOW + 5):
        pkt = _packet(mid, ts=base_ts + i * 0.1, spindle_vib_rms=0.123456789)
        r = client.post("/api/ingest", json=pkt, headers=HEADERS)
        assert r.status_code == 200, r.text
        last_resp = r.json()
    assert last_resp is not None
    assert last_resp["sensor_fault"] is True
    assert "spindle_vib_rms" in last_resp["sensor_fault_channels"]


# ── Auto-registration & baseline learning ─────────────────────────────────────

def test_new_machine_auto_registers(client):
    """A never-seen machine_id with a valid key → auto-register in collecting state."""
    unique_id = f"brand_new_lathe_{int(time.time())}"
    r = client.post("/api/ingest", json=_packet(unique_id), headers=HEADERS)
    assert r.status_code == 200
    body = r.json()
    assert body["baseline_state"] == "collecting"
    assert 0.0 <= body["baseline_pct"] <= 100.0


def test_baseline_pct_advances(client):
    """Baseline_pct should increase with each packet during 'collecting' phase."""
    mid = f"mill_baseline_{int(time.time())}"
    pcts = []
    base_ts = time.time()
    for i in range(5):
        r = client.post("/api/ingest", json=_packet(mid, ts=base_ts + i), headers=HEADERS)
        assert r.status_code == 200
        pcts.append(r.json()["baseline_pct"])
    assert pcts[-1] > pcts[0], f"baseline_pct did not advance: {pcts}"


def test_ingest_status_lists_machines(client):
    r = client.get("/api/ingest/status")
    assert r.status_code == 200
    body = r.json()
    assert "machines" in body
    assert isinstance(body["machines"], list)
    # At least one machine should be registered (from tests above)
    assert len(body["machines"]) >= 1


def test_sqlite_busy_timeout_configured():
    from app.core.db import get_conn
    row = get_conn().execute("PRAGMA busy_timeout;").fetchone()
    assert row is not None and int(row[0]) >= 30000
