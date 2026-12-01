# CNN training environment

Checked **2026-12-01**. The machine's Python 3.14.8 is within current support. The official [PyTorch install page](https://pytorch.org/get-started/locally/) says stable PyTorch requires Python 3.11 or later and its Linux/macOS guidance includes Python 3.14. The [ONNX Runtime install page](https://onnxruntime.ai/docs/install/) documents pip installs but does not state a single Python range; its current [PyPI release metadata](https://pypi.org/project/onnxruntime/1.32.0/) lists CPython 3.11–3.14 and publishes a regular CPython 3.14 wheel. The source install instructions and wheel metadata were checked before pinning.

`requirements-train.txt` pins versions with CPython 3.14 wheels verified from release artifacts: NumPy 2.5.4, SciPy 1.18.1, scikit-learn 1.8.0, PyTorch 2.14.1, ONNX 1.21.0, ONNX Script 0.7.2, and ONNX Runtime 1.32.0. PyTorch and ONNX Runtime wheels were checked for CPython 3.14; the ONNX wheel is `abi3` from CPython 3.12 onward. PyPI release-file pages were inspected for the numerical libraries and ONNX packages; PyTorch's official previous-version install page and CPU wheel index were checked for the PyTorch pin. No artifacts were downloaded and no install command was run here.

## Create and verify a separate venv

Run from the repository root. If `python3.14` is not installed, install the interpreter separately with your preferred version manager; for mise, use `mise install python@3.14.8` and then rerun this script. The script itself never installs Python. Its default PyTorch wheel is CPU; select a compatible PyTorch index URL for the training host's accelerator before running it.

```bash
PYTHON_BIN=python3.14 TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu scripts/make_train_env.sh
```

For a different CPU/CUDA/ROCm platform, use the URL from the [official PyTorch selector](https://pytorch.org/get-started/locally/) in `TORCH_INDEX_URL`. The script creates `.venv-train`, installs the pinned requirements, then runs `data_tools.check_train_env`. Success prints all package versions and `forward_pass=PASS output_shape=(2, 7)`. A failed import, version mismatch, or output shape exits nonzero.
