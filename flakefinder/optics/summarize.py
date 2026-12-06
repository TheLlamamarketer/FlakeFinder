"""Export validation plots and comparable split summaries from the offline replay."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path

import numpy as np

from flakefinder.optics.prepare import write_rows
from flakefinder.optics.validate import load_sweeps


COLORS = {"A_independent":"#bc6221","B_shared":"#296d9b","D":"#228157"}
MODEL_NAMES = {"A_independent":"Independent pupil","B_shared":"Shared pupil","D":"Interpolation"}
SPLITS = {"excluded_z":"Omitted heights","excluded_orientation":"Omitted orientation","excluded_sweep":"Omitted sweeps"}


def read_csv(path):
    with path.open(newline="",encoding="utf-8") as file:
        return list(csv.DictReader(file))


def matched_profile_errors(rows):
    matched = defaultdict(dict)
    for row in rows:
        key = tuple(row[k] for k in ("split","sweep","edge","z_um"))
        matched[key]["D" if row["model"].startswith("D_") else row["model"]] = 100*float(row["rms_relative"])
    result = []
    for split,label in SPLITS.items():
        common = [v for k,v in matched.items() if k[0]==split and set(COLORS)<=v.keys()]
        for model in COLORS:
            values = np.asarray([v[model] for v in common])
            if values.size:
                result.append(dict(split=split,description=label,model=model,profile_count=len(values),
                                   median_rms_pct=float(np.median(values)),p90_rms_pct=float(np.percentile(values,90))))
    return result


def inverse_summary(rows):
    groups = defaultdict(list)
    for row in rows:
        if row["in_support"]=="True":
            groups[(row["objective"],"filtered" if row["wavelength_nm"] else "white",row["gain_offset"])].append(row)
    output = []
    for (objective,illumination,affine),group in sorted(groups.items(),key=lambda item:(int(item[0][0]),*item[0][1:])):
        estimated = [r for r in group if r["estimated_um"]]
        valid = [r for r in estimated if r["accepted"]=="True"]
        err = np.array([float(r["error_um"]) for r in estimated])
        selected = np.array([float(r["error_um"]) for r in valid])
        by_sweep = defaultdict(list)
        for r in valid:
            by_sweep[r["test"],r["channel"]].append(float(r["error_um"]))
        demeaned = np.concatenate([np.asarray(e)-np.median(e) for e in by_sweep.values()]) if by_sweep else np.array([])
        output.append(dict(objective=int(objective),illumination=illumination,gain_offset=affine,eligible=len(group),
                           estimated=len(estimated),accepted=len(valid),attempt_mae_um=float(np.mean(abs(err))) if estimated else None,
                           accepted_mae_um=float(np.mean(abs(selected))) if valid else None,
                           accepted_nonboundary_max_um=float(np.max(abs(selected))) if valid else None,
                           offset_removed_mae_um=float(np.mean(abs(demeaned))) if valid else None))
    return output


def noise_and_shifts(sweeps):
    rows = []
    for sweep in sweeps:
        for i,name in enumerate(sweep.data["edge_names"]):
            for ch,c in enumerate("RGB"):
                p = sweep.data["shift_px"][:,i]
                noise = sweep.data["repeat_profile_noise_dn"][i,ch]
                rows.append(dict(sweep=sweep.record["sweep"],band_nm=sweep.band,objective=sweep.record["objective"],
                                 edge=name,channel=c,repeated_profile_noise_dn=float(noise) if np.isfinite(noise) else None,
                                 reference_shift_median_px=float(np.nanmedian(p)) if np.isfinite(p).any() else None,
                                 reference_shift_p90_abs_px=float(np.nanpercentile(abs(p),90)) if np.isfinite(p).any() else None,
                                 alignment_success=float(np.mean(np.isfinite(p))),
                                 median_clipping_fraction=float(np.median(sweep.data["clipping_fraction"][:,i,ch]))))
    return rows


def plot_validation(validation, out, plt, rows, logs, metrics):
    fit = json.loads((validation/"fit.json").read_text())
    view = {r["band_nm"]:r for r in fit["bands"]}
    with np.load(validation/"profile-validation.npz",allow_pickle=False) as packed:
        fig,axes = plt.subplots(2,3,figsize=(11,6),layout="constrained")
        for col,band in enumerate((560,600,620)):
            run = view[band]["train"]
            rows_band = [r for r in rows if int(r["band_nm"])==band and r["split"]=="excluded_z"]
            log_band = [r for r in logs if int(r["band_nm"])==band and r["sweep"]==run
                        and r["split"]=="excluded_z"]
            heights = sorted({float(r["z_um"]) for r in log_band})
            z_example = heights[len(heights)//2]
            panel = axes[0,col]
            curve = axes[1,col]
            for model in COLORS:
                tag = "D_interpolation" if model=="D" else model
                example = next(r for r in rows_band if r["model"]==tag and float(r["z_um"])==z_example)
                key = example["series"]
                i = np.argmin(abs(packed[key+"_z"]-z_example))
                x = packed[key+"_x"]
                measured = np.nanmedian(packed[key+"_measured"][i],axis=0)
                predicted = np.nanmedian(packed[key+"_prediction"][i],axis=0)
                if model=="A_independent":
                    panel.plot(x,measured,c="black",label="Measured",lw=1.6)
                panel.plot(x,predicted,c=COLORS[model],label=MODEL_NAMES[model],lw=1.1)
                y = [np.median([float(r["log_predicted"]) for r in log_band
                                if float(r["z_um"])==z and r["model"]==tag]) for z in heights]
                y_measured = [np.median([float(r["log_measured"]) for r in log_band
                                         if float(r["z_um"])==z and r["model"]==tag]) for z in heights]
                scale = max(y_measured)
                if model=="A_independent":
                    curve.plot(np.array(heights)-np.median(heights),np.array(y_measured)/scale,c="black",marker="o")
                curve.plot(np.array(heights)-np.median(heights),np.array(y)/scale,c=COLORS[model],marker=".")
            panel.set(title=f"{band} nm",xlabel="Edge-normal distance (camera px)",ylabel="Intensity / substrate")
            curve.set(xlabel="Z from test bracket midpoint (µm)",ylabel="1D LoG energy / measured max")
        handles,labels = axes[0,0].get_legend_handles_labels()
        fig.legend(handles,labels,ncol=4,loc="outside upper center",frameon=False)
        fig.savefig(out/"profiles-and-log.png",dpi=165)
        plt.close(fig)
    fig,ax = plt.subplots(figsize=(8,4),layout="constrained")
    for i,model in enumerate(COLORS):
        groups = [r for r in metrics if r["model"]==model]
        ax.bar(np.arange(len(groups))+.25*(i-1),[r["median_rms_pct"] for r in groups],
               color=COLORS[model],width=.23,label=MODEL_NAMES[model])
    groups = [r for r in metrics if r["model"]=="A_independent"]
    ax.set_xticks(np.arange(len(groups)),[f"{r['description']}\nn={r['profile_count']}" for r in groups])
    ax.set(ylabel="Median profile RMS (% of substrate)")
    ax.legend(frameon=False)
    fig.savefig(out/"matched-validation.png",dpi=165)
    plt.close(fig)


def plot_inverse(rows, out, plt):
    fig,axes = plt.subplots(1,2,figsize=(9,3.8),layout="constrained")
    sets = [(r,"White light") for r in (10,20,50)] + [(50,"Filtered")]
    for ax,affine in zip(axes,("False","True"),strict=True):
        for i,(mag,light) in enumerate(sets):
            sample = [r for r in rows if int(r["objective"])==mag and bool(r["wavelength_nm"])==(light=="Filtered")
                      and r["estimated_um"] and r["in_support"]=="True" and r["gain_offset"]==affine]
            for j,accepted in enumerate(("False","True")):
                selected = [float(r["error_um"]) for r in sample if r["accepted"]==accepted]
                ax.scatter(np.linspace(i-.18+.21*j,i-.03+.21*j,len(selected)),selected,
                           color=(".65","#296d9b")[j],s=7,alpha=.55,label=("Rejected","Accepted")[j] if i==0 else None)
        ax.axhline(0,color="black",lw=.8)
        ax.set_xticks(range(len(sets)),[f"{m}×\n{s}" for m,s in sets])
        ax.set(title="Gain and offset fitted" if affine=="True" else "Fixed intensity calibration",
               ylabel="Predicted − measured stage Z (µm)")
    axes[0].legend(frameon=False)
    fig.savefig(out/"single-frame-defocus.png",dpi=165)
    plt.close(fig)


def main(argv=None):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("prepared",type=Path)
    p.add_argument("validation",type=Path)
    p.add_argument("output",type=Path)
    args = p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    profiles = read_csv(args.validation/"profile-validation.csv")
    log = read_csv(args.validation/"log-validation.csv")
    inverse = read_csv(args.validation/"single-frame-defocus.csv")
    errors = matched_profile_errors(profiles)
    write_rows(args.output/"matched-profile-errors.csv",errors)
    write_rows(args.output/"defocus-by-objective.csv",inverse_summary(inverse))
    write_rows(args.output/"noise-and-apparent-edge-shifts.csv",noise_and_shifts(load_sweeps(args.prepared)))
    plot_validation(args.validation,args.output,plt,profiles,log,errors)
    plot_inverse(inverse,args.output,plt)


if __name__ == "__main__":
    main()
