"""Measure RGB focus, terrace contrast and edge width on already captured flake stacks."""
import argparse
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from flakefinder.imaging.focus import estimate_focus
from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.analysis.report import pyplot
from flakefinder.analysis.flake_candidates import csv_write


def stack_groups(path, archive=None, *, crops=False):
    data=read_recipe(path)
    if "rows" in data:
        if len(data["rows"])!=1 or archive is None:
            raise ValueError("Supply the archive and a single-site physical probe manifest")
        for row in data["rows"][0]["samples"]:
            yield "forward",row["pose"]["z_um"],[archive/Path(p).with_suffix(".png") for p in row["images"]]
        return
    groups=defaultdict(list)
    for row in data["frames"]:
        full=None if crops else (row.get("full_frame_path") or row.get("full_path") or row.get("full_image"))
        image=path.parent/(full or row["path"])
        if not image.is_file():
            image=image.with_suffix(".png")
        groups[(row["direction"],row["target_um"])].append((row["z_um"],image,bool(full)))
    use_full=any(full for rows in groups.values() for _,_,full in rows)
    for (direction,_),rows in groups.items():
        images=[image for _,image,full in rows if full==use_full]
        if not images:
            raise ValueError(f"{direction} stack has a sampled height without a full-frame image")
        yield direction,float(np.median([z for z,_,_ in rows])),images


def edge_profile(image, boundary):
    p,q=np.asarray(boundary,float).reshape(2,2)
    u=q-p
    if np.linalg.norm(u)<12:
        raise ValueError("Use a straight boundary segment at least 12 pixels long")
    u/=np.linalg.norm(u)
    n=np.array([-u[1],u[0]])
    distances=np.arange(-16.,16.1,.5)
    points=p+np.linspace(.12,.88,40)[:,None,None]*(q-p)+distances[None,:,None]*n
    if (points<0).any() or (points>np.asarray(image.shape[1::-1])-1).any():
        raise ValueError("Boundary profile extends outside the input image")
    sampled=cv2.remap(image,points[...,0].astype(np.float32),points[...,1].astype(np.float32),cv2.INTER_LINEAR)
    values=np.median(sampled,axis=0)
    widths=[]
    for channel in range(3):
        data=values[:,channel]
        left,right=np.median(data[:12]),np.median(data[-12:])
        if abs(right-left)<3:
            widths.append(None);continue
        fraction=(data-left)/(right-left)
        if np.min(fraction)<-.30 or np.max(fraction)>1.30:
            widths.append(None);continue
        crossings=[]
        for level in (.20,.80):
            indices=np.flatnonzero((fraction[:-1]<level)&(fraction[1:]>=level))
            if len(indices)!=1:
                break
            k=indices[0]
            crossings.append(float(distances[k]+.5*(level-fraction[k])/(fraction[k+1]-fraction[k])))
        widths.append(crossings[1]-crossings[0] if len(crossings)==2 and crossings[1]>crossings[0] else None)
    return widths, distances, sampled.mean(axis=0)


def summarize(path, archive, rectangles, boundary, out, *, isolated=False, crops=False):
    out.mkdir(parents=True,exist_ok=False)
    rows, profiles = [], []
    contrast_key = "candidate_pct" if isolated else "A_1L_pct"
    cnr_key = "signed_candidate_to_substrate_spatial_cnr" if isolated else "signed_layer_spatial_cnr"
    for direction,z,images in stack_groups(path,archive,crops=crops):
        frames=[read_image(p).astype(np.float32) for p in images]
        image=np.mean(frames,axis=0)
        patches=[]
        for x,y,w,h in rectangles:
            patch=image[y:y+h,x:x+w]
            if patch.shape!=(h,w,3):
                raise ValueError("ROI is outside the saved frame")
            patches.append(patch)
        width, offsets, profile = edge_profile(image,boundary)
        for channel,ch in enumerate("RGB"):
            flake_patches = [p[...,channel] for p in patches[:-1]]
            bare = patches[-1][...,channel]
            bg=bare.mean()
            signal=[100*(p.mean()/bg-1) if bg>=10 else None for p in flake_patches]
            if isolated:
                gap=flake_patches[0].mean()-bg
                sd=np.sqrt((flake_patches[0].var()+bare.var())/2)
                contrast={contrast_key:signal[0]}
            else:
                a,b,c=flake_patches
                gap=b.mean()-(a.mean()+c.mean())/2
                sd=np.sqrt(np.mean([p.var() for p in flake_patches]))
                contrast={contrast_key:signal[0], "B_2L_pct":signal[1], "C_1L_pct":signal[2]}
            noise=[]
            if len(frames)==2:
                difference=frames[1][...,channel]-frames[0][...,channel]
                noise=[float(difference[y:y+h,x:x+w].std()/np.sqrt(2)) for x,y,w,h in rectangles]
            scores=[]
            for sigma in (1.,2.):
                x0,y0=np.maximum(0,np.minimum(boundary[:2],boundary[2:])-24)
                x1,y1=np.minimum(image.shape[1::-1],np.maximum(boundary[:2],boundary[2:])+25)
                roi=image[y0:y1,x0:x1,channel]
                lap=cv2.Laplacian(cv2.GaussianBlur(roi,(0,0),sigma),cv2.CV_32F)
                scores.append(float(np.mean(lap**2)))
            rows.append(dict(direction=direction,z_um=z,channel=ch,**contrast,substrate_dn=float(bg),
              **{cnr_key:float(gap/max(sd,.001))},spatial_noise_dn=float(sd),
              flake_temporal_noise_dn=noise[0] if noise else None,
              substrate_temporal_noise_dn=noise[-1] if noise else None, paired_frames=len(frames),
              width_20_80_px=width[channel],log_sigma_1=scores[0],log_sigma_2=scores[1],
              source_paths="|".join(map(str,images))))
            profiles.extend(dict(direction=direction,z_um=z,channel=ch,distance_px=float(offset),mean_dn=float(dn))
                            for offset,dn in zip(offsets,profile[:,channel],strict=True))
    csv_write(out/"focus-metrics.csv",rows)
    csv_write(out/"edge-profiles.csv",profiles)
    fits=[]
    plt=pyplot()
    fig,axes=plt.subplots(2,2,figsize=(10,7),layout="constrained")
    metrics=("log_sigma_1","width_20_80_px",contrast_key,cnr_key)
    for direction in sorted({row["direction"] for row in rows}):
        for ch,color in zip("RGB",("#b83440","#2e8c60","#3666c4")):
            same=sorted([row for row in rows if row["direction"]==direction and row["channel"]==ch],key=lambda row:row["z_um"])
            for i,key in enumerate(metrics):
                ax=axes.flat[i]
                ax.plot([row["z_um"] for row in same],[row[key] for row in same],"o-",color=color,
                        label=f"{ch} {direction}",alpha=.9 if direction=="forward" else .45)
            for key in ("log_sigma_1","log_sigma_2"):
                fits.append(dict(channel=ch,direction=direction,metric=key,
                          **estimate_focus([row["z_um"] for row in same],[row[key] for row in same],require_five=True)))
    labels = ("Candidate contrast (%)","Signed candidate–oxide spatial CNR") if isolated else (
        "A monolayer contrast (%)","Signed mono–bilayer spatial CNR")
    for ax,y in zip(axes.flat,("LoG energy (DN²), σ = 1 px","20–80% edge width (px)",*labels)):
        ax.set(xlabel="Measured Z (µm)",ylabel=y);ax.grid(alpha=.22)
    axes[0,0].legend(fontsize=8);fig.savefig(out/"focus-comparison.png",dpi=145);plt.close(fig)
    key = "candidate_substrate_xywh" if isolated else "terrace_A_B_C_substrate_xywh"
    write_json(out/"analysis.json",dict({key:rectangles},boundary_endpoints=boundary,
                                      roi_crops=crops,stack=str(path),fits=fits))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stack",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--archive",type=Path)
    p.add_argument("--roi",type=int,nargs=4,action="append",required=True)
    p.add_argument("--boundary",type=int,nargs=4,required=True)
    p.add_argument("--isolated",action="store_true",help="Measure candidate and bare oxide boxes")
    p.add_argument("--roi-repeats",action="store_true",help="Analyze paired saved crops using crop-relative coordinates")
    a=p.parse_args()
    if len(a.roi)!=(2 if a.isolated else 4):
        p.error("Give candidate and oxide boxes in isolated mode, or A, B, C and oxide boxes")
    summarize(a.stack,a.archive,a.roi,a.boundary,a.output,isolated=a.isolated,crops=a.roi_repeats)
