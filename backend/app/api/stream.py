"""
app/api/stream.py — Server-Sent Events (SSE) live stream + dataset/simulator scenarios.

Supports:
  - HUST 6206 bearing replay (real recorded data, 51,200 Hz) on cnc_mill_01/spindle
  - MaFaulDa replay (real recorded data, 50,000 Hz) on cnc_mill_01/drive_motor
  - UCI AI4I 2020 replay (published synthetic benchmark, synthetic timestamps) on cnc_mill_01/tool_holder
  - Simulator fault scenarios (overheating, electrical_overload, coolant_loss) on cnc_mill_01
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import AsyncIterator

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.core.security import auth_guard, engineer_guard, stream_guard

from app.connectors.simulator import get_simulator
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

_DATA_PROCESSED = Path(__file__).resolve().parents[3] / "data" / "processed"
_NPZ_PATH = _DATA_PROCESSED / "hust_features.npz"
_MAFAULDA_NPZ_PATH = _DATA_PROCESSED / "mafaulda_features.npz"
_AI4I_NPZ_PATH = _DATA_PROCESSED / "ai4i_features.npz"

_replay_lock = threading.Lock()
_replay_ts: float = 0.0
_replay_gen: int = 0
_spindle_fitted: bool = False
_active_scenario: str = "healthy"
_active_machine: str = "cnc_mill_01"  # machine the active scenario runs on


_npz_cache: dict[str, tuple[float, dict[str, np.ndarray]]] = {}
_npz_cache_lock = threading.Lock()


def _load_npz(path: Path) -> dict[str, np.ndarray]:
    """
    Load a processed dataset once and keep it in memory (reloaded if the file changes).
    A HUST scenario used to decompress the same ~10 MB archive three times per click,
    and /replay/files decompressed it on every request.
    """
    mtime = path.stat().st_mtime
    key = str(path)
    with _npz_cache_lock:
        cached = _npz_cache.get(key)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        with np.load(key, allow_pickle=True) as d:
            data = {k: d[k] for k in d.files}
        _npz_cache[key] = (mtime, data)
        return data


def _load_hust_windows(file_name: str) -> tuple[np.ndarray, list[str], dict, np.ndarray | None, np.ndarray | None]:
    if not _NPZ_PATH.exists():
        raise FileNotFoundError(f"Processed HUST NPZ not found at {_NPZ_PATH}")
    d = _load_npz(_NPZ_PATH)
    meta = d["metadata"][0]
    feat_names = list(meta["feature_names"])
    real_wfs: np.ndarray | None = None
    win_idxs: np.ndarray | None = None
    if "sample_waveforms" in d and "waveform_files" in d:
        wf_files = list(d["waveform_files"])
        if file_name in wf_files:
            f_i = wf_files.index(file_name)
            real_wfs = d["sample_waveforms"][f_i]
            if "sample_window_indices" in d:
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
    fs_label: str = "51.2 kHz",
    nyquist_label: str = "25.6 kHz",
    band_labels: list[str] | None = None,
    band_ranges: list[str] | None = None,
) -> dict:
    """Build computed 5-band FFT features + 1,024-sample real recorded excerpt from nearest stored window."""
    b_labels = band_labels or ["0-1k", "1-3k", "3-6k", "6-10k", "10-25.6k"]
    b_ranges = band_ranges or ["0-1000", "1000-3000", "3000-6000", "6000-10000", "10000-25600"]
    fft_vals = [float(row[feat_names.index(f"fft_band_{i}_{b}Hz")]) for i, b in enumerate(b_ranges)]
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
        "bearing_model": entry.get("bearing_model", "MaFaulDa" if "MaFaulDa" in fs_label else "6206"),
        "load_w": entry.get("load_w", "50 kHz" if "50" in fs_label else "400W"),
        "fault_type": entry.get("fault_type", preset),
        "baseline_files": entry.get("baseline_files", sorted(BASELINE_FILES)),
        "window_idx": window_idx,
        "waveform_window_idx": waveform_win_idx,
        "fs_label": fs_label,
        "nyquist_label": nyquist_label,
        "fft_bands": [{"band": lbl, "energy": round(val, 5)} for lbl, val in zip(b_labels, fft_vals)],
        "waveform": waveform,
    }


def _build_stream_payload(machine_id: str) -> dict | None:
    machines = {m["machine_id"]: m for m in list_machines()}
    m = machines.get(machine_id)
    if m is None:
        return None
    summary = baseline_engine.get_machine_summary(machine_id, m["baseline_state"], m.get("machine_type"))
    return {
        "machine_id": machine_id,
        "machine_type": m.get("machine_type"),
        "display_name": m.get("display_name") or machine_id,
        "baseline_state": m["baseline_state"],
        "baseline_pct": m["baseline_pct"],
        "active_scenario": _active_scenario if _active_machine == machine_id else "healthy",
        **summary,
    }


def _reset_other_parts_to_nominal(machine_id: str, keep_part: str | None = None) -> None:
    """Clear replay overrides on parts other than keep_part and reset simulator to nominal."""
    sim = get_simulator()
    sim.clear_overrides(machine_id)
    sim.set_fault(machine_id, "nominal")
    for pid in ("spindle", "drive_motor", "tool_holder"):
        if pid != keep_part:
            baseline_engine.clear_part_replay(machine_id, pid)
    baseline_engine.set_machine_fault_mode(
        machine_id,
        {p: None for p in ("spindle", "drive_motor", "ball_screw", "coolant", "tool_holder", "electrical_cabinet")},
    )


def invalidate_replay(machine_id: str) -> None:
    """Stop any running replay on this machine and force the next one to refit its baseline
    (the in-memory models it relied on were just discarded)."""
    global _replay_gen, _spindle_fitted, _active_scenario
    if machine_id != "cnc_mill_01":
        return
    _replay_gen += 1
    _spindle_fitted = False
    _active_scenario = "healthy"
    sim = get_simulator()
    sim.clear_overrides(machine_id)
    sim.set_fault(machine_id, "nominal")


@router.get("/scenarios", summary="List available scenarios and dataset readiness", dependencies=[Depends(auth_guard)])
def list_scenarios(machine_id: str = Query("cnc_mill_01")) -> dict:
    has_hust = _NPZ_PATH.exists()
    has_mafaulda = _MAFAULDA_NPZ_PATH.exists()
    has_ai4i = _AI4I_NPZ_PATH.exists()
    scenarios = [
        {"id": "healthy", "label": "Healthy (Baseline)", "target_part": None, "data_source": "real replay" if has_hust else "simulated"},
        {"id": "inner", "label": "Bearing wear (inner)", "target_part": "spindle", "data_source": "real replay"},
        {"id": "outer", "label": "Bearing wear (outer)", "target_part": "spindle", "data_source": "real replay"},
        {"id": "ball", "label": "Bearing wear (ball)", "target_part": "spindle", "data_source": "real replay"},
        {"id": "unbalance", "label": "Unbalance", "target_part": "drive_motor", "data_source": "real replay" if has_mafaulda else "simulated"},
        {"id": "misalignment", "label": "Misalignment", "target_part": "drive_motor", "data_source": "real replay" if has_mafaulda else "simulated"},
        {"id": "tool_wear", "label": "Tool wear (AI4I 2020)", "target_part": "tool_holder", "data_source": "published synthetic" if has_ai4i else "simulated"},
        {"id": "overheating", "label": "Overheating", "target_part": "electrical_cabinet", "data_source": "simulated"},
        {"id": "electrical_overload", "label": "Electrical overload", "target_part": "electrical_cabinet", "data_source": "simulated"},
        {"id": "coolant_loss", "label": "Coolant loss", "target_part": "coolant", "data_source": "simulated"},
    ]
    return {
        "active_scenario": _active_scenario if _active_machine == machine_id else "healthy",
        "hust_ready": has_hust,
        "mafaulda_ready": has_mafaulda,
        "ai4i_ready": has_ai4i,
        "scenarios": scenarios,
    }


@router.get("/replay/files", summary="List replayable HUST files not used in baseline", dependencies=[Depends(auth_guard)])
def list_replay_files() -> dict:
    if not _NPZ_PATH.exists():
        return {"files": []}
    d = _load_npz(_NPZ_PATH)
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


@router.post("/replay/stop", summary="Stop replay and restore simulated baseline", dependencies=[Depends(engineer_guard)])
def stop_replay() -> dict:
    global _replay_gen, _spindle_fitted, _active_scenario
    _replay_gen += 1
    _spindle_fitted = False
    _active_scenario = "healthy"
    _reset_other_parts_to_nominal("cnc_mill_01", keep_part=None)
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
        fmode = None if preset_label == "nominal" else "bearing_wear"
        for w_idx, row in enumerate(X_tgt):
            if gen != _replay_gen:
                return
            _replay_ts += 0.05
            meta = _window_evidence(row, feat_names, entry, preset_label, w_idx, real_wfs, win_idxs)
            raw_window = None
            if real_wfs is not None and len(real_wfs):
                wi = int(np.argmin(np.abs(win_idxs - w_idx))) if win_idxs is not None and len(win_idxs) == len(real_wfs) else 0
                raw_window = real_wfs[wi]
            baseline_engine.score_part_replay_window(
                machine_id,
                "spindle",
                _replay_ts,
                row,
                feat_names,
                meta,
                kind="real_replay",
                raw_window=raw_window,
                fault_mode=fmode,
            )
            time.sleep(0.025)


def _run_mafaulda_worker(machine_id: str, fault_type: str, scenario_id: str, gen: int) -> None:
    global _replay_ts
    with _replay_lock:
        _replay_ts = max(_replay_ts, time.time())
        d = _load_npz(_MAFAULDA_NPZ_PATH)
        meta = d["metadata"][0]
        feat_names = list(meta["feature_names"])
        registry = meta["file_registry"]

        train_rows = [
            d["X_normal"][e["class_row_start"] : e["class_row_end"]]
            for e in registry
            if e["fault_type"] == "normal" and e.get("split") == "train"
        ]
        X_train = np.concatenate(train_rows, axis=0)
        baseline_engine.fit_part_replay(machine_id, "drive_motor", X_train, feat_names, kind="real_replay")

        test_entries = [e for e in registry if e["fault_type"] == fault_type and e.get("split") == "test"]
        pool = test_entries if test_entries else [e for e in registry if e["fault_type"] == fault_type]
        target_entry = pool[len(pool) // 2]
        X_tgt = d[f"X_{fault_type}"][target_entry["class_row_start"] : target_entry["class_row_end"]]

        real_wfs = None
        win_idxs = None
        if "sample_waveforms" in d and "waveform_files" in d:
            wf_files = list(d["waveform_files"])
            if target_entry["source_file"] in wf_files:
                f_i = wf_files.index(target_entry["source_file"])
                real_wfs = d["sample_waveforms"][f_i]
                if "sample_window_indices" in d:
                    win_idxs = d["sample_window_indices"][f_i]

        target_entry_enriched = {
            **target_entry,
            "bearing_model": "MaFaulDa (50 kHz)",
            "load_w": "underhang_radial",
            "baseline_files": ["MaFaulDa normal (train split)"],
        }
        fmode = "unbalance" if scenario_id == "unbalance" else "misalignment"
        for w_idx, row in enumerate(X_tgt):
            if gen != _replay_gen:
                return
            _replay_ts += 0.05
            ev = _window_evidence(
                row,
                feat_names,
                target_entry_enriched,
                scenario_id,
                w_idx,
                real_wfs,
                win_idxs,
                fs_label="50.0 kHz",
                nyquist_label="25.0 kHz",
                band_labels=["0-1k", "1-3k", "3-6k", "6-10k", "10-25k"],
                band_ranges=["0-1000", "1000-3000", "3000-6000", "6000-10000", "10000-25000"],
            )
            baseline_engine.score_part_replay_window(
                machine_id,
                "drive_motor",
                _replay_ts,
                row,
                feat_names,
                ev,
                kind="real_replay",
                fault_mode=fmode,
            )
            time.sleep(0.03)


def _run_ai4i_worker(machine_id: str, gen: int) -> None:
    global _replay_ts
    with _replay_lock:
        _replay_ts = max(_replay_ts, time.time())
        d = _load_npz(_AI4I_NPZ_PATH)
        meta = d["metadata"][0]
        feat_names = list(meta["feature_names"])
        X_healthy = d["X_healthy"][:500]
        X_failure = d["X_failure"]
        baseline_engine.fit_part_replay(
            machine_id, "tool_holder", X_healthy, feat_names, kind="published_synthetic"
        )
        for idx, row in enumerate(X_failure[:80]):
            if gen != _replay_gen:
                return
            _replay_ts += 0.1
            ev = {
                "active": True,
                "preset": "tool_wear",
                "file": "ai4i2020.csv",
                "bearing_model": "UCI AI4I 2020",
                "load_w": "synthetic timestamps",
                "fault_type": "tool_wear",
                "baseline_files": ["ai4i2020 X_healthy (500 rows)"],
                "window_idx": idx,
                "waveform_window_idx": idx,
                "fft_bands": [],
                "waveform": [],
            }
            baseline_engine.score_part_replay_window(
                machine_id,
                "tool_holder",
                _replay_ts,
                row,
                feat_names,
                ev,
                kind="published_synthetic",
                fault_mode="tool_wear",
            )
            time.sleep(0.05)


@router.post("/scenario/{scenario_id}", summary="Run a high-level diagnostic scenario on a machine (default cnc_mill_01)", dependencies=[Depends(engineer_guard)])
def trigger_scenario(scenario_id: str, machine_id: str = Query("cnc_mill_01", description="Machine to run the scenario on")) -> dict:
    global _replay_gen, _active_scenario, _spindle_fitted, _active_machine
    sid = scenario_id.lower()
    from app.services.health_service import list_machines

    if machine_id != "cnc_mill_01" and machine_id not in {m["machine_id"] for m in list_machines()}:
        raise HTTPException(status_code=404, detail=f"Machine '{machine_id}' not found")
    _active_machine = machine_id

    if sid in ("healthy", "nominal"):
        _active_scenario = "healthy"
        _reset_other_parts_to_nominal(machine_id, keep_part="spindle")
        if _NPZ_PATH.exists():
            _replay_gen += 1
            gen = _replay_gen
            threading.Thread(
                target=_run_preset_worker,
                args=(machine_id, REPLAY_PRESETS["nominal"], "nominal", gen),
                daemon=True,
            ).start()
            return {"status": "started", "scenario": "healthy", "data_source": "real replay", "target_part": "spindle"}
        return {"status": "started", "scenario": "healthy", "data_source": "simulated", "target_part": None}

    if sid in ("inner", "outer", "ball"):
        _active_scenario = sid
        _reset_other_parts_to_nominal(machine_id, keep_part="spindle")
        if not _NPZ_PATH.exists():
            raise HTTPException(status_code=503, detail="Processed HUST NPZ not found")
        _replay_gen += 1
        gen = _replay_gen
        threading.Thread(
            target=_run_preset_worker,
            args=(machine_id, REPLAY_PRESETS[sid], sid, gen),
            daemon=True,
        ).start()
        return {"status": "started", "scenario": sid, "data_source": "real replay", "target_part": "spindle"}

    if sid in ("unbalance", "misalignment"):
        _active_scenario = sid
        _spindle_fitted = False
        _reset_other_parts_to_nominal(machine_id, keep_part="drive_motor")
        if _MAFAULDA_NPZ_PATH.exists():
            _replay_gen += 1
            gen = _replay_gen
            fault_key = "imbalance" if sid == "unbalance" else "horizontal_misalignment"
            threading.Thread(
                target=_run_mafaulda_worker,
                args=(machine_id, fault_key, sid, gen),
                daemon=True,
            ).start()
            return {"status": "started", "scenario": sid, "data_source": "real replay", "target_part": "drive_motor"}
        _replay_gen += 1
        get_simulator().set_fault(machine_id, sid)
        baseline_engine.set_machine_fault_mode(machine_id, {"drive_motor": sid})
        return {"status": "started", "scenario": sid, "data_source": "simulated", "target_part": "drive_motor"}

    if sid == "tool_wear":
        _active_scenario = sid
        _spindle_fitted = False
        _reset_other_parts_to_nominal(machine_id, keep_part="tool_holder")
        if _AI4I_NPZ_PATH.exists():
            _replay_gen += 1
            gen = _replay_gen
            threading.Thread(
                target=_run_ai4i_worker,
                args=(machine_id, gen),
                daemon=True,
            ).start()
            return {"status": "started", "scenario": sid, "data_source": "published synthetic", "target_part": "tool_holder"}
        _replay_gen += 1
        get_simulator().set_fault(machine_id, "tool_wear")
        baseline_engine.set_machine_fault_mode(machine_id, {"tool_holder": "tool_wear"})
        return {"status": "started", "scenario": sid, "data_source": "simulated", "target_part": "tool_holder"}

    if sid in ("overheating", "electrical_overload", "coolant_loss"):
        _active_scenario = sid
        _spindle_fitted = False
        _replay_gen += 1
        _reset_other_parts_to_nominal(machine_id, keep_part=None)
        get_simulator().set_fault(machine_id, sid)
        if sid == "overheating":
            fmap = {"drive_motor": "overheating", "electrical_cabinet": "thermal_runaway"}
            target = "electrical_cabinet"
        elif sid == "electrical_overload":
            fmap = {"electrical_cabinet": "overcurrent", "drive_motor": "overload"}
            target = "electrical_cabinet"
        else:
            fmap = {"coolant": "leak"}
            target = "coolant"
        baseline_engine.set_machine_fault_mode(machine_id, fmap)
        return {"status": "started", "scenario": sid, "data_source": "simulated", "target_part": target}

    raise HTTPException(status_code=400, detail=f"Unknown scenario '{scenario_id}'")


@router.post("/replay/file/{file_name}", summary="Replay any held-out HUST file onto cnc_mill_01 spindle", dependencies=[Depends(engineer_guard)])
def trigger_replay_file(file_name: str) -> dict:
    global _replay_gen, _active_scenario, _active_machine
    _active_machine = "cnc_mill_01"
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
    _active_scenario = entry["fault_type"]
    _reset_other_parts_to_nominal(machine_id, keep_part="spindle")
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


@router.post("/replay/{preset}", summary="Replay HUST 6206 preset (nominal, inner, outer, ball) onto cnc_mill_01 spindle", dependencies=[Depends(engineer_guard)])
def trigger_replay_preset(preset: str) -> dict:
    global _replay_gen, _active_scenario, _active_machine
    _active_machine = "cnc_mill_01"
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
    _active_scenario = "healthy" if key == "nominal" else key
    _reset_other_parts_to_nominal(machine_id, keep_part="spindle")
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


@router.get("/{machine_id}", summary="SSE stream of per-part live health & attribution", dependencies=[Depends(stream_guard)])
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
