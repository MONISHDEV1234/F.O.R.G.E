"""
app/services/notify_service.py — Optional webhook when an alert opens or escalates.

Set FORGE_ALERT_WEBHOOK_URL to enable. The JSON body carries a "text" summary (so
Slack/Mattermost/Teams-style incoming webhooks work as-is) plus the structured alert.
With FORGE_ALERT_WEBHOOK_SECRET set, X-Forge-Signature is "sha256=<HMAC of the body>".
Delivery runs on a background thread with retries, so scoring is never blocked.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import queue
import threading
import time
import urllib.parse
import urllib.request

log = logging.getLogger("forge.notify")

MAX_QUEUE = 200
ATTEMPTS = 3
RETRY_DELAY_S = 2.0
TIMEOUT_S = 5.0

_queue: queue.Queue[dict] = queue.Queue(maxsize=MAX_QUEUE)
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()


def webhook_url() -> str | None:
    url = os.getenv("FORGE_ALERT_WEBHOOK_URL", "").strip()
    if not url:
        return None
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        log.warning("FORGE_ALERT_WEBHOOK_URL must be http(s); webhook disabled")
        return None
    return url


def _min_state() -> str:
    state = os.getenv("FORGE_ALERT_WEBHOOK_MIN_STATE", "O").strip().upper()
    return state if state in ("O", "F") else "O"


def build_payload(event: str, alert: dict) -> dict:
    label = {"O": "Out of Specification", "F": "Failure"}.get(alert["namur_state"], alert["namur_state"])
    verb = "escalated to" if event == "escalated" else "raised:"
    return {
        "text": (
            f"F.O.R.G.E. alert {verb} {label} on {alert['machine_id']} / {alert['part_id']} "
            f"(risk {alert['risk_score']:.0f}/100). {alert.get('explanation') or ''}"
        ).strip(),
        "event": f"alert.{event}",
        "alert": alert,
    }


def notify_alert(event: str, alert: dict) -> bool:
    """Queue a notification. Returns True if it was queued."""
    if webhook_url() is None or (_min_state() == "F" and alert["namur_state"] != "F"):
        return False
    try:
        _queue.put_nowait(build_payload(event, alert))
    except queue.Full:
        log.warning("Webhook queue full; dropping notification for alert %s", alert.get("id"))
        return False
    _ensure_worker()
    return True


def deliver(payload: dict) -> bool:
    url = webhook_url()
    if url is None:
        return False
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "forge-webhook"}
    secret = os.getenv("FORGE_ALERT_WEBHOOK_SECRET", "")
    if secret:
        headers["X-Forge-Signature"] = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    for attempt in range(1, ATTEMPTS + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=TIMEOUT_S):
                return True
        except Exception as exc:
            # The URL often embeds a token, so it is never logged.
            log.warning("Webhook delivery failed (attempt %d/%d): %s", attempt, ATTEMPTS, type(exc).__name__)
            if attempt < ATTEMPTS:
                time.sleep(RETRY_DELAY_S * attempt)
    return False


def _run() -> None:
    while True:
        payload = _queue.get()
        try:
            deliver(payload)
        except Exception as exc:
            log.warning("Webhook worker error: %s", type(exc).__name__)
        finally:
            _queue.task_done()


def _ensure_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, daemon=True, name="webhook")
            _worker.start()
