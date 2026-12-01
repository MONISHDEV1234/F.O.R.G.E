"""Tests for Item 1: explanation validator and fallback chain (local -> Gemini -> template)."""

from __future__ import annotations

import json
import pytest

from app.explain.chain import generate_explanation
from app.explain.validator import validate_explanation

SAMPLE_EVIDENCE = {
    "part_id": "bearing",
    "part_label": "Test Bearing (6204-6208)",
    "namur_code": "F",
    "namur_label": "Failure",
    "risk_ema": 96.2,
    "baseline_windows": 398,
    "top_sensor": "fft_band_4_10000-25600Hz",
    "top_z": 12.4,
    "direction": "high",
    "top_feature_groups": ["fft_band"],
    "z_scores": [{"sensor": "fft_band_4_10000-25600Hz", "z_score": 12.4, "direction": "high"}],
}


class TestExplanationValidator:
    def test_accepts_valid_grounded_json(self):
        cand = json.dumps({
            "summary": "High-frequency vibration on Test Bearing is 12.4 sigma above baseline.",
            "likely_cause": "fft_band_4_10000-25600Hz is elevated.",
            "recommended_action": "Inspect bearing housing and lubrication.",
            "confidence_note": "NAMUR F; Z-score attribution is not a fault-type classifier.",
        })
        res = validate_explanation(SAMPLE_EVIDENCE, cand)
        assert res.valid is True
        assert res.data is not None

    def test_rejects_invalid_json_and_missing_keys(self):
        assert validate_explanation(SAMPLE_EVIDENCE, "{not valid json").valid is False
        partial = json.dumps({"summary": "only summary"})
        res = validate_explanation(SAMPLE_EVIDENCE, partial)
        assert res.valid is False
        assert "missing_or_empty_key" in res.reason

    def test_rejects_wrong_part_named(self):
        cand = json.dumps({
            "summary": "Drive motor is overheating.",
            "likely_cause": "High current on drive motor.",
            "recommended_action": "Inspect coolant pump.",
            "confidence_note": "NAMUR F.",
        })
        res = validate_explanation(SAMPLE_EVIDENCE, cand)
        assert res.valid is False
        assert "wrong_part_named" in res.reason

    def test_rejects_unsupported_fault_type_claim(self):
        cand = json.dumps({
            "summary": "Confirmed outer-race fault on Test Bearing.",
            "likely_cause": "fft_band_4 elevation.",
            "recommended_action": "Replace bearing.",
            "confidence_note": "NAMUR F.",
        })
        res = validate_explanation(SAMPLE_EVIDENCE, cand)
        assert res.valid is False
        assert "unsupported_fault_claim" in res.reason

    def test_rejects_unsupported_numbers_and_uncertain_cnn_contradiction(self):
        evidence = {"part": {"id": "spindle", "label": "Spindle & Bearings"},
                    "namur": {"state": "O", "label": "Out of Specification"},
                    "risk_index": "72.0/100", "top_feature_groups": [{"group": "fft_band", "z_score": 4.2}],
                    "trend": {"status": "not_available"}, "data_source": "replay", "simulated": False,
                    "fault_type_hint": {"label": "uncertain", "probability": 0.42}}
        unsupported_number = {"summary": "Risk index is 99.", "likely_cause": "fft_band deviates.",
                              "recommended_action": "Inspect spindle.", "confidence_note": "No confirmed fault."}
        assert "unsupported_number" in validate_explanation(evidence, unsupported_number).reason
        contradictory = {"summary": "Outer fault suggested.", "likely_cause": "fft_band deviates.",
                         "recommended_action": "Inspect spindle.", "confidence_note": "The hint is uncertain."}
        assert validate_explanation(evidence, contradictory).valid is False


class TestExplanationChain:
    @pytest.fixture(autouse=True)
    def _enable_llm(self, monkeypatch):
        monkeypatch.setenv("FORGE_EXPLAIN_LLM", "1")

    def test_local_llm_accepted_when_valid(self):
        valid_json = json.dumps({
            "summary": "High-frequency vibration deviating from baseline on Test Bearing.",
            "likely_cause": "fft_band_4_10000-25600Hz z=+12.4.",
            "recommended_action": "Inspect bearing housing.",
            "confidence_note": "NAMUR F; attribution only.",
        })
        out = generate_explanation(
            SAMPLE_EVIDENCE,
            local_fn=lambda _e: valid_json,
            gemini_fn=lambda _e: None,
        )
        assert out.source == "local_llm"
        assert out.rejected_attempts == []

    def test_rejected_local_falls_back_to_gemini_then_template(self):
        bad_local = json.dumps({
            "summary": "Confirmed outer-race fault on Test Bearing.",
            "likely_cause": "fft_band_4.",
            "recommended_action": "Replace.",
            "confidence_note": "High.",
        })
        good_gemini = json.dumps({
            "summary": "High-frequency vibration elevated on Test Bearing.",
            "likely_cause": "fft_band_4_10000-25600Hz deviated high.",
            "recommended_action": "Inspect bearing housing.",
            "confidence_note": "NAMUR F.",
        })
        out = generate_explanation(
            SAMPLE_EVIDENCE,
            local_fn=lambda _e: bad_local,
            gemini_fn=lambda _e: good_gemini,
        )
        assert out.source == "gemini"
        assert len(out.rejected_attempts) == 1
        assert out.rejected_attempts[0]["source"] == "local_llm"

        # If Gemini also returns bad output -> falls back to deterministic template
        out2 = generate_explanation(
            SAMPLE_EVIDENCE,
            local_fn=lambda _e: bad_local,
            gemini_fn=lambda _e: "{bad json",
        )
        assert out2.source == "template"
        assert len(out2.rejected_attempts) == 2
        assert "inspect bearing housing" in out2.text.lower()

    def test_offline_unset_returns_template(self, monkeypatch):
        monkeypatch.setenv("FORGE_EXPLAIN_LLM", "0")
        out = generate_explanation(SAMPLE_EVIDENCE, local_fn=lambda _e: (_ for _ in ()).throw(AssertionError()),
                                   gemini_fn=lambda _e: (_ for _ in ()).throw(AssertionError()))
        assert out.source == "template"
        assert "inspect bearing housing" in out.text.lower()
