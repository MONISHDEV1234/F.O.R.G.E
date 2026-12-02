"""
app/explain/validator.py — Guardrail validator for LLM-generated explanations.

Ensures any candidate explanation JSON:
  1. Parses cleanly and contains {summary, likely_cause, recommended_action, confidence_note}.
  2. Does not mention a machine part absent from the evidence.
  3. Does not assert a confirmed fault type unsupported by unsupervised Z-score attribution
     (e.g., claiming "confirmed outer-race fault" when top group is fft_band_4).
  4. Does not contradict the NAMUR NE 107 severity state.

On rejection, callers fall back to the deterministic template explanation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

REQUIRED_KEYS = ("summary", "likely_cause", "recommended_action", "confidence_note")
EXPLANATION_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {key: {"type": "string"} for key in REQUIRED_KEYS},
    "required": list(REQUIRED_KEYS),
    "additionalProperties": False,
}

DEFAULT_KNOWN_PARTS: tuple[tuple[str, ...], ...] = (
    ("spindle", "spindle & bearings", "spindle_group"),
    ("drive_motor", "drive motor", "motor_group"),
    ("ball_screw", "ball screw", "axis drive", "ballscrew_group"),
    ("coolant", "coolant system", "coolant_group"),
    ("tool_holder", "tool & holder", "tool_group"),
    ("electrical_cabinet", "electrical cabinet", "cabinet_group"),
    ("bearing", "test bearing"),
)

_UNSUPPORTED_DIAGNOSIS_PATTERNS = (
    re.compile(r"(?<!no )(?<!not )(?<!without )\bconfirmed\s+[a-z\-\s]{0,25}fault\b", re.IGNORECASE),
    re.compile(r"\bdiagnosed\s+(as|with)\b", re.IGNORECASE),
    re.compile(r"\b(inner[\s\-_]?race|outer[\s\-_]?race|ball)\s+fault\b", re.IGNORECASE),
    re.compile(r"\bwinding\s+fault\b", re.IGNORECASE),
    re.compile(r"\btool\s+breakage\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of validating a candidate explanation."""

    valid: bool
    data: dict[str, str] | None
    reason: str = "ok"


def validate_explanation(
    evidence: dict,
    candidate: str | dict,
) -> ValidationResult:
    """Validate a candidate JSON explanation against part evidence."""
    if isinstance(candidate, str):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError as exc:
            return ValidationResult(valid=False, data=None, reason=f"invalid_json: {exc.msg}")
    elif isinstance(candidate, dict):
        parsed = candidate
    else:
        return ValidationResult(valid=False, data=None, reason="invalid_type")

    if not isinstance(parsed, dict):
        return ValidationResult(valid=False, data=None, reason="json_not_object")

    cleaned: dict[str, str] = {}
    for k in REQUIRED_KEYS:
        val = parsed.get(k)
        if not isinstance(val, str) or not val.strip():
            return ValidationResult(valid=False, data=None, reason=f"missing_or_empty_key:{k}")
        cleaned[k] = val.strip()

    if set(parsed) != set(REQUIRED_KEYS):
        return ValidationResult(valid=False, data=None, reason="unexpected_or_missing_keys")
    full_text = " ".join(cleaned.values())
    full_lower = full_text.lower()

    # 1. Reject if text names a part not in the evidence
    part = evidence.get("part", {}) if isinstance(evidence.get("part"), dict) else {}
    part_id = str(evidence.get("part_id", part.get("id", ""))).lower()
    part_label = str(evidence.get("part_label", part.get("label", ""))).lower()
    for aliases in DEFAULT_KNOWN_PARTS:
        canonical = aliases[0]
        if canonical == part_id or any(a in part_label for a in aliases):
            continue
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}\b", full_lower):
                return ValidationResult(
                    valid=False,
                    data=None,
                    reason=f"wrong_part_named:{canonical}",
                )

    # 2. Reject unsupported fault-type claims (attribution is not a classifier)
    for pat in _UNSUPPORTED_DIAGNOSIS_PATTERNS:
        if pat.search(full_text):
            return ValidationResult(
                valid=False,
                data=None,
                reason=f"unsupported_fault_claim:{pat.pattern}",
            )

    # A specific type is never supported by feature attribution alone. A confident
    # experimental CNN hint can be paraphrased as a hint; it is never a diagnosis.
    hint = evidence.get("fault_type_hint") or evidence.get("cnn_hint")
    hint_label = str(hint.get("label", "uncertain")) if isinstance(hint, dict) else "uncertain"
    class_words = ("inner", "outer", "ball", "inner_ball", "inner_outer", "outer_ball")
    type_text = full_lower
    allowed_aliases = [part_id, part_label]
    for aliases in DEFAULT_KNOWN_PARTS:
        if aliases[0] == part_id or any(alias in part_label for alias in aliases):
            allowed_aliases.extend(aliases)
    for alias in allowed_aliases:
        if alias:
            type_text = re.sub(re.escape(alias), " ", type_text, flags=re.IGNORECASE)
    mentioned = [name for name in class_words if re.search(rf"\b{re.escape(name).replace('_', '[- ]?')}\b", type_text)]
    if hint_label == "uncertain" and mentioned:
        return ValidationResult(valid=False, data=None, reason="cnn_hint_uncertain_type_claim")
    if hint_label not in ("uncertain", "", "None") and mentioned and hint_label not in mentioned:
        return ValidationResult(valid=False, data=None, reason="contradicts_cnn_hint")

    # 2b. Reject unsupported physical causes not present in evidence (in summary/likely_cause)
    evidence_lower = json.dumps(evidence).lower()
    cause_text_lower = f"{cleaned['summary']} {cleaned['likely_cause']}".lower()
    physical_cause_pat = re.compile(
        r"\b(lubrication|misalignment|unbalance|imbalance|spalling|pitting|"
        r"short circuit|cavitation|overload|overheating|electrical fault|"
        r"mechanical wear|worn|wear)\b",
        re.IGNORECASE,
    )
    for m in physical_cause_pat.finditer(cause_text_lower):
        term = m.group(1).lower()
        if term not in evidence_lower:
            return ValidationResult(valid=False, data=None, reason=f"unsupported_physical_cause:{term}")

    # 2c. Reject describing the heuristic risk index as a probability or percentage
    if re.search(r"\bprobability\b", full_lower):
        return ValidationResult(valid=False, data=None, reason="risk_described_as_probability")
    share_pcts = {
        str(item.get("share_pct"))
        for item in (evidence.get("top_feature_groups") or evidence.get("top_features") or [])
        if isinstance(item, dict) and item.get("share_pct") is not None
    }
    risk_candidates: list[str] = []
    if isinstance(evidence.get("risk_index"), str) and "/" in evidence["risk_index"]:
        risk_candidates.append(evidence["risk_index"].split("/", 1)[0].strip())
    if evidence.get("risk_ema") is not None:
        risk_candidates.append(str(evidence["risk_ema"]))
    for rv in risk_candidates:
        if rv and rv not in share_pcts and re.search(rf"(?<!\d){re.escape(rv)}\s*%", full_lower):
            return ValidationResult(valid=False, data=None, reason=f"risk_described_as_percentage:{rv}%")

    # 2d. Reject attribution direction contradictions (high vs low, or flipped z-score sign)
    attr_items: list[tuple[str, str, float | None]] = []
    for key in ("top_feature_groups", "top_features"):
        raw_list = evidence.get(key)
        if isinstance(raw_list, list):
            for item in raw_list:
                if isinstance(item, dict) and item.get("direction") in ("high", "low"):
                    fname = str(item.get("feature") or item.get("group") or "").lower()
                    z_val = float(item["z_score"]) if item.get("z_score") is not None else None
                    if fname:
                        attr_items.append((fname, str(item["direction"]), z_val))
    if evidence.get("top_sensor") and evidence.get("direction") in ("high", "low"):
        z_val = float(evidence["top_z"]) if evidence.get("top_z") is not None else None
        attr_items.append((str(evidence["top_sensor"]).lower(), str(evidence["direction"]), z_val))

    sentences = [s.strip() for s in re.split(r"[.!?\n]+", full_lower) if s.strip()]
    high_dir_pat = re.compile(
        r"\b(high|elevated|increased|above baseline|spiking|spike|surge|excessive|rising|higher than baseline)\b"
    )
    low_dir_pat = re.compile(
        r"\b(low|decreased|dropped|below baseline|reduced|falling|dip|lower than baseline)\b"
    )
    neutral_strip = re.compile(
        r"\b(high|low)[-\s]+(frequency|risk|likelihood|severity|confidence|level)\b"
    )
    for fname, direction, z_val in attr_items:
        short_name = fname.split("__", 1)[0]
        tokens = {fname, short_name, fname.replace("_", " "), short_name.replace("_", " ")}
        # Check explicit opposite sign on z-score (e.g. +3.25 when z=-3.25)
        if z_val is not None and abs(z_val) > 0.0:
            opp_sign = f"+{abs(z_val):.2f}" if z_val < 0 else f"-{abs(z_val):.2f}"
            if opp_sign in full_text:
                return ValidationResult(valid=False, data=None, reason=f"direction_contradiction:flipped_z_sign:{fname}")
        for sent in sentences:
            if not any(t and t in sent for t in tokens):
                continue
            cleaned_sent = neutral_strip.sub(" ", sent)
            if direction == "low" and high_dir_pat.search(cleaned_sent) and not low_dir_pat.search(cleaned_sent):
                return ValidationResult(valid=False, data=None, reason=f"direction_contradiction:low_as_high:{fname}")
            if direction == "high" and low_dir_pat.search(cleaned_sent) and not high_dir_pat.search(cleaned_sent):
                return ValidationResult(valid=False, data=None, reason=f"direction_contradiction:high_as_low:{fname}")

    # Every numeral must occur in the evidence payload; words such as "five" are
    # rejected too, so the model cannot smuggle in a measurement in prose.
    evidence_numbers = {float(n) for n in re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", json.dumps(evidence))}
    for token in re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", full_text):
        if float(token) not in evidence_numbers:
            return ValidationResult(valid=False, data=None, reason=f"unsupported_number:{token}")
    number_words = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                    "eleven": 11, "twelve": 12, "hundred": 100}
    for word, value in number_words.items():
        if re.search(rf"\b{word}\b", full_lower) and float(value) not in evidence_numbers:
            return ValidationResult(valid=False, data=None, reason=f"unsupported_number_word:{word}")

    # 3. Reject severity contradiction with NAMUR state
    namur_obj = evidence.get("namur", {}) if isinstance(evidence.get("namur"), dict) else {}
    namur = str(evidence.get("namur_code", namur_obj.get("state", "C"))).upper()
    if namur in ("O", "F") and re.search(r"\b(normal operation|within healthy baseline|no anomaly|operating normally|healthy state)\b", full_lower):
        return ValidationResult(valid=False, data=None, reason="severity_contradiction:claims_normal_on_OF")
    if namur == "N" and re.search(r"\b(critical failure|imminent failure|failure state|out of specification|maintenance required|severe fault|failed)\b", full_lower):
        return ValidationResult(valid=False, data=None, reason="severity_contradiction:claims_failure_on_N")

    return ValidationResult(valid=True, data=cleaned, reason="ok")
