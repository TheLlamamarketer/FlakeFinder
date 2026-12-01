"""Replay the 23 November 50x stack and saved sweeps from original pixels."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.patches import Rectangle

from Nikon_test.calibration.focus import estimate_focus, tenengrad
from Nikon_test.calibration.focus_experiment import log_energy
from Nikon_test.calibration.images import read_image
from Nikon_test.reports.autofocus_benchmark import (
    METRICS, apply_roi, describe_curve, grayscale, load_json, log_map,
    rois, score_image, write_table,
)
from Nikon_test.reports.replay_noise_and_color import edge_shift


BOXES = {"cross": (1252, 826, 384, 384), "mark": (1655, 825, 500, 384),
         "background": (944, 840, 256, 256)}
BANDS = ("gray", "R", "G", "B")
RGB = ("R", "G", "B")
LOGS = ("LoG sigma 1", "LoG sigma 1.5", "LoG sigma 2", "LoG sigma 3")
ALL = (*METRICS, "LoG sigma 1.5", "LoG sigma 3")
CHANNEL_METRICS = (*LOGS, "Tenengrad", "Brenner X", "Brenner Y", "Laplacian variance")
FULL = (*LOGS, "Tenengrad", "Normalized variance", "Laplacian variance")
CURVE_COLORS = {"gray": "#343c49", "R": "#bd3639", "G": "#258157", "B": "#3475b7",
                "R-G": "#a25d22", "channel_equal": "#6d57a2"}


def read_events(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()]


def image_bands(pixels):
    rgb = pixels.astype(np.float32)
    return dict(zip(BANDS, (grayscale(rgb), *cv2.split(rgb)), strict=True))


def scores(gray, mask, methods):
    # The previous benchmark trims 8 px. Trim 4 more for a common 12 px margin.
    interior = np.s_[4:-4, 4:-4]
    plain = [m for m in methods if m in METRICS]
    output, _ = score_image(gray[interior], mask[interior] if mask is not None else None, plain)
    keep = np.s_[12:-12, 12:-12]
    for name, sigma in (("LoG sigma 1.5", 1.5), ("LoG sigma 3", 3)):
        if name in methods:
            energy = log_map(gray, sigma)[keep]
            output[name] = float(energy[mask[keep] if mask is not None else ...].mean())
    return output


def masks(reference):
    h, w = reference.shape[:2]
    band = {name: mask for name, _, mask in rois(reference, (0, 0, w, h))}
    chroma = reference[:, :, :1].astype(float) - reference[:, :, 1:]
    material = (chroma.min(axis=2) > 45).astype(np.uint8)
    kernel = lambda radius: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
    core = cv2.erode(material, kernel(12)).astype(bool)
    bg = (cv2.dilate(material, kernel(32)).astype(bool)
          & ~cv2.dilate(material, kernel(12)).astype(bool))
    return band, core, bg


def photometry(pixels, core, bg, z, region, capture):
    fg_mean = pixels[core].mean(axis=0)
    bg_mean = pixels[bg].mean(axis=0)
    a = np.r_[float(fg_mean@[.299, .587, .114]), fg_mean]
    b = np.r_[float(bg_mean@[.299, .587, .114]), bg_mean]
    return [dict(z_um=z, region=region, capture=capture, band=band, material_dn=material,
                 background_dn=background, delta_dn=material-background,
                 contrast_pct=100*(material-background)/background)
            for band, material, background in zip(BANDS, a, b, strict=True)]


def edge_shape(coords, profile):
    outside, inside = profile[:5].mean(), profile[-5:].mean()
    contrast = inside-outside
    if abs(contrast) < 2:
        return dict(edge_dn=contrast, width_10_90_px=None, edge_50_px=None)
    normalized = (profile-outside)/contrast
    # Use the last rising crossing to follow the material step through the halo.
    crossings = []
    for level in (.1, .5, .9):
        indices = np.flatnonzero((normalized[:-1]<level) & (normalized[1:]>=level))
        if not len(indices):
            crossings.append(None)
            continue
        k = indices[-1]
        crossings.append(float(np.interp(level, normalized[k:k+2], coords[k:k+2])))
    width = crossings[2]-crossings[0] if None not in crossings and crossings[2]>=crossings[0] else None
    return dict(edge_dn=contrast, width_10_90_px=width, edge_50_px=crossings[1])


def store_curves(curves, rows, *, region, roi, band, z, values):
    for name, value in values.items():
        curves[region, roi, band, name].append(value)
        rows.append(dict(z_um=z, region=region, roi=roi, band=band, metric=name, score=value))


def fit_row(z, y):
    stat, peaks, status, _ = describe_curve(z, y)
    fit = estimate_focus(z, y)
    return dict(**stat, **{name+"_um": value for name, value in peaks.items()},
                **{name+"_status": reason for name, reason in status.items()},
                mapper_um=fit["z_um"], mapper_accepted=fit["accepted"],
                mapper_flags=";".join(fit["flags"]), mapper_sigma_um=fit["sigma_um"])


def dense_replay(stack):
    manifest = load_json(stack/"stack.json")
    reference_path = stack/"reference.tiff"
    if not reference_path.is_file():
        reference_path = reference_path.with_suffix(".png")
    reference = read_image(reference_path)
    reference_crops = {name: apply_roi(reference, rect) for name, rect in BOXES.items()}
    masks_by_region = {name: masks(reference_crops[name]) for name in ("cross", "mark")}
    z = np.array([frame["z_um"] for frame in manifest["frames"]])
    if len(z) != len(set(z)) or not np.all(np.diff(z)>0):
        raise ValueError("Expected one ascending sweep with distinct measured Z")
    curves = defaultdict(list)
    measurements, colour, edges, positions, lateral, profiles = [], [], [], [], [], []
    tight = (z>=620) & (z<=628)
    cross_series, examples = {}, {}
    for frame in manifest["frames"]:
        height = frame["z_um"]
        image = read_image(stack/frame["path"])
        metadata = frame["metadata"]
        if image.shape != reference.shape or height != frame["target_um"]:
            raise ValueError(f"Inconsistent frame at Z {height}")
        positions.append(dict(z_um=height, target_um=frame["target_um"], time_s=frame["time_s"],
                              path=frame["path"], **{k: metadata[k] for k in (
                                  "width", "height", "frame_number", "sdk_end_time64",
                                  "exposure_us", "gain", "shutter_delay_us")}))
        for region, rect in BOXES.items():
            pixels = apply_roi(image, rect)
            if region == "background":
                store_curves(curves, measurements, region=region, roi="crop", band="gray",
                             z=height, values=scores(grayscale(pixels), None, ALL))
                continue
            area_masks, core, bg = masks_by_region[region]
            colour += photometry(pixels, core, bg, height, region, "sweep")
            for band, channel in image_bands(pixels).items():
                store_curves(curves, measurements, region=region, roi="crop", band=band,
                             z=height, values=scores(channel, None, ALL if band=="gray" else CHANNEL_METRICS))
                if band == "gray":
                    for area in ("edge_band", "horizontal_edge", "vertical_edge"):
                        store_curves(curves, measurements, region=region, roi=area, band=band,
                                     z=height, values=scores(channel, area_masks[area], ALL))
            chroma = pixels[:, :, 0].astype(np.float32)-pixels[:, :, 1]
            store_curves(curves, measurements, region=region, roi="crop", band="R-G",
                         z=height, values=scores(chroma, None, CHANNEL_METRICS))
            if 620 <= height <= 628:
                for colour_band, info in edge_shift(pixels).items():
                    lateral.append(dict(z_um=height, region=region, band=colour_band,
                                        dx_px=info["xy_px"][0], dy_px=info["xy_px"][1],
                                        response=info["response"]))
        store_curves(curves, measurements, region="sensor", roi="full", band="gray",
                     z=height, values=scores(grayscale(image), None, FULL))
        if 620 <= height <= 628:
            cross_series[height] = grayscale(apply_roi(image, BOXES["cross"]))
        if height in (600, 615, 620, 622, 623.5, 624, 624.5, 625.75, 628, 632, 650, 700):
            examples[height] = image[790:1240, 1200:2175].copy()
        if 615 <= height <= 635:
            for band, channel in image_bands(image[900:1030, 1300:1470]).items():
                for axis, (coords, profile) in arm_profiles_local(channel).items():
                    edges.append(dict(z_um=height, band=band, axis=axis, **edge_shape(coords, profile)))
                    profiles.extend(dict(z_um=height, band=band, axis=axis, pixel=int(x), dn=float(y))
                                    for x,y in zip(coords,profile,strict=True))
        if height == 624:
            a, b = apply_roi(image, BOXES["cross"]), reference_crops["cross"]
            reference_delta = np.mean(abs(a.astype(float)-b), axis=(0, 1))
    for region, (_, core, bg) in masks_by_region.items():
        colour += photometry(reference_crops[region], core, bg, 624., region, "reference")
    for region in ("cross", "mark"):
        for metric in CHANNEL_METRICS:
            series = np.array([curves[region,"crop",band,metric] for band in RGB])
            equal = (series / series[:, tight].max(axis=1)[:, None]).mean(axis=0)
            curves[region,"crop","channel_equal",metric] = equal
            measurements.extend(dict(z_um=height, region=region, roi="crop",
                                     band="channel_equal", metric=metric, score=value)
                                for height, value in zip(z, equal, strict=True))
    return (z, curves, measurements, colour, edges, positions, lateral, profiles,
            cross_series, examples, reference, masks_by_region, reference_delta)


def arm_profiles_local(image):
    # Straight edges run through these strips away from the center and endcaps.
    x, y = np.arange(1396,1435), np.arange(994,1021)
    return {"vertical arm": (x, image[933-900:980-900, x-1300].mean(axis=0)),
            "horizontal arm": (y, image[y-900, 1340-1300:1394-1300].mean(axis=1))}


def evaluate(z, curves):
    for (region, roi, band, metric), series in curves.items():
        y = np.asarray(series)
        for window, keep in (("full", np.ones(len(z),bool)), ("620-628", (z>=620)&(z<=628)),
                             ("623.25-624.75", (z>=623.25)&(z<=624.75))):
            yield dict(region=region, roi=roi, band=band, metric=metric, window=window,
                       n_positions=int(keep.sum()), **fit_row(z[keep], y[keep]))


def resampling(z, curves):
    keep = (z>=620)&(z<=628)
    fine_z = z[keep]
    for (region, roi, band, metric), series in curves.items():
        if region not in ("cross","mark") or roi != "crop":
            continue
        y = np.asarray(series)[keep]
        dense = estimate_focus(fine_z, y)
        for step in (1,2,3,4,5,6,8,10):
            for phase in range(step):
                zs, ys = fine_z[phase::step], y[phase::step]
                fits = fit_row(zs, ys)
                fitted = fits["mapper_um"] if fits["mapper_accepted"] else None
                yield dict(region=region, band=band, metric=metric, step_um=step/4,
                           offset_um=phase/4, n_positions=len(zs), dense_um=dense["z_um"],
                           delta_um=fitted-dense["z_um"] if fitted is not None and dense["accepted"] else None,
                           **fits)


def broad_resampling(z, curves):
    for (region, roi, band, metric), series in curves.items():
        if region not in ("cross", "mark") or roi != "crop":
            continue
        y = np.asarray(series)
        for grid, step, keep in (
            ("all measured", None, np.ones(len(z), bool)),
            ("integer", 1., z % 1 == 0),
            ("even", 2., z % 2 == 0),
            ("odd", 2., z % 2 == 1),
        ):
            yield dict(region=region, band=band, metric=metric, grid=grid, step_um=step,
                       n_positions=int(keep.sum()), **fit_row(z[keep], y[keep]))


def window_replay(z, curves):
    for region in ("cross","mark"):
        for band in ("gray", *RGB):
            for metric in (*LOGS, "Tenengrad"):
                y = np.asarray(curves[region,"crop",band,metric])
                for half in (.75, 1, 1.5, 2, 3, 4):
                    for seed in np.arange(621, 627.01, .25):
                        keep = abs(z-seed)<=half
                        if keep.sum()<3:
                            continue
                        f=estimate_focus(z[keep],y[keep])
                        yield dict(region=region,band=band,metric=metric,seed_um=seed,half_range_um=half,
                                   positions=int(keep.sum()),accepted=f["accepted"],sample_um=f["sampled_z_um"],
                                   fit_um=f["z_um"], flags=";".join(f["flags"]))


def noise_replay(frames):
    z=np.array(list(frames))
    keep=(z>=622.5)&(z<=626.5)
    z=z[keep]
    original = np.array([frames[height] for height in z])
    methods=("LoG sigma 1","LoG sigma 1.5","LoG sigma 2","LoG sigma 3","Tenengrad")
    clean=[scores(frame,None,methods) for frame in original]
    baseline={m:estimate_focus(z,[r[m] for r in clean]) for m in methods}
    for condition, gain, noise in (("clean",1.,0.),("2 DN",1.,2.),("5 DN",1.,5.),("10 DN",1.,10.),
                                   ("30% contrast + 2 DN",.3,2.)):
        for seed in range(12 if noise else 1):
            rng=np.random.default_rng(seed)
            # Preserve the image median while reducing contrast.
            mid=np.median(original, axis=(1,2), keepdims=True)
            altered=np.clip(mid+gain*(original-mid)+rng.normal(0,noise,original.shape),0,255).astype(np.float32)
            sampled=[scores(frame,None,methods) for frame in altered]
            for m in methods:
                f=estimate_focus(z,[s[m] for s in sampled])
                ref=baseline[m]
                yield dict(condition=condition, seed=seed, metric=m, accepted=f["accepted"], z_um=f["z_um"],
                           flags=";".join(f["flags"]), clean_um=ref["z_um"],
                           delta_um=f["z_um"]-ref["z_um"] if f["accepted"] and ref["accepted"] else None)


def repeat_replay(lab, out):
    groups=defaultdict(list)
    measurements=[]
    drift=next(lab.glob("drift_test_*"))
    drift_run=load_json(drift/"drift.json")
    for sweep in drift_run["sweeps"]:
        for row in sweep["rows"]:
            crop=read_image(drift/row["image"])
            if abs(log_energy(crop,2)-row["score"])>1e-7:
                raise ValueError("Saved drift crop does not reproduce recorded score")
            groups["drift",f'pair_{sweep["repeat"]}',sweep["direction"]].append((row,crop))
    wide=next(lab.glob("sample_plane_*"))
    sites={r["id"]:r for r in load_json(wide/"run.json")["sites"]}
    events={(r["site"],r["phase"],r["frame_number"]):r
            for r in read_events(wide/"events.jsonl") if r["kind"]=="score"}
    for row in read_events(wide/"sweep_images.jsonl"):
        event=events[row["site"],row["phase"],row["frame_number"]]
        point=sites[row["site"]]["center_offset_px"]
        x,y=(round(56+o)+d for o,d in zip(point,event["shift_px"],strict=True))
        crop=read_image(wide/row["path"])[y:y+400,x:x+400]
        if abs(log_energy(crop,2)-row["score"])>1e-7:
            raise ValueError("Saved wide sweep crop does not reproduce recorded score")
        groups["corners",row["site"],row["phase"]].append((row,crop))
    estimates=[]
    for (run,site,phase),frames in groups.items():
        curves=defaultdict(list)
        for row,crop in frames:
            for band,image in image_bands(crop).items():
                for metric,value in scores(image,None,(*LOGS,"Tenengrad","Modified Laplacian")).items():
                    curves[band,metric].append(value)
                    measurements.append(dict(run=run,site=site,phase=phase,z_um=row["z_um"],
                                             target_um=row["target_um"],frame_number=row["frame_number"],
                                             band=band,metric=metric,score=value))
        measured=[r["z_um"] for r,_ in frames]
        targets=[r["target_um"] for r,_ in frames]
        for (band,metric),values in curves.items():
            fit=estimate_focus(measured,values,sample_groups=targets)
            estimates.append(dict(run=run,site=site,phase=phase,band=band,metric=metric,
                                  n_frames=len(frames), n_positions=len(set(targets)),
                                  sample_um=fit["sampled_z_um"],fit_um=fit["z_um"],accepted=fit["accepted"],
                                  sigma_um=fit["sigma_um"],flags=";".join(fit["flags"])))
    write_table(out/"repeat_scores.csv",measurements)
    write_table(out/"repeat_estimates.csv",estimates)
    write_table(out/"corner_planes.csv",corner_planes(estimates, sites, drift_run["start_xy_mm"]))


def corner_planes(estimates, sites, interior_xy):
    by_method = defaultdict(list)
    for row in estimates:
        if row["run"] == "corners" and row["phase"] in ("forward", "reverse"):
            by_method[row["band"], row["metric"], row["phase"]].append(row)
    for (band, metric, phase), rows in by_method.items():
        accepted = [row for row in rows if row["accepted"]]
        result = dict(band=band, metric=metric, phase=phase, accepted=len(accepted))
        if len(accepted) == 4:
            xy = np.array([sites[row["site"]]["cross_xy_um"] for row in accepted])/1000
            z = np.array([row["fit_um"] for row in accepted])
            origin = xy.mean(axis=0)
            design = np.column_stack([xy-origin, np.ones(len(xy))])
            coeff = np.linalg.lstsq(design, z, rcond=None)[0]
            result.update(slope_x_um_per_mm=coeff[0], slope_y_um_per_mm=coeff[1],
                          rms_um=np.sqrt(np.mean((z-design@coeff)**2)),
                          interior_prediction_um=(interior_xy-origin)@coeff[:2]+coeff[2])
        yield result


def save_figure(fig, path):
    fig.savefig(path, dpi=145)
    plt.close(fig)


def plot_curves(out, z, curves):
    fig, ax = plt.subplots(2, 2, figsize=(13, 8), layout="constrained")
    for panel, area, limits in [(ax[0,0],"crop",(600,700)), (ax[0,1],"crop",(619,631)),
                                (ax[1,0],"edge_band",(619,631))]:
        keep=(z>=limits[0])&(z<=limits[1])
        for name in ALL:
            vals=np.asarray(curves["cross",area,"gray",name])
            panel.plot(z[keep],vals[keep]/vals.max(),label=name.replace("sigma ","σ"),lw=1.35)
        panel.axvline(624,color="0.4",ls=":")
        panel.set(xlim=limits,title=f"Cross {area.replace('_',' ')}",
                  ylabel="Score / peak across full sweep",xlabel="Nikon Z (µm)")
    ax[0,0].legend(fontsize=7,ncol=2)
    panel=ax[1,1]
    keep=(z>=619)&(z<=631)
    for region,area in (("cross","crop"),("mark","crop"),("sensor","full"),("background","crop")):
        vals=np.asarray(curves[region,area,"gray","LoG sigma 2"])
        panel.plot(z[keep],vals[keep]/vals.max(),label=region,lw=1.5)
    panel.axvline(624,color="0.4",ls=":")
    panel.set(xlim=(619,631),title="Grayscale LoG σ2 by region",ylabel="Score / peak across full sweep",
              xlabel="Nikon Z (µm)")
    panel.legend(fontsize=8)
    save_figure(fig,out/"grayscale.png")

    fig, axs=plt.subplots(2,3,figsize=(14,7),sharex=True,sharey=True,layout="constrained")
    for panels, region in zip(axs,("cross","mark"),strict=True):
        for panel, metric in zip(panels,("LoG sigma 1.5","LoG sigma 2","Tenengrad"),strict=True):
            for band in ("gray",*RGB,"R-G","channel_equal"):
                vals=np.asarray(curves[region,"crop",band,metric])
                anchor=(z>=620)&(z<=628)
                panel.plot(z[keep],vals[keep]/vals[anchor].max(),color=CURVE_COLORS[band],
                           label="even RGB weights" if band=="channel_equal" else band,lw=1.45,
                           ls="--" if band in ("R-G","channel_equal") else "-")
            panel.axvline(624,color="0.45",ls=":")
            panel.set(title=f"{region.title()} · {metric.replace('sigma ','σ')}",xlim=(620,628))
    axs[0,0].legend(fontsize=7,ncol=2)
    fig.supxlabel("Nikon Z (µm)")
    fig.supylabel("Score / each channel’s peak within 620–628 µm")
    save_figure(fig,out/"rgb_focus.png")


def plot_images(out, reference, examples, masks_by_region):
    fig, axes=plt.subplots(3,4,figsize=(14,5.7),layout="constrained")
    for panel,(height,pixels) in zip(axes.flat,examples.items(),strict=True):
        panel.imshow(pixels)
        panel.set_title(f"{height:g} µm",fontsize=10)
        panel.axis("off")
    fig.suptitle("Fixed sensor crop from 12 real frames · native RGB display levels",fontsize=14)
    save_figure(fig,out/"image_montage.png")

    fig, axes=plt.subplots(1,2,figsize=(12,4.8),layout="constrained")
    for panel,name in zip(axes,("cross","mark"),strict=True):
        x,y,w,h=BOXES[name]
        pixels=apply_roi(reference,BOXES[name])
        panel.imshow(pixels,extent=(x,x+w,y+h,y))
        area,core,bg=masks_by_region[name]
        for mask,c in ((core,"#ffcb53"),(bg,"#74e4eb"),(area["edge_band"],"#ea9cf0")):
            panel.contour(np.arange(x,x+w)+.5,np.arange(y,y+h)+.5,mask,levels=[.5],colors=c,linewidths=.65)
        if name=="cross":
            for rect in ((1396,933,39,47),(1340,994,54,27)):
                panel.add_patch(Rectangle(rect[:2],*rect[2:],facecolor="none",edgecolor="#fff",lw=1))
        panel.set(title=name.title(),xlabel="Sensor X (px)",ylabel="Sensor Y (px)")
    fig.suptitle("Fixed photometry and focus regions · core (gold), background (cyan), strong edges (purple)")
    save_figure(fig,out/"roi_masks.png")


def plot_colour(out, colour, edges, profiles):
    fig, ax=plt.subplots(2,2,figsize=(13,8),layout="constrained")
    for region, panel in (("cross",ax[0,0]),("mark",ax[0,1])):
        for band in BANDS:
            rows=[r for r in colour if r["region"]==region and r["band"]==band and r["capture"]=="sweep"]
            panel.plot([r["z_um"] for r in rows],[r["contrast_pct"] for r in rows],
                       label=band,color=CURVE_COLORS[band])
        panel.axvline(624,ls=":",color="0.45")
        panel.set(title=f"{region.title()} material-to-background contrast",
                  ylabel="100 × (material − background) / background (%)",xlabel="Nikon Z (µm)")
        panel.legend()
    for band in BANDS:
        for axis,style in (("vertical arm","-"),("horizontal arm","--")):
            rows=[r for r in edges if r["band"]==band and r["axis"]==axis and 621<=r["z_um"]<=627]
            ax[1,0].plot([r["z_um"] for r in rows],[r["width_10_90_px"] for r in rows],color=CURVE_COLORS[band],
                         ls=style,label=band if axis=="vertical arm" else None)
        for height,style in ((623.5,":"),(624,"-"),(625.75,"--")):
            rows=[r for r in profiles if r["band"]==band and r["z_um"]==height and r["axis"]=="vertical arm"]
            ax[1,1].plot([r["pixel"] for r in rows],[r["dn"] for r in rows],color=CURVE_COLORS[band],
                         ls=style,label=band if height==624 else None)
    ax[1,0].set(title="10–90% edge rise · vertical arm solid, horizontal dashed",
                ylabel="Edge width (px)",xlabel="Nikon Z (µm)")
    ax[1,1].set(title="Vertical edge profiles · 623.50 (dotted), 624 (solid), 625.75 µm (dashed)",
                ylabel="Mean pixel level (DN)",xlabel="Sensor X (px)")
    ax[1,0].legend(fontsize=8)
    ax[1,1].legend(fontsize=8)
    save_figure(fig,out/"colour_and_edges.png")


def plot_replay(out, grid, noise):
    fig, axes=plt.subplots(1,3,figsize=(15,4.4),layout="constrained")
    methods=(*LOGS,"Tenengrad")
    for method in methods:
        selected=[r for r in grid if r["region"]=="cross" and r["band"]=="gray" and r["metric"]==method]
        by_step=defaultdict(list)
        for row in selected:
            by_step[row["step_um"]].append(row)
        accepted=[]
        delta=[]
        for step, rows in by_step.items():
            accepted.append(sum(r["mapper_accepted"] for r in rows)/len(rows)*100)
            d=[abs(r["delta_um"]) for r in rows if r["delta_um"] is not None]
            delta.append(max(d) if d else np.nan)
        label=method.replace("sigma ","σ")
        line,=axes[0].plot(list(by_step),accepted,"o-",label=label)
        axes[1].plot(list(by_step),delta,"o-",color=line.get_color())
        conditions=defaultdict(list)
        for row in noise:
            if row["metric"]==method:
                conditions[row["condition"]].append(row["accepted"])
        axes[2].plot(range(len(conditions)),[100*np.mean(v) for v in conditions.values()],"o-",
                     color=line.get_color())
    axes[0].set(xlabel="Retained Z spacing (µm)",ylabel="Accepted grid phases (%)",
                title="Cross grayscale · mapper gate")
    axes[1].set(xlabel="Retained Z spacing (µm)",ylabel="Maximum accepted shift (µm)",
                title="Compared with each metric’s 0.25 µm fit")
    axes[2].set(ylabel="Accepted trials (%)",title="Synthetic noise on measured frames",
                xticks=range(5),xticklabels=("Clean","2 DN","5 DN","10 DN","30% + 2 DN"))
    for axis in (axes[0],axes[2]):
        axis.set_ylim(-3,103)
    axes[0].legend(fontsize=8)
    save_figure(fig,out/"sampling_and_noise.png")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args=parser.parse_args()
    lab=args.archive/"lab_results"
    stack=next(lab.glob("dense_z_*"))
    out=args.output
    out.mkdir(parents=True,exist_ok=False)
    plt.style.use("seaborn-v0_8-whitegrid")
    (z,curves,measurements,colour,edges,positions,lateral,profiles, images,
     examples,reference,masks_by_region,reference_delta)=dense_replay(stack)
    grid=list(resampling(z,curves))
    noise=list(noise_replay(images))
    for name,rows in (("frames",positions),("scores",measurements),("estimates",evaluate(z,curves)),
                      ("colour",colour),("edge_widths",edges),("edge_profiles",profiles),
                      ("channel_shift",lateral),("resampling",grid),
                      ("broad_sampling",broad_resampling(z,curves)),("windows",window_replay(z,curves)),
                      ("noise",noise)):
        write_table(out/(name+".csv"),rows)
    repeat_replay(lab,out)
    plot_curves(out,z,curves)
    plot_images(out,reference,examples,masks_by_region)
    plot_colour(out,colour,edges,profiles)
    plot_replay(out,grid,noise)
    print(f"{len(positions)} original frames, {len(curves)} score curves, {len(measurements)} score values")
    print("Cross-crop mean absolute reference-to-sweep RGB difference at 624 µm:", reference_delta)
    for region, (_, core, bg) in masks_by_region.items():
        print(region, np.count_nonzero(core), "core pixels;", np.count_nonzero(bg), "background pixels")


if __name__=="__main__":
    main()
