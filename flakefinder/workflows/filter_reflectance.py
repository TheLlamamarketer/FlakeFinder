"""Stationary filter-band reflectance checks on the WSe2 terrace field at 50×."""
import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path
from shutil import disk_usage
import socket
from time import perf_counter, sleep
from types import SimpleNamespace
from uuid import uuid4

import cv2
import numpy as np

from flakefinder.hardware.camera import (
    LINEAR_SCENE, MAX_EXPOSURE_US, ConstantSettings, NikonCamera, acquire_frames, exposure_matches, exposure_timeout,
    first_scene_frame, manual_exposure_us, processing_codes, require_scene, valid_manual_exposure,
    verified_exposure, wait_for_manual_profile, white_balance_codes,
)
from flakefinder.imaging.images import read_image, write_json, write_png, write_tiff
from flakefinder.storage.local_output import local_run_path
from flakefinder.workflows.color_test import crop


ROI_NAMES = ("A_1L", "B_2L", "C_1L", "substrate_left", "substrate_right")
ISOLATED_ROIS = ("candidate", "substrate_left", "substrate_right")
WB = ((100, 100, 100), (322, 100, 98))
PILOT_BANDS = (540, 560, 600)
ALL_BANDS = tuple(range(440, 621, 20))
GEOMETRY = ("width", "height", "roi_left", "roi_top", "mode", "color")
LIGHT_FRAMES = 8
DARK_FRAMES = 4


def pause(message):
    from flakefinder.runtime import operator_input
    reply = operator_input(message + " Press Enter to continue [q to stop]. ").strip()
    if reply.lower() == "q":
        raise KeyboardInterrupt
    return reply


def box_stats(pixels, rois, *, shading=None):
    means, clips, p99 = [], [], []
    for roi in rois:
        native = crop(pixels, roi)
        patch = native.reshape(-1, 3)
        if shading is None:
            means.append(patch.mean(axis=0))
        else:
            from flakefinder.imaging.flatfield import apply_gain
            means.append(apply_gain(native, shading, origin=roi[:2]).mean(axis=(0,1), dtype=np.float64))
        clips.append((patch == 255).mean(axis=0))
        p99.append(np.percentile(patch, 99, axis=0))
    return dict(mean_dn=np.array(means), clip=np.array(clips), p99=np.array(p99))


def draw_boxes(pixels, rois, names=ROI_NAMES):
    image = pixels.copy()
    for (x,y,w,h), name in zip(rois, names, strict=True):
        color = (242,242,242) if "substrate" not in name else (32,225,230)
        cv2.rectangle(image,(x,y),(x+w-1,y+h-1),color,2)
        cv2.putText(image,name,(x,y-8),cv2.FONT_HERSHEY_SIMPLEX,.65,color,2)
    return image


def choose_rois(pixels, provided, names=ROI_NAMES):
    if provided is None:
        from flakefinder.workflows.monday_campaign import region, view_pick
        points = view_pick(pixels, len(names), "Click in order: " + ", ".join(names))
        radius = [10,10] if names == ISOLATED_ROIS else [20,20]
        provided = [region(pixels, xy, radius) for xy in points]
    for roi in provided:
        crop(pixels, roi)
    for i, (x,y,w,h) in enumerate(provided):
        for xx,yy,ww,hh in provided[:i]:
            if x < xx+ww and xx < x+w and y < yy+hh and yy < y+h:
                raise ValueError("The measurement boxes must be distinct and nonoverlapping")
    return provided


def locate(reference, current, rois, channel):
    """Match the flake edge structure across filters without moving the microscope."""
    x0 = max(0,min(x for x,y,w,h in rois)-170)
    y0 = max(0,min(y for x,y,w,h in rois)-170)
    x1 = min(reference.shape[1],max(x+w for x,y,w,h in rois)+170)
    y1 = min(reference.shape[0],max(y+h for x,y,w,h in rois)+170)
    features = []
    for pixels in (reference,current):
        gray = pixels[y0:y1,x0:x1,channel].astype(np.float32)
        filtered = cv2.GaussianBlur(gray,(0,0),1.)-cv2.GaussianBlur(gray,(0,0),8.)
        features.append(np.abs(filtered))
    window = cv2.createHanningWindow((x1-x0,y1-y0),cv2.CV_32F)
    offset, score = cv2.phaseCorrelate(*features,window)
    if not np.all(np.isfinite([*offset,score])) or score < .14 or np.linalg.norm(offset)>12:
        raise ValueError(f"Image position could not be verified (shift {offset}, correlation {score:.2f})")
    dx,dy = np.rint(offset).astype(int).tolist()
    shifted = [[x+dx,y+dy,w,h] for x,y,w,h in rois]
    for roi in shifted:
        crop(current,roi)
    return shifted, dict(shift_xy_px=list(offset),correlation=float(score))


class StationaryCamera:
    def __init__(self, camera, initial):
        self.camera = camera
        self.original = initial.metadata
        self.wb = white_balance_codes(self.original)
        self.gain = self.original["gain"]
        self.exposure = self.original["exposure_us"]
        self.last_metadata = self.original

    def verify(self, frame, exposure, wb, gain):
        m = frame.metadata
        if (not exposure_matches(m, exposure) or m["trigger_mode"] != 0 or m["gain"] != gain
                or white_balance_codes(m) != wb
                or any(m[key] != self.original[key] for key in GEOMETRY)
                or processing_codes(m) != processing_codes(self.original)):
            raise RuntimeError("Delivered camera profile, format, or processing changed")
        return frame

    def apply(self, exposure, wb, gain):
        frame = None
        if self.exposure != exposure:
            frame = verified_exposure(self.camera,exposure,initial=SimpleNamespace(metadata=self.last_metadata))
            self.exposure = exposure
        color_changed = self.gain != gain or self.wb != wb
        if self.gain != gain:
            self.camera.set_gain(gain)
            self.gain = gain
        if self.wb != wb:
            self.camera.set_white_balance(wb[0],wb[2])
            self.wb = wb
        if color_changed:
            frame = wait_for_manual_profile(self.camera,exposure,wb,gain)
        elif frame is None:
            frame = self.camera.next_frame(exposure_timeout(10,exposure))
        frame = self.verify(frame,exposure,wb,gain)
        self.last_metadata = frame.metadata
        return frame

    def restore(self):
        return self.apply(self.original["exposure_us"],white_balance_codes(self.original),self.original["gain"])


def select_exposures(camera, rois, profiles=WB, gains=(200,800)):
    """Choose a common exposure ladder at one of the allowed gains."""
    probes = []
    for gain in gains:
        for exposure in (950000,500000,250000,125000,60000,30000,15000,7500,3750):
            outputs = [box_stats(camera.apply(exposure,wb,gain).pixels,rois) for wb in profiles]
            brightest = np.max([item["p99"].max(axis=0) for item in outputs],axis=0)
            weakest = np.min([item["mean_dn"].min(axis=0) for item in outputs],axis=0)
            usable = (brightest <= 240) & (weakest >= 20)
            probes.append(dict(gain=gain,exposure_us=exposure,peak_p99=brightest.tolist(),
                               weakest_mean_dn=weakest.tolist()))
            if usable.any():
                return gain, [round(exposure * fraction) for fraction in (.25,.5,.75,1.)], usable, probes
            if (brightest <= 240).all():
                break
    return None, [], np.zeros(3,dtype=bool), probes


def select_high_exposure(camera, reference, rois, wb, gain, maximum):
    """Find the longest tested exposure with headroom in every measured channel."""
    probes = []
    best = None
    probes_us = (5_000_000, 4_000_000, 2_000_000, 1_000_000, 500_000, 200_000,
                 100_000, 40_000, 20_000, 10_000, 5_000, 1_000)
    if maximum > probes_us[0]:
        long_probes = (exposure for exposure in (20_000_000, 10_000_000) if exposure < maximum)
        probes_us = (maximum, *long_probes, *probes_us)
    for exposure in probes_us:
        if exposure > maximum:
            continue
        frame = camera.apply(exposure, wb, gain)
        initial = box_stats(frame.pixels, rois)
        stats = initial
        if np.all(initial["clip"] == 0) and np.all(initial["p99"] <= 245):
            channel = int(initial["mean_dn"][-2:].mean(axis=0).argmax())
            try:
                shifted, _ = locate(reference, frame.pixels, rois, channel)
            except ValueError:
                # This setting did not expose a usable stationary landmark.
                probes.append(dict(exposure_us=exposure, accepted=False, gain=gain,
                                   reason="Unverified image registration"))
                continue
            stats = box_stats(frame.pixels, shifted)
        safe = bool(np.all(stats["clip"] == 0) and np.all(stats["p99"] <= 245))
        probes.append(dict(exposure_us=exposure, accepted=safe, gain=gain,
                           max_roi_clip=float(stats["clip"].max()), peak_roi_p99=float(stats["p99"].max()),
                           full_frame_clip_by_channel=(frame.pixels == 255).mean(axis=(0, 1)).tolist()))
        if safe:
            best = exposure, (stats["mean_dn"].min(axis=0) >= 20)
            break
    if best is None or not best[1].any():
        return None, [], np.zeros(3, dtype=bool), probes
    exposure, usable = best
    return gain, [round(exposure * fraction) for fraction in (.25, .5, .75, 1.)], usable, probes


def quick_probe_step(exposure):
    if exposure <= 1_000_000:
        return exposure
    presets = (1_000_000, 2_000_000, 4_000_000, 5_000_000, 10_000_000, 20_000_000, MAX_EXPOSURE_US)
    return max(step for step in presets if step <= exposure)


def quick_exposure(camera, reference, rois, wb, gain, maximum):
    preview_us = min(100_000,maximum)
    preview = camera.apply(preview_us,wb,gain)
    peak = box_stats(preview.pixels,rois)["p99"].max()
    exposure = quick_probe_step(min(maximum, max(1000, round(preview_us*.18/max(peak,1))*1000)))
    probes = []
    for _ in range(5):
        trial = preview if exposure==preview_us and not probes else camera.apply(exposure,wb,gain)
        stats = box_stats(trial.pixels,rois)
        if stats["clip"].max()==0 and stats["p99"].max()<=245:
            proposed = min(maximum,exposure*2)
            channel = int(stats["mean_dn"][-2:].mean(axis=0).argmax())
            if stats["mean_dn"][:,channel].min()>=20:
                try:
                    shifted, position = locate(reference,trial.pixels,rois,channel)
                    checked = box_stats(trial.pixels,shifted)
                    if checked["clip"].max()==0 and checked["p99"].max()<=245:
                        probes.append(dict(exposure_us=exposure,accepted=True))
                        return trial, shifted, position, channel, probes
                    proposed = max(1000,exposure//2)
                except ValueError:
                    pass
        else:
            proposed = max(1000,exposure//2)
        probes.append(dict(exposure_us=exposure,accepted=False))
        proposed = quick_probe_step(proposed)
        if proposed==exposure or any(p["exposure_us"]==proposed for p in probes):
            break
        exposure = proposed
    return None, None, None, None, probes


def burst(camera, directory, name, rois, gain, exposure, profile, count, alignment=None, profiles=WB, first=None):
    rows = []
    write_s = 0.
    wb = profiles[profile]
    if first is None:
        first = camera.apply(exposure,wb,gain)
    else:
        camera.verify(first,exposure,wb,gain)
    evidence = None
    if alignment is not None:
        rois,evidence = locate(alignment[0],first.pixels,alignment[1],alignment[2])
    for index, frame in enumerate(acquire_frames(camera.camera,count,first=first,mode="continuous")):
        if index:
            camera.verify(frame,exposure,wb,gain)
        stats = box_stats(frame.pixels,rois)
        path = f"{name}/frame-{index+1:02d}.tif"
        started = perf_counter()
        write_tiff(directory/path,frame.pixels,frame.metadata)
        write_s += perf_counter()-started
        rows.append(dict(file=path,metadata=frame.metadata,**{k:v.tolist() for k,v in stats.items()}))
    result = dict(name=name,profile=profile,exposure_us=exposure,gain=gain,rois=rois,frames=rows,tiff_write_s=write_s)
    if evidence is not None:
        result["alignment"] = evidence
    write_json(directory/name/"capture.json",result)
    return result


def means(group, key):
    return np.array([frame[key] for frame in group["frames"]],dtype=float)


def analyze_band(light, dark, repeat):
    """Calculate dark-subtracted exposure slopes and check the WB dependence."""
    by_profile = []
    for profile in range(len(WB)):
        bright = [group for group in light if group["profile"] == profile]
        dim = {group["exposure_us"]:group for group in dark if group["profile"] == profile}
        t = np.array([group["exposure_us"]/1000 for group in bright])
        d = np.array([means(dim[group["exposure_us"]],"mean_dn").mean(axis=0) for group in bright])
        y = np.array([means(group,"mean_dn").mean(axis=0) for group in bright])-d
        slope = (y*t[:,None,None]).sum(axis=0)/(t@t)
        variance = np.array([
            means(group,"mean_dn").var(axis=0,ddof=1)/len(group["frames"])
            + means(dim[group["exposure_us"]],"mean_dn").var(axis=0,ddof=1)
              /len(dim[group["exposure_us"]]["frames"])
            for group in bright
        ])
        slope_variance = (variance*t[:,None,None]**2).sum(axis=0)/(t@t)**2
        residual = np.abs(y-t[:,None,None]*slope)
        clipped = np.array([means(group,"clip").max(axis=0) for group in bright])
        dark_ceiling = d.max(axis=0)
        valid = ((y[0]>=4).all(axis=0) & (y[-1]>=20).all(axis=0)
                 & (clipped <= .001).all(axis=(0,1))
                 & (dark_ceiling<=5).all(axis=0)
                 & (residual <= np.maximum(1.,.02*y[-1])).all(axis=(0,1)))
        bare = slope[3:].mean(axis=0)
        bare_variance = slope_variance[3:].sum(axis=0)/4
        delta = slope[1]-(slope[0]+slope[2])/2
        delta_variance = slope_variance[1]+(slope_variance[0]+slope_variance[2])/4
        with np.errstate(divide="ignore",invalid="ignore"):
            ratio = 100*(slope[:3]/bare-1)
            bare_mismatch = 100*np.abs(slope[3]-slope[4])/bare
            gap_repeat_se = 100*np.sqrt(delta_variance/bare**2+delta**2*bare_variance/bare**4)
            gap_by_exposure = 100*(y[:,1]-(y[:,0]+y[:,2])/2)/y[:,3:].mean(axis=1)
        valid &= (bare>0) & (bare_mismatch<=3)
        by_profile.append(dict(y=y,d=d,ratio=ratio,residual=residual,valid=valid,
                               bare_mismatch=bare_mismatch,gap_repeat_se=gap_repeat_se,
                               gap_by_exposure=gap_by_exposure,bare_rate=bare))
    before = by_profile[0]["y"][-1]
    after = means(repeat,"mean_dn").mean(axis=0)-by_profile[0]["d"][-1]
    rows = []
    for index,ch in enumerate("RGB"):
        left,right = by_profile
        v0,v1 = (entry["ratio"][:,index] for entry in by_profile)
        with np.errstate(divide="ignore",invalid="ignore"):
            drift = 100*np.max(np.abs(after[:,index]-before[:,index]))/np.min(before[:,index])
        repeat_clip = means(repeat,"clip")[...,index].max()
        wb_delta = np.max(np.abs(v1-v0))
        qualified = all(entry["valid"][index] for entry in by_profile) and drift<=2 and wb_delta<=2 and repeat_clip<=.001
        layer_gap = [v[1]-(v[0]+v[2])/2 for v in (v0,v1)]
        gaps = np.concatenate([entry["gap_by_exposure"][:,index] for entry in by_profile])
        noise = [entry["gap_repeat_se"][index] for entry in by_profile]
        # A conservative report flag for repeat noise only. The other checks
        # account separately for nonlinearity, background mismatch and drift.
        layer_order = "unresolved"
        if qualified and min(gaps)>0 and all(gap>3*se for gap,se in zip(layer_gap,noise,strict=True)):
            layer_order = "bilayer_brighter"
        if qualified and max(gaps)<0 and all(gap<-3*se for gap,se in zip(layer_gap,noise,strict=True)):
            layer_order = "bilayer_darker"
        rows.append(dict(channel=ch,quality="passes" if qualified else "review",
                         layer_order=layer_order,
                         wb100_pass=bool(left["valid"][index]),wb322_pass=bool(right["valid"][index]),
                         wb100_A_pct=finite(v0[0]),wb100_B_pct=finite(v0[1]),wb100_C_pct=finite(v0[2]),
                         wb322_A_pct=finite(v1[0]),wb322_B_pct=finite(v1[1]),wb322_C_pct=finite(v1[2]),
                         wb100_bilayer_minus_mono_pp=finite(layer_gap[0]),
                         wb322_bilayer_minus_mono_pp=finite(layer_gap[1]),
                         wb100_gap_repeat_se_pp=finite(noise[0]),wb322_gap_repeat_se_pp=finite(noise[1]),
                         wb100_substrate_rate_dn_per_ms=finite(left["bare_rate"][index]),
                         wb322_substrate_rate_dn_per_ms=finite(right["bare_rate"][index]),
                         wb_change_max_pp=finite(wb_delta),return_drift_pct=finite(drift),
                         wb100_max_fit_residual_dn=finite(left["residual"][...,index].max()),
                         wb322_max_fit_residual_dn=finite(right["residual"][...,index].max()),
                         wb100_substrate_mismatch_pct=finite(left["bare_mismatch"][index]),
                         wb322_substrate_mismatch_pct=finite(right["bare_mismatch"][index])))
    return rows


def finite(value):
    return float(value) if np.isfinite(value) else None


def analyze_fixed_band(light, dark, repeat, names):
    light_values = [means(group, "mean_dn") for group in light]
    light_se2 = np.array([a.var(axis=0, ddof=1)/len(a) for a in light_values])
    y = np.array([a.mean(axis=0) for a in light_values])
    post = means(repeat,"mean_dn").mean(axis=0)
    dark_max = np.zeros(3)
    sample_se2 = light_se2
    if dark is not None:
        covered = {group["exposure_us"]: means(group, "mean_dn") for group in dark}
        dark_values = [covered[group["exposure_us"]] for group in light]
        dark_mean = np.array([b.mean(axis=0) for b in dark_values])
        y -= dark_mean
        post -= dark_mean[-1]
        sample_se2 += np.array([b.var(axis=0, ddof=1)/len(b) for b in dark_values])
        dark_max = dark_mean.max(axis=(0,1))
    t = np.asarray([group["exposure_us"] / 1000 for group in light])
    slopes = np.tensordot(t, y, axes=1) / (t@t)
    slope_se2 = np.tensordot(t*t, sample_se2, axes=1) / (t@t)**2
    residual = np.max(np.abs(y - t[:,None,None]*slopes), axis=0)
    clip = np.max([means(group, "clip").max(axis=0) for group in [*light,repeat]],axis=(0,1))
    with np.errstate(divide="ignore", invalid="ignore"):
        drift = np.max(100*np.abs(post-y[-1])/np.maximum(y[-1],1e-6),axis=0)
        bare = slopes[-2:].mean(axis=0)
        bare_se2 = slope_se2[-2:].sum(axis=0)/4
        mismatch = 100*np.abs(slopes[-2]-slopes[-1])/bare
        contrast = 100*(slopes[:-2]/bare-1)
        contrast_se = 100*np.sqrt(slope_se2[:-2]/bare**2 + slopes[:-2]**2*bare_se2/bare**4)
    valid = ((y[0]>=4).all(axis=0) & (y[-1]>=20).all(axis=0) & (clip<=.001) & (dark_max<=5)
             & (residual<=np.maximum(1.,.02*y[-1])).all(axis=0) & (bare>0) & (mismatch<=3) & (drift<=2))
    rows = []
    for channel, label in enumerate("RGB"):
        row = dict(channel=label, quality="passes" if valid[channel] else "review",
                   substrate_rate_dn_per_ms=finite(bare[channel]), substrate_mismatch_pct=finite(mismatch[channel]),
                   return_drift_pct=finite(drift[channel]),
                   max_fit_residual_dn=finite(residual[:,channel].max()) if len(t)>1 else None,
                   exposure_levels=len(t),
                   max_clip_fraction=finite(clip[channel]), max_dark_dn=finite(dark_max[channel]) if dark is not None else None)
        for i,name in enumerate(names[:-2]):
            row[f"{name}_pct"] = finite(contrast[i,channel])
            row[f"{name}_repeat_se_pp"] = finite(contrast_se[i,channel])
        rows.append(row)
    return rows


def correct_band_frames(directory, groups, fields, optics, band, placement):
    calibration = fields.measurement((frame["metadata"] for group in groups for frame in group["frames"]),
                                    dict(objective=50,optics=optics,band=band,filter_placement=placement))
    if calibration.field:
        for group in groups:
            for frame in group["frames"]:
                stats = box_stats(read_image(directory/frame["file"]), group["rois"], shading=calibration.field.gain)
                frame["mean_dn"] = stats["mean_dn"]
    return calibration.evidence()


def acquire_band(camera, root, label, reference, rois, result, *, names=ROI_NAMES, fixed=False,
                 maximum=None, light_frames=LIGHT_FRAMES, attempt=None, flatfields=None,
                 optics=None, filter_placement=None, native_zero=False, quick=False, no_dark=False):
    start = perf_counter()
    dest = root/(attempt or label)
    dest.mkdir()
    profiles = (white_balance_codes(camera.original),) if fixed else WB
    gains = (camera.original["gain"],) if fixed else (200,800)
    if quick:
        gain = gains[0]
        trial, shifted, position, channel, probes = quick_exposure(camera,reference,rois,profiles[0],gain,maximum)
        exposures = [trial.metadata["exposure_us"]] if trial is not None else []
        if not exposures:
            gain = None
    elif maximum is None:
        gain, exposures, usable, probes = select_exposures(camera,rois,profiles,gains)
    else:
        gain, exposures, usable, probes = select_high_exposure(camera,reference,rois,profiles[0],gains[0],maximum)
    result["pilot"] = probes
    if gain is None:
        result.update(status="no_common_usable_exposure",timing_s={"pilot":perf_counter()-start})
        return []
    result.update(gain=gain,exposures_us=exposures)
    if not quick:
        trial = camera.apply(exposures[-1],profiles[0],gain)
        active = np.where(usable,box_stats(trial.pixels,rois)["mean_dn"][-2:].mean(axis=0),-np.inf)
        channel = int(np.argmax(active))
        shifted, position = locate(reference,trial.pixels,rois,channel)
    result["registration"] = position
    write_png(dest/"roi-preview.png",draw_boxes(trial.pixels,shifted,names),trial.metadata)
    print(f"{label}: gain {gain}, exposures {[t/1000 for t in exposures]} ms",flush=True)
    field = (trial.pixels,shifted,channel)
    pilot_end = perf_counter()
    light = []
    for profile in range(len(profiles)):
        for exposure in exposures:
            light.append(burst(camera,dest,f"light-wb{profile}-{exposure}",shifted,gain,exposure,
                               profile,light_frames,alignment=field if exposure == exposures[-1] and not quick else None,
                               profiles=profiles,first=trial if quick else None))
    repeat = burst(camera,dest,"light-wb0-return",shifted,gain,exposures[-1],0,1 if quick else light_frames,
                   alignment=field,profiles=profiles)
    light_end = perf_counter()
    dark = None
    if not (native_zero or no_dark):
        pause(f"{label}: close the illumination shutter or block the lamp beam. Keep this filter in place.")
        sleep(.75)
        dark = [burst(camera,dest,f"dark-wb{profile}-{exposure}",shifted,gain,exposure,profile,DARK_FRAMES,
                      profiles=profiles) for profile in range(len(profiles)) for exposure in exposures]
    elif native_zero:
        result["dark_reference"] = "December 16 WSe2 Linear RGB dark-ROI audit; no dark acquired for this run"
    else:
        result["dark_reference"] = "No dark acquired or subtracted; relative camera contrast"
    dark_end = perf_counter()
    if flatfields is not None:
        band = "broadband" if label.startswith("unfiltered") else label
        result["flatfield"] = correct_band_frames(dest, [*light,repeat,*(dark or [])], flatfields, optics, band,
                                                 filter_placement if band!="broadband" else None)
    rows = analyze_fixed_band(light,dark,repeat,names) if fixed else analyze_band(light,dark,repeat)
    if result.get("flatfield",{}).get("status") not in (None,"applied"):
        for row in rows:
            row["flatfield_status"] = result["flatfield"]["status"]
    if maximum is not None:
        for channel, row in enumerate(rows):
            if any(np.max(frame["clip"], axis=0)[channel] > 0
                   for group in [*light, repeat] for frame in group["frames"]):
                row.update(quality="review", rejection="Clipped retained measurement ROI")
    result["status"] = "complete"
    result["channels"] = rows
    result["timing_s"] = dict(pilot=pilot_end-start,light_acquisition=light_end-pilot_end,
                              shutter_and_dark=dark_end-light_end,postprocessing=perf_counter()-dark_end,
                              tiff_write_within_acquisition=sum(g["tiff_write_s"] for g in [*light,repeat,*(dark or [])]))
    return [dict(band=label,gain=gain,**row) for row in rows]


def write_summary(path, rows):
    if rows:
        with path.open("w",newline="",encoding="utf-8") as file:
            writer = csv.DictWriter(file,fieldnames=list(dict.fromkeys(key for row in rows for key in row)))
            writer.writeheader()
            writer.writerows(rows)


def unfiltered_check(rows):
    results = []
    for channel in "RGB":
        start = next((r for r in rows if r["band"]=="unfiltered-start" and r["channel"]==channel),None)
        end = next((r for r in rows if r["band"]=="unfiltered-end" and r["channel"]==channel),None)
        if start is None or end is None or start["gain"]!=end["gain"] or "review" in (start["quality"],end["quality"]):
            continue
        if "substrate_rate_dn_per_ms" in start:
            rate = 100*(end["substrate_rate_dn_per_ms"]/start["substrate_rate_dn_per_ms"]-1)
            differences = [abs(end[f"{name}_pct"]-start[f"{name}_pct"])
                           for key in start if key.endswith("_repeat_se_pp")
                           for name in [key.removesuffix("_repeat_se_pp")]
                           if start.get(f"{name}_pct") is not None and end.get(f"{name}_pct") is not None]
            if not differences:
                continue
            gap = max(differences)
        else:
            rate = 100*(end["wb100_substrate_rate_dn_per_ms"]/start["wb100_substrate_rate_dn_per_ms"]-1)
            gap = end["wb100_bilayer_minus_mono_pp"]-start["wb100_bilayer_minus_mono_pp"]
        results.append(dict(channel=channel,substrate_drift_pct=rate,layer_gap_drift_pp=gap,
                            stability="passes" if abs(rate)<=2 and abs(gap)<=2 else "review"))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    bands = parser.add_mutually_exclusive_group()
    bands.add_argument("--all-filters",action="store_true",help="Measure all ten archived filter wavelengths")
    bands.add_argument("--filters",type=int,nargs="+",choices=ALL_BANDS,default=PILOT_BANDS)
    parser.add_argument("--output-root",type=Path,required=True)
    parser.add_argument("--confirm-exclusive-control",action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--illumination",required=True,help="Record illuminator and aperture")
    parser.add_argument("--pose",nargs=4,type=float,metavar=("X_MM","Y_MM","Z_UM","R"),help="Legacy operator readback; otherwise measure pose on the microscope")
    parser.add_argument("--specimen",help="Physical specimen ID")
    parser.add_argument("--mounting-id",help="Physical mounting identifier")
    parser.add_argument("--oxide-nm",type=float)
    parser.add_argument("--oxide-source",choices=("nominal","confirmed"))
    parser.add_argument("--layer-labels",nargs="+",help="Verified terrace labels; then select two bare-oxide references")
    parser.add_argument("--filter-placement",help="Physical location of the filters in the optical path")
    parser.add_argument("--resume",type=Path,help="Resume unfinished bands in the same spectrum directory")
    parser.add_argument("--reference-run",type=Path,help="Reuse ROI boxes from a registered prior spectrum")
    parser.add_argument("--native-zero",action="store_true",help="Use the audited WSe2 Linear RGB zero-dark protocol")
    parser.add_argument("--no-dark",action="store_true",help="Fixed-profile relative contrast without dark subtraction")
    parser.add_argument("--quick",action="store_true",help="Use one verified exposure per band and a same-setting repeat")
    parser.add_argument("--dry-run",action="store_true",help="Check the sequence offline")
    parser.add_argument("--rotation-code",type=int,help="Rotary readback unit code")
    parser.add_argument("--expect-gain",type=int)
    parser.add_argument("--expect-wb",type=int,nargs=3)
    parser.add_argument("--expect-scene",type=int,choices=(16,LINEAR_SCENE),default=LINEAR_SCENE,
                        help="Select and verify the Nikon scene code (default: 80, Linear)")
    parser.add_argument("--fixed-profile",action="store_true",help="Keep delivered gain, WB and processing fixed")
    parser.add_argument("--maximize-ms",type=float,help="Search for unclipped exposure up to this cap (fixed profile only)")
    parser.add_argument("--frames",type=int,choices=range(3,17),default=LIGHT_FRAMES,
                        help="Original RGB frames per illuminated setting")
    parser.add_argument("--isolated",action="store_true",help="Use one candidate box and two bare-oxide boxes")
    parser.add_argument("--roi",action="append",type=int,nargs=4,metavar=("X","Y","W","H"),
                        help="Give boxes in specimen then bare-left, bare-right order, or select them interactively")
    args = parser.parse_args(argv)
    if (args.oxide_nm is None) != (args.oxide_source is None) or (args.oxide_nm is not None and
            (not np.isfinite(args.oxide_nm) or args.oxide_nm <= 0)):
        parser.error("Provide a positive oxide thickness and its evidence status together")
    if args.layer_labels and (args.isolated or not args.fixed_profile or
            len(set(args.layer_labels)) != len(args.layer_labels) or
            set(args.layer_labels) & {"substrate_left","substrate_right"}):
        parser.error("Use unique layer labels with --fixed-profile; two substrate references are added automatically")
    names = (*args.layer_labels,"substrate_left","substrate_right") if args.layer_labels else (
        ISOLATED_ROIS if args.isolated else ROI_NAMES)
    if args.isolated and not args.fixed_profile:
        parser.error("Use --fixed-profile for an isolated candidate")
    if args.maximize_ms is not None and (not args.fixed_profile or not 1 <= args.maximize_ms <= MAX_EXPOSURE_US / 1000):
        parser.error(f"Use a fixed profile and an exposure cap of 1 to {MAX_EXPOSURE_US / 1000:g} ms")
    maximum = manual_exposure_us(args.maximize_ms) if args.maximize_ms is not None else None
    if args.quick and (not args.fixed_profile or maximum is None):
        parser.error("--quick requires --fixed-profile and --maximize-ms")
    if args.roi is not None and len(args.roi)!=len(names):
        parser.error(f"Provide all {len(names)} ROI boxes or use interactive selection")
    if args.reference_run and args.roi:
        parser.error("Choose reference registration or supplied ROI boxes")
    if args.native_zero and (not args.fixed_profile or args.expect_scene!=LINEAR_SCENE or args.expect_gain!=200
            or args.expect_wb!=[246,100,195] or args.specimen!="wse2-chip"
            or args.maximize_ms is None or args.maximize_ms>5000 or args.pose is not None):
        parser.error("Native-zero requires the audited WSe2 Linear profile at gain 200, WB 246 100 195 and at most 5 s")
    wavelengths = list(ALL_BANDS if args.all_filters else dict.fromkeys(args.filters))
    if args.no_dark and (not args.fixed_profile or args.native_zero):
        parser.error("--no-dark requires --fixed-profile and is separate from --native-zero")
    skip_dark = args.native_zero or args.no_dark
    if args.dry_run:
        print(f"Broadband, {wavelengths}, broadband; {'no dark subtraction' if skip_dark else 'matched darks'}; "
              f"{'one verified exposure per band' if args.quick else 'four-exposure ladder'}")
        return
    if socket.gethostname().casefold()!="bolotin18":
        parser.error("Run on BOLOTIN18 with exclusive camera control")
    out = args.resume or local_run_path("filter_reflectance_50x",args.output_root)
    if not args.resume:
        out.mkdir(parents=True)
    profiles = 1 if args.fixed_profile else 2
    dark_frames = 0 if skip_dark else DARK_FRAMES
    levels = 1 if args.quick else 4
    approx_bytes = (len(wavelengths)+2)*(levels*profiles*(args.frames+dark_frames)+args.frames)*2880*2048*3
    if disk_usage(out).free < approx_bytes*1.1:
        raise RuntimeError(f"Free at least {approx_bytes*1.1/1e9:.1f} GB for this run")
    print(out.resolve(),flush=True)
    run = dict(status="running",created_utc=datetime.now(timezone.utc).isoformat(),
               objective_operator_confirmed=50,nominal_wavelengths_nm=wavelengths,
               pose_operator_recorded=args.pose,rotation_unit_code=args.rotation_code,
               illumination_operator_recorded=args.illumination,
               coordinates="native pixels, top left",white_balance_profiles=WB,bands=[],
               specimen=args.specimen, filter_placement=args.filter_placement, nominal_filter_fwhm_nm=20,
               mounting_id=args.mounting_id, oxide_nm=args.oxide_nm, oxide_source=args.oxide_source,
               measurement="band-integrated relative reflected signal versus bare SiO2")
    summary = []
    signature = dict(wavelengths=wavelengths, illumination=args.illumination, specimen=args.specimen,
                     filter_placement=args.filter_placement, fixed=args.fixed_profile, names=list(names),
                     maximum_ms=args.maximize_ms, frames=args.frames, scene=args.expect_scene)
    if args.native_zero:
        signature["native_zero"] = True
    if args.no_dark:
        signature["no_dark"] = True
    if args.quick:
        signature["quick"] = True
    if args.mounting_id is not None or args.oxide_nm is not None:
        signature.update(mounting_id=args.mounting_id,oxide_nm=args.oxide_nm,oxide_source=args.oxide_source)
    if args.resume:
        import json
        run = json.loads((out/"run.json").read_bytes())
        if run.get("configuration") != signature or args.pose is not None:
            parser.error("Resume with the original options and live measured pose")
        if run["status"] == "complete":
            print(f"Already complete: {out}")
            return
        summary = [dict(band=b["label"],gain=b["gain"],**row) for b in run["bands"]
                   if b["status"]=="complete" for row in b["channels"]]
    run["configuration"] = signature
    try:
        from contextlib import ExitStack
        from flakefinder.hardware.optics import imaging_optics
        from flakefinder.imaging.flatfield import FlatFields
        from flakefinder.workflows.friday import check_pose
        from flakefinder.workflows.optical_research import instruments, repository_revision
        if "revision" not in run:
            run["revision"] = repository_revision()
        with ExitStack() as opened:
            flatfields = FlatFields()
            if args.pose is None:
                _, z, live_pose, _ = opened.enter_context(instruments(50))
                run.setdefault("measured_pose",live_pose())
                run.setdefault("optics",imaging_optics(z.owner))
                if not run["optics"] or run["optics"]["observation_mode"] != 1:
                    raise RuntimeError("Verify 50× brightfield before stationary spectra")
                if args.native_zero and not np.isclose(run["optics"]["aperture_mm"],2.4):
                    raise RuntimeError("The December WSe2 sequence requires the measured 2.4 mm iris")

                def verify():
                    check_pose(live_pose(), run["measured_pose"])
                    if imaging_optics(z.owner) != run["optics"]:
                        raise RuntimeError("Nikon optics changed during the fixed spectral sequence")
            else:
                def verify():
                    pass
            camera = opened.enter_context(NikonCamera())
            initial = first_scene_frame(camera, args.expect_scene)
            ConstantSettings().check(initial)
            m = initial.metadata
            if m["color"]!=1 or not valid_manual_exposure(m["exposure_us"]) or white_balance_codes(m)[1]!=100:
                raise RuntimeError(f"Use RGB24, manual exposure up to {MAX_EXPOSURE_US / 1000:g} ms, and green WB code 100")
            if (args.expect_gain is not None and m["gain"] != args.expect_gain
                    or args.expect_wb is not None and white_balance_codes(m) != tuple(args.expect_wb)):
                raise RuntimeError("Delivered gain or WB differs from the paired spectrum settings")
            scene = require_scene(m, args.expect_scene)
            stationary = StationaryCamera(camera,initial)
            if args.resume:
                verify()
                earlier = run["initial_camera"]
                if (m["gain"] != earlier["gain"] or white_balance_codes(m)!=white_balance_codes(earlier)
                        or processing_codes(m)!=processing_codes(earlier)):
                    raise RuntimeError("The resumed spectrum's camera profile differs")
                reference = read_image(out/"reference.tif")
                rois = [run["rois"][name] for name in names]
            else:
                reference = initial.pixels.copy()
                rois = args.roi
                if args.reference_run:
                    from flakefinder.calibration.map_recipe import read_recipe
                    prior = read_recipe(args.reference_run/"run.json")
                    try:
                        if prior.get("objective_operator_confirmed")!=50 or prior.get("specimen")!=args.specimen:
                            raise ValueError("Reference objective or specimen differs")
                        saved_boxes = [prior["rois"][name] for name in names]
                        rois, proof = locate(read_image(args.reference_run/"reference.tif"),reference,saved_boxes,1)
                        run["roi_reference"] = dict(path=str(args.reference_run),**proof)
                    except (ValueError, KeyError) as exc:
                        print(f"Select the ROIs once for the current field: {exc}",flush=True)
                rois = choose_rois(reference,rois,names)
                write_tiff(out/"reference.tif",reference,m)
                write_png(out/"reference-rois.png",draw_boxes(reference,rois,names),m)
            run.setdefault("initial_camera",m)
            run.update(scene=scene,expected_scene_code=args.expect_scene,status="running")
            run["rois"] = dict(zip(names,rois,strict=True))
            if args.fixed_profile:
                run["white_balance_profiles"] = [white_balance_codes(m)]
            write_json(out/"run.json",run)
            try:
                labels = ["unfiltered-start",*(f"{wavelength}nm" for wavelength in wavelengths),"unfiltered-end"]
                for label in labels:
                    if any(b["label"]==label and b["status"]=="complete" for b in run["bands"]):
                        continue
                    message = f"Set the filter to {label} while keeping the flake and aperture fixed."
                    if label.endswith("nm"):
                        message += " Enter the filter part number or other edge markings if visible."
                    if not skip_dark:
                        message += " Reopen the shutter for light capture."
                    wait_start = perf_counter()
                    marking = pause(message)
                    filter_prompt_s = perf_counter()-wait_start
                    sleep(.75)
                    verify()
                    attempt = f"{label}-{uuid4().hex[:8]}"
                    band = dict(label=label,status="running",attempt=attempt,filter_marking_operator_recorded=marking or None,
                                filter_prompt_s=filter_prompt_s)
                    run["bands"].append(band)
                    write_json(out/"run.json",run)
                    try:
                        summary.extend(acquire_band(stationary,out,label,reference,rois,band,
                                                    names=names,fixed=args.fixed_profile,
                                                    maximum=maximum,
                                                    light_frames=args.frames,attempt=attempt,flatfields=flatfields,
                                                    optics=run.get("optics"),filter_placement=args.filter_placement,
                                                    native_zero=args.native_zero,quick=args.quick,no_dark=args.no_dark))
                    except ValueError as exc:
                        band.update(status="rejected",reason=str(exc))
                    verify()
                    write_json(out/"run.json",run)
                    write_summary(out/"band-summary.csv",summary)
                    print(label,band["status"],
                          [x["channel"] for x in band.get("channels",[]) if x["quality"]=="passes"],flush=True)
            finally:
                try:
                    run["restored_camera"] = stationary.restore().metadata
                except Exception as exc:
                    run["restore_error"] = str(exc)
                    print("Camera settings restoration could not be verified.",flush=True)
                    raise
        run["unfiltered_start_end"] = unfiltered_check(summary)
        run["status"] = ("complete" if all(any(b["label"]==label and b["status"]=="complete" for b in run["bands"])
                                         for label in labels) else "partial")
    except BaseException as exc:
        run.update(status="stopped",reason=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        write_json(out/"run.json",run)
        if not skip_dark:
            print("If the light was blocked for a dark capture, reopen the shutter manually.",flush=True)
    if run["status"]!="complete":
        print(f"Partial spectrum at {out}. Repeat the same sequence on this placement to resume.",flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
