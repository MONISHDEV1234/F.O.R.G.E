import json, sys, types
import numpy as np
from types import SimpleNamespace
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
    assert out['label']=='uncertain' and out['source']=='cnn_experimental'
    assert np.isclose(out['probability'],1/(1+np.exp(-.5)))

def test_bad_window_shape_fails_closed(tmp_path,monkeypatch):
    model=tmp_path/'fixture.onnx'; model.write_bytes(b'fixture'); (tmp_path/'metadata.json').write_text('{"class_names":["normal"],"window_samples":5120}')
    monkeypatch.setenv('FORGE_CNN_HINT','1')
    assert cnn_hint.predict_hint(np.ones(10),model) is None

def test_baseline_invokes_hint_only_after_alarm_and_hint_does_not_change_risk(monkeypatch):
    from app.ml import baseline
    from app.ml.baseline import MachineBaselineEngine
    calls=[]
    monkeypatch.setattr(baseline,'compute_attribution',lambda *args: None)
    monkeypatch.setattr(cnn_hint,'predict_hint',lambda window: calls.append(window) or {'label':'outer','probability':0.8,'source':'cnn_experimental'})
    class Detector:
        fitted=True
        scaler=SimpleNamespace(mean_=np.zeros(1),scale_=np.ones(1))
        def score(self,row): return SimpleNamespace(risk_raw=100.0)
    def runtime(initial):
        return SimpleNamespace(detector=Detector(),hust_override=False,last_ts=0,last_dt=None,replay_meta=None,
            latest_sensors={},risk_raw=0,risk_ema=initial,namur=None,attribution=None,fault_type_hint=None,last_alert_ts=999)
    rt=runtime(0.0)
    engine=MachineBaselineEngine(); monkeypatch.setattr(engine,'_ensure_machine',lambda *args:{'spindle':rt})
    engine.score_hust_spindle_window('m',1.0,np.array([1.0]),['x'],{},np.ones(5120))
    assert calls==[] and rt.fault_type_hint is None
    alarm=runtime(100.0); monkeypatch.setattr(engine,'_ensure_machine',lambda *args:{'spindle':alarm})
    engine.score_hust_spindle_window('m',2.0,np.array([1.0]),['x'],{},np.ones(5120))
    assert len(calls)==1 and alarm.namur.code=='F' and alarm.risk_ema==100.0
    assert alarm.fault_type_hint['source']=='cnn_experimental'
