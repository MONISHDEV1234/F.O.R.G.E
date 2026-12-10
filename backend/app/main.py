"""
app/main.py — FastAPI application factory for F.O.R.G.E. v4.0
Updated Phase 1: adds ingest router, device keys, simulator, retention service.
"""
import logging
import os
import zlib
import time
from contextlib import asynccontextmanager
import json as _stdlib_json
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from starlette.responses import Response

from app.core.config import settings
from app.core.db import init_db, execute, fetchone
from app.core.security import auth_guard, engineer_guard, hash_password, validate_jwt_secret_strength
from app.ingest.device_keys import load_env_keys
from app.api import health, auth, machines, metrics, parts, alerts, history, maintenance, stream, admin
from app.ingest import router as ingest_router
from app.web import mount_web_ui

logging.basicConfig(
    level=getattr(logging, os.getenv("FORGE_LOG_LEVEL", "INFO").strip().upper(), logging.INFO),
    format="%(asctime)s.%(msecs)03d %(levelname)-8s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("forge")


def _seed_users() -> None:
    if os.getenv("FORGE_DEV_DEMO_MODE", "0").strip() != "1":
        log.info("Demo user seeding skipped (FORGE_DEV_DEMO_MODE != 1).")
        return
    defaults = [
        ("operator", "operator123", "operator"),
        ("engineer", "engineer123", "engineer"),
        ("admin",    "admin123",    "admin"),
    ]
    for username, password, role in defaults:
        row = fetchone("SELECT password_hash FROM users WHERE username = ?", (username,))
        if row is None:
            execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, hash_password(password), role),
                commit=True,
            )
            log.info("Seeded dev demo user '%s' (role: %s)", username, role)


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("=" * 60)
    log.info("  F.O.R.G.E. v4.0 — Fault Observation & Real-time Gateway Engine")
    log.info("=" * 60)

    # 1. Security secret check & DB
    validate_jwt_secret_strength()
    init_db()

    # ML detectors are in-memory only; persisted active states are stale after restart.
    from app.services.health_service import reset_baselines_after_restart
    reset_baselines_after_restart()

    # 2. Users
    _seed_users()

    # 3. Device keys
    load_env_keys()

    # 4. Retention service + risk-history writer
    from app.services import history_service, retention_service
    retention_service.start()
    history_service.start()

    # 5. Simulator connector (disable with FORGE_SIMULATOR=0 when real edge nodes feed /api/ingest)
    from app.connectors.simulator import get_simulator
    sim = get_simulator()
    sim_enabled = os.getenv("FORGE_SIMULATOR", "1").strip() != "0"
    if sim_enabled:
        sim.start()
    else:
        log.info("Built-in simulator disabled (FORGE_SIMULATOR=0).")

    # 5b. Digital twins created in the UI keep simulating after a restart.
    from app.services.health_service import list_twins
    for twin in list_twins():
        sim.add_machine(twin["machine_id"], twin["machine_type"] or "cnc_mill", seed=zlib.crc32(twin["machine_id"].encode()) % 1000)

    # 6. MQTT connector (only when FORGE_MQTT_URL is set)
    from app.connectors import mqtt_source
    mqtt_source.start_from_env()

    log.info(
        "Startup complete. Backend on %s:%s (db=%s, warmup=%d, retention=%dh, device_keys=%d)",
        settings.host,
        settings.port,
        settings.db_path,
        settings.baseline_warmup_samples,
        settings.retention_raw_hours,
        len(settings.parsed_device_keys()),
    )
    yield

    # Shutdown
    sim.stop()
    mqtt_source.stop()
    retention_service.stop()
    history_service.stop()
    log.info("Shutting down.")


def create_app() -> FastAPI:
    app = FastAPI(
        title="F.O.R.G.E. v4.0",
        description="Fault Observation & Real-time Gateway Engine",
        version="4.0.0",
        lifespan=lifespan,
    )

    raw_origins = os.getenv("FORGE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    cors_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    _auth = [Depends(auth_guard)]
    app.include_router(health.router,            prefix="")
    app.include_router(metrics.router,           prefix="", dependencies=[Depends(auth_guard)])
    app.include_router(ingest_router.router,     prefix="")
    app.include_router(auth.router,              prefix="/api/auth",     tags=["auth"])
    app.include_router(machines.router,          prefix="/api/machines", tags=["machines"], dependencies=_auth)
    app.include_router(parts.router,             prefix="/api/parts",    tags=["parts"],    dependencies=_auth)
    app.include_router(alerts.router,            prefix="/api/alerts",   tags=["alerts"],   dependencies=_auth)
    app.include_router(history.router,           prefix="/api/history",  tags=["history"],  dependencies=_auth)
    app.include_router(maintenance.router,       prefix="/api/maintenance", tags=["maintenance"], dependencies=_auth)
    # Stream router guards each route itself (SSE accepts ?access_token=, controls need engineer).
    app.include_router(stream.router,            prefix="/api/stream",   tags=["stream"])
    app.include_router(admin.router,             prefix="/api/admin",    tags=["admin"],    dependencies=[Depends(engineer_guard)])

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(req: Request, exc: RequestValidationError) -> Response:
        """
        FastAPI's default handler echoes back the invalid input (which may contain
        NaN/Inf or non-serialisable exception objects) into a JSON response.
        We sanitise the error list so it always serialises cleanly.
        """
        def _sanitise(obj):
            if isinstance(obj, float):
                if obj != obj or obj == float("inf") or obj == float("-inf"):
                    return str(obj)
                return obj
            if isinstance(obj, dict):
                return {k: _sanitise(v) for k, v in obj.items()}
            if isinstance(obj, (list, tuple)):
                return [_sanitise(v) for v in obj]
            if isinstance(obj, Exception):
                return str(obj)
            # Anything else that isn't JSON-primitive: stringify it
            if not isinstance(obj, (str, int, bool, type(None))):
                return str(obj)
            return obj
        try:
            safe = _sanitise(exc.errors())
        except Exception:
            safe = [{"msg": "Validation error"}]
        return JSONResponse(status_code=422, content={"detail": safe})

    static_dir = os.getenv("FORGE_STATIC_DIR", "").strip()
    if static_dir:
        mount_web_ui(app, static_dir)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
        log_level="info",
    )
