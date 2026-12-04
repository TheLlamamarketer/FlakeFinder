"""Band-integrated flake contrast for the matched Flake Chip A terrace patches."""
import csv
import json
from pathlib import Path
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from compare_objective_contrast import PATCHES, TRAIN, CHECK, point, box, settings, read_image

COLORS = ("#bd373b", "#138148", "#285db3")
REGION_COLORS = ("#365fa5", "#c16320", "#4d9d97")


def shifts(reference, frames):
    crop = np.s_[695:1550,620:1680]
    h,w = reference[crop].shape[:2]
    window = cv2.createHanningWindow((w,h),cv2.CV_32F)
    for frame in frames:
        color = int(np.argmax(frame[crop].mean(axis=(0,1))))
        def channel(rgb):
            data = rgb[crop][...,color].astype(np.float32)
            return cv2.GaussianBlur(data,(0,0),1.)-cv2.GaussianBlur(data,(0,0),10.)
        shift, score = cv2.phaseCorrelate(channel(reference),channel(frame),window)
        if score < .1 or np.linalg.norm(shift)>12:
            raise ValueError(f"Unverified alignment of filter frame: {score}, {shift}")
        yield shift, score


def sample(frame, matrix):
    half = int(round(8*np.linalg.norm(matrix[:,0])))
    xy = np.array([point(matrix,p) for p in TRAIN])
    bare = np.array([np.median(box(frame,p,half),axis=(0,1)) for p in xy])
    center = xy.mean(axis=0)
    design = np.column_stack((np.ones(len(xy)),(xy-center)/500))
    fit, *_ = np.linalg.lstsq(design,bare,rcond=None)
    for region,(p,layer) in (PATCHES | {
        f"S{i+1}":(p,"bare substrate check") for i,p in enumerate(CHECK)
    }).items():
        xy = point(matrix,p)
        area = box(frame,xy,half)
        signal = area.mean(axis=(0,1))
        background = np.r_[1.,(xy-center)/500] @ fit
        for index,color in enumerate("RGB"):
            dn = float(background[index])
            contrast = float(100*(signal[index]/dn-1)) if dn>=10 else None
            yield dict(region=region,layer=layer,channel=color,x_native=xy[0],y_native=xy[1],
                       substrate_dn=dn, signal_dn=signal[index], contrast_pct=contrast,
                       saturation_fraction=float((area[...,index]==255).mean()))


def plot(groups, destination):
    fig,ax = plt.subplots(3,1,figsize=(10,9),layout="constrained",sharex=True)
    plotted = sorted(groups)
    for region,color in zip(PATCHES,REGION_COLORS):
        contrast, lower, upper = [],[],[]
        for nm in plotted:
            data = groups[nm]
            dominant = max("RGB",key=lambda ch: np.mean([r["substrate_dn"] for r in data if r["channel"]==ch]))
            values = [r["contrast_pct"] for r in data if r["region"]==region and r["channel"]==dominant]
            contrast.append(np.mean(values))
            lower.append(min(values))
            upper.append(max(values))
            if region=="B":
                ax[0].annotate(dominant,(nm,contrast[-1]),xytext=(0,8),textcoords="offset points",
                               ha="center",color=COLORS["RGB".index(dominant)],fontsize=9)
        ax[0].plot(plotted,contrast,"o-",color=color,label=f'{region} · {PATCHES[region][1]}')
        ax[0].vlines(plotted,lower,upper,color=color,lw=2)
    for ch,color in zip("RGB",COLORS):
        difference, shares = [], []
        for nm in plotted:
            rows=groups[nm]
            values={name:[r["contrast_pct"] for r in rows if r["region"]==name and r["channel"]==ch]
                    for name in PATCHES}
            if all(all(v is not None for v in group) for group in values.values()):
                difference.append(np.mean(values["B"])-.5*(np.mean(values["A"])+np.mean(values["C"])))
            else:
                difference.append(np.nan)
            base={letter:max(0,np.mean([r["substrate_dn"] for r in rows if r["channel"]==letter])) for letter in "RGB"}
            shares.append(100*base[ch]/sum(base.values()))
        ax[1].plot(plotted,difference,"o-",color=color,label=ch)
        ax[2].plot(plotted,shares,"o-",color=color,label=ch)
    ax[0].set_ylabel("Flake vs substrate (%)")
    ax[0].set_title("Flake contrast in each filter's strongest recorded channel",fontsize=11)
    ax[1].set_ylabel("B − mean(A, C) (pp)")
    ax[1].set_title("Bilayer–monolayer separation within each RGB channel",fontsize=11)
    ax[2].set_ylabel("Share of substrate RGB DN (%)")
    ax[2].set_title("Recorded substrate RGB channel mix",fontsize=11)
    ax[2].set(xlabel="Nominal filter wavelength (nm)",xticks=plotted,ylim=(-4,104))
    for axis in ax:
        axis.axhline(0,color="0.6",lw=.8)
        axis.grid(alpha=.22)
        axis.legend(frameon=False,ncol=3,fontsize=9)
    fig.suptitle("50× Flake Chip A · stationary filter series\n"
                 "Three frames per band · 950 ms except 480 nm at 2 s · gain varies")
    fig.savefig(destination,dpi=175)
    plt.close(fig)


def main(day):
    raw=day/"flake-session-20261202"
    output = Path(__file__).resolve().parent/"contrast-by-objective"
    alignment = json.loads((output/"sources-and-registration.json").read_text())
    matrix=np.asarray(next(x["canonical_to_image"] for x in alignment if x["dataset"]=="50x-balanced-burst"))
    ref=read_image(raw/"unfiltered-50x-balanced/rgb_1.png")
    acquisitions=json.loads((raw/"filter-summary.json").read_text())["runs"]
    rows,groups=[],{}
    for acquisition in acquisitions:
        name, nm = acquisition["label"],acquisition.get("nm")
        if nm is None:
            continue
        folder=raw/name
        paths=sorted(folder.glob("rgb_*.png"))+sorted(folder.glob("fixed-*.png"))
        frames=[read_image(path) for path in paths]
        for path, frame, (shift, score) in zip(paths,frames,shifts(ref,frames),strict=True):
            actual=settings(path)
            placement=matrix.copy()
            placement[:,2]+=shift
            for row in sample(frame,placement):
                entry=dict(objective=50,label=name,nominal_wavelength_nm=nm,source=str(path),frame=path.name,
                           exposure_ms=actual["exposure_ms"],gain=actual["gain"],
                           wb="/".join(map(str,actual["wb"])),scene=actual["scene"],
                           shift_x_px=shift[0],shift_y_px=shift[1],alignment_response=score,**row)
                rows.append(entry)
                if path.name.startswith("rgb_") and actual["exposure_ms"]==(2000 if nm==480 else 950):
                    groups.setdefault(nm,[]).append(entry)
    # The archive has a single additional filter band at 100x. Keep it separate
    # from the 50x spectrum, with its own image registration and substrate fit.
    name = "440-nm-100x-retry"
    matrix = np.asarray(next(x["canonical_to_image"] for x in alignment if x["dataset"]=="100x-wb100-burst"))
    ref = read_image(raw/"unfiltered-100x/rgb_1.png")
    paths = sorted((raw/name).glob("rgb_*.png"))
    frames = [read_image(path) for path in paths]
    for path, frame, (shift, score) in zip(paths,frames,shifts(ref,frames),strict=True):
        actual = settings(path)
        placement = matrix.copy()
        placement[:,2] += shift
        for row in sample(frame,placement):
            rows.append(dict(objective=100,label=name,nominal_wavelength_nm=440,source=str(path),frame=path.name,
                             exposure_ms=actual["exposure_ms"],gain=actual["gain"],
                             wb="/".join(map(str,actual["wb"])),scene=actual["scene"],
                             shift_x_px=shift[0],shift_y_px=shift[1],alignment_response=score,**row))
    with (output/"filter-matched-terrace-contrast.csv").open("w",newline="",encoding="utf-8") as file:
        writer=csv.DictWriter(file,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    plot(groups,output/"filter-matched-terrace-contrast.png")
    for nm in sorted(groups):
        data=groups[nm]
        bg=[np.mean([r["substrate_dn"] for r in data if r["channel"]==ch]) for ch in "RGB"]
        channels={}
        for i,ch in enumerate("RGB"):
            if bg[i]<10:
                continue
            c={region:[r["contrast_pct"] for r in data if r["channel"]==ch and r["region"]==region]
               for region in PATCHES}
            if any(None in values for values in c.values()):
                continue
            v=[np.mean(c[r]) for r in PATCHES]
            checks=[abs(np.mean([r["contrast_pct"] for r in data if r["channel"]==ch and r["region"]==f"S{i}"]))
                    for i in range(1,len(CHECK)+1)]
            channels[ch]=[np.round(v,2).tolist(),round(v[1]-.5*(v[0]+v[2]),2),round(max(checks),2)]
        print(nm, np.round(bg,1), channels)
    print("minimum alignment", min(row["alignment_response"] for row in rows))


if __name__=="__main__":
    cv2.setNumThreads(3)
    main(Path(sys.argv[1]))

