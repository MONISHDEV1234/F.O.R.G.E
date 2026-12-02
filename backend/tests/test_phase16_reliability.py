"""Phase 16: SQLite Retention, WAL Checkpoint & Queue Accounting Reliability Tests."""

from __future__ import annotations

import sqlite3
import tempfile
import time
from pathlib import Path

from app.core import db as db_mod
from app.core.config import settings
from app.services import retention_service
from app.virtual_lab.models import VirtualMachineConfig
from app.virtual_lab.runner import VirtualLabRunner
from fastapi.testclient import TestClient
from app.main import app


class TestPhase16DatabaseAndQueueReliability:
    def test_incremental_retention_idempotent_and_preserves_recent(self, monkeypatch):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "test_ret.db"
            monkeypatch.setattr(settings, "db_path", str(tmp_db))
            monkeypatch.setattr(settings, "retention_raw_hours", 1)
            # Reset thread-local connection so get_conn() opens tmp_db
            if getattr(db_mod._local, "conn", None) is not None:
                db_mod._local.conn.close()
                db_mod._local.conn = None
            try:
                db_mod.init_db()
                now = time.time()
                conn = db_mod.get_conn()
                # Insert 20 recent rows (5s old) and 20 expired rows (2h old)
                rows = [
                    ("m_ret", "spindle", now - 5.0 - (i * 0.1), "spindle_vib_rms", 0.25, now - 5.0)
                    for i in range(20)
                ] + [
                    ("m_ret", "spindle", now - 7200.0 - (i * 0.1), "spindle_vib_rms", 0.30, now - 7200.0)
                    for i in range(20)
                ]
                conn.executemany(
                    "INSERT INTO telemetry (machine_id, part_id, ts, channel, value, inserted_at) VALUES (?,?,?,?,?,?)",
                    rows,
                )
                conn.commit()

                res1 = retention_service.run_retention_cycle(max_batches=5)
                assert res1["downsampled_buckets"] > 0
                assert res1["pruned_rows"] == 20  # expired only; recent 20 preserved
                cnt_raw = db_mod.fetchone("SELECT COUNT(*) AS c FROM telemetry")["c"]
                assert cnt_raw == 20

                # Idempotent second pass
                res2 = retention_service.run_retention_cycle(max_batches=5)
                assert res2["downsampled_buckets"] == 0
                assert res2["pruned_rows"] == 0
            finally:
                if getattr(db_mod._local, "conn", None) is not None:
                    db_mod._local.conn.close()
                    db_mod._local.conn = None

    def test_runner_separates_generation_and_queue_drain_durations(self):
        cfg = VirtualMachineConfig(machine_id="p16_q_test", sample_hz=10.0, seed=42)
        with TestClient(app) as client:
            summary = VirtualLabRunner([cfg], scenario_name="p16_q", seed=42, client=client, start_ts=time.time()).run(
                duration_s=1.0, realtime=False, poll_model_outputs=False
            )
            assert summary.generated_packets == 10
            assert summary.accepted_packets == 10
            assert summary.generation_duration_s > 0.0
            assert summary.queue_drain_duration_s >= 0.0
            assert summary.final_queue_depth == 0
            assert summary.latency_p50_ms > 0.0
