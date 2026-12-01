# Experimental local explanation LLM

Disabled by default with `FORGE_EXPLAIN_LLM=0`. It rewrites the deterministic template after the detector has produced evidence; it never affects detection, risk index, or NAMUR. Provider and validator failures fall through to the deterministic template.

## Providers and local serving

The provider abstraction supports llama.cpp's OpenAI-compatible server endpoint and Ollama's local HTTP API. Configure `FORGE_EXPLAIN_LLM=1`, `FORGE_EXPLAIN_PROVIDER=llama.cpp|ollama`, `FORGE_EXPLAIN_MODEL`, optional `FORGE_EXPLAIN_ENDPOINT`, and `FORGE_EXPLAIN_TIMEOUT`. Gemini is attempted only after local failure/rejection and only when its key is configured and online. The prompt contains only evidence fields; generated JSON is checked for schema, part names, unsupported diagnosis, unsupported numbers, NAMUR contradiction, and conflict with an uncertain CNN hint.

After selecting and separately staging a model, use the matching command (do not run either until a model is selected and staged):

```bash
# llama.cpp; replace path with the locally staged GGUF
llama-server -m /local/path/to/model.gguf --host 127.0.0.1 --port 8080 -c 2048

# Ollama; replace MODEL with a model already imported locally
ollama serve
ollama run MODEL
```

Measure the local endpoint only after it is running:

```bash
python -m data_tools.measure_explain_latency --provider ollama --model MODEL --cases artifacts/explain/eval_cases.jsonl
```

## Candidate models (selection pending)

No model is selected, downloaded, or loaded. Catalog entries are mutable; license terms must be checked for the intended use before selection. Quantized size labels below are **from catalog, unverified**; RAM labels are **estimate, unmeasured**.

| Candidate | License | Quantized size | RAM |
|---|---|---|---|
| Qwen2.5 1.5B Instruct | [Apache-2.0](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/blob/main/LICENSE) | 986 MB, from catalog, unverified | 2–3 GB, estimate, unmeasured |
| Llama 3.2 1B Instruct | [Llama 3.2 Community License](https://llama.com/llama3_2) | 808 MB, from catalog, unverified | 2–3 GB, estimate, unmeasured |
| Gemma 3 1B IT | [Gemma Terms](https://ai.google.dev/gemma/terms) | 806 MB, from catalog, unverified | 2–3 GB, estimate, unmeasured |

Catalog references: [Qwen2.5 1.5B Ollama](https://ollama.com/library/qwen2.5:1.5b), [Llama 3.2 tags](https://ollama.com/library/llama3.2/tags), [Gemma 3 1B Ollama](https://ollama.com/library/gemma3:1b). These are references only; no weights were downloaded. **Please choose a candidate before any model-specific fine-tuning preparation.**

## Evaluation and no-weight dry run

```bash
python -m data_tools.eval_explain --dry-run
```

This builds the evaluation cases, reports their actual count, checks the deterministic template with the validator and ensures a mock invalid response is rejected. It makes no network calls and loads no weights. The full evaluator compares template, base model, and fine-tuned model over the generated HUST and explicitly simulated cases, records JSON validity, validator acceptance, fallback rate, CPU latency, and saves a 20-output manual review sample. Fine-tuned evaluation is not started until a model is selected and weights are separately staged.
