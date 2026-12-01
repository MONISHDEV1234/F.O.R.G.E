"""app/explain — Validated explanation chain (local LLM -> Gemini -> template)."""

from app.explain.chain import ExplanationOutput, build_template_explanation, generate_explanation
from app.explain.validator import ValidationResult, validate_explanation

__all__ = [
    "ExplanationOutput",
    "ValidationResult",
    "build_template_explanation",
    "generate_explanation",
    "validate_explanation",
]
