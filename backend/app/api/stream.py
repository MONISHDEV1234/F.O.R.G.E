"""
app/api/stream.py — Server-Sent Events (SSE) live stream + HUST 6206 replay presets.

Drives the 'spindle' part of cnc_mill_01 with the 19-feature HUST PartIsolationForest
model (baseline learned on N600 + N602 at 0/200 W; replayed on any held-out HUST file),
while the other 5 parts of cnc_mill_01 continue running simulated nominal telemetry.
"""

from __future__ import annotations

import asyncio
import json
import math
import threading
import time
from pathlib import Path
from typing import AsyncIterator

import numpy as np
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.ml.baseline import baseline_engine
from app.services.health_service import list_machines

router = APIRouter()

REPLAY_PRESETS: dict[str, str] = {
    "nominal": "N604.mat",
    "inner": "I604.mat",
    "outer": "O604.mat",
    "ball": "B604.mat",
}
BASELINE_FILES = {"N600.mat", "N602.mat"}

_NPZ_PATH = Path(__file__).resolve().parents[3] / "data" / "processed" / "hust_features.npz"
_replay_lock = threading.Lock()
_replay_ts: float = 0.0
_replay_gen: int = 0
_spindle_fitted: bool = False


def _load_hust_windows(file_name: str) -> tuple[np.ndarray, list[str], dict, np.ndarray | None, np.ndarray | None]:
    if not _NPZ_PATH.exists():
        raise FileNotFoundError(f"Processed HUST NPZ not found at {_NPZ_PATH}")
    d = np.load(str(_NPZ_PATH), allow_pickle=True)
    meta = d["metadata"][0]
    feat_names = list(meta["feature_names"])
    real_wfs: np.ndarray | None = None
    win_idxs: np.ndarray | None = None
    if "sample_waveforms" in d.files and "waveform_files" in d.files:
        wf_files = list(d["waveform_files"])
        if file_name in wf_files:
            f_i = wf_files.index(file_name)
            real_wfs = d["sample_waveforms"][f_i]
            if "sample_window_indices" in d.files:
                win_idxs = d["sample_window_indices"][f_i]

    for entry in meta["file_registry"]:
        if entry["source_file"] == file_name:
            lbl = entry["fault_type"]
            X = d[f"X_{lbl}"][entry["class_row_start"] : entry["class_row_end"]]
            return X, feat_names, entry, real_wfs, win_idxs
    raise FileNotFoundError(f"{file_name} not found in {_NPZ_PATH}")


def _window_evidence(
    row: np.ndarray,
    feat_names: list[str],
    entry: dict,
    preset: str,
    window_idx: int,
    real_wfs: np.ndarray | None,
    win_idxs: np.ndarray | None,
) -> dict:
    """Build computed 5-band FFT features + 1,024-sample real recorded excerpt from nearest stored window."""
    band_labels = ["0-1k", "1-3k", "3-6k", "6-10k", "10-25.6k"]
    fft_vals = [float(row[feat_names.index(f"fft_band_{i}_{b}Hz")]) for i, b in enumerate(
        ["0-1000", "1000-3000", "3000-6000", "6000-10000", "10000-25600"]
    )]
    waveform: list[dict] = []
    waveform_win_idx = 0
    if real_wfs is not None and real_wfs.ndim == 2 and len(real_wfs) > 0:
        if win_idxs is not None and len(win_idxs) == len(real_wfs):
            nearest_i = int(np.argmin(np.abs(win_idxs - window_idx)))
            waveform_win_idx = int(win_idxs[nearest_i])
        else:
            nearest_i = 0
            waveform_win_idx = 0
        seg = real_wfs[nearest_i]
        n_pts = min(1024, len(seg))
        waveform = [{"i": k, "v": round(float(seg[k]), 4)} for k in range(n_pts)]

    return {
        "active": True,
        "preset": preset,
        "file": entry["source_file"],
        "bearing_model": entry.get("bearing_model", "6206"),
        "load_w": entry.get("load_w", "400W"),
        "fault_type": entry.get("fault_type", preset),
        "baseline_files": sorted(BASELINE_FILES),
        "window_idx": window_idx,
        "waveform_window_idx": waveform_win_idx,
        "fft_bands": [{"band": lbl, "energy": round(val, 5)} for lbl, val in zip(band_labels, fft_vals)],
        "waveform": waveform,
    }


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


@router.get("/replay/files", summary="List replayable HUST files not used in baseline")
def list_replay_files() -> dict:
    if not _NPZ_PATH.exists():
        return {"files": []}
    d = np.load(str(_NPZ_PATH), allow_pickle=True)
    meta = d["metadata"][0]
    files = [
        {
            "file": e["source_file"],
            "fault_type": e["fault_type"],
            "bearing_model": e["bearing_model"],
            "load_w": e["load_w"],
            "n_segments": e["n_segments"],
        }
        for e in meta["file_registry"]
        if e["source_file"] not in BASELINE_FILES
    ]
    return {"files": files}


@router.post("/replay/stop", summary="Stop HUST replay and restore simulated spindle")
def stop_replay() -> dict:
    global _replay_gen, _spindle_fitted
    _replay_gen += 1
    _spindle_fitted = False
    baseline_engine.clear_hust_spindle("cnc_mill_01")
    return {"status": "stopped", "machine_id": "cnc_mill_01"}


def _run_preset_worker(machine_id: str, target_file: str, preset_label: str, gen: int) -> None:
    global _replay_ts, _spindle_fitted
    with _replay_lock:
        _replay_ts = max(_replay_ts, time.time())

        if not _spindle_fitted:
            X1, feat_names, _, _, _ = _load_hust_windows("N600.mat")
            X2, _, _, _, _ = _load_hust_windows("N602.mat")
            X_base = np.concatenate([X1, X2], axis=0)
            baseline_engine.fit_hust_spindle(machine_id, X_base, feat_names)
            _spindle_fitted = True

        X_tgt, feat_names, entry, real_wfs, win_idxs = _load_hust_windows(target_file)
        for w_idx, row in enumerate(X_tgt):
            if gen != _replay_gen:
                return
            _replay_ts += 0.05
            meta = _window_evidence(row, feat_names, entry, preset_label, w_idx, real_wfs, win_idxs)
            baseline_engine.score_hust_spindle_window(machine_id, _replay_ts, row, feat_names, meta)
            time.sleep(0.025)


@router.post("/replay/file/{file_name}", summary="Replay any held-out HUST file onto cnc_mill_01 spindle")
def trigger_replay_file(file_name: str) -> dict:
    global _replay_gen
    if not _NPZ_PATH.exists():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Processed HUST NPZ not found; run python -m data_tools.preprocess_hust",
        )
    if file_name in BASELINE_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{file_name} is part of the training baseline and cannot be replayed as test data",
        )
    try:
        _, _, entry, _, _ = _load_hust_windows(file_name)
    except FileNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown HUST file: {file_name}")

    machine_id = "cnc_mill_01"
    _replay_gen += 1
    gen = _replay_gen
    t = threading.Thread(
        target=_run_preset_worker,
        args=(machine_id, file_name, entry["fault_type"], gen),
        daemon=True,
    )
    t.start()
    return {
        "status": "started",
        "preset": entry["fault_type"],
        "file": file_name,
        "machine_id": machine_id,
        "part_id": "spindle",
        "baseline_files": sorted(BASELINE_FILES),
    }


@router.post("/replay/{preset}", summary="Replay HUST 6206 preset (nominal, inner, outer, ball) onto cnc_mill_01 spindle")
def trigger_replay_preset(preset: str) -> dict:
    global _replay_gen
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
    machine_id = "cnc_mill_01"
    _replay_gen += 1
    gen = _replay_gen
    t = threading.Thread(
        target=_run_preset_worker,
        args=(machine_id, target_file, key, gen),
        daemon=True,
    )
    t.start()
    return {
        "status": "started",
        "preset": key,
        "file": target_file,
        "machine_id": machine_id,
        "part_id": "spindle",
        "baseline_files": sorted(BASELINE_FILES),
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
                await asyncio.sleep(0.25)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
