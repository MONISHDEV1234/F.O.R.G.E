"""MQTT ingest: payload parsing, the shared ingest path, and a real broker when one is available.

The broker test runs when FORGE_TEST_MQTT_URL is set (CI starts Mosquitto), e.g.
    docker run -d -p 127.0.0.1:18830:1883 eclipse-mosquitto:2 mosquitto -c /mosquitto-no-auth.conf
    FORGE_TEST_MQTT_URL=mqtt://127.0.0.1:18830 pytest tests/test_mqtt.py
"""

from __future__ import annotations

import json
import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors.mqtt_source import (
    MqttConnector,
    PayloadError,
    broker_settings,
    machine_id_from_topic,
    parse_message,
)
from app.core.db import fetchone, init_db
from app.main import app


def test_machine_id_from_topic():
    assert machine_id_from_topic("forge/+/telemetry", "forge/mill_7/telemetry") == "mill_7"
    assert machine_id_from_topic("plant/a/+/data", "plant/a/lathe/data") == "lathe"
    assert machine_id_from_topic("forge/#", "forge/x/y") is None
    assert machine_id_from_topic("forge/+/telemetry", "forge") is None


def test_parse_nested_and_flat_payloads():
    nested = parse_message("forge/+/telemetry", "forge/m1/telemetry", b'{"ts": 10.5, "channels": {"rpm": 3200}, "machine_type": "cnc_mill"}')
    assert nested == {"machine_id": "m1", "device_id": "mqtt", "ts": 10.5, "channels": {"rpm": 3200.0}, "machine_type": "cnc_mill"}
    flat = parse_message("forge/+/telemetry", "forge/m1/telemetry", b'{"rpm": 3200, "motor_temp": 61}', now=99.0)
    assert flat["ts"] == 99.0 and flat["channels"] == {"rpm": 3200.0, "motor_temp": 61.0}
    assert parse_message("x/#", "x/y", b'{"machine_id": "m2", "rpm": 1}')["machine_id"] == "m2"


@pytest.mark.parametrize("raw", [b"not json", b"[1,2]", b'{"rpm": "fast"}', b'{"rpm": true}', b'{"channels": 5}', b'{"ts": "now", "rpm": 1}'])
def test_parse_rejects_bad_payloads(raw):
    with pytest.raises(PayloadError):
        parse_message("forge/+/telemetry", "forge/m1/telemetry", raw)


def test_broker_settings():
    assert broker_settings("mqtt://u%40x:p%3Ass@h:1884") == {"host": "h", "port": 1884, "tls": False, "username": "u@x", "password": "p:ss"}
    assert broker_settings("mqtts://h")["port"] == 8883 and broker_settings("mqtts://h")["tls"]
    with pytest.raises(ValueError):
        broker_settings("http://h")


def test_handle_uses_the_normal_ingest_path():
    init_db()
    conn = MqttConnector("mqtt://unused")
    mid = f"mq_{uuid.uuid4().hex[:6]}"
    ts = time.time()
    topic = f"forge/{mid}/telemetry"
    assert conn.handle(topic, json.dumps({"ts": ts, "coolant_flow": 12.0}).encode())
    assert not conn.handle(topic, json.dumps({"ts": ts, "coolant_flow": 12.0}).encode())  # duplicate ts
    assert not conn.handle(topic, json.dumps({"ts": ts + 1, "coolant_flow": float("1e9")}).encode())  # out of range
    assert not conn.handle(topic, b"garbage")
    assert not conn.handle(topic, json.dumps({"ts": ts + 2, "rpm": 1, "machine_type": "warp_drive"}).encode())
    st = conn.status()
    assert st["accepted"] == 1 and st["rejected"] == 4
    assert st["rejected_by_reason"] == {"duplicate": 1, "invalid": 1, "bad_payload": 1, "rejected": 1}
    assert fetchone("SELECT COUNT(*) AS n FROM telemetry WHERE machine_id = ?", (mid,))["n"] == 1


BROKER = os.getenv("FORGE_TEST_MQTT_URL", "")


@pytest.mark.skipif(not BROKER, reason="set FORGE_TEST_MQTT_URL to run against a real broker")
def test_end_to_end_through_a_real_broker(monkeypatch):
    import paho.mqtt.client as mqtt

    topic_root = f"forgetest{uuid.uuid4().hex[:6]}"
    monkeypatch.setenv("FORGE_MQTT_URL", BROKER)
    monkeypatch.setenv("FORGE_MQTT_TOPIC", f"{topic_root}/+/telemetry")
    mid = f"mqe_{uuid.uuid4().hex[:6]}"
    with TestClient(app) as client:
        deadline = time.time() + 10
        while not (client.get("/health").json().get("mqtt") or {}).get("connected"):
            assert time.time() < deadline, "backend never connected to the broker"
            time.sleep(0.1)

        u = broker_settings(BROKER)
        pub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        pub.connect(u["host"], u["port"])
        pub.loop_start()
        t0 = time.time()
        for i in range(20):
            pub.publish(f"{topic_root}/{mid}/telemetry", json.dumps({"ts": t0 + i * 0.1, "coolant_flow": 12.0 + i * 0.01}), qos=1).wait_for_publish(5)
        pub.loop_stop()
        pub.disconnect()

        deadline = time.time() + 10
        while client.get(f"/api/machines/{mid}").status_code != 200 or fetchone(
            "SELECT COUNT(*) AS n FROM telemetry WHERE machine_id = ?", (mid,)
        )["n"] < 20:
            assert time.time() < deadline, "messages did not arrive"
            time.sleep(0.1)
        status = client.get("/api/ingest/status").json()["mqtt"]
        assert status["accepted"] >= 20 and status["connected"]
        assert 'forge_mqtt_connected 1' in client.get("/metrics").text
