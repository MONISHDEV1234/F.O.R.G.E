"""Serving the built UI from the API: SPA fallback without shadowing the API or leaking files."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import mount_web_ui


def test_spa_serving(tmp_path):
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<div id=root></div>")
    (root / "assets" / "app.js").write_text("js")
    (root / "favicon.svg").write_text("<svg/>")
    app = FastAPI()
    assert mount_web_ui(app, str(root))
    c = TestClient(app)
    assert c.get("/").text == c.get("/machines/cnc_mill_01").text == "<div id=root></div>"
    assert c.get("/assets/app.js").text == "js" and c.get("/favicon.svg").text == "<svg/>"
    assert c.get("/api/nothing").status_code == 404
    for path in ("/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt"):
        assert "TOPSECRET" not in c.get(path).text


def test_missing_build_is_skipped(tmp_path):
    assert mount_web_ui(FastAPI(), str(tmp_path)) is False
