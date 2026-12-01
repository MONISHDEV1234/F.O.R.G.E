"""Optional experimental HUST fault-type hint. Fail closed on absent/invalid models."""
from __future__ import annotations
import json, os
from pathlib import Path

_SESSION = None
_SESSION_PATH: Path | None = None
_METADATA: dict | None = None
DEFAULT_MODEL = Path(__file__).resolve().parents[2] / 'models' / 'fault_type.onnx'

def enabled() -> bool: return os.getenv('FORGE_CNN_HINT','0').strip() == '1'

def predict_hint(window, model_path: Path | None = None) -> dict | None:
    """Return a hint payload or None; never affects detector, risk or NAMUR."""
    global _SESSION, _SESSION_PATH, _METADATA
    if not enabled(): return None
    path=model_path or Path(os.getenv('FORGE_CNN_MODEL',str(DEFAULT_MODEL)))
    meta_path=path.with_name('metadata.json')
    if not path.is_file() or not meta_path.is_file(): return None
    try:
        import numpy as np
        import onnxruntime as ort
        if _SESSION is None or _SESSION_PATH != path:
            _SESSION=ort.InferenceSession(str(path),providers=['CPUExecutionProvider']); _SESSION_PATH=path
            _METADATA=json.loads(meta_path.read_text())
        x=np.asarray(window,dtype=np.float32).reshape(1,-1)
        expected=int((_METADATA or {}).get('window_samples',5120))
        if x.shape[1] != expected: return None
        x=np.clip((x-x.mean(axis=1,keepdims=True))/np.maximum(x.std(axis=1,keepdims=True),1e-6),-12,12)[:,None,:]
        logits=_SESSION.run(None,{_SESSION.get_inputs()[0].name:x})[0][0]
        probs=np.exp(logits-np.max(logits)); probs=probs/probs.sum(); idx=int(np.argmax(probs)); prob=float(probs[idx])
        classes=(_METADATA or {})['class_names']; threshold=float((_METADATA or {}).get('validation_uncertain_below',1.0))
        return {'label':classes[idx] if prob>=threshold else 'uncertain','probability':prob,'source':'cnn_experimental'}
    except Exception:
        return None
