"""
Tests for Phase 3 ML pipeline:
  - Machine/part registry
  - Time-based rolling windows (real ts & Δt)
  - Feature extraction
  - Per-part Isolation Forest (healthy-only training)
  - Z-score attribution
  - NAMUR NE 107 mapping
  - End-to-end baseline learning + per-part fault isolation via /api/machines & /api/parts
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.features.extractors import extract_part_features, feature_names_for_sensors
from app.features.windows import TimeRollingBuffer
from app.main import app
from app.ml.attribution import compute_attribution
from app.ml.baseline import baseline_engine
from app.ml.isolation_forest import PartIsolationForest
from app.ml.namur import map_namur
from app.ml.registry import load_machine_spec


class TestRegistry:
    def test_cnc_mill_loads_six_parts(self):
        spec = load_machine_spec("cnc_mill")
        assert spec.machine_type == "cnc_mill"
        assert len(spec.parts) == 6
        part_ids = {p.id for p in spec.parts}
        assert part_ids == {
            "spindle",
            "drive_motor",
            "ball_screw",
            "coolant",
            "tool_holder",
            "electrical_cabinet",
        }
        assert spec.sensor_to_part["spindle_vib_rms"] == "spindle"
        assert spec.sensor_to_part["motor_temp"] == "drive_motor"


class TestTimeRollingBuffer:
    def test_evicts_old_samples_by_timestamp(self):
        buf = TimeRollingBuffer(window_seconds=5.0, min_samples=2)
        assert buf.push(100.0, {"a": 1.0}) is None
        dt = buf.push(102.0, {"a": 2.0})
        assert dt == pytest.approx(2.0)
        buf.push(106.5, {"a": 3.0})  # 100.0 is now < 101.5 -> evicted
        assert len(buf) == 2
        assert buf.samples[0].ts == pytest.approx(102.0)

    def test_soft_ooo_insertion_keeps_order(self):
        buf = TimeRollingBuffer(window_seconds=10.0, min_samples=2)
        buf.push(100.0, {"a": 1.0})
        buf.push(105.0, {"a": 3.0})
        buf.push(102.0, {"a": 2.0})
        ts_list = [s.ts for s in buf.samples]
        assert ts_list == [100.0, 102.0, 105.0]


class TestFeaturesAndIsolationForest:
    def test_extract_part_features_shape_and_roc(self):
        buf = TimeRollingBuffer(window_seconds=10.0, min_samples=2)
        buf.push(10.0, {"spindle_vib_rms": 0.4, "rpm": 3000.0})
        buf.push(12.0, {"spindle_vib_rms": 0.8, "rpm": 3000.0})
        sensors = ("spindle_vib_rms", "spindle_vib_crest", "rpm")
        vec, names = extract_part_features(buf.samples, sensors)
        assert len(vec) == len(names) == 21  # 3 sensors × 7 stats
        # roc for spindle_vib_rms: (0.8 - 0.4) / 2.0 = 0.2
        roc_idx = names.index("spindle_vib_rms__roc")
        assert vec[roc_idx] == pytest.approx(0.2, abs=1e-4)

    def test_iforest_healthy_low_risk_anomaly_high_risk(self):
        rng = np.random.default_rng(42)
        X_healthy = rng.normal(loc=0.0, scale=1.0, size=(200, 6))
        X_fault = rng.normal(loc=5.0, scale=1.5, size=(20, 6))

        clf = PartIsolationForest()
        clf.fit(X_healthy, feature_names=[f"f{i}" for i in range(6)])

        healthy_scores = [clf.score(x).risk_raw for x in X_healthy[:20]]
        fault_scores = [clf.score(x).risk_raw for x in X_fault]
        assert np.mean(healthy_scores) < 25.0
        assert np.mean(fault_scores) > 75.0


class TestAttributionAndNamur:
    def test_z_score_attribution_names_shifted_sensor(self):
        names = feature_names_for_sensors(["spindle_vib_rms", "rpm"])
        mean = np.zeros(len(names))
        std = np.ones(len(names))
        x = np.zeros(len(names))
        x[names.index("spindle_vib_rms__mean")] = 6.5  # strong positive shift

        attr = compute_attribution(x, names, mean, std)
        assert attr.top_sensor == "spindle_vib_rms"
        assert attr.direction == "high"
        assert attr.top_z == pytest.approx(6.5)

    def test_namur_thresholds(self):
        assert map_namur(90.0, baseline_state="collecting").code == "C"
        assert map_namur(15.0, baseline_state="active").code == "N"
        assert map_namur(42.0, baseline_state="active").code == "M"
        assert map_namur(65.0, baseline_state="active").code == "O"
        assert map_namur(88.0, baseline_state="active").code == "F"


class TestEndToEndPartHealthAPI:
    def test_baseline_learning_and_per_part_fault_isolation(self, monkeypatch):
        # Use 30-sample warmup (6s @ 5Hz) so Isolation Forest has a solid baseline
        monkeypatch.setattr(settings, "baseline_warmup_samples", 30)
        machine_id = f"test_mill_phase3_{int(time.time() * 1000)}"
        baseline_engine.reset_machine(machine_id)

        with TestClient(app) as client:
            headers = {"X-Device-Key": "devkey-sim-001"}
            base_ts = time.time()

            rng = np.random.default_rng(7)
            # 1. Feed 30 healthy packets -> completes warmup and fits per-part models
            for i in range(30):
                pkt = {
                    "machine_id": machine_id,
                    "device_id": "test_device",
                    "ts": base_ts + i * 0.2,
                    "channels": {
                        "spindle_vib_rms": float(0.40 + rng.normal(0, 0.02)),
                        "spindle_vib_crest": float(3.0 + rng.normal(0, 0.08)),
                        "rpm": float(3200.0 + rng.normal(0, 10.0)),
                        "coolant_flow": float(12.0 + rng.normal(0, 0.1)),
                        "coolant_temp": float(28.0 + rng.normal(0, 0.2)),
                        "coolant_pressure": float(4.0 + rng.normal(0, 0.05)),
                    },
                }
                resp = client.post("/api/ingest", json=pkt, headers=headers)
                assert resp.status_code == 200

            r_mach = client.get(f"/api/machines/{machine_id}")
            assert r_mach.status_code == 200
            mach_data = r_mach.json()
            assert mach_data["baseline_state"] == "active"

            # 2. Inject a clear fault ONLY on spindle (keep coolant normal) for 6s
            for j in range(30):
                pkt = {
                    "machine_id": machine_id,
                    "device_id": "test_device",
                    "ts": base_ts + (30 + j) * 0.2,
                    "channels": {
                        "spindle_vib_rms": float(2.80 + rng.normal(0, 0.05)),
                        "spindle_vib_crest": float(6.5 + rng.normal(0, 0.1)),
                        "rpm": float(3200.0 + rng.normal(0, 10.0)),
                        "coolant_flow": float(12.0 + rng.normal(0, 0.1)),
                        "coolant_temp": float(28.0 + rng.normal(0, 0.2)),
                        "coolant_pressure": float(4.0 + rng.normal(0, 0.05)),
                    },
                }
                resp = client.post("/api/ingest", json=pkt, headers=headers)
                assert resp.status_code == 200

            r_spindle = client.get(f"/api/parts/{machine_id}/spindle")
            r_coolant = client.get(f"/api/parts/{machine_id}/coolant")
            assert r_spindle.status_code == 200
            assert r_coolant.status_code == 200

            spindle = r_spindle.json()
            coolant = r_coolant.json()
            assert spindle["risk_ema"] > 60.0
            assert spindle["namur_code"] in ("O", "F")
            assert spindle["attribution"]["top_sensor"] in ("spindle_vib_rms", "spindle_vib_crest")
            assert coolant["risk_ema"] < 35.0
            assert coolant["namur_code"] == "N"


class TestHustRealReplayE2E:
    def test_hust_bearing_baseline_and_fault_replay(self):
        """End-to-end Phase 3 test on real HUST 6206 data via /api/ingest."""
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        npz_path = root / "data" / "processed" / "hust_features.npz"
        if not npz_path.exists():
            pytest.skip("hust_features.npz not present")

        sys.path.insert(0, str(root))
        from data_tools.replay_hust_e2e import run_e2e_replay

        summary = run_e2e_replay(save_outputs=False)
        assert summary["model_info"]["fitted"] is True
        assert summary["model_info"]["train_windows"] == 398
        assert summary["model_info"]["n_features"] == 19

        phases = summary["replay_phases"]
        # Held-out normal: 0 persistence alarm episodes
        assert phases["normal"]["persistence_episodes"] == 0
        assert phases["normal"]["risk_ema_median"] < 40.0

        # Inner, outer, ball faults: detected with persistence + NAMUR F + envelope/high-freq attribution
        for fault in ("inner", "outer", "ball"):
            assert phases[fault]["persistence_episodes"] >= 1
            assert phases[fault]["namur_counts"].get("F", 0) > 100
            assert phases[fault]["risk_ema_median"] > 80.0
            grp = phases[fault]["attribution_group_counts"]
            assert grp.get("envelope", 0) + grp.get("fft_band", 0) == phases[fault]["n_windows"]
