"""QLoRA adapter training from synthetic examples; model must already exist locally."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np
import torch
from datasets import Dataset
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig,
                          DataCollatorForLanguageModeling, Trainer, TrainingArguments)


def main():
    p = argparse.ArgumentParser(); p.add_argument("--config", type=Path, default=Path("data_tools/explain_training_config.json")); p.add_argument("--base-model-path", type=Path, required=True); p.add_argument("--dataset", type=Path); p.add_argument("--out-dir", type=Path); a = p.parse_args()
    cfg = json.loads(a.config.read_text()); seed = int(cfg["seed"])
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    if not torch.cuda.is_available(): raise SystemExit("QLoRA requires CUDA on the separate training machine")
    base = a.base_model_path.resolve()
    if not base.exists(): raise SystemExit(f"Local model path does not exist: {base}; this script never downloads model weights")
    dataset_path = a.dataset or Path(cfg["dataset"]); out_dir = a.out_dir or Path(cfg["output_dir"])
    rows = [json.loads(line) for line in dataset_path.read_text().splitlines() if line.strip()]
    if not rows or not all(row.get("synthetic") is True for row in rows): raise SystemExit("Expected explicitly synthetic JSONL rows")
    tokenizer = AutoTokenizer.from_pretrained(str(base), local_files_only=True)
    if tokenizer.pad_token is None: tokenizer.pad_token = tokenizer.eos_token
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    model = AutoModelForCausalLM.from_pretrained(str(base), local_files_only=True, device_map="auto",
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=dtype, bnb_4bit_use_double_quant=True))
    model = prepare_model_for_kbit_training(model)
    model = get_peft_model(model, LoraConfig(r=int(cfg["lora_rank"]), lora_alpha=int(cfg["lora_alpha"]),
        lora_dropout=float(cfg["lora_dropout"]), bias="none", task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    def to_text(row):
        prompt = "Rewrite only this synthetic evidence as JSON with keys summary, likely_cause, recommended_action, confidence_note. Evidence: " + json.dumps(row["evidence"], sort_keys=True)
        completion = json.dumps(row["output"], sort_keys=True)
        return {"text": prompt + "\n" + completion + tokenizer.eos_token}
    ds = Dataset.from_list(rows).map(to_text)
    def tokenize(row): return tokenizer(row["text"], truncation=True, max_length=int(cfg["max_length"]))
    ds = ds.map(tokenize, remove_columns=ds.column_names)
    args = TrainingArguments(output_dir=str(out_dir), num_train_epochs=float(cfg["epochs"]), per_device_train_batch_size=int(cfg["batch_size"]),
        gradient_accumulation_steps=int(cfg["gradient_accumulation_steps"]), learning_rate=float(cfg["learning_rate"]),
        seed=seed, data_seed=seed, logging_steps=10, save_strategy="no", report_to="none", bf16=dtype == torch.bfloat16,
        fp16=dtype == torch.float16, optim="paged_adamw_8bit")
    Trainer(model=model, args=args, train_dataset=ds, data_collator=DataCollatorForLanguageModeling(tokenizer, mlm=False)).train()
    out_dir.mkdir(parents=True, exist_ok=True); model.save_pretrained(out_dir); tokenizer.save_pretrained(out_dir)
    (out_dir / "Modelfile.template").write_text("# Fill BASE_GGUF with the approved, matching GGUF base model.\nFROM BASE_GGUF\nADAPTER ./lora_adapter\nPARAMETER temperature 0.1\n")
    (out_dir / "training_manifest.json").write_text(json.dumps({"synthetic_data_only": True, "base_model_path": str(base),
        "seed": seed, "config": cfg, "examples": len(rows), "adapter_format": "PEFT"}, indent=2) + "\n")
    print(out_dir)


if __name__ == "__main__": main()
