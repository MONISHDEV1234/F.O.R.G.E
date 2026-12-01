"""Report per-class metrics, calibration and paired file-bootstrap CIs.

Run: python -m data_tools.eval_cnn --predictions artifacts/cnn/heldout_predictions.npz --out artifacts/cnn/evaluation.json
"""
from __future__ import annotations
import argparse, json, time, platform, subprocess
from pathlib import Path
import numpy as np
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support
from data_tools.cnn_data import LABELS, WINDOW_SAMPLES

def metrics(y,p):
    pred=p.argmax(axis=1); prec,rec,_,support=precision_recall_fscore_support(y,pred,labels=np.arange(len(LABELS)),zero_division=0)
    conf=p.max(axis=1); correct=pred==y; bins=[]; ece=0.0
    edges=np.linspace(0,1,16)
    for lo,hi in zip(edges[:-1],edges[1:]):
        m=(conf>=lo)&((conf<hi) if hi<1 else (conf<=hi))
        if m.any():
            acc=float(correct[m].mean()); c=float(conf[m].mean()); ece+=float(m.mean()*abs(acc-c)); bins.append({'lower':float(lo),'upper':float(hi),'count':int(m.sum()),'accuracy':acc,'confidence':c})
    return {'macro_f1':float(f1_score(y,pred,average='macro',zero_division=0)),
      'per_class':{name:{'precision':float(prec[i]),'recall':float(rec[i]),'support_windows':int(support[i])} for i,name in enumerate(LABELS)},
      'confusion_matrix':confusion_matrix(y,pred,labels=np.arange(len(LABELS))).tolist(),
      'prevalence':{name:float(np.mean(y==i)) for i,name in enumerate(LABELS)},'calibration':{'ece':ece,'reliability_bins':bins}}

def bootstrap(y,p,files,iterations,seed):
    rng=np.random.default_rng(seed); uniq=np.unique(files); ix={f:np.flatnonzero(files==f) for f in uniq}; values=[]
    class_values={n:{'precision':[],'recall':[]} for n in LABELS}
    for _ in range(iterations):
        draw=rng.choice(uniq,len(uniq),replace=True); idx=np.concatenate([ix[f] for f in draw])
        value=f1_score(y[idx],p[idx].argmax(axis=1),average='macro',zero_division=0)
        values.append(value)
        prec,rec,_,_=precision_recall_fscore_support(y[idx],p[idx].argmax(axis=1),labels=np.arange(len(LABELS)),zero_division=0)
        for j,name in enumerate(LABELS): class_values[name]['precision'].append(float(prec[j])); class_values[name]['recall'].append(float(rec[j]))
    ci=lambda xs:[float(np.quantile(xs,.025)),float(np.quantile(xs,.975))]
    return {'macro_f1':ci(values),'per_class':{n:{m:ci(v) for m,v in by.items()} for n,by in class_values.items()}}

def paired_difference(y,p,against,files,iterations,seed):
    rng=np.random.default_rng(seed); uniq=np.unique(files); ix={f:np.flatnonzero(files==f) for f in uniq}; values=[]
    for _ in range(iterations):
        draw=rng.choice(uniq,len(uniq),replace=True); idx=np.concatenate([ix[f] for f in draw])
        values.append(f1_score(y[idx],p[idx].argmax(axis=1),average='macro',zero_division=0)-
                      f1_score(y[idx],against[idx].argmax(axis=1),average='macro',zero_division=0))
    return [float(np.quantile(values,.025)),float(np.quantile(values,.975))]

def report_group(d,mask,iterations,seed):
    y=d['y'][mask]; files=d['files'][mask].astype(str); out={}
    for model in ('cnn','logistic','forest'):
        probs=d[model][mask]; result=metrics(y,probs); result['file_bootstrap_95_ci']=bootstrap(y,probs,files,iterations,seed)
        out[model]=result
    out['cnn_minus_baseline_macro_f1_paired_file_bootstrap_95_ci']={name:paired_difference(y,d['cnn'][mask],d[name][mask],files,iterations,seed+ord(name[0])) for name in ('logistic','forest')}
    for name,ci in out['cnn_minus_baseline_macro_f1_paired_file_bootstrap_95_ci'].items():
        out[f'cnn_clearly_beats_{name}']=ci[0]>0
    out['uniform_chance_accuracy']=1/len(LABELS)
    out['majority_class_chance_accuracy']=float(max(out['cnn']['prevalence'].values()))
    out['test_files']=int(len(np.unique(files))); out['test_windows']=int(len(y))
    return out

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--predictions',type=Path,default=Path('artifacts/cnn/heldout_predictions.npz')); ap.add_argument('--iterations',type=int,default=1000); ap.add_argument('--out',type=Path,default=Path('artifacts/cnn/evaluation.json')); ap.add_argument('--smoke',action='store_true'); a=ap.parse_args()
    d=np.load(a.predictions,allow_pickle=False); protocols=d['protocol'].astype(str); rotations=d['rotation']
    smoke=a.smoke or bool(d.get('simulated',False))
    report={'evidence':'SIMULATED pipeline smoke fixture' if smoke else 'real HUST lab data, one testbench; not evidence of cross-machine generalization','bootstrap_unit':'source file','bootstrap_iterations':a.iterations,'protocols':{}}
    for protocol in (('cross_load_smoke',) if smoke else ('cross_load','cross_bearing')):
        mask=protocols==protocol; group=report['protocols'].setdefault(protocol,{})
        group['pooled']=report_group(d,mask,a.iterations,42)
        group['rotations']={str(int(rot)):report_group(d,mask&(rotations==rot),a.iterations,100+int(rot)) for rot in np.unique(rotations[mask])}
    try:
        import onnxruntime as ort
        model=a.predictions.parent/'fault_type.onnx'; sess=ort.InferenceSession(str(model),providers=['CPUExecutionProvider']); x=np.zeros((1,1,WINDOW_SAMPLES),np.float32)
        for _ in range(20): sess.run(None,{'window':x})
        start=time.perf_counter()
        for _ in range(1000): sess.run(None,{'window':x})
        report['cpu_latency_ms_per_window']=((time.perf_counter()-start)*1000/1000)
    except Exception as exc: report['cpu_latency_ms_per_window']=None; report['latency_error']=f'{type(exc).__name__}: {exc}'
    try: commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    except Exception: commit='unknown'
    report.update({'seed':42,'git_commit':commit,'python':platform.python_version(),'numpy':np.__version__})
    summary=a.predictions.parent/'training_summary.json'
    if summary.exists(): report['training_summary']=json.loads(summary.read_text())
    try:
        import scipy, sklearn, torch, onnx, onnxruntime
        report['library_versions']={'numpy':np.__version__,'scipy':scipy.__version__,'scikit_learn':sklearn.__version__,'torch':torch.__version__,'onnx':onnx.__version__,'onnxruntime':onnxruntime.__version__}
    except Exception as exc: report['library_versions_error']=f'{type(exc).__name__}: {exc}'
    a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(report,indent=2)+'\n')
    if not smoke and a.out.name=='evaluation.json':
        target=Path('results/cnn/evaluation.json'); target.parent.mkdir(parents=True,exist_ok=True); target.write_text(json.dumps(report,indent=2)+'\n')
        lines=['# CNN experiment results','','Generated by `data_tools.eval_cnn.py`; do not hand edit metric values.','',f"Evidence: **{report['evidence']}**",'']
        for proto,block in report['protocols'].items():
            lines += [f'## {proto}','','| Rotation | Model | Macro F1 | 95% file bootstrap CI |','|---|---|---:|---:|']
            for rotation,res in [('pooled',block['pooled']),*block['rotations'].items()]:
                for model in ('cnn','logistic','forest'):
                    m=res[model]; ci=m['file_bootstrap_95_ci']['macro_f1']; lines.append(f"| {rotation} | {model} | {m['macro_f1']:.4f} | [{ci[0]:.4f}, {ci[1]:.4f}] |")
                lines.append(f"| {rotation} | CNN vs baselines | logistic clear: {res['cnn_clearly_beats_logistic']}; forest clear: {res['cnn_clearly_beats_forest']} | — |")
            lines.append('')
        summary=report.get('training_summary',{})
        lines += ['',f"Parameter count: {summary.get('parameters')}",f"ONNX file bytes: {summary.get('model_bytes')}",f"CPU latency ms/window: {report.get('cpu_latency_ms_per_window')}",f"Seed: {report['seed']}",f"Git commit: `{commit}`",f"Library versions: `{json.dumps(report.get('library_versions',report.get('library_versions_error',{})),sort_keys=True)}`",'']
        Path('docs/cnn_results.md').write_text('\n'.join(lines))
    print(a.out)
if __name__=='__main__': main()
