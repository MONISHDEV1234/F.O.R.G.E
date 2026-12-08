"""
app/connectors/mqtt_source.py — Subscribe to an MQTT broker and feed telemetry into ingest.

Enable with FORGE_MQTT_URL, e.g. mqtt://user:pass@broker:1883 or mqtts://broker:8883.
Messages on FORGE_MQTT_TOPIC (default "forge/+/telemetry") are ingested exactly like
POST /api/ingest: same validation, duplicate/out-of-order checks, storage and scoring.

Topic: the machine id is the topic level matched by the first "+" (forge/<machine_id>/telemetry),
unless the payload carries "machine_id".

Payload (JSON), either
    {"ts": 1765000000.25, "channels": {"rpm": 3200, "motor_temp": 61.2}, "machine_type": "cnc_mill"}
or a flat object of numbers:
    {"ts": 1765000000.25, "rpm": 3200, "motor_temp": 61.2}
"ts" (unix seconds) is optional; the receive time is used when it is missing.

Security: device keys do not apply to MQTT. Anyone who can publish on the topic can
send data, so use broker authentication and topic ACLs.
"""

from __future__ import annotations

import json
import logging
import math
import os
import queue
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

from app.connectors.base import BaseConnector

log = logging.getLogger("forge.mqtt")

DEFAULT_TOPIC = "forge/+/telemetry"
QUEUE_SIZE = 10_000
_RESERVED_KEYS = {"ts", "machine_id", "machine_type", "device_id", "channels"}


class PayloadError(ValueError):
    """The message could not be turned into an ingest packet."""


@dataclass
class MqttStats:
    received: int = 0
    accepted: int = 0
    rejected: int = 0
    dropped: int = 0
    last_error: str | None = None
    last_message_at: float | None = None
    connected: bool = False
    rejected_by_reason: dict[str, int] = field(default_factory=dict)

    def reject(self, reason: str, detail: str) -> None:
        self.rejected += 1
        self.rejected_by_reason[reason] = self.rejected_by_reason.get(reason, 0) + 1
        self.last_error = detail[:300]


def machine_id_from_topic(pattern: str, topic: str) -> str | None:
    """Return the topic level matched by the first '+' in the subscription pattern."""
    p_parts, t_parts = pattern.split("/"), topic.split("/")
    for i, p in enumerate(p_parts):
        if p == "#":
            return None
        if i >= len(t_parts):
            return None
        if p == "+":
            return t_parts[i] or None
    return None


def parse_message(pattern: str, topic: str, raw: bytes, now: float | None = None) -> dict:
    """Turn an MQTT message into IngestPacket fields. Raises PayloadError."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PayloadError(f"not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PayloadError("payload must be a JSON object")

    machine_id = data.get("machine_id") or machine_id_from_topic(pattern, topic)
    if not machine_id:
        raise PayloadError(f"no machine_id in payload or topic '{topic}'")

    if "channels" in data:
        channels = data["channels"]
        if not isinstance(channels, dict):
            raise PayloadError("'channels' must be an object")
    else:
        channels = {k: v for k, v in data.items() if k not in _RESERVED_KEYS}
    clean: dict[str, float] = {}
    for k, v in channels.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise PayloadError(f"channel '{k}' is not a number")
        clean[str(k)] = float(v)

    ts = data.get("ts")
    if ts is None:
        ts = now if now is not None else time.time()
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
        raise PayloadError("'ts' must be a finite number (unix seconds)")

    out = {"machine_id": str(machine_id), "device_id": str(data.get("device_id") or "mqtt"), "ts": float(ts), "channels": clean}
    if data.get("machine_type"):
        out["machine_type"] = str(data["machine_type"])
    return out


def broker_settings(url: str) -> dict:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("mqtt", "mqtts", "tcp", "ssl"):
        raise ValueError("FORGE_MQTT_URL must start with mqtt:// or mqtts://")
    tls = parsed.scheme in ("mqtts", "ssl")
    return {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or (8883 if tls else 1883),
        "tls": tls,
        "username": urllib.parse.unquote(parsed.username) if parsed.username else None,
        "password": urllib.parse.unquote(parsed.password) if parsed.password else None,
    }


class MqttConnector(BaseConnector):
    def __init__(self, url: str, topic: str = DEFAULT_TOPIC, qos: int = 1, client_id: str | None = None):
        self.url = url
        self.topic = topic
        self.qos = qos
        self.client_id = client_id or f"forge-{os.getpid()}"
        self.stats = MqttStats()
        self._queue: queue.Queue[tuple[str, bytes, float]] = queue.Queue(maxsize=QUEUE_SIZE)
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._client = None

    @property
    def name(self) -> str:
        return "mqtt"

    # ── paho callbacks (network thread: never do real work here) ────────────
    def _on_connect(self, client, _userdata, _flags, reason_code, _props=None):
        if getattr(reason_code, "is_failure", False):
            self.stats.connected = False
            self.stats.last_error = f"connect refused: {reason_code}"
            log.warning("MQTT broker refused the connection: %s", reason_code)
            return
        self.stats.connected = True
        client.subscribe(self.topic, qos=self.qos)
        log.info("MQTT connected to %s:%s, subscribed to '%s'", self._host, self._port, self.topic)

    def _on_disconnect(self, _client, _userdata, _flags, reason_code, _props=None):
        self.stats.connected = False
        if not self._stop.is_set():
            log.warning("MQTT disconnected (%s); reconnecting", reason_code)

    def _on_message(self, _client, _userdata, msg):
        self.stats.received += 1
        try:
            self._queue.put_nowait((msg.topic, bytes(msg.payload), time.time()))
        except queue.Full:
            self.stats.dropped += 1

    # ── worker ──────────────────────────────────────────────────────────────
    def handle(self, topic: str, raw: bytes, received_at: float | None = None) -> bool:
        """Ingest one message. Returns True if accepted. Safe to call directly (tests)."""
        from fastapi import HTTPException
        from pydantic import ValidationError

        from app.ingest.router import ingest
        from app.ingest.schemas import IngestPacket

        self.stats.last_message_at = time.time()
        try:
            packet = IngestPacket(**parse_message(self.topic, topic, raw, now=received_at))
            ingest(packet, _key="mqtt")
        except PayloadError as exc:
            self.stats.reject("bad_payload", f"{topic}: {exc}")
            return False
        except ValidationError as exc:
            self.stats.reject("invalid", f"{topic}: {exc.errors()[0].get('msg', 'invalid')}")
            return False
        except HTTPException as exc:
            reason = {409: "duplicate", 422: "rejected"}.get(exc.status_code, "rejected")
            self.stats.reject(reason, f"{topic}: {exc.detail}")
            return False
        except Exception as exc:  # keep the connector alive whatever one message does
            self.stats.reject("error", f"{topic}: {type(exc).__name__}: {exc}")
            log.exception("MQTT message handling failed")
            return False
        self.stats.accepted += 1
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                topic, raw, received_at = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self.handle(topic, raw, received_at)

    def start(self) -> None:
        import paho.mqtt.client as mqtt

        cfg = broker_settings(self.url)
        self._host, self._port = cfg["host"], cfg["port"]
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id)
        if cfg["username"]:
            client.username_pw_set(cfg["username"], cfg["password"])
        if cfg["tls"]:
            client.tls_set(ca_certs=os.getenv("FORGE_MQTT_CA_FILE") or None)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client = client
        self._stop.clear()
        self._worker = threading.Thread(target=self._run, daemon=True, name="mqtt-ingest")
        self._worker.start()
        # connect_async + loop_start: a broker that is down at startup does not block the API.
        client.connect_async(self._host, self._port, keepalive=30)
        client.loop_start()
        log.info("MQTT connector starting (broker %s:%s, tls=%s)", self._host, self._port, cfg["tls"])

    def stop(self) -> None:
        self._stop.set()
        if self._client is not None:
            self._client.disconnect()
            self._client.loop_stop()
        if self._worker is not None:
            self._worker.join(timeout=5)

    def status(self) -> dict:
        s = self.stats
        return {
            "enabled": True,
            "connected": s.connected,
            "topic": self.topic,
            "received": s.received,
            "accepted": s.accepted,
            "rejected": s.rejected,
            "rejected_by_reason": dict(s.rejected_by_reason),
            "dropped": s.dropped,
            "queued": self._queue.qsize(),
            "last_message_at": s.last_message_at,
            "last_error": s.last_error,
        }


_connector: MqttConnector | None = None


def get_mqtt() -> MqttConnector | None:
    return _connector


def start_from_env() -> MqttConnector | None:
    """Start the connector if FORGE_MQTT_URL is set."""
    global _connector
    url = os.getenv("FORGE_MQTT_URL", "").strip()
    if not url:
        return None
    try:
        qos = int(os.getenv("FORGE_MQTT_QOS", "1"))
    except ValueError:
        qos = 1
    conn = MqttConnector(url, os.getenv("FORGE_MQTT_TOPIC", DEFAULT_TOPIC).strip() or DEFAULT_TOPIC, qos=min(max(qos, 0), 2))
    try:
        conn.start()
    except ValueError as exc:
        log.error("MQTT not started: %s", exc)
        return None
    _connector = conn
    return conn


def stop() -> None:
    global _connector
    if _connector is not None:
        _connector.stop()
        _connector = None
