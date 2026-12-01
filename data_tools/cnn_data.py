"""Raw HUST windows, labels, and leakage-safe split helpers for the optional CNN."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import scipy.io

LABELS = ("normal", "inner", "outer", "ball", "inner_ball", "inner_outer", "outer_ball")
PREFIX = {"N": "normal", "I": "inner", "O": "outer", "B": "ball", "IB": "inner_ball", "IO": "inner_outer", "OB": "outer_ball"}
NAME_RE = re.compile(r"^(IO|IB|OB|N|I|O|B)([4-8])(00|02|04)\.mat$")
FS_HZ, WINDOW_SAMPLES, HOP_SAMPLES = 51_200, 5_120, 2_560


def identify_file(path: Path) -> tuple[str, str, str]:
    match = NAME_RE.fullmatch(path.name)
    if not match:
        raise ValueError(f"Unrecognized HUST filename: {path.name}")
    prefix, bearing, load = match.groups()
    return PREFIX[prefix], bearing, load


def load_mat_windows(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Use only the vibration `data` channel; do not use the known-bad RPM channel."""
    mat = scipy.io.loadmat(str(path))
    if "data" not in mat:
        raise ValueError(f"{path.name} has no vibration `data` channel")
    raw = np.asarray(mat["data"]).reshape(-1).astype(np.float32, copy=False)
    if not np.isfinite(raw).all():
        raise ValueError(f"{path.name} contains non-finite vibration values")
    if len(raw) < WINDOW_SAMPLES:
        raise ValueError(f"{path.name} shorter than one {WINDOW_SAMPLES}-sample window")
    windows = np.lib.stride_tricks.sliding_window_view(raw, WINDOW_SAMPLES)[::HOP_SAMPLES].copy()
    return windows, np.arange(len(windows), dtype=np.int64)


def normalize_windows(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    return np.clip((x - x.mean(axis=-1, keepdims=True)) / np.maximum(x.std(axis=-1, keepdims=True), 1e-6), -12, 12)


def file_splits(files: list[Path], *, train: set[str], validation: set[str], test: set[str], bearing: str | None = None):
    """Assign whole files by bearing/load; `files` are never split into windows here."""
    if train & validation or train & test or validation & test:
        raise ValueError("train/validation/test roles must be disjoint")
    result = {"train": [], "validation": [], "test": []}
    roles = {"train": train, "validation": validation, "test": test}
    for path in sorted(files):
        _, b, load = identify_file(path)
        if bearing is not None and b != bearing:
            continue
        for role, allowed in roles.items():
            if load in allowed:
                result[role].append(path)
                break
    assert_file_disjoint(result)
    return result


def assert_file_disjoint(splits: dict[str, list[Path]]) -> None:
    for a, b in (("train", "validation"), ("train", "test"), ("validation", "test")):
        overlap = {p.name for p in splits.get(a, [])} & {p.name for p in splits.get(b, [])}
        if overlap:
            raise AssertionError(f"source files leak across {a}/{b}: {sorted(overlap)}")


def assert_window_disjoint(train_records: list[dict], test_records: list[dict]) -> None:
    train_files = {r["file"] for r in train_records}
    test_files = {r["file"] for r in test_records}
    if train_files & test_files:
        raise AssertionError(f"source files leak across train/test: {sorted(train_files & test_files)}")
    train_ids = {(r["file"], int(i)) for r in train_records for i in r["indices"]}
    test_ids = {(r["file"], int(i)) for r in test_records for i in r["indices"]}
    if train_ids & test_ids:
        raise AssertionError(f"window IDs leak across train/test: {sorted(train_ids & test_ids)[:5]}")
