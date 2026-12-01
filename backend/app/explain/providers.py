"""Small provider adapters for optional local explanation polishing."""
from __future__ import annotations

import json
import os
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
        "Do not invent measurements or name an unsupported fault type. If the CNN hint is uncertain, "
        "do not guess a type. The input below is the complete evidence.\n" + json.dumps(evidence, sort_keys=True)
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
        body = {"model": self.model, "messages": [{"role": "user", "content": evidence_prompt(evidence)}],
                "temperature": 0.1, "stream": False,
                "response_format": {"type": "json_schema", "json_schema": {"name": "explanation", "schema": EXPLANATION_JSON_SCHEMA}}}
        try:
            raw = self._post(body)
            return json.loads(raw)["choices"][0]["message"]["content"] if raw else None
        except Exception:
            return None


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


def configured_provider() -> ExplanationProvider | None:
    provider = os.getenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp").strip().lower()
    model = os.getenv("FORGE_EXPLAIN_MODEL", "").strip()
    timeout = max(0.1, float(os.getenv("FORGE_EXPLAIN_TIMEOUT", "2.0")))
    if not model:
        return None
    if provider in ("llama.cpp", "llama_cpp", "llama-server"):
        endpoint = os.getenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:8080/v1/chat/completions")
        return LlamaServerProvider(endpoint, model, timeout, "json_schema")
    if provider == "ollama":
        endpoint = os.getenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:11434/api/chat")
        return OllamaProvider(endpoint, model, timeout, "json_schema")
    return None


def gemini_provider(evidence: dict) -> str | None:
    """Optional online Gemini fallback; imported/called only when a key is configured."""
    from app.core.config import settings
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key:
        return None
    try:
        model = urllib.parse.quote(os.getenv("FORGE_EXPLAIN_GEMINI_MODEL", "gemini-2.5-flash"), safe="")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={urllib.parse.quote(api_key)}"
        payload = {"contents": [{"parts": [{"text": evidence_prompt(evidence)}]}],
                   "generationConfig": {"responseMimeType": "application/json", "responseSchema": EXPLANATION_JSON_SCHEMA}}
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=max(0.1, float(os.getenv("FORGE_EXPLAIN_TIMEOUT", "2.0")))) as response:
            data = json.loads(response.read().decode())
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return None
