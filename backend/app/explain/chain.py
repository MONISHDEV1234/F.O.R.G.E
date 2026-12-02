"""
app/explain/chain.py — Fallback explanation chain: local LLM -> Gemini -> template.

Detection NEVER depends on an LLM. This module only polishes explanations and
validates every LLM output through app/explain/validator.py before returning.
When LOCAL_LLM_MODEL_PATH and GEMINI_API_KEY are unset (or offline), it returns
the deterministic template immediately with zero network or model overhead.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field

from app.explain.validator import REQUIRED_KEYS, validate_explanation
from app.explain.providers import configured_provider, gemini_provider

log = logging.getLogger("forge.explain")

EXPLANATION_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in REQUIRED_KEYS},
    "required": list(REQUIRED_KEYS),
    "additionalProperties": False,
}


@dataclass(frozen=True)
class ExplanationOutput:
    """Validated explanation plus provenance."""

    text: str
    structured: dict[str, str]
    source: str  # "local_llm" | "gemini" | "template"
    rejected_attempts: list[dict[str, str]] = field(default_factory=list)


def build_template_explanation(evidence: dict) -> dict[str, str]:
    """Deterministic template explanation matching demo-v1 behavior."""
    part_label = str(evidence.get("part_label", "Part"))
    namur_obj = evidence.get("namur") if isinstance(evidence.get("namur"), dict) else {}
    namur_code = str(evidence.get("namur_code") or namur_obj.get("state") or "C")
    namur_label = str(evidence.get("namur_label") or namur_obj.get("label") or "Check Function")
    risk_index_str = str(evidence.get("risk_index", "")).split("/", 1)[0].strip()
    risk_ema = float(evidence.get("risk_ema") if evidence.get("risk_ema") is not None else (risk_index_str or 0.0))
    top_sensor = str(evidence.get("top_sensor") or "")
    top_z = float(evidence.get("top_z", 0.0))
    direction = str(evidence.get("direction", "high"))
    n_train = int(evidence.get("baseline_windows", 0))

    if namur_code == "C":
        return {
            "summary": f"Collecting healthy baseline windows ({n_train} windows collected).",
            "likely_cause": "Baseline warmup in progress.",
            "recommended_action": "Continue nominal operation until warmup completes.",
            "confidence_note": "NAMUR C (Check Function); risk index not yet active.",
        }

    if namur_code == "N":
        return {
            "summary": f"Operating within learned healthy baseline (risk index {risk_ema:.1f}/100).",
            "likely_cause": "No significant feature deviation detected.",
            "recommended_action": "No action required; continue routine monitoring.",
            "confidence_note": "NAMUR N; unsupervised baseline comparison.",
        }

    if not top_sensor:
        return {
            "summary": f"{part_label} {namur_label} (risk index {risk_ema:.1f}/100).",
            "likely_cause": "Multivariate anomaly score exceeded baseline range.",
            "recommended_action": f"Inspect {part_label.lower()} channels.",
            "confidence_note": f"NAMUR {namur_code}; heuristic risk index (not a probability).",
        }

    if top_sensor.startswith("fft_band_4"):
        summary = (
            f"High-frequency vibration deviating from baseline (z={top_z:+.2f}); "
            "inspect bearing housing."
        )
        action = "Inspect bearing housing, mounting, and lubrication; check operating load."
    elif top_sensor.startswith("env_"):
        summary = (
            f"Envelope-spectrum energy deviating {direction} from baseline "
            f"({top_sensor}, z={top_z:+.2f}); inspect {part_label.lower()}."
        )
        action = f"Inspect {part_label.lower()} rolling surfaces and verify load conditions."
    else:
        summary = (
            f"{part_label}: {top_sensor} deviating {direction} from baseline "
            f"(z={top_z:+.2f}); inspect {part_label.lower()}."
        )
        action = f"Inspect {part_label.lower()} and verify sensor {top_sensor}."

    return {
        "summary": summary,
        "likely_cause": f"Top deviating feature {top_sensor} (z={top_z:+.2f}, {direction}).",
        "recommended_action": action,
        "confidence_note": f"NAMUR {namur_code}; Z-score attribution reports deviating features, not a fault-type diagnosis.",
    }


def _build_prompt(evidence: dict) -> str:
    return (
        "You are an industrial diagnostics assistant. Summarize ONLY the evidence below as JSON "
        "with keys: summary, likely_cause, recommended_action, confidence_note. "
        "Do NOT name any other machine part, and do NOT claim a confirmed fault type.\n"
        f"Evidence: {json.dumps(evidence)}"
    )


def _try_local_llm(evidence: dict) -> str | None:
    try:
        provider = configured_provider()
        return provider.generate(evidence) if provider else None
    except Exception as exc:
        log.warning("Local explanation provider failed: %s", exc)
        return None


def _try_gemini(evidence: dict) -> str | None:
    return gemini_provider(evidence)


def generate_explanation(
    evidence: dict,
    local_fn=_try_local_llm,
    gemini_fn=_try_gemini,
    template_text: str | None = None,
) -> ExplanationOutput:
    """
    Run fallback chain: local_llm -> gemini -> template.
    Never raises; every LLM candidate is checked by validate_explanation().
    """
    template = {"summary": template_text} if template_text is not None else build_template_explanation(evidence)
    if os.getenv("FORGE_EXPLAIN_LLM", "0").strip() != "1":
        return ExplanationOutput(text=template["summary"], structured=template, source="template")
    rejected: list[dict[str, str]] = []

    for src_name, fn in (("local_llm", local_fn), ("gemini", gemini_fn)):
        try:
            raw = fn(evidence)
        except Exception as exc:
            rejected.append({"source": src_name, "reason": f"exception:{exc}"})
            continue
        if raw is None:
            continue
        val = validate_explanation(evidence, raw)
        if val.valid and val.data is not None:
            return ExplanationOutput(
                text=val.data["summary"],
                structured=val.data,
                source=src_name,
                rejected_attempts=rejected,
            )
        rejected.append({"source": src_name, "reason": val.reason})

    tmpl = template if template_text is not None else build_template_explanation(evidence)
    return ExplanationOutput(
        text=tmpl["summary"],
        structured=tmpl,
        source="template",
        rejected_attempts=rejected,
    )
