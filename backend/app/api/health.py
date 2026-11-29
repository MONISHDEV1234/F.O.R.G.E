"""
api/health.py — /health and /api/status endpoints.
No auth required. Used by setup scripts and monitors.
"""
import time
import platform
import sys
from fastapi import APIRouter
from pydantic import BaseModel
from app.core.config import settings
from app.core.db import fetchone

router = APIRouter()


class HealthResponse(BaseModel):
    status: str
    version: str
    uptime_s: float
    python: str
    db_ok: bool
    local_llm_loaded: bool
    gemini_configured: bool


_start = time.time()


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

    return HealthResponse(
        status="ok",
        version="4.0.0",
        uptime_s=round(time.time() - _start, 1),
        python=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        db_ok=db_ok,
        local_llm_loaded=bool(settings.local_llm_model_path),
        gemini_configured=bool(settings.gemini_api_key),
    )
