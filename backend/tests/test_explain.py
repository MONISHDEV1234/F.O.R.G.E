"""Tests for Item 1: explanation validator and fallback chain (local -> Gemini -> template)."""

from __future__ import annotations

import json
import pytest

from app.explain.chain import generate_explanation
from app.explain.providers import LlamaServerProvider, configured_provider
from app.explain.validator import EXPLANATION_JSON_SCHEMA, validate_explanation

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

    def test_rejects_confirmed_fault_when_top_group_is_fft_band_4(self):
        cand = json.dumps({
            "summary": "Confirmed fault on Test Bearing.",
            "likely_cause": "fft_band_4_10000-25600Hz is elevated.",
            "recommended_action": "Inspect bearing housing.",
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

    def test_invalid_json_and_timeout_fall_back_to_template(self, monkeypatch):
        import urllib.error
        out_bad = generate_explanation(SAMPLE_EVIDENCE, local_fn=lambda _e: "not-json", gemini_fn=lambda _e: None)
        assert out_bad.source == "template"
        assert out_bad.rejected_attempts[0]["reason"].startswith("invalid_json")

        monkeypatch.delenv("FORGE_EXPLAIN_PROVIDER", raising=False)
        monkeypatch.delenv("FORGE_EXPLAIN_MODEL", raising=False)
        monkeypatch.delenv("FORGE_EXPLAIN_ENDPOINT", raising=False)
        prov = configured_provider()
        assert isinstance(prov, LlamaServerProvider)
        assert prov.endpoint == "http://127.0.0.1:8080/v1/chat/completions"

        def _raise_timeout(_body):
            raise urllib.error.URLError(TimeoutError("timed out"))

        monkeypatch.setattr(prov, "_post", _raise_timeout)
        out_to = generate_explanation(SAMPLE_EVIDENCE, local_fn=prov.generate, gemini_fn=lambda _e: None)
        assert out_to.source == "template"
        assert "inspect bearing housing" in out_to.text.lower()

    def test_provider_payload_uses_json_schema(self, monkeypatch):
        captured = {}
        prov = LlamaServerProvider("http://127.0.0.1:8080/v1/chat/completions", "qwen2.5-1.5b-instruct-q4_k_m.gguf", 15.0, "json_schema")

        def _fake_post(body):
            captured["body"] = body
            return json.dumps({"choices": [{"message": {"content": json.dumps({
                "summary": "High-frequency vibration on Test Bearing.",
                "likely_cause": "fft_band_4_10000-25600Hz elevated.",
                "recommended_action": "Inspect bearing housing.",
                "confidence_note": "NAMUR F.",
            })}}]})

        monkeypatch.setattr(prov, "_post", _fake_post)
        raw = prov.generate(SAMPLE_EVIDENCE)
        assert raw is not None
        assert captured["body"]["response_format"]["type"] == "json_schema"
        assert captured["body"]["response_format"]["json_schema"]["schema"] == EXPLANATION_JSON_SCHEMA

    def test_source_layer_names_template_local_llm_and_gemini(self):
        good = json.dumps({
            "summary": "High-frequency vibration on Test Bearing.",
            "likely_cause": "fft_band_4_10000-25600Hz elevated.",
            "recommended_action": "Inspect bearing housing.",
            "confidence_note": "NAMUR F.",
        })
        assert generate_explanation(SAMPLE_EVIDENCE, local_fn=lambda _e: good, gemini_fn=lambda _e: None).source == "local_llm"
        assert generate_explanation(SAMPLE_EVIDENCE, local_fn=lambda _e: None, gemini_fn=lambda _e: good).source == "gemini"
        assert generate_explanation(SAMPLE_EVIDENCE, local_fn=lambda _e: None, gemini_fn=lambda _e: None).source == "template"


class TestAdversarialValidatorRegressions:
    LOW_Z_EVIDENCE = {
        "part": {"id": "spindle", "label": "Spindle & Bearings"},
        "namur": {"state": "M", "label": "Maintenance Required"},
        "risk_index": "38.5/100",
        "top_feature_groups": [
            {"group": "fft_band", "feature": "fft_band_4_10000-25600Hz", "z_score": -3.25, "direction": "low"},
        ],
        "data_source": "replay",
        "fault_type_hint": None,
    }

    def test_rejects_low_z_described_as_high_and_accepts_low(self):
        bad_dir = json.dumps({
            "summary": "Spindle & Bearings maintenance required; fft_band_4_10000-25600Hz is elevated above baseline.",
            "likely_cause": "fft_band_4_10000-25600Hz deviated high.",
            "recommended_action": "Inspect spindle & bearings.",
            "confidence_note": "NAMUR M; heuristic risk index 38.5/100.",
        })
        res = validate_explanation(self.LOW_Z_EVIDENCE, bad_dir)
        assert res.valid is False
        assert "direction_contradiction" in res.reason

        bad_sign = json.dumps({
            "summary": "Spindle & Bearings maintenance required; fft_band_4_10000-25600Hz z=+3.25.",
            "likely_cause": "fft_band_4_10000-25600Hz is low.",
            "recommended_action": "Inspect spindle & bearings.",
            "confidence_note": "NAMUR M; risk index 38.5/100.",
        })
        res_sign = validate_explanation(self.LOW_Z_EVIDENCE, bad_sign)
        assert res_sign.valid is False
        assert "flipped_z_sign" in res_sign.reason

        good_low = json.dumps({
            "summary": "Spindle & Bearings maintenance required; fft_band_4_10000-25600Hz is low (z=-3.25).",
            "likely_cause": "fft_band_4_10000-25600Hz is below baseline.",
            "recommended_action": "Inspect spindle & bearings.",
            "confidence_note": "NAMUR M; heuristic risk index 38.5/100.",
        })
        assert validate_explanation(self.LOW_Z_EVIDENCE, good_low).valid is True

    def test_rejects_high_z_described_as_low(self):
        bad = json.dumps({
            "summary": "Test Bearing failure; fft_band_4_10000-25600Hz dropped below baseline.",
            "likely_cause": "fft_band_4_10000-25600Hz decreased.",
            "recommended_action": "Inspect bearing housing.",
            "confidence_note": "NAMUR F; risk index 96.2/100.",
        })
        res = validate_explanation(SAMPLE_EVIDENCE, bad)
        assert res.valid is False
        assert "direction_contradiction:high_as_low" in res.reason

    def test_rejects_healthy_described_as_failure(self):
        healthy_ev = {
            "part": {"id": "spindle", "label": "Spindle & Bearings"},
            "namur": {"state": "N", "label": "Normal"},
            "risk_index": "18.0/100",
            "top_feature_groups": [],
            "fault_type_hint": None,
        }
        bad = json.dumps({
            "summary": "Spindle & Bearings is in a critical failure state.",
            "likely_cause": "Severe fault.",
            "recommended_action": "Shut down immediately.",
            "confidence_note": "NAMUR N; risk index 18.0/100.",
        })
        res = validate_explanation(healthy_ev, bad)
        assert res.valid is False
        assert "severity_contradiction:claims_failure_on_N" in res.reason

    def test_rejects_unsupported_physical_cause_and_risk_percentage(self):
        bad_cause = json.dumps({
            "summary": "Test Bearing failure; fft_band_4_10000-25600Hz is high.",
            "likely_cause": "Likely due to bearing wear and poor lubrication.",
            "recommended_action": "Inspect bearing housing.",
            "confidence_note": "NAMUR F; risk index 96.2/100.",
        })
        res_cause = validate_explanation(SAMPLE_EVIDENCE, bad_cause)
        assert res_cause.valid is False
        assert "unsupported_physical_cause" in res_cause.reason

        bad_pct = json.dumps({
            "summary": "Test Bearing failure; fft_band_4_10000-25600Hz is high with 96.2% risk.",
            "likely_cause": "fft_band_4_10000-25600Hz deviated high.",
            "recommended_action": "Inspect bearing housing.",
            "confidence_note": "NAMUR F.",
        })
        res_pct = validate_explanation(SAMPLE_EVIDENCE, bad_pct)
        assert res_pct.valid is False
        assert "risk_described_as_percentage" in res_pct.reason
