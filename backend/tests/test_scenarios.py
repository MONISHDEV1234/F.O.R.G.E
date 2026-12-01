"""Clean-clone & scenario data-source tests for /api/stream/scenarios."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.api import stream as stream_mod


def test_clean_clone_without_mafaulda_labels_unbalance_and_misalignment_simulated(
    monkeypatch, tmp_path: Path
):
    """When mafaulda_features.npz is absent, MaFaulDa scenarios must be labeled simulated, never real."""
    missing = tmp_path / "nonexistent_mafaulda_features.npz"
    monkeypatch.setattr(stream_mod, "_MAFAULDA_NPZ_PATH", missing)

    with TestClient(app) as client:
        r = client.get("/api/stream/scenarios")
        assert r.status_code == 200
        body = r.json()
        assert body["mafaulda_ready"] is False
        by_id = {s["id"]: s for s in body["scenarios"]}
        for sid in ("unbalance", "misalignment"):
            assert by_id[sid]["data_source"] == "simulated"
            assert "real" not in by_id[sid]["data_source"].lower()

        r_unb = client.post("/api/stream/scenario/unbalance")
        assert r_unb.status_code == 200
        assert r_unb.json()["data_source"] == "simulated"

        r_mis = client.post("/api/stream/scenario/misalignment")
        assert r_mis.status_code == 200
        assert r_mis.json()["data_source"] == "simulated"

        # Restore nominal
        client.post("/api/stream/replay/stop")
