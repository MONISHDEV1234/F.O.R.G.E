"""
api/health.py — /health and /api/status endpoints.
No auth required. Used by setup scripts and monitors.
"""
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from fastapi import APIRouter
from pydantic import BaseModel
from app.core.config import settings
from app.core.db import fetchone

router = APIRouter()

_PROBE_TIMEOUT_S = 0.5
_PROBE_TTL_S = 5.0
_probe_lock = threading.Lock()
_probe_cache: dict[tuple[str, str, str], tuple[float, bool, str]] = {}


class HealthResponse(BaseModel):
    status: str
    version: str
    uptime_s: float
    python: str
    db_ok: bool
    local_llm_loaded: bool
    llm_endpoint_configured: bool
    local_llm_reachable: bool
    local_llm_status: str
    gemini_configured: bool
    mqtt: dict | None = None


_start = time.time()


def _probe_url_for(provider: str, raw_endpoint: str) -> str | None:
    parsed = urllib.parse.urlsplit(raw_endpoint.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    if provider in ("llama.cpp", "llama_cpp", "llama-server"):
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/v1/models", "", ""))
    if provider == "ollama":
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/api/tags", "", ""))
    return None


def check_local_llm_health(use_cache: bool = True) -> tuple[bool, bool, str]:
    """
    Distinguish LLM endpoint configuration from live reachability.

    Returns (endpoint_configured, reachable, status_label).
    Probes the lightweight metadata path (/v1/models or /api/tags) with a 0.5s timeout
    and caches the result for _PROBE_TTL_S (5.0s) to avoid stalling /health.
    """
    enabled = os.getenv("FORGE_EXPLAIN_LLM", "0").strip() == "1"
    provider = os.getenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp").strip().lower()
    raw_ep = os.getenv("FORGE_EXPLAIN_ENDPOINT", "").strip()
    probe_url = _probe_url_for(provider, raw_ep) if raw_ep else None
    configured = bool(probe_url)

    if not configured:
        return False, False, "unconfigured"
    if not enabled:
        return True, False, "disabled"

    cache_key = (str(enabled), provider, probe_url or "")
    now = time.monotonic()
    if use_cache:
        with _probe_lock:
            cached = _probe_cache.get(cache_key)
            if cached is not None and (now - cached[0]) < _PROBE_TTL_S:
                return True, cached[1], cached[2]

    reachable = False
    status_label = "unreachable"
    try:
        req = urllib.request.Request(probe_url, method="GET")
        with urllib.request.urlopen(req, timeout=_PROBE_TIMEOUT_S) as resp:
            if 200 <= resp.status < 300:
                reachable = True
                status_label = "reachable"
            else:
                status_label = f"http_{resp.status}"
    except urllib.error.HTTPError as exc:
        status_label = f"http_{exc.code}"
    except (TimeoutError, socket.timeout):
        status_label = "timeout"
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            status_label = "timeout"
        else:
            status_label = "unreachable"
    except Exception:
        status_label = "error"

    with _probe_lock:
        _probe_cache[cache_key] = (now, reachable, status_label)
    return True, reachable, status_label


def _mqtt_health() -> dict | None:
    from app.connectors.mqtt_source import get_mqtt

    conn = get_mqtt()
    if conn is None:
        return None
    s = conn.status()
    return {"connected": s["connected"], "topic": s["topic"], "accepted": s["accepted"], "rejected": s["rejected"]}


@router.get("/health", response_model=HealthResponse, tags=["health"])
@router.get("/api/health", response_model=HealthResponse, tags=["health"])
def health():
    """Liveness + readiness check. Returns 200 when backend is usable."""
    # Quick DB round-trip
    try:
        fetchone("SELECT 1")
        db_ok = True
    except Exception:
        db_ok = False

    ep_configured, llm_reachable, llm_status = check_local_llm_health()

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version="4.0.0",
        uptime_s=round(time.time() - _start, 1),
        python=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        db_ok=db_ok,
        local_llm_loaded=llm_reachable,
        llm_endpoint_configured=ep_configured,
        local_llm_reachable=llm_reachable,
        local_llm_status=llm_status,
        gemini_configured=bool(settings.gemini_api_key),
        mqtt=_mqtt_health(),
    )
