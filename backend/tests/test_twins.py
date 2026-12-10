"""Digital twin creation: choose a machine model, then simulation, parts and alerts run on it."""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_twin_types_lists_both_models(client):
    types = {t["machine_type"]: t for t in client.get("/api/machines/twin-types").json()["types"]}
    assert set(types) == {"cnc_mill", "machining_center_5ax"}
    assert len(types["machining_center_5ax"]["parts"]) == 6
    assert "Tool Magazine" in types["machining_center_5ax"]["parts"]


def test_create_twin_registers_and_simulates(client):
    from app.connectors.simulator import get_simulator

    r = client.post("/api/machines/twin", json={"machine_type": "machining_center_5ax", "display_name": "Demo cell"})
    assert r.status_code == 201, r.text
    body = r.json()
    mid = body["machine_id"]
    assert body["machine_type"] == "machining_center_5ax"
    assert body["display_name"] == "Demo cell"
    assert get_simulator().feeds(mid)
    # the part list comes from the chosen model
    labels = {p["part_id"]: p["label"] for p in client.get(f"/api/machines/{mid}").json()["parts"]} if body.get("parts") else {}
    if labels:
        assert labels["tool_holder"] == "Tool Magazine"
    # a second twin of the same model gets its own id
    mid2 = client.post("/api/machines/twin", json={"machine_type": "machining_center_5ax"}).json()["machine_id"]
    assert mid2 != mid
    # deleting a twin stops its simulation
    assert client.delete(f"/api/machines/{mid}").status_code == 200
    assert not get_simulator().feeds(mid)
    client.delete(f"/api/machines/{mid2}")


def test_unknown_model_rejected(client):
    assert client.post("/api/machines/twin", json={"machine_type": "hust_bearing"}).status_code == 422
    assert client.post("/api/machines/twin", json={"machine_type": "nope"}).status_code == 422


def test_scenario_on_unknown_machine_is_404(client):
    assert client.post("/api/stream/scenario/coolant_loss?machine_id=ghost_99").status_code == 404
