"""Within-sweep withheld-score replay. Full sweeps are comparison references only."""
from pathlib import Path
from collections import defaultdict
import argparse
import json

import numpy as np
from flakefinder.imaging.adaptive import decide,quality,Surface
from flakefinder.imaging.images import read_image
from .flake_focus_metrics import stack_groups


def replay_curve(samples):
    dense=decide(samples)
    ref=dense['z_um'] if dense['accepted'] else None
    def report(method,offset,stride,r):
        selected=r['z_um'] if r['accepted'] else None
        return dict(n=method,offset=offset,stride=stride,images=r['images'],accepted=r['accepted'],
                    flags=r['flags'],reference_um=ref,estimate_um=selected,
                    error_um=None if ref is None or selected is None else abs(selected-ref))
    yield report('full',0,1,dense)
    # Start at the recorded midpoint, never at the dense maximum.
    for n in (3,5,7):
        for stride in (1,2):
            for offset in (-2,0,2):
                indices=len(samples)//2+offset+stride*np.arange(-n//2+1,n//2+1)
                if indices.min()>=0 and indices.max()<len(samples):
                    yield report(str(n),offset,stride,decide([samples[i] for i in indices]))


def spatial(visits,seed):
    rows=[]
    for method in ('constant','global','local','triangle'):
        model=Surface(seed,method)
        for i,(x,y,z,show) in enumerate(visits):
            prediction=model.predict(x,y)
            value=prediction['z_um']
            rows.append(dict(index=i,**prediction,hidden=not show,
                             error_um=None if z is None or value is None else abs(value-z)))
            if show and z is not None:
                model.observe(x,y,dict(accepted=True,z_um=z))
    return rows


def feature(name):
    # Journal family only, never used to set a focus target or validate a height.
    key=name.casefold()
    for feature,tags in {'cross':('cross','grid','gold'), 'edge':('edge','border'),
                         'flake':('monolayer','terrace','flake-','layers','flake_')}.items():
        if any(tag in key for tag in tags):
            return feature
    return 'unassigned'


def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument('--surface',type=Path,help='Optional single-profile site journal')
    p.add_argument('--root',type=Path)
    p.add_argument('--curves',type=Path,help='Existing measured curves for score-only replay')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--metric',default='tenengrad')
    args=p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    if args.surface:
        sites=json.loads(args.surface.read_bytes())['sites']
        usable=[s for s in sites if s.get('measured_xy_mm') is not None and s.get('focus_z_um') is not None
                and s['status']=='accepted']
        seed=usable[0]['focus_z_um']
        import pandas as pd
        reports=[]
        for split in ['sequential','east_holdout']:
            cut=np.median([s['measured_xy_mm'][0] for s in usable])
            visits=[(*s['measured_xy_mm'],s['focus_z_um'],split=='sequential' or s['measured_xy_mm'][0]<=cut)
                    for s in usable]
            # In the spatial split expose only the western side before any scoring.
            if split!='sequential':
                visits.sort(key=lambda t:not t[3])
            for row in spatial(visits,seed if split=='sequential' else visits[0][2]):
                if (split=='sequential' and row['index']) or row['hidden']:
                    reports.append(dict(split=split,**row))
        table=pd.DataFrame(reports)
        table.to_csv(args.output/'visits.csv',index=False)
        table.groupby(['split','method']).error_um.agg(['size','count','median','max']).to_csv(args.output/'surface.csv')
        print(table.groupby(['split','method']).error_um.agg(['count','median','max']))
    if args.root is None and not args.curves:
        if not args.surface:
            p.error('Provide --root or --surface')
        return
    rows=[]
    skipped=[]
    curves=[]
    if args.curves:
        if not args.root:
            p.error('Use --root for per-stack objective settings')
        skipped=json.loads(args.curves.with_name('skipped.json').read_bytes())
        curves=json.loads(args.curves.read_bytes())
        for entry in curves:
            path=args.root/entry['stack']
            doc=json.loads(path.read_bytes())
            for result in replay_curve(entry['samples']):
                rows.append(dict(stack=entry['stack'],direction=entry['direction'],
                                 objective=doc.get('objective'),**result))
    for path in ([] if args.curves else sorted(args.root.rglob('stack.json'))):
        name=path.relative_to(args.root).as_posix()
        local=defaultdict(list)
        try:
            doc=json.loads(path.read_bytes())
            for direction,z,files in stack_groups(path,crops=True):
                value,why=quality(read_image(files[0]),args.metric)
                local[direction].append((z,value,why))
        except (ValueError,KeyError,OSError,RuntimeError,TypeError) as exc:
            skipped.append([name,str(exc)])
            continue
        for direction,data in local.items():
            curves.append(dict(stack=name,direction=direction,samples=data))
            for result in replay_curve(data):
                rows.append(dict(stack=name,direction=direction,objective=doc.get('objective'),**result))
    (args.output/'curves.json').write_text(json.dumps(curves,allow_nan=False))
    (args.output/'skipped.json').write_text(json.dumps(skipped))
    (args.output/'scores.json').write_text(json.dumps(rows,allow_nan=False))
    import pandas as pd
    df=pd.DataFrame(rows)
    if df.empty:
        raise ValueError('No readable stack groups')
    full=df[df.n=='full']
    paired=full.pivot(index='stack',columns='direction',values='reference_um')
    if {'forward','reverse'}<=set(paired):
        gap=(paired.forward-paired.reverse).dropna()
        gap.to_csv(args.output/'paired.csv',header=['forward_minus_reverse_um'])
        print('Paired sweeps',len(gap), 'absolute gap (median, p95) um',gap.abs().quantile([.5,.95]).tolist())
    df['feature']=df['stack'].map(feature)
    df['unscored_accepted']=df.accepted & df.reference_um.isna()
    df['caution']=df['flags'].map(lambda x:'|'.join(x) or 'clear')
    df.groupby(['n','caution']).size().to_csv(args.output/'flags.csv')
    for keys in [['n'],['n','offset','stride'],['n','direction'],['n','objective'],['n','feature']]:
        def stats(group):
            e=group.error_um.dropna()
            return pd.Series(dict(trials=len(group),accepted=group.accepted.sum(),coverage=group.accepted.mean(),
                                  rejected=(~group.accepted).mean(),mean_images=group.images.mean(),
                                  no_dense_reference=group.unscored_accepted.sum(),compared=len(e),median_um=e.median(),p95_um=e.quantile(.95),over_1um=(e>1).sum()))
        result=df.groupby(keys,dropna=False)[['accepted','images','error_um','unscored_accepted']].apply(stats)
        result.to_csv(args.output/('-'.join(keys)+'.csv'))
        if len(keys)==1:
            print(result.to_string())
