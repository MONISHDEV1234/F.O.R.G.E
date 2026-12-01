"""Train HUST CNN and 19-feature baselines; exports predictions and an ONNX hint model.

Run: python -m data_tools.train_cnn --raw-dir data/raw/hust --out-dir artifacts/cnn
All splits are made from source files before windows are loaded.
"""
from __future__ import annotations
import argparse, json, random, platform, subprocess
from pathlib import Path
import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from data_tools.cnn_data import LABELS, assert_file_disjoint, assert_window_disjoint, file_splits, identify_file, load_mat_windows, normalize_windows

class SmallFaultCNN(nn.Module):
    def __init__(self, n_classes=len(LABELS)):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv1d(1, 16, 9, stride=4, padding=4), nn.BatchNorm1d(16), nn.GELU(), nn.MaxPool1d(4),
            nn.Conv1d(16, 32, 7, stride=2, padding=3), nn.BatchNorm1d(32), nn.GELU(), nn.MaxPool1d(4),
            nn.Conv1d(32, 48, 5, stride=2, padding=2), nn.GELU(), nn.AdaptiveAvgPool1d(1), nn.Flatten(), nn.Linear(48, n_classes))
    def forward(self, x): return self.net(x)

def load_record(path: Path):
    from data_tools.preprocess_hust import _extract_features_segment
    label, bearing, load = identify_file(path); raw, ids = load_mat_windows(path)
    features = np.stack([_extract_features_segment(w.astype(np.float64)) for w in raw]).astype(np.float32)
    return {'x': normalize_windows(raw)[:, None, :], 'f': features, 'y': LABELS.index(label), 'file': path.name,
            'bearing': bearing, 'load': load, 'indices': ids}

def flatten(records, key):
    return (np.concatenate([r[key] for r in records]),
            np.concatenate([np.full(len(r[key]), r['y'], np.int64) for r in records]),
            np.concatenate([np.full(len(r[key]), r['file']) for r in records]))

def check_classes(records, role):
    have = {LABELS[r['y']] for r in records}; missing = sorted(set(LABELS)-have)
    if missing: raise ValueError(f'{role} split misses classes {missing}; refusing to fabricate or silently score seven classes')

def fit_fold(train, val, test, cfg, seed, out_model: Path | None = None):
    for role, rows in [('train',train),('validation',val),('test',test)]: check_classes(rows, role)
    assert_window_disjoint(train, test)
    xtr,ytr,_=flatten(train,'x'); xva,yva,_=flatten(val,'x'); xte,yte,gte=flatten(test,'x')
    ftr,fytr,_=flatten(train,'f'); fva,fyva,_=flatten(val,'f'); fte,fyte,_=flatten(test,'f')
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    if torch.cuda.is_available(): torch.cuda.manual_seed_all(seed)
    model=SmallFaultCNN(); counts=np.bincount(ytr,minlength=len(LABELS)); weights=torch.tensor(len(ytr)/np.maximum(counts,1)/len(LABELS),dtype=torch.float32)
    ds=TensorDataset(torch.from_numpy(xtr),torch.from_numpy(ytr)); gen=torch.Generator().manual_seed(seed)
    loader=DataLoader(ds,batch_size=int(cfg['batch_size']),shuffle=True,generator=gen)
    opt=torch.optim.AdamW(model.parameters(),lr=float(cfg['learning_rate'])); loss_fn=nn.CrossEntropyLoss(weight=weights)
    for _ in range(int(cfg['epochs'])):
        model.train()
        for xb,yb in loader:
            opt.zero_grad(set_to_none=True); loss=loss_fn(model(xb),yb); loss.backward(); opt.step()
    model.eval()
    with torch.no_grad():
        vp=torch.softmax(model(torch.from_numpy(xva)),dim=1).numpy()
        tp=torch.softmax(model(torch.from_numpy(xte)),dim=1).numpy()
    lr=make_pipeline(StandardScaler(),LogisticRegression(max_iter=2000,class_weight='balanced',random_state=seed))
    rf=RandomForestClassifier(n_estimators=300,class_weight='balanced_subsample',random_state=seed,n_jobs=-1)
    lr.fit(ftr,fytr); rf.fit(ftr,fytr)
    def align(est, x):
        out=np.zeros((len(x),len(LABELS)),dtype=np.float64)
        for j,c in enumerate(est.classes_): out[:,int(c)]=est.predict_proba(x)[:,j]
        return out
    if out_model:
        torch.onnx.export(model,torch.zeros(1,1,int(cfg['window_samples'])),out_model,input_names=['window'],output_names=['logits'],opset_version=17,
                          dynamic_axes={'window':{0:'batch'},'logits':{0:'batch'}})
    return {'y':yte,'files':gte,'cnn':tp,'logistic':align(lr,fte),'forest':align(rf,fte),
            'threshold':float(np.quantile(vp.max(axis=1),float(cfg['validation_threshold_quantile']))),
            'n_train_files':len({r['file'] for r in train}),'n_validation_files':len({r['file'] for r in val}),
            'n_test_files':len({r['file'] for r in test}), 'parameters':sum(p.numel() for p in model.parameters())}

def records(paths): return [load_record(p) for p in sorted(paths)]
def pack(rows, protocol, rotation):
    return {**rows,'protocol':np.full(len(rows['y']),protocol),'rotation':np.full(len(rows['y']),rotation)}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--raw-dir',type=Path,default=Path('data/raw/hust')); p.add_argument('--out-dir',type=Path,default=Path('artifacts/cnn')); p.add_argument('--config',type=Path,default=Path('data_tools/cnn_config.json')); p.add_argument('--smoke',action='store_true'); a=p.parse_args()
    cfg=json.loads(a.config.read_text()); all_files=sorted(a.raw_dir.glob('*.mat'))
    if a.smoke:
        # Fully synthetic, tiny end-to-end pipeline fixture; never report as HUST evidence.
        cfg={**cfg,'epochs':2,'batch_size':16}
        rng=np.random.default_rng(int(cfg['seed'])); toy=[]
        for li,load in enumerate(cfg['loads']):
            rows=[]
            for ci,label in enumerate(LABELS):
                x=rng.normal(0,.2,(2,int(cfg['window_samples']))).astype(np.float32)
                x[:,(ci*31)%x.shape[1]] += ci+1
                f=np.stack([np.full(19,ci,dtype=np.float32)+rng.normal(0,.01,19) for _ in range(2)])
                rows.append({'x':normalize_windows(x)[:,None,:],'f':f,'y':ci,'file':f'SMOKE-{load}-{label}.mat','bearing':'6','load':load,'indices':np.arange(2)})
            toy.append(rows)
        train,val,test=toy
        out_model=a.out_dir/'fault_type.onnx'; a.out_dir.mkdir(parents=True,exist_ok=True)
        result=fit_fold(train,val,test,cfg,int(cfg['seed']),out_model)
        packed=pack(result,'cross_load_smoke',1)
        np.savez_compressed(a.out_dir/'heldout_predictions.npz',**packed)
        (a.out_dir/'metadata.json').write_text(json.dumps({'class_names':list(LABELS),'normalization':'per-window mean/std; clip [-12,12]','sample_rate_hz':cfg['sample_rate_hz'],'window_samples':cfg['window_samples'],'version':'experimental-hust-cnn-smoke','training_config':cfg,'validation_uncertain_below':result['threshold'],'simulated':True},indent=2)+'\n')
        (a.out_dir/'training_summary.json').write_text(json.dumps({'evidence':'SIMULATED smoke fixture','parameters':result['parameters'],'model_bytes':out_model.stat().st_size,'seed':cfg['seed'],'python':platform.python_version(),'torch':torch.__version__},indent=2)+'\n')
        print(a.out_dir/'training_summary.json'); return
    if len(all_files)!=99: raise ValueError(f'Expected 99 raw HUST .mat files; found {len(all_files)}')
    selected=[p for p in all_files if identify_file(p)[1] in cfg['bearings']]
    for b in cfg['bearings']:
        found={identify_file(p)[0] for p in selected if identify_file(p)[1]==b}
        if found!=set(LABELS): raise ValueError(f'Bearing 620{b} incomplete for seven-class protocol: missing {sorted(set(LABELS)-found)}')
    cache={p:load_record(p) for p in selected}; outputs=[]; fold_meta=[]; representative=None
    loads=cfg['loads']; bears=cfg['bearings']
    # Primary: for each bearing, rotate train/validation/test over all load roles.
    for bi,b in enumerate(bears):
        bfiles=[p for p in selected if identify_file(p)[1]==b]
        for rot in range(3):
            train_load,val_load,test_load=loads[rot],loads[(rot+1)%3],loads[(rot+2)%3]
            split=file_splits(bfiles,train={train_load},validation={val_load},test={test_load},bearing=b); assert_file_disjoint(split)
            model_out=None
            if b=='6' and rot==0: a.out_dir.mkdir(parents=True,exist_ok=True); model_out=a.out_dir/'fault_type.onnx'
            result=fit_fold([cache[x] for x in split['train']],[cache[x] for x in split['validation']],[cache[x] for x in split['test']],cfg,int(cfg['seed'])+bi*10+rot,model_out)
            outputs.append(pack(result,'cross_load',rot+1)); fold_meta.append({'protocol':'cross_load','bearing_model':'620'+b,'rotation':rot+1,'train_load':train_load,'validation_load':val_load,'test_load':test_load,**{k:result[k] for k in ('n_train_files','n_validation_files','n_test_files','threshold')}})
            if model_out: representative=(result,{'trained_load':train_load,'validation_load':val_load,'test_load':test_load})
    # Secondary: rotate held-out bearing as test; next bearing validates; remaining two train.
    for rot,btest in enumerate(bears):
        bval=bears[(rot+1)%len(bears)]; btrain={b for b in bears if b not in (btest,bval)}
        train=[cache[p] for p in selected if identify_file(p)[1] in btrain]
        val=[cache[p] for p in selected if identify_file(p)[1]==bval]
        test=[cache[p] for p in selected if identify_file(p)[1]==btest]
        assert_file_disjoint({'train':[Path(r['file']) for r in train], 'validation':[Path(r['file']) for r in val], 'test':[Path(r['file']) for r in test]})
        result=fit_fold(train,val,test,cfg,int(cfg['seed'])+100+rot)
        outputs.append(pack(result,'cross_bearing',rot+1)); fold_meta.append({'protocol':'cross_bearing','rotation':rot+1,'train_bearings':['620'+b for b in sorted(btrain)],'validation_bearing':'620'+bval,'test_bearing':'620'+btest,**{k:result[k] for k in ('n_train_files','n_validation_files','n_test_files','threshold')}})
    a.out_dir.mkdir(parents=True,exist_ok=True)
    keys=('y','files','cnn','logistic','forest','protocol','rotation')
    arrays={k:np.concatenate([o[k] for o in outputs]) for k in keys}; np.savez_compressed(a.out_dir/'heldout_predictions.npz',**arrays)
    meta={'class_names':list(LABELS),'normalization':'per-window mean subtraction and standard deviation division; clip [-12,12]',
          'sample_rate_hz':cfg['sample_rate_hz'],'window_samples':cfg['window_samples'],'version':'experimental-hust-cnn-1',
          'training_config':cfg,'validation_uncertain_below':representative[0]['threshold'],**representative[1]}
    (a.out_dir/'metadata.json').write_text(json.dumps(meta,indent=2)+'\n')
    try: commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    except Exception: commit='unknown'
    (a.out_dir/'training_summary.json').write_text(json.dumps({'protocols':fold_meta,'parameters':representative[0]['parameters'],
        'model_bytes':(a.out_dir/'fault_type.onnx').stat().st_size,'seed':cfg['seed'],'git_commit':commit,'python':platform.python_version(),'torch':torch.__version__},indent=2)+'\n')
    print(a.out_dir/'training_summary.json')
if __name__=='__main__': main()
