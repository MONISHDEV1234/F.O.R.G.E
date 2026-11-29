"""
End-to-end Phase 3 proof on real HUST bearing data through POST /api/ingest.

1. Registers a new machine (`hust_6206_e2e`, machine_type="hust_bearing") in an
   isolated SQLite database.
2. Replays healthy normal files (`N600.mat`, `N602.mat`) through `/api/ingest`
   (dt = 0.05 s) to learn the per-part baseline, logging progress and fitted
   IsolationForest parameters.
3. Replays held-out normal (`N604.mat`) followed by fault files (`I604.mat`,
   `O604.mat`, `B604.mat`) through `/api/ingest`, recording:
     - 0–100 risk_raw & risk_ema (heuristic risk index, not probability)
     - persistence-filtered alarm (k=3 of last n=5 windows with risk_raw >= 60 or is_anomaly)
     - Z-score attribution (top feature, feature group, z-score, direction)
     - NAMUR NE 107 status (C / N / M / O / F)
4. Saves outputs to:
     - docs/hust_replay_trace.csv
     - docs/hust_replay_summary.json

Run:
    cd /home/dark/Documents/FORGE/forge
    backend/venv/bin/python data_tools/replay_hust_e2e.py
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

import app.core.db as db_mod
from app.core.config import settings
from app.core.db import execute, init_db
from app.main import app
from app.ml.baseline import baseline_engine
from app.services import health_service

NPZ_PATH = ROOT / "data" / "processed" / "hust_features.npz"
OUT_CSV = ROOT / "docs" / "hust_replay_trace.csv"
OUT_JSON = ROOT / "docs" / "hust_replay_summary.json"


def feature_group(feat_name: str) -> str:
    """Classify a HUST feature name into time_domain / fft_band / envelope."""
    base = feat_name.split("__", 1)[0]
    if base.startswith("env_"):
        return "envelope"
    if base.startswith("fft_band_"):
        return "fft_band"
    return "time_domain"


def load_hust_file_windows(file_name: str) -> tuple[np.ndarray, list[str]]:
    d = np.load(str(NPZ_PATH), allow_pickle=True)
    meta = d["metadata"][0]
    feat_names = list(meta["feature_names"])
    for entry in meta["file_registry"]:
        if entry["source_file"] == file_name:
            lbl = entry["fault_type"]
            X = d[f"X_{lbl}"][entry["class_row_start"] : entry["class_row_end"]]
            return X, feat_names
    raise FileNotFoundError(f"{file_name} not found in {NPZ_PATH}")


def run_e2e_replay(save_outputs: bool = True) -> dict:
    """Run the full /api/ingest replay on HUST bearing 6206 and return summary."""
    with tempfile.TemporaryDirectory() as tmpdir:
        orig_db = settings.db_path
        orig_warmup = settings.baseline_warmup_samples
        try:
            settings.db_path = Path(tmpdir) / "e2e_hust.db"
            settings.baseline_warmup_samples = 398  # Both N600.mat (199w) + N602.mat (199w)
            db_mod._local = db_mod.threading.local()
            init_db()
            health_service._cache.clear()
            baseline_engine.reset_machine("hust_6206_e2e", machine_type="hust_bearing")

            with TestClient(app) as client:
                from app.connectors.simulator import get_simulator
                get_simulator().stop()
                return _run_with_client(client, save_outputs)
        finally:
            settings.db_path = orig_db
            settings.baseline_warmup_samples = orig_warmup
            db_mod._local = db_mod.threading.local()
            health_service._cache.clear()


def _run_with_client(client: TestClient, save_outputs: bool) -> dict:
            # Pre-register machine_type = "hust_bearing" (after lifespan init_db)
            execute(
                """INSERT OR IGNORE INTO machine_registry
                   (machine_id, machine_type, display_name, baseline_state, baseline_pct)
                   VALUES (?, ?, ?, 'collecting', 0.0)""",
                ("hust_6206_e2e", "hust_bearing", "HUST 6206 E2E Replay"),
                commit=True,
            )
            headers = {"X-Device-Key": "devkey-sim-001"}

            ts = 1_700_000_000.0
            dt = 0.05  # 50 ms hop (51,200 Hz / 2,560 samples)

            # 1. Baseline learning: N600.mat (199w) + N602.mat (199w)
            baseline_progress = []
            for fname in ["N600.mat", "N602.mat"]:
                X, feat_names = load_hust_file_windows(fname)
                for i, row in enumerate(X):
                    ts += dt
                    channels = {name: float(row[j]) for j, name in enumerate(feat_names)}
                    resp = client.post(
                        "/api/ingest",
                        json={
                            "machine_id": "hust_6206_e2e",
                            "device_id": "replay_hust",
                            "ts": round(ts, 4),
                            "channels": channels,
                        },
                        headers=headers,
                    )
                    assert resp.status_code == 200, resp.text
                    body = resp.json()
                    if i in (0, 99, 198) or body["baseline_state"] == "trained":
                        baseline_progress.append({
                            "file": fname,
                            "window_idx": i,
                            "baseline_state": body["baseline_state"],
                            "baseline_pct": round(body["baseline_pct"], 1),
                        })

            m_state = client.get("/api/machines/hust_6206_e2e").json()
            part_rt = baseline_engine._machines["hust_6206_e2e"]["bearing"]
            model_info = {
                "fitted": part_rt.detector.fitted,
                "train_windows": len(part_rt.train_windows),
                "n_features": len(part_rt.feature_names),
                "healthy_score_median": round(part_rt.detector._healthy_median, 5),
                "healthy_score_iqr": round(part_rt.detector._healthy_iqr, 5),
                "machine_baseline_state": m_state["baseline_state"],
            }

            # 2. Replay held-out normal + faults (inner, outer, ball)
            replay_files = [
                ("N604.mat", "normal"),
                ("I604.mat", "inner"),
                ("O604.mat", "outer"),
                ("B604.mat", "ball"),
            ]

            trace_rows: list[dict] = []
            recent_anom: list[int] = []
            phase_summaries: dict[str, dict] = {}

            for fname, true_label in replay_files:
                X, feat_names = load_hust_file_windows(fname)
                recent_anom.clear()
                phase_rows: list[dict] = []
                episodes = 0
                prev_alarm = 0

                for i, row in enumerate(X):
                    ts += dt
                    channels = {name: float(row[j]) for j, name in enumerate(feat_names)}
                    resp = client.post(
                        "/api/ingest",
                        json={
                            "machine_id": "hust_6206_e2e",
                            "device_id": "replay_hust",
                            "ts": round(ts, 4),
                            "channels": channels,
                        },
                        headers=headers,
                    )
                    assert resp.status_code == 200, resp.text

                    p_detail = client.get("/api/parts/hust_6206_e2e/bearing").json()
                    risk_raw = float(p_detail["risk_raw"])
                    risk_ema = float(p_detail["risk_ema"])
                    namur_code = p_detail["namur_code"]
                    attr = p_detail.get("attribution") or {}
                    top_sensor = attr.get("top_sensor", "")
                    top_feature = attr.get("top_feature", "")
                    top_z = float(attr.get("top_z", 0.0))
                    direction = attr.get("direction", "nominal")

                    # Persistence rule: k=3 of last n=5 windows with risk_raw >= 55 (NAMUR O/F boundary)
                    is_anom = 1 if risk_raw >= 55.0 else 0
                    recent_anom.append(is_anom)
                    if len(recent_anom) > 5:
                        recent_anom.pop(0)
                    pers_alarm = 1 if sum(recent_anom) >= 3 else 0
                    if pers_alarm == 1 and prev_alarm == 0:
                        episodes += 1
                    prev_alarm = pers_alarm

                    rec = {
                        "file": fname,
                        "true_label": true_label,
                        "window_idx": i,
                        "ts": round(ts, 4),
                        "risk_raw": risk_raw,
                        "risk_ema": risk_ema,
                        "namur_code": namur_code,
                        "pers_alarm": pers_alarm,
                        "top_sensor": top_sensor,
                        "top_feature": top_feature,
                        "top_group": feature_group(top_sensor),
                        "top_z": round(top_z, 3),
                        "direction": direction,
                    }
                    trace_rows.append(rec)
                    phase_rows.append(rec)

                risks = [r["risk_ema"] for r in phase_rows]
                namur_counts = dict(Counter(r["namur_code"] for r in phase_rows))
                group_counts = dict(Counter(r["top_group"] for r in phase_rows))
                top_sensors = Counter(r["top_sensor"] for r in phase_rows).most_common(3)
                phase_summaries[true_label] = {
                    "file": fname,
                    "n_windows": len(phase_rows),
                    "risk_ema_min": round(min(risks), 2),
                    "risk_ema_median": round(float(np.median(risks)), 2),
                    "risk_ema_max": round(max(risks), 2),
                    "persistence_alarm_windows": sum(r["pers_alarm"] for r in phase_rows),
                    "persistence_episodes": episodes,
                    "namur_counts": namur_counts,
                    "attribution_group_counts": group_counts,
                    "top_attributed_features": [
                        {"feature": k, "count": v} for k, v in top_sensors
                    ],
                }

            summary = {
                "machine_id": "hust_6206_e2e",
                "baseline_files": ["N600.mat", "N602.mat"],
                "model_info": model_info,
                "baseline_progress_sample": baseline_progress[:6],
                "replay_phases": phase_summaries,
            }

            if save_outputs:
                OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
                with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=list(trace_rows[0].keys()))
                    writer.writeheader()
                    writer.writerows(trace_rows)
                OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")

            return summary


if __name__ == "__main__":
    res = run_e2e_replay(save_outputs=True)
    print(json.dumps(res, indent=2))
