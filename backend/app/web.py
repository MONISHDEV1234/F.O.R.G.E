"""Serve the built web UI from the API process (FORGE_STATIC_DIR), for single-container installs."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

log = logging.getLogger("forge.web")
_API_PREFIXES = ("api/", "health", "metrics", "docs", "redoc", "openapi.json")


def mount_web_ui(app: FastAPI, static_dir: str) -> bool:
    root = Path(static_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        log.warning("FORGE_STATIC_DIR=%s has no index.html; web UI not served", static_dir)
        return False
    if (root / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    # Registered after the API routers, so it only sees paths nothing else matched.
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(_API_PREFIXES):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (root / path).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})  # client-side route

    return True
