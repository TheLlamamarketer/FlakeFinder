"""Summarize existing stationary RGB bursts and matched light/dark ladders."""

import argparse
from pathlib import Path

import numpy as np

from flakefinder.analysis.flake_candidates import csv_write, detect
from flakefinder.imaging.display_contrast import crop_box
from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.workflows.color_test import crop


def measurements(path, boxes):
    settings = read_recipe(path)["settings"]
    for setting in settings:
        rows = [row for row in setting["frames"] if row.get("image")]
        if len(rows) < 2:
            raise ValueError(f"{path} requires at least two saved images per setting")
        first = rows[0]
        meta = first["metadata"]
        keys = ("exposure_us", "gain", "mode", "color", "width", "height", "roi_left", "roi_top")
        signature = tuple(meta[key] for key in keys), first["white_balance_rgb"], first["processing"]
        samples = [[] for _ in boxes]
        for row in rows:
            if (tuple(row["metadata"][key] for key in keys), row["white_balance_rgb"],
                    row["processing"]) != signature:
                raise ValueError(f"Camera profile changed in {path}")
            source = path.parent / row["image"]
            rgb = read_image(source if source.is_file() else source.with_suffix(".png"))
            for series, box in zip(samples, boxes, strict=True):
                series.append(crop_box(rgb,box).copy() if box is not None else rgb.copy())
        yield signature, [np.stack(series) for series in samples]


def summarize(light, dark, names, boxes, out):
    settings = list(measurements(light, boxes))
    dark_settings = list(measurements(dark, boxes)) if dark else []
    if dark and [sig for sig,_ in settings] != [sig for sig,_ in dark_settings]:
        raise ValueError("Light and dark setting order or delivered camera profiles differ")
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    for index,(signature, patches) in enumerate(settings):
        codes, wb, processing = signature
        dark_patches = dark_settings[index][1] if dark else [None]*len(patches)
        dark_mean = [p.mean(axis=(0,1,2)) if p is not None else np.zeros(3) for p in dark_patches]
        bare = patches[-1].mean(axis=(0,1,2)) - dark_mean[-1]
        for name, pixels, offset in zip(names, patches, dark_mean, strict=True):
            means = pixels.mean(axis=(1,2))
            summary = means.mean(axis=0) - offset
            for channel,label in enumerate("RGB"):
                signal = pixels[...,channel].astype(np.float32)
                base = bare[channel]
                common = dict(setting=index, exposure_ms=codes[0]/1000, gain=codes[1],
                              scene=processing["scene"], wb_red=wb[0], wb_green=wb[1], wb_blue=wb[2],
                              roi=name, channel=label, frames=len(pixels),
                              mean_dn=float(means[:,channel].mean()), dark_dn=float(offset[channel]) if dark else None,
                              corrected_mean_dn=float(summary[channel]), clipping_fraction=float((signal==255).mean()),
                              floor_fraction=float((signal==0).mean()),
                              contrast_pct=float(100*(summary[channel]/base-1)) if base>0 else None)
                for n in (1,2,4,8,16,32):
                    count = len(signal)//n
                    if not count:
                        continue
                    averaged = signal[:count*n].reshape(count,n,*signal.shape[1:]).mean(axis=1)
                    differences = averaged[1:count:2] - averaged[:count-count%2:2]
                    spatial = averaged.std(axis=(1,2))
                    rows.append(dict(common, frames_per_average=n,
                        mean_spatial_std_dn=float(spatial.mean()),
                        paired_temporal_noise_dn=float(np.median(differences.std(axis=(1,2)))/np.sqrt(2))
                        if len(differences) else None))
    csv_write(out/"roi-response.csv", rows)
    groups = {}
    for row in rows:
        if row["frames_per_average"] == 1:
            key = tuple(row[name] for name in ("scene","gain","wb_red","wb_green","wb_blue","roi","channel"))
            if row["clipping_fraction"] < .001 and row["floor_fraction"] < .01:
                groups.setdefault(key, {}).setdefault(row["exposure_ms"], []).append(row["corrected_mean_dn"])
    fits = {}
    for key, levels in groups.items():
        if len(levels) < 3:
            continue
        t = np.asarray(sorted(levels))
        y = np.asarray([np.mean(levels[k]) for k in t])
        slope, intercept = np.polyfit(t, y, 1)
        fits[key] = dict(scene=key[0],gain=key[1],wb_rgb=key[2:5],roi=key[5],channel=key[6],
                         exposures_ms=t.tolist(),slope_dn_per_ms=float(slope),intercept_dn=float(intercept),
                         rms_residual_dn=float(np.sqrt(np.mean((y-slope*t-intercept)**2))))
    for key,fit in fits.items():
        bare = fits.get((*key[:5],names[-1],key[-1]))
        if bare and bare["slope_dn_per_ms"]>0 and bare["exposures_ms"]==fit["exposures_ms"]:
            fit["slope_contrast_pct"] = 100*(fit["slope_dn_per_ms"]/bare["slope_dn_per_ms"]-1)
    write_json(out/"linear-fits.json", dict(light=str(light),dark=str(dark) if dark else None,
                                           rois=dict(zip(names,boxes,strict=True)),fits=list(fits.values())))


def compare_detector(light, reference, gain_path, box, out):
    """Replay the frozen detector on a first frame and a full-burst mean."""
    run = read_recipe(light)
    model = read_recipe(reference)
    if run["objective_operator_selected"] != model["objective"] or len(run["settings"]) != 1:
        raise ValueError("Use a single burst and an objective-matched frozen detector")
    if model["objective"] == 20 and gain_path is None:
        raise ValueError("The frozen 20x detector requires its compatible shared gain")
    group = run["settings"][0]["frames"]
    average = None
    for row in group:
        source = light.parent / row["image"]
        image = read_image(source if source.is_file() else source.with_suffix(".png"))
        if average is None:
            first = image
            average = image.astype(np.float32)
        else:
            average += image
    average /= len(group)
    gain = np.load(gain_path, allow_pickle=False) if gain_path else None
    matrix = np.asarray(model["matrix_um_per_px"])
    anchor = np.asarray(model["substrate_anchor_dn"])
    centers = np.asarray(model["centers_pct"])
    inverse = np.asarray(model["inverse_covariance"])
    x,y,w,h = box
    output = {}
    for label,image in (("first",first),("burst_mean",average)):
        found, _, evidence, _ = detect(image,gain,None,matrix,np.zeros(2),anchor,centers,inverse,label,str(light))
        within_box = [{k:v for k,v in row.items() if k not in ("bitmap", "x_mm", "y_mm")}
                      for row in found if row["method"]=="pixel_covariance"
                      and row["x0"] < x+w and row["x0"]+row["width"] > x
                      and row["y0"] < y+h and row["y0"]+row["height"] > y]
        output[label] = dict(substrate_fit=evidence, overlapping_components=within_box)
    write_json(out/"frozen-detector-check.json",
               dict(reference=str(reference), frames=len(group), candidate_box_xywh=box, comparisons=output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("light",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--dark",type=Path)
    parser.add_argument("--roi",action="append",nargs=5,required=True,metavar=("NAME","X","Y","W","H"))
    parser.add_argument("--frozen-detector",type=Path,help="Replay compatible objective-specific detection around the first ROI")
    parser.add_argument("--gain",type=Path,help="Validated shared flat-field gain for the frozen detector")
    args = parser.parse_args()
    names = [entry[0] for entry in args.roi]
    if len(set(names)) != len(names) or len(names)<2 or names[-1]!="oxide":
        parser.error("Supply distinct ROI names and finish with the oxide box")
    boxes = [list(map(int,entry[1:])) for entry in args.roi]
    summarize(args.light,args.dark,names,boxes,args.output)
    if args.frozen_detector:
        compare_detector(args.light,args.frozen_detector,args.gain,boxes[0],args.output)
