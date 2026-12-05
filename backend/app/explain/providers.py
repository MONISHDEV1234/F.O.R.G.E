"""Small provider adapters for optional local explanation polishing."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Protocol

from app.explain.validator import EXPLANATION_JSON_SCHEMA


class ExplanationProvider(Protocol):
    def generate(self, evidence: dict) -> str | None: ...


def evidence_prompt(evidence: dict) -> str:
    return (
        "Rewrite this evidence as fluent concise text. Return only JSON with keys "
        "summary, likely_cause, recommended_action, confidence_note. Use only the supplied evidence. "
        "Preserve every feature name, z-score sign, and direction ('high' or 'low') exactly—never describe "
        "a 'low' or negative-z feature as high/elevated/increased, or a 'high' feature as low/decreased. "
        "Describe risk_index as a heuristic 0-100 risk index, never as a percentage (%) or probability. "
        "Do not invent measurements, physical causes (such as wear, lubrication, misalignment, or electrical faults), "
        "or unsupported fault types. If the CNN hint is uncertain or null, do not guess a fault type. "
        "Do not name any other machine part. The input below is the complete evidence.\n"
        + json.dumps(evidence, sort_keys=True)
    )


class LocalHTTPProvider:
    def __init__(self, endpoint: str, model: str, timeout: float, schema_format: str):
        self.endpoint, self.model, self.timeout, self.schema_format = endpoint, model, timeout, schema_format

    def _post(self, body: dict) -> str | None:
        req = urllib.request.Request(self.endpoint, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read().decode()


class LlamaServerProvider(LocalHTTPProvider):
    def generate(self, evidence: dict) -> str | None:
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": evidence_prompt(evidence)}],
            "temperature": 0.1,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "explanation",
                    "strict": True,
                    "schema": EXPLANATION_JSON_SCHEMA,
                },
            },
        }
        try:
            raw = self._post(body)
            return json.loads(raw)["choices"][0]["message"]["content"] if raw else None
        except Exception:
            return None

    def generate_stream_timed(self, evidence: dict) -> tuple[str | None, float | None, float]:
        """Stream from llama-server /v1/chat/completions to measure (text, ttft_s, total_s)."""
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": evidence_prompt(evidence)}],
            "temperature": 0.1,
            "stream": True,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "explanation",
                    "strict": True,
                    "schema": EXPLANATION_JSON_SCHEMA,
                },
            },
        }
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        ttft: float | None = None
        chunks: list[str] = []
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    obj = json.loads(payload)
                    delta = (obj.get("choices") or [{}])[0].get("delta", {}).get("content", "")
                    if delta:
                        if ttft is None:
                            ttft = time.perf_counter() - t0
                        chunks.append(delta)
            total = time.perf_counter() - t0
            return ("".join(chunks) if chunks else None), ttft, total
        except Exception:
            return None, ttft, time.perf_counter() - t0


class OllamaProvider(LocalHTTPProvider):
    def generate(self, evidence: dict) -> str | None:
        body = {"model": self.model, "messages": [{"role": "user", "content": evidence_prompt(evidence)}],
                "stream": False, "format": EXPLANATION_JSON_SCHEMA,
                "options": {"temperature": 0.1, "num_gpu": 0}}
        try:
            raw = self._post(body)
            return json.loads(raw)["message"]["content"] if raw else None
        except Exception:
            return None


def _normalize_endpoint(endpoint: str, default_path: str) -> str:
    parsed = urllib.parse.urlsplit(endpoint.strip())
    if not parsed.path or parsed.path == "/":
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, default_path, parsed.query, parsed.fragment))
    return endpoint.strip()


DEFAULT_LLAMA_MODEL = "qwen2.5-1.5b-instruct-q4_k_m.gguf"


def _timeout_from_env(default: str) -> float:
    try:
        return max(0.1, float(os.getenv("FORGE_EXPLAIN_TIMEOUT", default)))
    except ValueError:
        return float(default)


def configured_provider() -> ExplanationProvider | None:
    provider = os.getenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp").strip().lower()
    model = os.getenv("FORGE_EXPLAIN_MODEL", "").strip()
    timeout = _timeout_from_env("15.0")
    if provider in ("llama.cpp", "llama_cpp", "llama-server"):
        # llama-server serves whatever model it was started with; the name is only a label,
        # so a blank FORGE_EXPLAIN_MODEL (as shipped in .env.example) must not disable it.
        model = model or DEFAULT_LLAMA_MODEL
        raw_ep = os.getenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:8080")
        endpoint = _normalize_endpoint(raw_ep, "/v1/chat/completions")
        return LlamaServerProvider(endpoint, model, timeout, "json_schema")
    if provider == "ollama":
        if not model:
            return None  # Ollama needs an explicit model tag
        raw_ep = os.getenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:11434")
        endpoint = _normalize_endpoint(raw_ep, "/api/chat")
        return OllamaProvider(endpoint, model, timeout, "json_schema")
    return None


def gemini_response_schema() -> dict:
    """
    Gemini's responseSchema is an OpenAPI subset that rejects JSON-Schema-only keys
    such as additionalProperties (HTTP 400), which silently disabled the Gemini fallback.
    """
    return {k: v for k, v in EXPLANATION_JSON_SCHEMA.items() if k != "additionalProperties"}


def gemini_provider(evidence: dict) -> str | None:
    """Optional online Gemini fallback; imported/called only when a key is configured."""
    from app.core.config import settings
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key:
        return None
    try:
        model = urllib.parse.quote(os.getenv("FORGE_EXPLAIN_GEMINI_MODEL", "gemini-2.5-flash"), safe="")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {"contents": [{"parts": [{"text": evidence_prompt(evidence)}]}],
                   "generationConfig": {"responseMimeType": "application/json", "responseSchema": gemini_response_schema()}}
        # Key goes in a header, not the query string, so it never lands in proxy or access logs.
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=_timeout_from_env("2.0")) as response:
            data = json.loads(response.read().decode())
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return None
