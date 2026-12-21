"""Audit native narrowband image quality and the effect of December 16 darks."""
import argparse
from pathlib import Path

import numpy as np
from matplotlib.patches import Rectangle

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.flatfield import apply_gain, valid_gain
from flakefinder.imaging.images import read_image
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.optical_research import read


def load_group(folder, journal, gain=None):
    group = read(journal)
    boxes = group["rois"]
    is_dark = group["name"].startswith("dark-")
    patches, full_dark, clip = [], [], []
    corrected = []
    example = None
    for row in group["frames"]:
        image = read_image(folder/row["file"])
        patches.append([image[y:y+h,x:x+w].reshape(-1,3) for x,y,w,h in boxes])
        if gain is not None:
            corrected.append([apply_gain(image[y:y+h,x:x+w],gain,origin=(x,y)).mean((0,1), dtype=np.float64)
                              for x,y,w,h in boxes])
        clip.append((image==255).mean((0,1)))
        if is_dark:
            full_dark.append((int(np.count_nonzero(image)), int(image.max())))
        elif example is None:
            example = image
    pixels = np.asarray(patches)
    means = pixels.mean(2)
    if not np.allclose(means, [row["mean_dn"] for row in group["frames"]],atol=1e-8,rtol=0):
        raise ValueError(f"Native pixels disagree with saved ROI measurements: {journal}")
    noise = None
    if len(pixels) > 1:
        differences = np.diff(pixels.astype(np.float32),axis=0)
        noise = np.sqrt(differences.var(2,ddof=1).mean(0)/2)
    times = [r["metadata"]["received_monotonic_s"] for r in group["frames"]]
    return dict(name=group["name"],t=group["exposure_us"]/1000,frames=len(pixels),means=means,
                corrected_means=np.asarray(corrected) if corrected else None,
                noise=noise,roi_clip=(pixels==255).mean(2).max(0),frame_clip=np.max(clip,axis=0),
                first_s=times[0],last_s=times[-1],dark=full_dark,example=example,boxes=boxes)


def fitted(t, values):
    slopes = t@values/(t@t)
    return slopes, 100*(slopes[:2]/slopes[2:].mean()-1)


def audit_band(folder, physical_nm, gain=None):
    groups = [load_group(folder,p,gain) for p in sorted(folder.glob("*/capture.json"))]
    dark = {g["t"]:g for g in groups if g["dark"]}
    lights = sorted((g for g in groups if g["name"].startswith("light-") and not g["name"].endswith("-return")),
                    key=lambda g:g["t"])
    repeat = next(g for g in groups if g["name"].endswith("-return"))
    t = np.array([g["t"] for g in lights])
    channel = int(lights[-1]["means"][:,2:].mean((0,1)).argmax())
    illuminated = np.array([g["means"][:,:,channel].mean(0) for g in lights])
    dark_values = np.array([dark[g["t"]]["means"][:,:,channel].mean(0) for g in lights])
    values = illuminated-dark_values
    slopes, contrast = fitted(t,values)
    _, no_dark = fitted(t,illuminated)
    ret = repeat["means"][:,:,channel].mean(0)-dark_values[-1]
    end = values[-1]
    end_contrast = 100*(end[:2]/end[2:].mean()-1)
    ret_contrast = 100*(ret[:2]/ret[2:].mean()-1)
    residual = np.max(abs(values-t[:,None]*slopes),axis=0)
    affine = np.linalg.lstsq(np.c_[t,np.ones(len(t))],values,rcond=None)[0]
    affine_contrast = 100*(affine[0,:2]/affine[0,2:].mean()-1)
    oxide_mismatch = 100*abs(np.diff(slopes[2:])[0])/slopes[2:].mean()
    return_drift = 100*np.max(abs(ret-end)/end)
    clip = max(float(g["roi_clip"][:,channel].max()) for g in [*lights,repeat])
    gate = {
        "shortest ROI below 4 DN": values[0].min()<4,
        "longest ROI below 20 DN": end.min()<20,
        "ROI clipping above 0.1%":clip>.001,
        "dark ROI above 5 DN":dark_values.max()>5,
        "slope residual above tolerance":bool((residual>np.maximum(1,.02*end)).any()),
        "oxide mismatch above 3%":oxide_mismatch>3,
        "return drift above 2%":return_drift>2,
    }
    frames = []
    for g in [*lights,repeat]:
        signal = g["means"][:,2:,channel].mean()
        noise = np.sqrt(np.mean(g["noise"][2:,channel]**2))
        frames.append(dict(physical_nm=physical_nm,channel="RGB"[channel],group=g["name"],exposure_ms=g["t"],
                           frames=g["frames"],oxide_mean_dn=signal,oxide_pixel_noise_dn=noise,
                           oxide_pixel_snr=signal/noise,roi_clip_max=g["roi_clip"][:,channel].max(),
                           full_frame_clip=g["frame_clip"][channel]))
    dark_nonzero=sum(n for g in dark.values() for n,_ in g["dark"])
    dark_roi_max=max(g["means"].max() for g in dark.values())
    individual_oxide=100*(slopes[:2,None]/slopes[None,2:]-1)
    result=dict(physical_nm=physical_nm,recorded_label=folder.name.split("-")[0],channel="RGB"[channel],
                start_ms=t[0],end_ms=t[-1],start_oxide_dn=frames[0]["oxide_mean_dn"],end_oxide_dn=frames[-2]["oxide_mean_dn"],
                start_snr=frames[0]["oxide_pixel_snr"],end_snr=frames[-2]["oxide_pixel_snr"],
                end_full_clip_pct=100*frames[-2]["full_frame_clip"],max_roi_clip_pct=100*clip,
                dark_frames=sum(g["frames"] for g in dark.values()),dark_nonzero_channel_samples=dark_nonzero,
                dark_max_dn=max(max(v for _,v in g["dark"]) for g in dark.values()),
                dark_roi_max_mean_dn=dark_roi_max,
                dark_integration_s=sum(g["frames"]*g["t"] for g in dark.values())/1000,
                recorded_dark_span_s=max(g["last_s"] for g in dark.values())-min(g["first_s"] for g in dark.values()),
                dark_vs_raw_max_pp=float(max(abs(contrast-no_dark))),
                oxide_mismatch_pct=oxide_mismatch,fit_residual_dn=residual.max(),
                return_drift_pct=return_drift,A_pct=contrast[0],B_pct=contrast[1],
                oxide_return_change_pct=100*(ret[2:].mean()/end[2:].mean()-1),
                A_return_change_pp=ret_contrast[0]-end_contrast[0],B_return_change_pp=ret_contrast[1]-end_contrast[1],
                A_single_oxide_range_pct=sorted(individual_oxide[0].tolist()),
                B_single_oxide_range_pct=sorted(individual_oxide[1].tolist()),
                A_free_intercept_delta_pp=affine_contrast[0]-contrast[0],
                B_free_intercept_delta_pp=affine_contrast[1]-contrast[1],
                quality_reasons=[name for name,failed in gate.items() if failed])
    if gain is not None:
        corrected = np.array([(g["corrected_means"][:,:,channel].mean(0)
                               - dark[g["t"]]["corrected_means"][:,:,channel].mean(0)) for g in lights])
        corrected_slopes, corrected_contrast = fitted(t,corrected)
        ratio = lambda rates: 100*(rates[-2]-rates[-1])/rates[-2:].mean()
        result.update(native_left_minus_right_pct=ratio(slopes),
                      exploratory_corrected_left_minus_right_pct=ratio(corrected_slopes),
                      exploratory_corrected_A_pct=corrected_contrast[0],
                      exploratory_corrected_B_pct=corrected_contrast[1])
    return result,frames,lights[-1]["example"],lights[-1]["boxes"]


def timing_from_journal(run, out):
    rows = []
    for band in run.iterdir():
        groups = [read(path) for path in band.glob("*/capture.json")]
        if not groups:
            continue
        times = [[f["metadata"]["received_monotonic_s"] for f in g["frames"]] for g in groups]
        first, last = min(t[0] for t in times), max(t[-1] for t in times)
        integration = {"light":0., "dark":0.}
        for g in groups:
            integration[g["name"].split("-")[0]] += len(g["frames"])*g["exposure_us"]/1e6
        inside_groups = sum(t[-1]-t[0] for t in times)
        rows.append(dict(folder=band.name,first_received_s=first,last_received_s=last,
                         light_integration_s=integration["light"],dark_integration_s=integration["dark"],
                         band_span_s=last-first,within_groups_s=inside_groups,between_groups_s=last-first-inside_groups))
    rows.sort(key=lambda row:row["first_received_s"])
    for i,row in enumerate(rows):
        row["from_previous_band_s"] = row["first_received_s"]-rows[i-1]["last_received_s"] if i else None
    write_rows(out/"narrowband-timing.csv",rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--sensitivity-gain",type=Path,help="Probe a historical map without qualifying it for use")
    parser.add_argument("--timing-only",action="store_true",help="Summarize retained frame timestamps without decoding images")
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    timing_from_journal(args.run,args.output)
    if args.timing_only:
        return
    note=next(args.run.glob("*important.txt")).read_text(encoding="utf-8-sig").lower()
    if not all(token in note for token in ("540nm","560nm")):
        raise ValueError("Check the physical filter correction note")
    gain = np.load(args.sensitivity_gain,allow_pickle=False) if args.sensitivity_gain else None
    if gain is not None and not valid_gain(gain,(2880,2048)):
        raise ValueError("Use a positive gain on the full native sensor")
    fig,axes=pyplot().subplots(2,3,figsize=(11,6),layout="constrained")
    rows,frames=[],[]
    for ax,nm in zip(axes.flat,(460,500,560,580,620)):
        folder=next(args.run.glob(f"{540 if nm==560 else nm}nm-*"))
        row,groups,image,boxes=audit_band(folder,nm,gain)
        print(nm, row["channel"],round(row["end_snr"],1),row["quality_reasons"],flush=True)
        rows.append(row)
        frames.extend(groups)
        x,y,w,h=boxes[0]
        u,v,a,b=boxes[1]
        left,top = min(x,u)-100,min(y,v)-100
        right,bottom = max(x+w,u+a)+100,max(y+h,v+b)+100
        ax.imshow(image[top:bottom,left:right,"RGB".index(row["channel"])],cmap="gray",vmin=0,vmax=160)
        for label,(px,py,width,height) in zip("AB",boxes[:2],strict=True):
            ax.add_patch(Rectangle((px-left,py-top),width,height,fill=False,color="cyan",linewidth=.9))
            ax.text(px-left,py-top-5,label,color="cyan",fontsize=9)
        ax.set_title(f"{nm} nm | {row['channel']} | {row['end_ms']/1000:g} s")
        ax.set_axis_off()
    ax=axes.flat[-1]
    for row in rows:
        series=[r for r in frames if r["physical_nm"]==row["physical_nm"] and not r["group"].endswith("-return")]
        ax.plot([r["exposure_ms"]/1000 for r in series],[r["oxide_pixel_snr"] for r in series],"o-",label=f"{row['physical_nm']} nm")
    ax.set(xlabel="Exposure (s)",ylabel="Oxide per-pixel SNR")
    ax.legend(fontsize=8)
    fig.savefig(args.output/"narrowband-image-quality.png",dpi=150)
    pyplot().close(fig)
    write_rows(args.output/"narrowband-audit.csv",rows)
    write_rows(args.output/"narrowband-exposures.csv",frames)
    if gain is not None:
        fig,ax=pyplot().subplots(figsize=(7,4),layout="constrained")
        wavelengths = [r["physical_nm"] for r in rows]
        for key,label in (("native_left_minus_right_pct","Native"),
                          ("exploratory_corrected_left_minus_right_pct","Historical 50x flat field")):
            ax.plot(wavelengths,[r[key] for r in rows],"o-",label=label)
        ax.axhline(0,color="gray",linewidth=.7)
        ax.set(xlabel="Physical filter center (nm)",ylabel="Left minus right oxide signal (% of mean)")
        ax.legend()
        fig.savefig(args.output/"narrowband-flatfield-sensitivity.png",dpi=150)
        pyplot().close(fig)


if __name__=="__main__":
    main()
