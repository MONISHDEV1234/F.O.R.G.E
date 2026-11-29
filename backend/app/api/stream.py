"""
app/api/stream.py — Server-Sent Events (SSE) live stream + HUST 6206 replay presets.

Endpoints:
  GET  /api/stream/{machine_id}     — SSE stream of per-part risk index, NAMUR,
                                      top feature groups, baseline status/coverage,
                                      sensor-health flags, and data source.
  POST /api/replay/{preset}         — Replay HUST 6206 preset (nominal|inner|outer|ball)
                                      at 400 W after ensuring baseline at 0/200 W.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import AsyncIterator

import numpy as np
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.core.db import execute
from app.ml.baseline import baseline_engine
from app.services.health_service import _cache as health_cache, get_machine_state, list_machines, record_ingest

router = APIRouter()

REPLAY_PRESETS: dict[str, str] = {
    "nominal": "N604.mat",
    "inner": "I604.mat",
    "outer": "O604.mat",
    "ball": "B604.mat",
}

_NPZ_PATH = Path(__file__).resolve().parents[3] / "data" / "processed" / "hust_features.npz"
_replay_lock = threading.Lock()
_replay_ts: float = 0.0


def _load_hust_windows(file_name: str) -> tuple[np.ndarray, list[str]]:
    if not _NPZ_PATH.exists():
        raise FileNotFoundError(f"Processed HUST NPZ not found at {_NPZ_PATH}")
    d = np.load(str(_NPZ_PATH), allow_pickle=True)
    meta = d["metadata"][0]
    feat_names = list(meta["feature_names"])
    for entry in meta["file_registry"]:
        if entry["source_file"] == file_name:
            lbl = entry["fault_type"]
            X = d[f"X_{lbl}"][entry["class_row_start"] : entry["class_row_end"]]
            return X, feat_names
    raise FileNotFoundError(f"{file_name} not found in {_NPZ_PATH}")


def _build_stream_payload(machine_id: str) -> dict | None:
    machines = {m["machine_id"]: m for m in list_machines()}
    m = machines.get(machine_id)
    if m is None:
        return None
    summary = baseline_engine.get_machine_summary(machine_id, m["baseline_state"])
    return {
        "machine_id": machine_id,
        "baseline_state": m["baseline_state"],
        "baseline_pct": m["baseline_pct"],
        **summary,
    }


@router.get("/{machine_id}", summary="SSE stream of per-part live health & attribution")
async def stream_machine(machine_id: str) -> StreamingResponse:
    machines = {m["machine_id"]: m for m in list_machines()}
    if machine_id not in machines:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Machine '{machine_id}' not found",
        )

    async def event_gen() -> AsyncIterator[str]:
        try:
            while True:
                payload = _build_stream_payload(machine_id)
                if payload is not None:
                    yield f"data: {json.dumps(payload)}\n\n"
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _run_preset_worker(machine_id: str, target_file: str) -> None:
    global _replay_ts
    with _replay_lock:
        if _replay_ts <= 0.0:
            _replay_ts = time.time()

        # Ensure machine is registered as hust_bearing and baseline learned on all 398 windows of N600 + N602 (0/200 W)
        machines = {m["machine_id"]: m for m in list_machines()}
        if machine_id not in machines:
            from app.core.config import settings
            orig_warmup = settings.baseline_warmup_samples
            settings.baseline_warmup_samples = 398
            try:
                execute(
                    """INSERT OR IGNORE INTO machine_registry
                       (machine_id, machine_type, display_name, baseline_state, baseline_pct)
                       VALUES (?, ?, ?, 'collecting', 0.0)""",
                    (machine_id, "hust_bearing", "HUST 6206 Bearing Replay"),
                    commit=True,
                )
                health_cache.pop(machine_id, None)
                baseline_engine.reset_machine(machine_id, machine_type="hust_bearing")

                for base_file in ("N600.mat", "N602.mat"):
                    X_b, feat_names = _load_hust_windows(base_file)
                    for row in X_b:
                        _replay_ts += 0.05
                        ch = {name: float(row[j]) for j, name in enumerate(feat_names)}
                        record_ingest(machine_id, ts=_replay_ts, channels=ch)
            finally:
                settings.baseline_warmup_samples = orig_warmup

        X_tgt, feat_names = _load_hust_windows(target_file)
        for row in X_tgt:
            _replay_ts += 0.05
            ch = {name: float(row[j]) for j, name in enumerate(feat_names)}
            record_ingest(machine_id, ts=_replay_ts, channels=ch)
            time.sleep(0.03)


@router.post("/replay/{preset}", summary="Replay HUST 6206 preset (nominal, inner, outer, ball) at 400 W")
def trigger_replay_preset(preset: str) -> dict:
    key = preset.lower()
    if key not in REPLAY_PRESETS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown preset '{preset}'. Choose from: {list(REPLAY_PRESETS.keys())}",
        )
    if not _NPZ_PATH.exists():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Processed HUST NPZ not found; run python -m data_tools.preprocess_hust",
        )
    target_file = REPLAY_PRESETS[key]
    machine_id = "hust_6206_replay"
    t = threading.Thread(target=_run_preset_worker, args=(machine_id, target_file), daemon=True)
    t.start()
    return {
        "status": "started",
        "preset": key,
        "file": target_file,
        "machine_id": machine_id,
        "baseline_files": ["N600.mat", "N602.mat"],
    }
