"""
app/ml/namur.py — NAMUR NE 107 status mapping for industrial diagnostics.

Standard NAMUR NE 107 signals mapped from the 0–100 risk index:
  N — Normal / Healthy           (risk < 35;  z_eff < ~2.77 IQRs above healthy_median)
  M — Maintenance Required       (35 <= risk < 55; ~2.77–3.74 IQRs above healthy_median)
  O — Out of Specification       (55 <= risk < 80; ~3.74–5.13 IQRs above healthy_median)
  F — Failure                    (risk >= 80; >= ~5.13 IQRs above healthy_median)
  C — Check Function / Learning  (baseline collecting or maintenance check)

Note: The fixed cutoffs (35 / 55 / 80) operate on the 0–100 risk index, which
PartIsolationForest._calibrate_risk() derives from each part's healthy training
distribution (healthy_median and healthy_iqr).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NamurStatus:
    """NAMUR NE 107 status descriptor."""

    code: str       # N | M | O | F | C
    label: str
    severity: int   # 0=N, 1=C, 2=M, 3=O, 4=F
    color: str


NAMUR_DEFINITIONS: dict[str, NamurStatus] = {
    "N": NamurStatus(code="N", label="Normal", severity=0, color="#ec4899"),
    "C": NamurStatus(code="C", label="Check Function", severity=1, color="#3b82f6"),
    "M": NamurStatus(code="M", label="Maintenance Required", severity=2, color="#3346c4"),
    "O": NamurStatus(code="O", label="Out of Specification", severity=3, color="#f97316"),
    "F": NamurStatus(code="F", label="Failure", severity=4, color="#ef4444"),
}


def map_namur(
    risk_ema: float,
    baseline_state: str = "active",
    has_sensor_fault: bool = False,
) -> NamurStatus:
    """
    Map EMA-smoothed risk index (0–100, not a probability) and machine baseline_state to NAMUR NE 107 code.

    During 'collecting' (baseline warmup), returns 'C' (Check Function).
    """
    if baseline_state == "collecting":
        return NAMUR_DEFINITIONS["C"]

    if risk_ema >= 80.0:
        return NAMUR_DEFINITIONS["F"]
    if risk_ema >= 55.0:
        return NAMUR_DEFINITIONS["O"]
    if risk_ema >= 35.0 or has_sensor_fault:
        return NAMUR_DEFINITIONS["M"]
    return NAMUR_DEFINITIONS["N"]


def worst_namur(statuses: list[NamurStatus]) -> NamurStatus:
    """Return the highest-severity NAMUR status across all parts of a machine."""
    if not statuses:
        return NAMUR_DEFINITIONS["C"]
    return max(statuses, key=lambda s: s.severity)
