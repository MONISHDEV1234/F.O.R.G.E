"""
app/ml/attribution.py — Explainable-by-construction Z-score attribution.

Computes per-feature and per-sensor Z-scores against the fitted healthy baseline
mean and std, so every alert names the exact sensor and direction driving it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class SensorContribution:
    """Single sensor/feature attribution entry."""

    sensor: str
    feature: str
    z_score: float
    abs_z: float
    direction: str
    share_pct: float


@dataclass(frozen=True)
class AttributionResult:
    """Full attribution summary for a part observation."""

    top_sensor: str
    top_feature: str
    top_z: float
    direction: str
    contributions: list[SensorContribution]

    def to_dict(self) -> dict:
        return {
            "top_sensor": self.top_sensor,
            "top_feature": self.top_feature,
            "top_z": self.top_z,
            "direction": self.direction,
            "contributions": [
                {
                    "sensor": c.sensor,
                    "feature": c.feature,
                    "z_score": c.z_score,
                    "abs_z": c.abs_z,
                    "direction": c.direction,
                    "share_pct": c.share_pct,
                }
                for c in self.contributions
            ],
        }


def _sensor_from_feature(feature_name: str) -> str:
    """Extract sensor name from '<sensor>__<stat>' convention."""
    return feature_name.split("__", 1)[0] if "__" in feature_name else feature_name


def compute_attribution(
    x: np.ndarray,
    feature_names: list[str],
    baseline_mean: np.ndarray,
    baseline_std: np.ndarray,
    top_k: int = 5,
) -> AttributionResult:
    """
    Compute Z-score attribution grouped by sensor (keeping each sensor's peak |z|).

    Returns an AttributionResult ranked by |z| descending.
    """
    if len(feature_names) == 0:
        return AttributionResult(
            top_sensor="unknown",
            top_feature="unknown",
            top_z=0.0,
            direction="nominal",
            contributions=[],
        )

    safe_std = np.where(baseline_std < 1e-6, 1.0, baseline_std)
    z_vec = (x.astype(np.float64) - baseline_mean) / safe_std

    # Group by sensor, taking the feature with max |z| for that sensor
    by_sensor: dict[str, tuple[str, float, float]] = {}
    for fname, z_val in zip(feature_names, z_vec):
        sensor = _sensor_from_feature(fname)
        abs_z = float(abs(z_val))
        prev = by_sensor.get(sensor)
        if prev is None or abs_z > prev[2]:
            by_sensor[sensor] = (fname, float(z_val), abs_z)

    total_abs_z = sum(v[2] for v in by_sensor.values())
    ranked = sorted(by_sensor.items(), key=lambda kv: kv[1][2], reverse=True)[:top_k]

    contributions: list[SensorContribution] = []
    for sensor, (fname, z_val, abs_z) in ranked:
        share = (abs_z / total_abs_z * 100.0) if total_abs_z > 1e-9 else 0.0
        direction = "high" if z_val >= 0 else "low"
        contributions.append(
            SensorContribution(
                sensor=sensor,
                feature=fname,
                z_score=round(z_val, 2),
                abs_z=round(abs_z, 2),
                direction=direction,
                share_pct=round(share, 1),
            )
        )

    top = contributions[0]
    return AttributionResult(
        top_sensor=top.sensor,
        top_feature=top.feature,
        top_z=top.z_score,
        direction=top.direction,
        contributions=contributions,
    )
