"""Controller trials, explicit dense reference centered offsets, real recorded images only."""
from pathlib import Path
import argparse
import json
import numpy as np
import pandas as pd
from flakefinder.imaging.adaptive import Surface,autofocus,decide,quality
from flakefinder.imaging.images import read_image
from .flake_focus_metrics import stack_groups
from .sparse_focus import feature


def trial(data,method,ref,initial,step):
    positions=np.array(sorted(data))
    calls=[]
    def visit(request):
        i=np.abs(positions-request).argmin()
        if abs(positions[i]-request)>step*.25 or positions[i] in calls:
            return None
        calls.append(float(positions[i]))
        return calls[-1],data[calls[-1]]
    # Each window is independent. Reuse measured metric values across offset trials.
    def measure(pixel,*args):
        return pixel
    result=autofocus(visit,Surface(initial),(0,0),(positions.min(),positions.max()),mode='recover',
                     step=step,metric=method,scorer=measure)
    movement=np.abs(np.diff([initial]+calls))
    ok=result['accepted']
    return dict(stage='wide' if result['attempted']>5 else 'fast',
                estimate=result['z_um'] if ok else None,missing=result['attempted']-len(calls),
                initial=ok and result['attempted']<=5,accepted=ok,recovery=ok and result['attempted']>5,
                error_um=abs(ref-result['z_um']) if ok and ref is not None else None,
                images=len(calls),moves=int((movement>1e-8).sum()),distance_um=float(sum(movement)),
                flags='|'.join(result['flags']),observed=calls)


def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--curves',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--per-group',type=int,default=2)
    p.add_argument('--sites',type=Path)
    a=p.parse_args(argv)
    a.out.mkdir(exist_ok=False,parents=True)
    import cv2
    cv2.setNumThreads(1)
    used={}
    rows=[]
    for entry in json.loads(a.curves.read_bytes()):
        name=entry['stack']
        path=a.root/name
        doc=json.loads(path.read_bytes())
        import re
        aperture=doc.get('aperture_mm')
        proxy=re.search(r'(?:aperture|iris)[-_ ]([0-9]+[.p][0-9]+)',name,re.I)
        if aperture is None and proxy:
            aperture='path_'+proxy[1].replace('p','.')
        key=(doc.get('objective'),feature(name),entry['direction'])
        if used.get(key,0)>=a.per_group or len(entry['samples'])<7:
            continue
        used[key]=used.get(key,0)+1
        actual=[(z,files[0]) for direction,z,files in stack_groups(path,crops=True) if direction==key[2]]
        curves={}
        for z,path in actual:
            img=read_image(path)
            h,w=img.shape[:2]
            for metric in ['log1','tenengrad','fft','R','G','B','edge']:
                if (metric=='edge' or metric in 'RGB') and img.ndim!=3:
                    continue
                try:
                    value=quality(img,metric,[(.15*w,h/2),(.85*w,h/2)])
                except (KeyError,ValueError,IndexError):
                    continue
                curves.setdefault(metric,{})[z]=value
        for metric,data in curves.items():
            ordered=sorted(data)
            if len(ordered)<7:
                continue
            step=float(np.median(np.diff(ordered)))
            dense=decide([(z,*data[z]) for z in ordered])
            ref=dense['z_um'] if dense['accepted'] else None
            for error in [None,0,-.05,.05,-.1,.1,-.25,.25,-.5,.5,-1,1,-2,2]:
                if error is not None and ref is None:
                    continue
                start=ordered[len(ordered)//2] if error is None else ref+error
                if not ordered[0]<=start<=ordered[-1]:
                    continue
                row=trial(data,metric,ref,start,step)
                rows.append(dict(stack=name,direction=key[2],objective=key[0],feature=key[1],
                                 aperture=aperture,metric=metric,offset=error,
                                 experiment='midpoint' if error is None else 'controlled',step_um=step,**row))
    if a.sites:
        from ..imaging.adaptive import Surface
        sites=json.loads(a.sites.read_bytes())['sites']
        surf=Surface(sites[0]['nominal_z_um'])
        for site in sites:
            if not site.get('measured_xy_mm') or not site.get('local_attempts'):
                continue
            xy=site['measured_xy_mm']
            dense=site['local_attempts'][0]['fit']
            measured=dict(zip(dense['z_positions_um'],[(v,None) for v in dense['scores']]))
            if len(measured)<5:
                continue
            guess=surf.predict(*xy)['z_um']
            reference=dense['z_um'] if dense['accepted'] else None
            step=float(np.median(np.diff(sorted(measured))))
            result=trial(measured,'recorded',reference,guess,step)
            rows.append(dict(stack=site['id'],direction='recorded',objective=None,feature='cross',
                    aperture=None,metric='journal_score',offset=None,experiment='sequential',step_um=step,**result))
            if result['accepted']:
                surf.observe(*xy,dict(accepted=True,z_um=result['estimate']))
    df=pd.DataFrame(rows)
    df['support']=np.where(df.missing>0,'unrecorded request',
            np.where(df['flags'].str.contains('unusable'),'unusable pixels',
            np.where(df['flags'].str.contains('boundary'),'boundary','other or clear')))
    df.to_csv(a.out/'trials.csv',index=False)
    def stats(r):
        e=r.error_um.dropna()
        return pd.Series(dict(trials=len(r),fast=r.initial.sum(),recovered=r.recovery.sum(),
                              accepted=r.accepted.sum(),coverage=r.accepted.mean(),compared=len(e),
                              median=e.median(),p95=e.quantile(.95),maximum=e.max(),above_one=(e>1).sum(),
                              frames=r.images.mean(),moves=r.moves.mean(),distance=r.distance_um.mean()))
    for split in ['metric','direction','objective','feature','aperture','offset','flags','support','step_um']:
        df.groupby(['experiment',split],dropna=False)[['initial','recovery','accepted','images','moves','distance_um','error_um']].apply(stats).to_csv(a.out/(split+'.csv'))


if __name__=='__main__':
    main()
