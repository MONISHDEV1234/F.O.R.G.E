# Experimental HUST fault-type CNN

This optional 1D CNN is a **hint only**. It is evaluated only after the existing spindle detector raises NAMUR O/F, requires `FORGE_CNN_HINT=1` and an ONNX model plus `metadata.json`, and cannot change detection, risk index, or NAMUR. Missing artifacts/runtime or inference errors preserve the existing behavior. The panel labels it “Fault-type hint (experimental, trained on HUST labels)”. No 2D model is included in this first experiment.

## Dataset and protocol

Raw files are local and gitignored. Reproduce the inventory with:

```bash
python -m data_tools.audit_hust_raw --raw-dir data/raw/hust
git check-ignore -v data/raw
git status --short data/raw
```

The audit reports 99 files, 33 per load. Prefix counts: normal 15, inner 15, outer 15, ball 12, inner+ball 12, inner+outer 15, outer+ball 15. Bearings 6205–6208 contain all seven labels at each load. Bearing 6204 is separately documented as missing `ball` and `inner_ball` at every load; it is excluded from all seven-class training and results. The raw vibration variable is `data`; the potentially corrupted RPM variable is never read. The protocol fixes sampling to 51,200 Hz, windows to 5,120 samples and hop to 2,560 samples, matching `data_tools/preprocess_hust.py`. Short final tails are dropped.

The primary protocol trains and tests each of 6205–6208 independently, rotating train, validation, and test across loads 00, 02, and 04. The secondary protocol rotates the test bearing: one bearing validates, two train, and one tests. Splits are assigned by source file before windowing. Tests assert file and window disjointness. The bootstrap unit is source file, with 1,000 resamples and 95% percentile intervals.

Each fold compares the 1D CNN with logistic regression and random forest on the existing 19 features; uniform and majority-class chance are reported. `eval_cnn.py` reports class prevalence, per-class precision/recall, macro-F1, confusion matrices, calibration reliability/ECE, pooled and per-rotation results, and paired file-bootstrap CIs for CNN minus each baseline. A baseline is marked clearly beaten only when the paired 95% CI lower bound is above zero. If it is not, the report and this document must state that the CNN does not clearly beat it. No trained metrics are available yet.

## Separate training machine

The demo machine uses Python 3.14.8 and has no system pip, NumPy, SciPy, or scikit-learn. In the previously audited backend environment, NumPy 2.5.5, SciPy 1.18.1 and scikit-learn 1.9.1 were present; PyTorch, ONNX and ONNX Runtime were absent. Do not install these on the demo machine. The training requirements are in `data_tools/requirements-train.txt`. Select the appropriate CPU/CUDA PyTorch wheel for the training machine at [the official PyTorch selector](https://pytorch.org/get-started/locally/), then use:

```bash
python3.11 -m venv .venv-cnn
source .venv-cnn/bin/activate
python -m pip install --upgrade pip
# Install the PyTorch wheel selected above, then:
python -m pip install -r data_tools/requirements-train.txt
python -m data_tools.audit_hust_raw --raw-dir data/raw/hust
python -m data_tools.train_cnn --raw-dir data/raw/hust --out-dir artifacts/cnn
python -m data_tools.eval_cnn --predictions artifacts/cnn/heldout_predictions.npz --iterations 1000 --out artifacts/cnn/evaluation.json
```

Config and seed are in `data_tools/cnn_config.json`. Exported files are `fault_type.onnx`, `metadata.json`, `heldout_predictions.npz`, and `training_summary.json`. The summary includes parameter count and ONNX byte size. The intended app artifact is the cross-load fold trained on 6206 load 00 (validated on 02, test on 04); copy only ONNX plus metadata to `backend/models/`, outside Git. Runtime uses CPU ONNX Runtime if installed.

Do not claim generalization beyond the HUST lab testbench. Results have not yet been generated, and model size, latency, confidence intervals, and whether the CNN beats either baseline remain unknown until the training commands run.
