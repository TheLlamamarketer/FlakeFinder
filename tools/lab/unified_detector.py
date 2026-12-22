"""Statistical experiment using forward color forecasts and independent oxide noise."""

import csv
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.unified import Specimen, contrast, plateau
from tools.lab.dec17_review import burst, conditions
from tools.lab.mosaic_regions import Settings, fuse, propose
from tools.lab.offline_mosaic_replay import (STEP, calibrated_links, datasets, local_prepare, pitch,
                                            raster, score_truth, translate)


OPPONENT = np.array([[1.,-1.,0.],[1,1,-2.]])/np.sqrt([[2.],[6.]])
METHODS = ("red-green baseline","noise-whitened optical color","optical color with halo exclusion")


class ColorEvidence:
    """Matched projections of oxide-centered chromatic contrast."""

    def __init__(self, oxide, forecasts):
        x=oxide@OPPONENT.T
        self.center=np.median(x,axis=0)
        delta=x-self.center
        mad=np.maximum(1e-4,1.4826*np.median(abs(delta),axis=0))
        keep=np.max(abs(delta)/mad,axis=1)<4.
        self.covariance=np.cov(delta[keep].T)+np.diag((.10*mad)**2)
        vectors=forecasts@OPPONENT.T
        whiten=np.linalg.solve(self.covariance,vectors.T)
        self.directions=whiten/np.sqrt(np.sum(vectors.T*whiten,axis=0))
        # Calibrate the maximum over two candidate directions jointly.
        self.cutoff=float(np.quantile(np.max(delta@self.directions,axis=1),.997))

    def score(self, image):
        return np.max((image@OPPONENT.T-self.center)@self.directions,axis=-1).astype(np.float32)


def region_evidence(region, model, pitch_um, correlation_um=2.):
    """Whitened interior evidence with conservative spatial effective support."""
    distance=cv2.distanceTransform(np.pad(region.mask.astype(np.uint8),1),cv2.DIST_L2,5)[1:-1,1:-1]
    core_fraction=float(np.mean(distance[region.mask]*pitch_um>=correlation_um))
    independent_area=max(1.,region.mask.sum()*pitch_um**2*core_fraction/(np.pi*correlation_um**2))
    return float(model.score(region.color))*np.sqrt(independent_area)


def detector(history, out, training, wave, weights, upgraded):
    from tools.lab.unified_optics import aperture_predict, flat_proxy, instrument, matrix

    def model(prepared, iris, objective):
        blank=np.concatenate([q[1][::3,::3][q[2][::3,::3]] for q in prepared])
        forecast=np.asarray(aperture_predict(training,iris,objective))/100
        return ColorEvidence(blank,forecast)

    def cases(prepared, iris, objective, model):
        p=pitch(matrix(objective))*STEP
        baseline=Settings(signal="red–green",threshold=.055)
        score=model.score(prepared[1])
        stat=replace(baseline,threshold=max(2.5,model.cutoff))
        return [propose(prepared,p,baseline),propose(prepared,p,stat,score_override=score),
                propose(prepared,p,replace(stat,bright_halo_um=1.5),score_override=score)]

    root=history/"2026-12-16"
    models,proof,results=[],{},[]
    pt=pitch(matrix(20))
    for prefix in ("130720","130755"):
        folder,=(root/"Calibration").glob(f"high-snr_20261216_{prefix}*")
        ctx,meta,files=burst(folder)
        iris=ctx["optics"]["aperture_mm"]
        if meta["recorded_camera_profile"]["processing"]["scene"]!=80:
            raise ValueError(f"{folder} is outside Linear mode")
        split=len(files)//2
        baseline=[local_prepare(read_image(f),pt) for f in files[:split]]
        scorer=model(baseline,iris,20)
        models.append((20,iris,scorer))
        proof[f"20x {iris:g} mm"]=dict(source=str(folder.relative_to(history)),train=[f.name for f in files[:split]],
                                       held=[f.name for f in files[split:]],cutoff=scorer.cutoff,
                                       covariance=scorer.covariance.tolist(),center=scorer.center.tolist())
        for file in files[split:]:
            prepared=local_prepare(read_image(file),pt)
            for name,regions in zip(METHODS,cases(prepared,iris,20,scorer),strict=True):
                area=float(prepared[2].sum()*(pt*STEP)**2/1e6)
                results.append(dict(dataset="operator-cleared oxide",field=file.name,aperture_mm=iris,method=name,
                                    proposals=len(regions),valid_area_mm2=area,observed_false_per_mm2=len(regions)/area,
                                    scope="temporal holdout, same calibration site"))
    mono=root/"Layers and aperture/layers/verified-mono-20261216-124602"
    truth=np.load(root/"Reviews/reviews/offline-20261216-131122/independent-mask.npy",allow_pickle=False)
    ref=None
    color_rows,ranking=[],[]
    for name,ctx,meta,files in conditions(mono):
        iris=ctx["optics"]["aperture_mm"]
        _,_,scorer=next(m for m in models if m[:2]==(20,iris))
        forecast=(contrast(plateau(Specimen("wse2",90),instrument(20),iris,wave,flat_proxy(wave,weights)))[0],
                  contrast(plateau(upgraded,instrument(20,True),iris,wave,weights))[0],
                  aperture_predict(training,iris,20)[0])
        for f in files:
            image=read_image(f)
            if ref is None:
                ref=image
            shift,_=translate(ref,image)
            transform=np.column_stack((np.eye(2),shift))
            moved=cv2.warpAffine(truth,transform,truth.shape[::-1],flags=cv2.INTER_NEAREST,borderValue=255)
            target=cv2.resize((moved==1).astype(np.float32),(truth.shape[1]//STEP,truth.shape[0]//STEP),interpolation=cv2.INTER_AREA)>.5
            oxide=np.median(image[moved==0],axis=0)
            mono_pixels=image[moved==1]
            measured=100*(np.median(mono_pixels,axis=0)/oxide-1)
            sigma=100*np.std(mono_pixels,axis=0,ddof=1)/oxide
            for mode,pred in zip(("nominal physical","constrained physical","empirical / hybrid"),forecast,strict=True):
                for c,ch in enumerate("RGB"):
                    color_rows.append(dict(field=name,frame=f.name,iris_mm=iris,channel=ch,model=mode,
                                           measured_pp=float(measured[c]),predicted_pp=float(pred[c]),
                                           residual_pp=float(pred[c]-measured[c]),spatial_sigma_pp=float(sigma[c])))
            prepared=local_prepare(image,pt)
            batch=cases(prepared,iris,20,scorer)
            for method,regions in zip(METHODS,batch,strict=True):
                results.append(dict(dataset="verified 1L",field=name+"/"+f.name,aperture_mm=iris,method=method,
                                    proposals=len(regions),scope="known interior, separate field, historically inspected",
                                    **score_truth(regions,target)))
            for ordering,key in (("original color strength",lambda r:r.strength),
                                 ("whitened forecast direction",lambda r:scorer.score(r.color)),
                                 ("interior support score",lambda r:region_evidence(r,scorer,pt*STEP))):
                ordered=sorted(batch[0],key=key,reverse=True)
                ranked=next((k for k,r in enumerate(ordered,1) if score_truth([r],target)["known_interior_detected"]),None)
                ranking.append(dict(field=name,frame=f.name,iris_mm=iris,ordering=ordering,candidates=len(ordered),
                                    target_rank=ranked,top_1=ranked==1,top_3=ranked is not None and ranked<=3))
    dec4=history/"2026-12-04/Studies/Linear and darkfield qualification"
    grid,=dec4.glob("linear50-flatfield-*/independent/manifest.json")
    doc=read(grid)
    if doc["imaging_profile"]["processing"]["scene"]!=80:
        raise ValueError("The independent 50x dither must be Linear")
    sites=doc["sites"]
    def dither_image(site):
        frames=site.get("frames",site.get("images",[]))
        if frames:
            file=frames[0]
            return read_image(grid.parent/(file["path"] if isinstance(file,dict) else file))
        return read_image(grid.parent/site["image"])
    inputs50=[local_prepare(dither_image(s),pitch(matrix(50))) for s in sites[:5]]
    scorer50=model(inputs50,2.,50)
    proof["50x 2 mm transfer"]=dict(source=str(grid.relative_to(history)),first_sites=5,cutoff=scorer50.cutoff,
         covariance=scorer50.covariance.tolist(),scope="Transferred from independent scene-80 dither, camera settings differ")
    mats={str(o):matrix(o) for o in (20,50)}
    fields=datasets(history,mats)
    fields["Dec04 second 20x Linear raster"]=raster(dec4/"final-raster-20x/tiff") | dict(matrix=matrix(20))
    manual = list(csv.DictReader(Path("results/offline-mosaic-replay/review-points.csv").open(encoding="utf-8")))
    inspected=[]
    for name,pack in fields.items():
        if pack["scene"]!=80:
            results.append(dict(dataset=name,scope="Excluded from quantitative test: historical scene 16",method="unqualified"))
            continue
        objective=50 if "50x" in name else 20
        iris=2. if objective==50 else 2.4
        scorer=scorer50 if objective==50 else models[0][2]
        p=pitch(pack["matrix"])
        origins,links,_=calibrated_links(pack["images"],pack["stage"],pack["planned"],pack["matrix"])
        all_regions=[[],[],[]]
        for tile,image in zip(pack["ids"],pack["images"],strict=True):
            prepared=local_prepare(image,p)
            proposals=cases(prepared,iris,objective,scorer)
            for method,local,regions in zip(METHODS,all_regions,proposals,strict=True):
                local.append(regions)
                for review in (r for r in manual if r["dataset"]==name and r["tile"]==tile):
                    tx,ty=[(float(review[k])-(STEP-1)/2)/STEP for k in ("native_x","native_y")]
                    matches=set()
                    for r in regions:
                        x,y,right,bottom=r.bbox
                        limit=float(review["radius_px"])/STEP
                        if x-limit<=tx<=right+limit and y-limit<=ty<=bottom+limit:
                            yy,xx=np.where(r.mask)
                            if np.min(np.hypot(xx+x-tx,yy+y-ty))<=limit:
                                matches.add(id(r))
                    record=review | dict(method=method,detected=bool(matches))
                    if matches and method==METHODS[0]:
                        for label,key in (("strength_rank",lambda r:r.strength),
                                          ("interior_score_rank",lambda r:region_evidence(r,scorer,p*STEP))):
                            record[label]=next(i for i,r in enumerate(sorted(regions,key=key,reverse=True),1)
                                               if id(r) in matches)
                    inspected.append(record)
        for method,local in zip(METHODS,all_regions,strict=True):
            fused=fuse(local,origins,links,p*STEP,Settings())
            results.append(dict(dataset=name,method=method,proposals=len(fused),tile_sightings=sum(map(len,local)),
                                tiles=len(pack["ids"]),scope="queue load under profile transfer; incomplete truth"))
    write_rows(out/"detector-benchmark.csv",results)
    write_rows(out/"detector-point-review.csv",inspected)
    write_rows(out/"verified-field-color.csv",color_rows)
    write_rows(out/"detector-ranking.csv",ranking)
    write_json(out/"detector-calibration.json",proof)


def read(path):
    import json
    return json.loads(path.read_bytes())
