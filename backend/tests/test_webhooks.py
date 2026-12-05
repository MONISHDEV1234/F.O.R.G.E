"""Alert webhooks: delivered to a real local receiver, signed, quiet on repeats, non-blocking."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.core.db import init_db
from app.services import alert_service, notify_service


@pytest.fixture
def receiver(monkeypatch):
    got: list[tuple[dict, bytes]] = []
    status = {"fail_first": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if status["fail_first"] > 0:
                status["fail_first"] -= 1
                self.send_response(500)
            else:
                got.append((dict(self.headers), body))
                self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("FORGE_ALERT_WEBHOOK_URL", f"http://127.0.0.1:{srv.server_port}/hook")
    monkeypatch.setattr(notify_service, "RETRY_DELAY_S", 0.01)
    init_db()
    yield got, status
    notify_service._queue.join()
    srv.shutdown()


def _alarm(mid, ts, state="O"):
    return alert_service.record_alarm(mid, "coolant", ts, state, 60.0 if state == "O" else 90.0, "coolant_flow", "{}", "flow low")


def test_notifies_on_open_and_escalation_only(receiver):
    got, _ = receiver
    mid = f"wh_{uuid.uuid4().hex[:6]}"
    _alarm(mid, 100.0)
    _alarm(mid, 160.0)  # repeat: quiet
    _alarm(mid, 220.0, "F")  # escalation
    notify_service._queue.join()
    events = [json.loads(b)["event"] for _, b in got]
    assert events == ["alert.opened", "alert.escalated"]
    first = json.loads(got[0][1])
    assert first["alert"]["machine_id"] == mid and "Out of Specification" in first["text"]


def test_signature_and_retry(receiver, monkeypatch):
    got, status = receiver
    monkeypatch.setenv("FORGE_ALERT_WEBHOOK_SECRET", "s3cret")
    status["fail_first"] = 2
    _alarm(f"wh_{uuid.uuid4().hex[:6]}", 100.0)
    notify_service._queue.join()
    assert len(got) == 1
    headers, body = got[0]
    assert headers["X-Forge-Signature"] == "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()


def test_min_state_f(receiver, monkeypatch):
    got, _ = receiver
    monkeypatch.setenv("FORGE_ALERT_WEBHOOK_MIN_STATE", "F")
    mid = f"wh_{uuid.uuid4().hex[:6]}"
    _alarm(mid, 100.0)
    _alarm(mid, 160.0, "F")
    notify_service._queue.join()
    assert [json.loads(b)["event"] for _, b in got] == ["alert.escalated"]


def test_unreachable_receiver_does_not_block(monkeypatch):
    init_db()
    monkeypatch.setenv("FORGE_ALERT_WEBHOOK_URL", "http://127.0.0.1:1/hook")
    monkeypatch.setattr(notify_service, "RETRY_DELAY_S", 0.01)
    t0 = time.monotonic()
    out = _alarm(f"wh_{uuid.uuid4().hex[:6]}", 100.0)
    assert out.kind == "opened" and time.monotonic() - t0 < 1.0
    notify_service._queue.join()


@pytest.mark.parametrize("url", ["", "file:///etc/passwd", "ftp://x/y"])
def test_disabled_or_unsafe_url(monkeypatch, url):
    monkeypatch.setenv("FORGE_ALERT_WEBHOOK_URL", url)
    assert notify_service.notify_alert("opened", {"namur_state": "F"}) is False
