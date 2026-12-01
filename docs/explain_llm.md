# Experimental local explanation LLM

Disabled by default with `FORGE_EXPLAIN_LLM=0`. It rewrites the deterministic template after the detector has produced evidence; it never affects detection, risk index, or NAMUR. Provider and validator failures fall through to the deterministic template.

## Providers and local serving

The provider abstraction supports llama.cpp's OpenAI-compatible `/v1/chat/completions` endpoint and Ollama's local HTTP API. Documented defaults for `llama.cpp` serving of **Qwen2.5 1.5B Instruct (4-bit GGUF)**:
- `FORGE_EXPLAIN_LLM=0` (disabled by default; app behaves identically to template-only)
- `FORGE_EXPLAIN_PROVIDER=llama.cpp`
- `FORGE_EXPLAIN_MODEL=qwen2.5-1.5b-instruct-q4_k_m.gguf`
- `FORGE_EXPLAIN_ENDPOINT=http://127.0.0.1:8080` (normalized to `/v1/chat/completions`)
- `FORGE_EXPLAIN_TIMEOUT=15.0`

**Verified `llama.cpp` server API:** `llama-server` `/v1/chat/completions` accepts `response_format: {"type": "json_schema", "json_schema": {"name": "explanation", "strict": true, "schema": ...}}` (which `llama-server` compiles to a GBNF grammar) with schema `{summary, likely_cause, recommended_action, confidence_note}`. Gemini is attempted only after local failure/rejection and only when its key is configured and online. Generated JSON is checked for schema, part names, unsupported diagnosis, unsupported numbers, NAMUR contradiction, and conflict with an uncertain CNN hint.

Start `llama-server` locally with the staged GGUF:

```bash
llama-server -m /local/path/to/qwen2.5-1.5b-instruct-q4_k_m.gguf --host 127.0.0.1 --port 8080 -c 2048
```

Then run the full evaluation and latency measurement against the running server:

```bash
python -m data_tools.eval_explain --provider llama.cpp --model qwen2.5-1.5b-instruct-q4_k_m.gguf --endpoint http://127.0.0.1:8080
python -m data_tools.measure_explain_latency --provider llama.cpp --model qwen2.5-1.5b-instruct-q4_k_m.gguf --endpoint http://127.0.0.1:8080 --cases artifacts/explain/eval_cases.jsonl
```

## Selected model (experimental, not yet measured live)

- **Selected base model:** `Qwen2.5 1.5B Instruct` (4-bit GGUF, [Apache-2.0](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/blob/main/LICENSE)), staged locally by the user (no weights downloaded by the repository).
- **Measured evaluation status:** Pending live `llama-server` run on `127.0.0.1:8080`. Do not quote acceptance rates, fallback rates, or latency numbers until `eval_explain` and `measure_explain_latency` have run on the target machine and the host CPU/RAM/`llama.cpp` build are recorded here. Fine-tuning is not started.

## Evaluation and no-weight dry run

```bash
python -m data_tools.eval_explain --dry-run
```

This builds the evaluation cases, reports their actual count, checks the deterministic template with the validator and ensures a mock invalid response is rejected. It makes no network calls and loads no weights. The full evaluator compares template, base model, and fine-tuned model over the generated HUST and explicitly simulated cases, records JSON validity, validator acceptance, fallback rate, CPU latency, and saves a 20-output manual review sample. Fine-tuned evaluation is not started until a model is selected and weights are separately staged.
