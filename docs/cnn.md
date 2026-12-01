# Experimental HUST fault-type CNN

The optional 1D CNN provides a fault-type hint after the existing spindle detector raises an alarm. It is disabled unless `FORGE_CNN_HINT=1`; missing model/runtime preserves existing behavior. It cannot change detection, the risk index, or NAMUR. The UI calls the output “Fault-type hint (experimental, trained on HUST labels)”.

## Dataset and protocol

Raw HUST `.mat` files stay local under `data/raw/hust/` and are gitignored. Check with `python -m data_tools.audit_hust_raw --raw-dir data/raw/hust`, `git check-ignore -v data/raw`, and `git status --short data/raw`. The raw vibration signal is `data`; the potentially corrupted RPM channel is not used. Sampling is configured at 51,200 Hz with 5,120-sample windows and 2,560-sample hop. Prefix labels are normal, inner, outer, ball, inner+ball, inner+outer and outer+ball.

The seven-class results use bearings 6205–6208 only. Bearing 6204 lacks ball and inner_ball labels and is excluded. Primary evaluation is same-bearing, cross-load, rotating train/validation/test across loads 00, 02 and 04. Secondary evaluation holds out one bearing for test, another for validation and trains on the other two. Splits occur by file; leakage assertions guard file/window separation. Models are compared with logistic regression and random forest on the existing 19 features, plus uniform and majority-class chance. Evaluation includes per-class precision/recall, macro-F1, confusion matrices, calibration/ECE, prevalence, pooled and per-rotation metrics, and 1,000 file-level bootstrap resamples.

## Results

All result entries are **NOT YET RUN**. `scripts/run_cnn_experiment.sh` generates `results/cnn/evaluation.json` and `docs/cnn_results.md`; values must not be hand-entered.

| Number/result | Produced by | Current value |
|---|---|---|
| CNN parameter count | `data_tools.train_cnn` -> `training_summary.json` | NOT YET RUN |
| ONNX artifact bytes | `data_tools.train_cnn` -> `training_summary.json` | NOT YET RUN |
| CNN, logistic, forest per-class metrics and confusion matrices | `data_tools.eval_cnn` | NOT YET RUN |
| Pooled/per-rotation macro-F1 and file-bootstrap 95% CIs | `data_tools.eval_cnn` | NOT YET RUN |
| Paired CNN-minus-baseline CIs and clear-beat decision | `data_tools.eval_cnn` | NOT YET RUN |
| Uniform/majority chance, prevalence, calibration/ECE | `data_tools.eval_cnn` | NOT YET RUN |
| CPU latency per window | `data_tools.eval_cnn` | NOT YET RUN |

HUST is one testbench. Results cannot establish generalization to other machines. If the paired confidence interval does not show a clear improvement over a baseline, the report must say the CNN does not clearly beat that baseline.

## Training machine commands

See [train_env.md](train_env.md) for the verified Python support and pinned venv setup. After staging raw HUST files on the training machine:

```bash
scripts/run_cnn_experiment.sh --smoke
scripts/run_cnn_experiment.sh
```

The smoke mode uses a tiny **SIMULATED** fixture and checks the training/export/evaluation pipeline only; it is not HUST evidence. Full mode audits raw files, trains both protocols and writes the evaluation outputs. Config and deterministic seed are in `data_tools/cnn_config.json`. Exported application artifacts are `results/cnn/fault_type.onnx` and `results/cnn/metadata.json`; copy them to the app model directory only after reviewing the metrics. Do not claim cross-machine generalization.
