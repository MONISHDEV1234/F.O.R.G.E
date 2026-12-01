import json, sys, types
import numpy as np
from app.ml import cnn_hint

def test_hint_disabled_and_missing_artifact_are_silent(tmp_path,monkeypatch):
    monkeypatch.setenv('FORGE_CNN_HINT','0')
    assert cnn_hint.predict_hint(np.ones(5120),tmp_path/'missing.onnx') is None
    monkeypatch.setenv('FORGE_CNN_HINT','1')
    assert cnn_hint.predict_hint(np.ones(5120),tmp_path/'missing.onnx') is None

def test_tiny_mock_onnx_fixture_and_uncertain_threshold(tmp_path,monkeypatch):
    model=tmp_path/'fixture.onnx'; model.write_bytes(b'tiny mocked ONNX fixture')
    (tmp_path/'metadata.json').write_text(json.dumps({'class_names':['normal','outer'],'window_samples':5120,'validation_uncertain_below':0.9}))
    class Session:
        def __init__(self,*args,**kwargs): pass
        def get_inputs(self): return [types.SimpleNamespace(name='window')]
        def run(self,*args): return [np.array([[0.0,0.5]],dtype=np.float32)]
    monkeypatch.setitem(sys.modules,'onnxruntime',types.SimpleNamespace(InferenceSession=Session))
    monkeypatch.setenv('FORGE_CNN_HINT','1'); monkeypatch.setattr(cnn_hint,'_SESSION',None); monkeypatch.setattr(cnn_hint,'_SESSION_PATH',None)
    out=cnn_hint.predict_hint(np.arange(5120,dtype=np.float32),model)
    assert out=={'label':'uncertain','probability':float(1/(1+np.exp(-.5))),'source':'cnn_experimental'}

def test_bad_window_shape_fails_closed(tmp_path,monkeypatch):
    model=tmp_path/'fixture.onnx'; model.write_bytes(b'fixture'); (tmp_path/'metadata.json').write_text('{"class_names":["normal"],"window_samples":5120}')
    monkeypatch.setenv('FORGE_CNN_HINT','1')
    assert cnn_hint.predict_hint(np.ones(10),model) is None
