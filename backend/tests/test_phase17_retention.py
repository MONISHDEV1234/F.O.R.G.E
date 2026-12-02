"""Phase 17: Cross-Batch Aggregation, Integer Watermark & Legacy Migration Tests."""

from __future__ import annotations

import sqlite3
import tempfile
import time
from pathlib import Path

import numpy as np

from app.core import db as db_mod
from app.core.config import settings
from app.services import retention_service


class TestPhase17RetentionIntegrity:
    def test_cross_batch_merge_exact_sufficient_statistics(self, monkeypatch):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "p17_cross_batch.db"
            monkeypatch.setattr(settings, "db_path", str(tmp_db))
            monkeypatch.setattr(settings, "retention_raw_hours", 24)
            monkeypatch.setattr(retention_service, "BATCH_ROWS", 5)

            if getattr(db_mod._local, "conn", None) is not None:
                db_mod._local.conn.close()
                db_mod._local.conn = None
            try:
                db_mod.init_db()
                now = time.time()
                bucket_ts = float(int(now - 20.0))
                vals = [0.10, 0.25, 0.40, 0.15, 0.80, 0.55, 0.30, 0.95, 0.20, 0.60, 0.45, 0.70]
                conn = db_mod.get_conn()
                conn.executemany(
                    "INSERT INTO telemetry (machine_id, part_id, ts, channel, value, inserted_at) VALUES (?,?,?,?,?,?)",
                    [
                        ("m_p17", "spindle", bucket_ts + i * 0.05, "spindle_vib_rms", v, now - 10.0)
                        for i, v in enumerate(vals)
                    ],
                )
                conn.commit()

                # 12 rows / BATCH_ROWS=5 -> 3 batches crossing the same 1s bucket boundary
                res = retention_service.run_retention_cycle(max_batches=10)
                assert res["downsampled_buckets"] > 0

                row = db_mod.fetchone(
                    "SELECT * FROM telemetry_1s WHERE machine_id = 'm_p17' AND bucket_ts = ?",
                    (bucket_ts,),
                )
                assert row is not None
                assert row["sample_count"] == len(vals)
                assert abs(row["value_sum"] - float(np.sum(vals))) < 1e-9
                assert abs(row["value_sq_sum"] - float(np.sum(np.square(vals)))) < 1e-9
                assert abs(row["mean"] - float(np.mean(vals))) < 1e-9
                assert abs(row["std"] - float(np.std(vals, ddof=0))) < 1e-9
                assert abs(row["min"] - float(np.min(vals))) < 1e-9
                assert abs(row["max"] - float(np.max(vals))) < 1e-9

                # Idempotency: second pass must not double-count
                res2 = retention_service.run_retention_cycle(max_batches=10)
                assert res2["downsampled_buckets"] == 0
                row2 = db_mod.fetchone(
                    "SELECT sample_count, mean, std FROM telemetry_1s WHERE machine_id = 'm_p17' AND bucket_ts = ?",
                    (bucket_ts,),
                )
                assert row2["sample_count"] == len(vals)
                assert abs(row2["mean"] - row["mean"]) < 1e-12

                # Integer watermark storage check
                wm = db_mod.fetchone("SELECT typeof(value) AS tp, value FROM retention_state WHERE key = ?", ("last_downsampled_telemetry_id",))
                assert wm["tp"] == "integer"
                assert wm["value"] == 12
            finally:
                if getattr(db_mod._local, "conn", None) is not None:
                    db_mod._local.conn.close()
                    db_mod._local.conn = None

    def test_legacy_db_migration_preserves_historical_aggregates(self, monkeypatch):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "p17_legacy.db"
            # Construct a pre-Phase-17 SQLite database
            raw_conn = sqlite3.connect(str(tmp_db))
            raw_conn.executescript(
                """
                CREATE TABLE telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    machine_id TEXT NOT NULL, part_id TEXT NOT NULL,
                    ts REAL NOT NULL, channel TEXT NOT NULL, value REAL NOT NULL,
                    inserted_at REAL NOT NULL
                );
                CREATE TABLE retention_state (key TEXT PRIMARY KEY, value REAL NOT NULL);
                INSERT INTO retention_state (key, value) VALUES ('last_downsampled_telemetry_id', 99796.0);
                CREATE TABLE telemetry_1s (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    machine_id TEXT NOT NULL, part_id TEXT NOT NULL,
                    bucket_ts REAL NOT NULL, channel TEXT NOT NULL,
                    mean REAL, std REAL, min REAL, max REAL
                );
                CREATE UNIQUE INDEX idx_tel1s_uniq ON telemetry_1s(machine_id, part_id, bucket_ts, channel);
                INSERT INTO telemetry_1s (machine_id, part_id, bucket_ts, channel, mean, std, min, max)
                VALUES ('m_leg', 'spindle', 1764000000.0, 'spindle_vib_rms', 0.42, 0.05, 0.35, 0.50);
                """
            )
            raw_conn.commit()
            raw_conn.close()

            monkeypatch.setattr(settings, "db_path", str(tmp_db))
            if getattr(db_mod._local, "conn", None) is not None:
                db_mod._local.conn.close()
                db_mod._local.conn = None
            try:
                db_mod.init_db()
                wm = db_mod.fetchone("SELECT typeof(value) AS tp, value FROM retention_state WHERE key = 'last_downsampled_telemetry_id'")
                assert wm["tp"] == "integer"
                assert wm["value"] == 99796

                leg = db_mod.fetchone("SELECT * FROM telemetry_1s WHERE machine_id = 'm_leg'")
                assert leg["sample_count"] is None
                assert leg["mean"] == 0.42
                assert leg["std"] == 0.05
            finally:
                if getattr(db_mod._local, "conn", None) is not None:
                    db_mod._local.conn.close()
                    db_mod._local.conn = None
