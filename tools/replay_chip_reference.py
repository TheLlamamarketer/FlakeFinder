"""Evaluate the frozen empirical scene using native replay, with no position inputs to discovery."""
from pathlib import Path
import json
import sys
import numpy as np
from flakefinder.detection.catalogue import run, fields
from tools.lab.chip20 import legacy_profiles

if __name__=="__main__":
    root=Path(sys.argv[1])
    out=Path(sys.argv[2])
    source=next(root.glob('2026-12-02/**/mosaic20/run.json'))
    plan,_,meta,_=fields(source)
    profile=out.with_suffix('.json')
    profile.parent.mkdir(exist_ok=True,parents=True)
    from concurrent.futures import ThreadPoolExecutor
    from flakefinder.imaging.images import read_image
    import cv2
    cv2.setNumThreads(1)
    def grid(tile):
        frames=[read_image(source.parent/name) for name in tile['images']]
        image=frames[0].astype(np.uint16)+frames[1]
        return cv2.resize(image,(180,128),interpolation=cv2.INTER_AREA).astype(np.float32)/2
    from flakefinder.detection.catalogue import bounded_results
    with ThreadPoolExecutor(4) as pool:
        images=np.stack(list(bounded_results(pool,grid,json.loads(source.read_bytes())['tiles'],8)))
    valid=np.max(abs(images/[96,91,81]-1),axis=3)<.2
    use=(np.arange(len(images))%5!=3)&(valid.mean(axis=(1,2))>.9)
    samples=np.where(valid[use,:,:,None],np.log(np.maximum(images[use],1)),np.nan)
    samples-=np.nanmedian(samples[:,::4,::4],axis=(1,2),keepdims=True)
    pattern=np.nanmedian(samples,axis=0)
    np.save(profile.with_suffix('.npy'),np.exp(pattern-pattern.mean(axis=(0,1))))
    config=dict(material='WSe2',substrate='SiO2',thickness_nm=90,
                acquisition={k:meta[k] for k in ['objective','scene','processing','exposure_us','gain',
                                                'white_balance_rgb','illumination','width','height']},
                references=dict(zip(['1L-like','2L-like'],legacy_profiles()[1:].tolist())),
                substrate_rgb=[96,91,81],flat=profile.with_suffix('.npy').name,
                extended=True,binning=2,sigma=1.6,opening=5,min_pixels=40,core_pixels=12)
    profile.write_text(json.dumps(config,indent=2))
    run(source,profile,out,workers=4)
