"""Held-out WB transforms and time-normalized spectral separability."""
import argparse
import csv
from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import isotonic_regression

from flakefinder.imaging.images import read_image, write_json
from flakefinder.analysis.report import pyplot
from flakefinder.workflows.flatfield_profiles import image_metadata
from flakefinder.analysis.flake_candidates import csv_write

CHANNEL = "RGB"


def read_csv(path):
    with path.open(newline="",encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def align(source, target):
    """Estimate translation on high-pass green, validate and preserve source sampling for tests."""
    w,h=720,512
    window=cv2.createHanningWindow((w,h),cv2.CV_32F)
    def highpass(image):
        g=cv2.resize(image[...,1],(w,h),interpolation=cv2.INTER_AREA).astype(np.float32)
        return cv2.GaussianBlur(g,(0,0),1.)-cv2.GaussianBlur(g,(0,0),6.)
    offset,response=cv2.phaseCorrelate(highpass(source),highpass(target),window)
    dx,dy=np.asarray(offset)*4
    if response<.3 or np.hypot(dx,dy)>12:
        raise ValueError(f"Unverified WB alignment: {response}, {[dx,dy]}")
    return cv2.warpAffine(source,np.float32([[1,0,dx],[0,1,dy]]),target.shape[1::-1],
                         borderMode=cv2.BORDER_REPLICATE),[float(dx),float(dy)],float(response)


def predictors(x,y):
    diag=np.sum(x*y,axis=0)/np.sum(x*x,axis=0)
    affine=np.array([np.polyfit(x[:,ch],y[:,ch],1) for ch in range(3)])
    matrix=np.linalg.lstsq(np.column_stack((x,np.ones(len(x)))),y,rcond=None)[0]
    knots=[]
    for ch in range(3):
        levels=np.rint(x[:,ch]).astype(int)
        indices=np.unique(levels)
        counts=np.bincount(levels)
        means=np.bincount(levels,weights=y[:,ch])[indices]/counts[indices]
        knots.append((indices,isotonic_regression(means,weights=counts[indices]).x))
    return [
        ("diagonal_gain",lambda z:z*diag,diag.tolist()),
        ("diagonal_affine",lambda z:z*affine[:,0]+affine[:,1],affine.tolist()),
        ("rgb_affine",lambda z:z@matrix[:3]+matrix[3],matrix.tolist()),
        ("monotone_channels",lambda z:np.stack([np.interp(z[...,i],a,b) for i,(a,b) in enumerate(knots)],axis=-1),
         [[a.tolist(),b.tolist()] for a,b in knots])
    ]


def wb(archive, output):
    original=[]
    for label in ("unfiltered-50x","unfiltered-50x-balanced"):
        paths=sorted((archive/label).glob("rgb_*.png"))
        original.append(np.mean([read_image(p).astype(np.float32) for p in paths],axis=0))
    x,offset,registration=align(*original)
    y=original[1]
    yy,xx=np.indices(x.shape[:2])
    # Alternate large blocks; the entire layer measurement field is excluded
    # from training, including separate bare-oxide references.
    flake=(xx>=650)&(xx<1600)&(yy>1010)&(yy<1600)
    blocks=((xx//320+yy//320)%2)==0
    sample=(xx%4==0)&(yy%4==0)
    valid=(np.minimum(x,y).min(axis=2)>=4)&(np.maximum(x,y).max(axis=2)<249)
    train=sample&valid&blocks&~flake
    held=sample&valid&~blocks&~flake
    models=predictors(x[train].astype(float),y[train].astype(float))
    points={"A_1L":(892,1376),"B_2L":(964,1445),"C_1L":(1151,1201),
            "bare_left":(786,1240),"bare_right":(1348,1440)}
    metrics, region_rows=[],[]
    def patches(image):
        return {name:image[py-20:py+20,px-20:px+20] for name,(px,py) in points.items()}
    for name,predict,coefficients in models:
        err=abs(predict(x[held])-y[held])
        metrics.append(dict(model=name,held_out_median_abs_dn=np.median(err,axis=0).tolist(),
                            held_out_p95_abs_dn=np.percentile(err,95,axis=0).tolist(),parameters=coefficients))
        predicted={k:predict(v) for k,v in patches(x).items()}
        measured=patches(y)
        ba,bb=(np.mean([p[k].mean(axis=(0,1)) for k in ("bare_left","bare_right")],axis=0)
               for p in (predicted,measured))
        for site in ("A_1L","B_2L","C_1L"):
            pa=100*(predicted[site].mean(axis=(0,1))/ba-1)
            pb=100*(measured[site].mean(axis=(0,1))/bb-1)
            py,px=points[site][::-1]
            for i,ch in enumerate(CHANNEL):
                region_rows.append(dict(model=name,site=site,channel=ch,predicted_contrast_pct=pa[i],
                    observed_contrast_pct=pb[i],error_pp=pa[i]-pb[i],
                    source_pixels_outside_fit_floor_fraction=float(1-valid[py-20:py+20,px-20:px+20].mean())))
    csv_write(output/"wb-heldout-terrace-contrast.csv",region_rows)
    write_json(output/"wb-transform.json",dict(shift_xy_px=offset,registration_response=registration,
        training_pixels=int(train.sum()),heldout_pixels=int(held.sum()),
        invalid_fraction=float(1-valid.mean()),floor_dn=4,ceiling_dn=249,models=metrics))
    plt=pyplot()
    fig,axes=plt.subplots(1,2,figsize=(10,4),layout="constrained")
    labels=["Gain","Gain+offset","RGB affine","Monotone"]
    for i,ch in enumerate(CHANNEL):
        axes[0].plot(labels,[r["held_out_median_abs_dn"][i] for r in metrics],"o-",label=ch)
        axes[1].plot(labels,[np.mean([abs(r["error_pp"]) for r in region_rows if r["channel"]==ch and r["model"]==m["model"]])
                            for m in metrics],"o-",label=ch)
    axes[0].set_ylabel("Held-out median |error| (DN)")
    axes[1].set_ylabel("Held-out terrace contrast MAE (pp)")
    for ax in axes:ax.legend();ax.grid(alpha=.2)
    fig.savefig(output/"wb-model-comparison.png",dpi=145);plt.close(fig)


def spectral(analysis, output):
    source=analysis/"contrast-by-objective/filter-matched-terrace-contrast.csv"
    data=read_csv(source)
    previous=None
    metadata={}
    groups=defaultdict(list)
    for row in data:
        if row["source"]!=previous:
            im=read_image(row["source"])
            metadata[row["source"]]=image_metadata(Path(row["source"]))
            previous=row["source"]
        half=20 if row["objective"]=="50" else 40
        x,y=(round(float(row[k])) for k in ("x_native","y_native"))
        channel=CHANNEL.index(row["channel"])
        region=im[y-half:y+half,x-half:x+half,channel].astype(np.float32)
        key=tuple(row[k] for k in ("objective","label","nominal_wavelength_nm","exposure_ms","gain","channel","region"))
        groups[key].append((row,region))
    roi_rows, paired = [],{}
    for key,frames in groups.items():
        mag,label,nm,exposure,gain,channel,site=key
        contrast=[float(r["contrast_pct"]) for r,_ in frames if r["contrast_pct"]]
        dn=float(np.mean([p.mean() for _,p in frames]))
        temporal=float(np.std([p for _,p in frames],axis=0,ddof=1).mean()) if len(frames)>1 else None
        stats=dict(objective_x=mag,label=label,wavelength_nm=nm,exposure_ms=exposure,gain=gain,channel=channel,region=site,
                   frames=len(frames),mean_dn=dn,spatial_sd_dn=float(np.mean([p.std(ddof=1) for _,p in frames])),
                   temporal_pixel_sd_dn=temporal,contrast_pct=float(np.mean(contrast)) if contrast else None,
                   contrast_across_frames_sd_pp=float(np.std(contrast,ddof=1)) if len(contrast)>1 else None)
        roi_rows.append(stats)
        paired.setdefault(key[:-1],{})[site]=(stats,frames)
    tables=[]
    for key,regions in paired.items():
        if not {"A","B","C"}<=regions.keys():
            continue
        mono=(regions["A"][0],regions["C"][0]); bi=regions["B"][0]
        if any(x["contrast_pct"] is None for x in (*mono,bi)):
            continue
        a,b,c=(np.array([float(r["contrast_pct"]) for r,_ in regions[k][1]]) for k in ("A","B","C"))
        signal=b-.5*(a+c)
        spatial_noise=np.sqrt(np.mean([x["spatial_sd_dn"]**2 for x in (*mono,bi)]))
        # Layer gap versus actual pixel-scale heterogeneity. Exposure-normalized
        # proxy assumes independent exposure noise and omits camera overhead.
        pp=float(signal.mean()); sigma=float(signal.std(ddof=1)) if len(signal)>1 else None
        local_substrate=np.mean([float(r["substrate_dn"]) for k in ("A","B","C") for r,_ in regions[k][1]])
        gap_dn=pp*local_substrate/100
        cnr=abs(gap_dn)/max(spatial_noise,.001)
        times=sorted(metadata[r["source"]].get("received_monotonic_s") for r,_ in regions["B"][1]
                     if metadata[r["source"]].get("received_monotonic_s") is not None)
        gap_s=float(np.median(np.diff(times))) if len(times)>1 and np.all(np.diff(times)>0) else None
        tables.append(dict(objective_x=key[0],label=key[1],wavelength_nm=key[2],exposure_ms=key[3],gain=key[4],channel=key[5],
                           frames=len(signal),gap_pp=pp,repeat_gap_sd_pp=sigma,gap_dn=float(gap_dn),spatial_cnr=float(cnr),
                           median_frame_receipt_gap_s=gap_s,
                           spatial_cnr_per_sqrt_receipt_gap_s=float(cnr/np.sqrt(gap_s)) if gap_s else None,
                           spatial_cnr_per_sqrt_exposure_s=float(cnr/np.sqrt(float(key[3])/1000))))
    csv_write(output/"filter-roi-noise.csv",roi_rows)
    csv_write(output/"filter-layer-separability.csv",tables)
    plt=pyplot()
    fig,axes=plt.subplots(2,1,figsize=(10,7),layout="constrained")
    for ch,color in zip(CHANNEL,("#c74549","#199475","#386bb9")):
        values=[x for x in tables if x["channel"]==ch and x["objective_x"]=="50" and
                float(x["exposure_ms"])==(2000 if x["wavelength_nm"]=="480" else 950)]
        for ax,key in zip(axes,("gap_pp","spatial_cnr_per_sqrt_exposure_s")):
            ax.plot([int(r["wavelength_nm"]) for r in values],[r[key] for r in values],"o",label=ch,color=color)
    axes[0].set_ylabel("Bilayer − monolayer contrast (pp)")
    axes[1].set_ylabel("Spatial CNR / √ exposure (s⁻½)")
    for ax in axes:
        ax.set_xlabel("Nominal filter wavelength (nm)");ax.legend();ax.grid(alpha=.2)
    fig.savefig(output/"spectral-separability.png",dpi=150);plt.close(fig)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("archive","analysis","output"):p.add_argument(key,type=Path)
    args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    cv2.setNumThreads(3)
    wb(args.archive,args.output)
    spectral(args.analysis,args.output)
