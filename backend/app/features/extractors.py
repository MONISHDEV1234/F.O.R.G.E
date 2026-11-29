"""
app/features/extractors.py — Deterministic statistical + rate-of-change features per part.

Extracts a fixed-length feature vector for a part's configured sensors from
a list of TimedSample objects. Uses actual Δt for rate-of-change (roc).
"""

from __future__ import annotations

import numpy as np

from app.features.windows import TimedSample

STATS_PER_SENSOR = ("mean", "std", "min", "max", "rms", "roc", "crest")


def feature_names_for_sensors(sensors: tuple[str, ...] | list[str]) -> list[str]:
    """Return ordered list of feature names for the given sensor list."""
    names: list[str] = []
    for s in sensors:
        for stat in STATS_PER_SENSOR:
            names.append(f"{s}__{stat}")
    return names


def extract_part_features(
    samples: list[TimedSample],
    sensors: tuple[str, ...] | list[str],
) -> tuple[np.ndarray, list[str]]:
    """
    Compute deterministic feature vector for a part's sensors over a time window.

    For each sensor in `sensors`:
      mean, std, min, max, rms, roc (slope via real Δt), crest (max|x|/rms).
    Missing sensor values default to 0.0 so vector length is always invariant.
    """
    names = feature_names_for_sensors(sensors)
    if not samples:
        return np.zeros(len(names), dtype=np.float32), names

    feats: list[float] = []
    ts_arr = np.array([s.ts for s in samples], dtype=np.float64)
    total_dt = float(ts_arr[-1] - ts_arr[0])

    for sensor in sensors:
        vals = np.array(
            [s.channels[sensor] for s in samples if sensor in s.channels],
            dtype=np.float64,
        )
        if len(vals) == 0:
            feats.extend([0.0] * len(STATS_PER_SENSOR))
            continue

        mean_v = float(np.mean(vals))
        std_v = float(np.std(vals))
        min_v = float(np.min(vals))
        max_v = float(np.max(vals))
        rms_v = float(np.sqrt(np.mean(vals ** 2)))
        roc_v = float((vals[-1] - vals[0]) / total_dt) if total_dt > 1e-6 and len(vals) >= 2 else 0.0
        crest_v = float(np.max(np.abs(vals)) / (rms_v + 1e-9))

        feats.extend([mean_v, std_v, min_v, max_v, rms_v, roc_v, crest_v])

    return np.array(feats, dtype=np.float32), names
