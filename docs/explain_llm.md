# Experimental local explanation LLM

This module rewrites the current deterministic explanation as fluent text. It is disabled unless `FORGE_EXPLAIN_LLM=1`. It does not participate in detection, the risk index, or NAMUR. The returned part state identifies `explanation_source` as `local_llm`, `gemini`, or `template`; invalid output or provider errors fall back without raising to the UI.

## Providers and configuration

The provider interface in `backend/app/explain/providers.py` supports the OpenAI-compatible llama.cpp server API and Ollama’s local chat API. Both send a constrained JSON schema where supported. Set:

```dotenv
FORGE_EXPLAIN_LLM=1
FORGE_EXPLAIN_PROVIDER=ollama  # or llama.cpp
FORGE_EXPLAIN_MODEL=local-model-name-or-server-model-name
FORGE_EXPLAIN_ENDPOINT=http://127.0.0.1:11434/api/chat
FORGE_EXPLAIN_TIMEOUT=2.0
```

For llama.cpp use `http://127.0.0.1:8080/v1/chat/completions`, launch the server with the selected local GGUF and CPU layers if CPU latency is being measured. Ollama is forced to CPU for the evaluation request. Gemini is tried only after local rejection/failure and only when `GEMINI_API_KEY` is configured; otherwise the deterministic template is used. No model weights are downloaded by the app.

The prompt contains only evidence fields: part id/label, NAMUR state, risk index, top feature groups with z-scores, trend availability, data source, simulated/real flag, and the experimental CNN hint when present. The validator rejects malformed JSON/schema, unknown parts, unsupported confirmed fault types, a specific type when the CNN hint is uncertain or contradictory, and numeric values absent from the evidence. Rejected generations fall back to the original template.

## Synthetic fine-tuning (optional, separate machine)

All training rows produced by this workflow are labeled synthetic. The synthetic generator derives part names and fault-mode scenario variety from `backend/config/machines/cnc_mill.json`, but omits the selected mode from the model evidence and never states it as a confirmed diagnosis. It includes normal, uncertain, and no-confirmed-fault examples.

```bash
python3 -m venv .venv-explain
source .venv-explain/bin/activate
python -m pip install --upgrade pip
python -m pip install -r data_tools/requirements_explain_training.txt
python -m data_tools.make_explain_dataset --machine backend/config/machines/cnc_mill.json --out artifacts/explain/synthetic_explanations.jsonl --seed 42
```

After selecting a base model and separately staging approved weights locally, run:

```bash
python -m data_tools.train_explain_lora --base-model-path /local/path/to/model --dataset artifacts/explain/synthetic_explanations.jsonl --out-dir artifacts/explain/lora_adapter
```

The training script uses `local_files_only=True` and exits if the model path is missing, so it cannot download weights. It exports a PEFT LoRA adapter, tokenizer, training manifest, and a `Modelfile.template` that must be filled with the matching base GGUF before Ollama import. The actual base-model choice and any weight download remain pending user selection and approval.

### Base-model candidates (no selection or download yet)

The listed disk sizes are the current Ollama Q4_K_M quantized artifacts. RAM figures are rough inference estimates for short context and include runtime overhead; actual use depends on context length and backend. LoRA fine-tuning generally needs a CUDA-capable GPU and substantially more memory than inference. Please choose one before we prepare model-specific training/export commands.

| Candidate | License | Q4_K_M size | Approx. inference RAM |
|---|---|---:|---:|
| Qwen2.5 1.5B Instruct | Apache-2.0 | 986 MB | 2–3 GB |
| Llama 3.2 1B Instruct | Meta Llama 3.2 Community License | 808 MB | 2–3 GB |
| Gemma 3 1B IT | Gemma Terms of Use | 806 MB | 2–3 GB |

Sources: [Qwen2.5 1.5B model/license/size](https://ollama.com/library/qwen2.5:1.5b), [Llama 3.2 1B quantized tags](https://ollama.com/library/llama3.2/tags), [Gemma 3 1B model/license/size](https://ollama.com/library/gemma3:1b). These sizes and license labels were checked on 2026-12-01.

## Evaluation

```bash
python -m data_tools.make_explain_eval_cases --raw-dir data/raw/hust --out artifacts/explain/eval_cases.jsonl
FORGE_EXPLAIN_PROVIDER=ollama python -m data_tools.eval_explain --cases artifacts/explain/eval_cases.jsonl --base-model BASE_MODEL_ALREADY_INSTALLED --finetuned-model FINETUNED_MODEL_ALREADY_INSTALLED --report docs/explain_eval_report.json --manual-review docs/explain_manual_review.md
```

The case builder produces 56 cases by default: four HUST demo presets, twelve picked real HUST files, and forty explicitly labeled simulated scenarios on other parts. It derives HUST evidence from raw windows and the existing 19-feature Isolation Forest. The evaluator compares base model, fine-tuned model, and template-only JSON validity, validator acceptance, fallback rate, unsupported-claim audit, and CPU latency; it saves a 20-output manual-review sample. These commands have not been run against any model because no model weights were selected or downloaded. Synthetic evaluation cases are not evidence of real-machine explanation quality.
