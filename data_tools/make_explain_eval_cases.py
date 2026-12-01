"""Build >=50 reproducible explanation cases: real HUST and labeled simulation."""
from __future__ import annotations
import argparse, json, random, sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'backend'))
from app.ml.isolation_forest import PartIsolationForest
from app.ml.namur import map_namur
from data_tools.cnn_data import identify_file, load_mat_windows
from data_tools.preprocess_hust import FEATURE_NAMES, _extract_features_segment

PRESETS=('N604.mat','I604.mat','O604.mat','B604.mat')
DEFAULT_PICKED=('N500.mat','N502.mat','N504.mat','I500.mat','I502.mat','I504.mat','O500.mat','O502.mat','O504.mat','B500.mat','B502.mat','B504.mat')

def real_case(path, root, case_id, category):
    label,bearing,load=identify_file(path); baseline=[]
    for code in ('00','02'):
        windows,_=load_mat_windows(root/f'N{bearing}{code}.mat')
        baseline.extend(_extract_features_segment(w.astype(np.float64)) for w in windows)
    X=np.asarray(baseline,dtype=np.float32); detector=PartIsolationForest(); detector.fit(X,FEATURE_NAMES)
    windows,_=load_mat_windows(path); raw=windows[len(windows)//2]
    x=_extract_features_segment(raw.astype(np.float64)); score=detector.score(x); z=(x-detector.scaler.mean_)/detector.scaler.scale_
    order=np.argsort(np.abs(z))[::-1][:5]
    groups=[]
    for i in order:
        name=FEATURE_NAMES[int(i)]; group='envelope' if name.startswith('env_') else 'fft_band' if name.startswith('fft_band_') else 'time_domain'
        groups.append({'group':group,'feature':name,'z_score':round(float(z[i]),4),'direction':'high' if z[i]>=0 else 'low'})
    namur=map_namur(score.risk_raw)
    ev={'part':{'id':'spindle','label':'Spindle & Bearings'},'namur':{'state':namur.code,'label':namur.label},
        'risk_index':f'{score.risk_raw:.2f}/100','top_feature_groups':groups,
        'trend':{'status':'unavailable','direction':'unknown'},'data_source':'real HUST replay','simulated':False,
        'source_file':path.name,'fault_type_hint':{'label':'uncertain','probability':0.0}}
    return {'case_id':case_id,'category':category,'synthetic':False,'evidence':ev}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--raw-dir',type=Path,default=Path('data/raw/hust')); p.add_argument('--machine',type=Path,default=Path('backend/config/machines/cnc_mill.json')); p.add_argument('--picked-files',nargs='*',default=list(DEFAULT_PICKED)); p.add_argument('--out',type=Path,default=Path('artifacts/explain/eval_cases.jsonl')); p.add_argument('--seed',type=int,default=42); a=p.parse_args()
    rng=random.Random(a.seed); rows=[]
    for name in PRESETS: rows.append(real_case(a.raw_dir/name,a.raw_dir,'hust-preset-'+Path(name).stem,'hust_preset'))
    for name in a.picked_files: rows.append(real_case(a.raw_dir/name,a.raw_dir,'hust-picked-'+Path(name).stem,'hust_picked_file'))
    machine=json.loads(a.machine.read_text())
    risk_options=[36.5,58.0,84.0,29.0]; groups=('time_domain','fft_band','envelope'); z_options=[2.4,3.8,5.2,1.9]
    for i in range(40):
        spec=machine['parts'][i%len(machine['parts'])]; state=('M','O','F','N')[i%4]; risk=risk_options[i%4]; group=groups[(i//4)%3]; z=z_options[i%4]
        ev={'part':{'id':spec['id'],'label':spec['label']},'namur':{'state':state,'label':{'N':'Normal','M':'Maintenance Required','O':'Out of Specification','F':'Failure'}[state]},
            'risk_index':f'{risk:.1f}/100','top_feature_groups':[] if state=='N' else [{'group':group,'feature':f'{group}_synthetic','z_score':z,'direction':rng.choice(['high','low'])}],
            'trend':{'status':'synthetic','direction':rng.choice(['stable','increasing','unavailable'])},'data_source':'simulated scenario','simulated':True,
            'fault_type_hint':{'label':'uncertain','probability':0.4}}
        rows.append({'case_id':f'simulated-{i+1:02d}','category':'simulated_other_part','synthetic':True,'evidence':ev})
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open('w') as f:
        for row in rows: f.write(json.dumps(row,sort_keys=True)+'\n')
    print(json.dumps({'cases':len(rows),'real_hust_cases':len(PRESETS)+len(a.picked_files),'simulated_cases':40,'seed':a.seed,'output':str(a.out)},indent=2))
if __name__=='__main__': main()
