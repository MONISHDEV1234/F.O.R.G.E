"""Phase 13: Deployment, Configuration, Health & Observability Regression Tests."""

from __future__ import annotations

import logging
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, settings
from app.main import app


class TestPhase13DeploymentAndObservability:
    def test_health_reports_degraded_when_db_fails(self, monkeypatch):
        from app.api import health as health_mod

        def _boom(*args, **kwargs):
            raise RuntimeError("simulated db outage")

        monkeypatch.setattr(health_mod, "fetchone", _boom)
        with TestClient(app) as client:
            resp = client.get("/health")
            assert resp.status_code == 200
            body = resp.json()
            assert body["db_ok"] is False
            assert body["status"] == "degraded"

    def test_settings_rejects_invalid_ema_alpha(self):
        with pytest.raises(ValueError, match="risk_ema_alpha"):
            Settings(risk_ema_alpha=1.5)
        with pytest.raises(ValueError, match="risk_ema_alpha"):
            Settings(risk_ema_alpha=0.0)

    def test_startup_logs_do_not_expose_secrets(self, caplog):
        with caplog.at_level(logging.INFO, logger="forge"):
            with TestClient(app) as client:
                assert client.get("/health").status_code == 200
        joined = "\n".join(rec.message for rec in caplog.records)
        assert "Startup complete." in joined
        assert settings.secret_key not in joined
        assert "devkey-sim-001" not in joined
