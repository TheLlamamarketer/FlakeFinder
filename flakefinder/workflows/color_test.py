"""Stationary DS-Fi3 exposure and white-balance tests, plus a saved-RGB simulation."""

import argparse
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path
from shutil import disk_usage
import socket
from time import perf_counter, sleep
from types import SimpleNamespace

import numpy as np

from flakefinder.hardware.camera import ConstantSettings, NikonCamera, processing_codes, white_balance_codes
from flakefinder.workflows.focus_experiment import log_energy, save_png
from flakefinder.imaging.images import frame_pair, read_image, write_json, write_tiff
from flakefinder.storage.local_output import local_run_path
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.workflows.recover_scan import check_order


def crop(image, box):
    if box is None:
        return image
    x, y, w, h = box
    if min(x, y) < 0 or min(w, h) < 1 or x+w > image.shape[1] or y+h > image.shape[0]:
        raise ValueError("ROI must be inside the frame (X Y WIDTH HEIGHT)")
    return image[y:y+h, x:x+w]


def describe(pixels, flake=None, substrate=None):
    if pixels.ndim != 3 or pixels.shape[2] != 3 or pixels.dtype not in (np.uint8, np.uint16):
        raise ValueError("Use an 8-bit or 16-bit RGB image")
    flat = pixels.reshape(-1, 3)
    result = dict(mean_rgb=flat.mean(axis=0).tolist(),
                  p99_rgb=np.percentile(flat, 99, axis=0).tolist(),
                  floor_fraction=(flat == 0).mean(axis=0).tolist(),
                  ceiling_fraction=(flat == np.iinfo(pixels.dtype).max).mean(axis=0).tolist())
    if flake is not None:
        fg, bg = crop(pixels, flake), crop(pixels, substrate)
        a, b = fg.mean(axis=(0, 1)), bg.mean(axis=(0, 1))
        noise = np.sqrt((fg.var(axis=(0, 1)) + bg.var(axis=(0, 1)))/2)
        result.update(flake_rgb=a.tolist(), substrate_rgb=b.tolist(),
                      contrast_rgb=[float((f-s)/s) if s > 0 else None for f, s in zip(a, b)],
                      pooled_roi_cnr_rgb=[float((f-s)/n) if n > 0 else None
                                         for f, s, n in zip(a, b, noise)])
    return result


def wait_for(camera, exposure, rgb, gain):
    deadline = perf_counter()+8
    matches = 0
    while (remaining := deadline-perf_counter()) > 0:
        frame = camera.next_frame(remaining)
        m = frame.metadata
        matches = matches+1 if (m["exposure_mode"] == 2 and m["exposure_us"] == exposure
                                and m["gain"] == gain and white_balance_codes(m) == rgb) else 0
        if matches == 3:
            return frame
    raise RuntimeError(f"Frames did not confirm {exposure} us, gain {gain} and WB {rgb}")


def sample_stats(pixels, args):
    stats = describe(pixels, args.flake_roi, args.substrate_roi)
    roi = crop(pixels, args.stats_roi)
    stats["roi_mean_rgb"] = roi.mean(axis=(0, 1)).tolist()
    stats["roi_p99_rgb"] = np.percentile(roi.reshape(-1, 3), 99, axis=0).tolist()
    stats["roi_ceiling_fraction"] = (roi == np.iinfo(roi.dtype).max).mean(axis=(0, 1)).tolist()
    stats["roi_floor_fraction"] = (roi == 0).mean(axis=(0, 1)).tolist()
    stats["tile_mean_rgb"] = [[cell.mean(axis=(0, 1)).tolist() for cell in np.array_split(line, 5, axis=1)]
                              for line in np.array_split(pixels, 5)]
    return stats


# DSCamFeature.h, ECamPresetsId. These are scene codes in CAM_ImageInfo.
SCENE_PRESETS = {"default": 0, "wafer-ic": 16, "linear": 80}


def white_balance_settings(args, rgb):
    if args.rb is not None:
        red_codes, blue_codes = ([args.rb[0]], [args.rb[1]])
    else:
        red_codes, blue_codes = (args.red_codes or [], args.blue_codes or [])
    settings = [(red, rgb[1], rgb[2]) for red in dict.fromkeys(red_codes) if red != rgb[0]]
    settings.extend((rgb[0], rgb[1], blue) for blue in dict.fromkeys(blue_codes) if blue != rgb[2])
    if not settings:
        raise ValueError("Choose at least one code different from the starting profile")
    return settings


def check_requested_profile(metadata, args, result):
    expected = getattr(args, "expect_scene", None)
    scene = processing_codes(metadata)["scene"]
    if expected is not None:
        result["expected_scene"] = expected
        result["initial_scene_code"] = scene
        if scene != SCENE_PRESETS[expected]:
            raise RuntimeError(f"Expected {expected} scene code {SCENE_PRESETS[expected]}, received {scene}")
    expected_ms = getattr(args, "expect_ms", None)
    for label, wanted, actual in (
            ("WB", getattr(args, "expect_wb", None), white_balance_codes(metadata)),
            ("gain", getattr(args, "expect_gain", None), metadata["gain"]),
            ("exposure (us)", None if expected_ms is None else round(expected_ms * 1000), metadata["exposure_us"])):
        if wanted is not None and wanted != actual:
            raise RuntimeError(f"Expected delivered {label} {wanted}, received {actual}")


def stationary(camera, args, out, result):
    initial = camera.fresh_frame()
    metadata = initial.metadata
    ConstantSettings().check(initial)
    if metadata["color"] != 1:
        raise ValueError("Select RGB24 before running the color test")
    check_requested_profile(metadata, args, result)
    exposure = metadata["exposure_us"]
    gain = metadata["gain"]
    rgb = white_balance_codes(metadata)
    result.setdefault("initial_camera", metadata)
    result.setdefault("initial_white_balance_rgb", rgb)
    settings = [(exposure, rgb, gain)]
    if args.command == "exposure":
        if not 100 <= exposure <= 1_000_000:
            raise ValueError("Start at a manual exposure within the available restore range")
        settings.extend((round(ms*1000), rgb, gain) for ms in args.ms)
    elif args.command == "white-balance":
        settings.extend((exposure, code, gain) for code in white_balance_settings(args, rgb))
    elif args.command == "gain":
        settings.extend((exposure, rgb, code) for code in args.codes)
    elif args.command == "one-push":
        settings.append((exposure, None, gain))
    if getattr(args, "return_baseline", False):
        settings.append(settings[0])
    changed = False
    completed = False
    path = out/"results.json"
    try:
        offset = len(result["settings"])
        for index, (requested_us, requested_rgb, requested_gain) in enumerate(settings):
            from flakefinder.runtime import checkpoint
            checkpoint('before stationary camera setting group')
            if index:
                changed = True
                if args.command == "exposure":
                    camera.set_exposure(requested_us)
                elif args.command == "white-balance":
                    camera.set_white_balance(requested_rgb[0], requested_rgb[2])
                elif args.command == "gain":
                    camera.set_gain(requested_gain)
                else:
                    camera.one_push_white_balance()
            frame = (camera.next_frame() if requested_rgb is None else
                     wait_for(camera, requested_us, requested_rgb, requested_gain))
            guard = ConstantSettings()
            frames = [frame]
            for _ in range(args.frames-1):
                if args.interval:
                    sleep(args.interval)
                    frames.append(camera.fresh_frame())
                else:
                    frames.append(camera.next_frame())
            check_order([frame.metadata for frame in frames])
            rows = []
            for n, frame in enumerate(frames):
                if requested_rgb is not None:
                    guard.check(frame)
                m = frame.metadata
                if (m["exposure_us"] != requested_us or m["exposure_mode"] != 2 or m["trigger_mode"] != 0
                        or m["gain"] != requested_gain
                        or (requested_rgb is not None and white_balance_codes(m) != requested_rgb)):
                    raise RuntimeError("Delivered frame does not match the requested settings")
                if any(m[key] != metadata[key] for key in
                       ("mode", "color", "width", "height", "roi_left", "roi_top")):
                    raise RuntimeError("Capture geometry changed across settings")
                if processing_codes(m) != processing_codes(metadata):
                    raise RuntimeError("Camera processing codes changed across settings")
                image_path = f"setting_{index+offset:02d}_frame_{n:02d}.tif"
                stats = sample_stats(frame.pixels, args)
                write_tiff(out/image_path,frame.pixels,m)
                rows.append(dict(image=image_path, metadata=m, white_balance_rgb=white_balance_codes(m),
                                 processing=processing_codes(m), **stats))
            cadence = [1000*(b["metadata"]["received_monotonic_s"]-a["metadata"]["received_monotonic_s"])
                       for a, b in pairwise(rows)]
            noise = [np.std(crop(b.pixels, args.stats_roi).astype(np.float32)
                            - crop(a.pixels, args.stats_roi), axis=(0, 1))/np.sqrt(2)
                     for a, b in pairwise(frames)]
            result["settings"].append(dict(exposure_us=requested_us, white_balance_rgb=requested_rgb,
                                           gain=requested_gain, temporal_pair_noise_dn=np.median(noise, axis=0).tolist(),
                                           median_interval_ms=float(np.median(cadence)), frames=rows))
            write_json(path, result)
            print(f"{requested_us/1000:g} ms, WB {requested_rgb}: "
                  f"first-frame p99 RGB {rows[0]['p99_rgb']}", flush=True)
        completed = True
    finally:
        if changed:
            try:
                if args.command == "exposure":
                    camera.set_exposure(exposure)
                elif args.command == "gain":
                    camera.set_gain(gain)
                else:
                    camera.set_white_balance(rgb[0], rgb[2])
                restored = wait_for(camera, exposure, rgb, gain)
                result["restored_white_balance_rgb"] = white_balance_codes(restored.metadata)
                result["restored_exposure_us"] = exposure
                result["restored_gain"] = gain
            except Exception as exc:
                result["restore_error"] = str(exc)
                print(f"Camera restore failed: {exc}", flush=True)
                if completed:
                    raise


def stability(camera, args, out, result, pending=None):
    """Measure one stream while retaining a bounded number of full RGB images."""
    rows = []
    group = dict(frames=rows, settings_consistent=True, frame_order_consistent=True)
    index = len(result["settings"])
    result["settings"].append(group)
    guard = ConstantSettings()
    start = perf_counter()
    previous = None
    frame = camera.fresh_frame()
    while True:
        metadata = frame.metadata
        try:
            guard.check(frame)
            if metadata["color"] != 1:
                raise RuntimeError("Select RGB24 before running the color test")
        except RuntimeError:
            group.update(settings_consistent=False, rejected_frame=metadata)
            raise
        if rows:
            try:
                check_order([rows[-1]["metadata"], metadata])
            except RuntimeError:
                group.update(frame_order_consistent=False, rejected_frame=metadata)
                raise
        if not rows:
            check_requested_profile(metadata, args, result)
            group.update(exposure_us=metadata["exposure_us"], gain=metadata["gain"],
                         white_balance_rgb=white_balance_codes(metadata))
            result.setdefault("initial_camera", metadata)
            result.setdefault("initial_white_balance_rgb", group["white_balance_rgb"])
        ceiling = np.iinfo(frame.pixels.dtype).max
        roi = crop(frame.pixels, args.stats_roi)
        means = roi.mean(axis=(0, 1)).tolist()
        clipped = (roi == ceiling).mean(axis=(0, 1)).tolist()
        row = dict(metadata=metadata, white_balance_rgb=white_balance_codes(metadata),
                   processing=processing_codes(metadata), roi_mean_rgb=means,
                   roi_floor_fraction=(roi == 0).mean(axis=(0, 1)).tolist(),
                   roi_ceiling_fraction=clipped, elapsed_s=perf_counter()-start)
        current = roi.astype(np.float32)
        if previous is not None:
            row["pair_noise_dn"] = (np.std(current-previous, axis=(0, 1))/np.sqrt(2)).tolist()
        previous = current
        rows.append(row)
        finished = (len(rows) >= args.frames if args.duration is None
                    else len(rows) >= 2 and row["elapsed_s"] >= args.duration)
        if len(rows) == 1 or len(rows) % args.save_every == 0 or finished:
            row["image"] = f"stream_{index:02d}_frame_{len(rows):04d}.tif"
            if pending is None:
                write_tiff(out/row["image"],frame.pixels,metadata)
                write_json(out/"results.json", result)
            else:
                pending.append(frame.pixels)
        if finished:
            break
        if args.interval:
            remaining = args.interval
            if args.duration is not None:
                remaining = min(remaining, max(0., args.duration-row["elapsed_s"]))
            sleep(remaining)
        from flakefinder.runtime import checkpoint
        checkpoint('before stationary observation')
        frame = camera.next_frame()

    levels = np.array([row["roi_mean_rgb"] for row in rows])
    times = [row["metadata"]["received_monotonic_s"] for row in rows]
    elapsed = times[-1]-times[0]
    delta = levels[-1]-levels[0]
    group.update(frame_count=len(rows), elapsed_s=elapsed, first_to_last_rgb_dn=delta.tolist(),
                 first_to_last_rgb_pct=[float(100*d/v) if v else None for d, v in zip(delta, levels[0])],
                 peak_to_peak_rgb_pct=[float(100*d/v) if v else None
                                      for d, v in zip(np.ptp(levels, axis=0), np.median(levels, axis=0))],
                 temporal_std_rgb_dn=levels.std(axis=0).tolist(),
                 drift_rgb_dn_per_min=(np.polyfit(np.subtract(times, times[0])/60, levels, 1)[0].tolist()
                                       if elapsed > 0 else None),
                 median_interval_ms=float(1000*np.median(np.diff(times))),
                 temporal_pair_noise_dn=np.median([row["pair_noise_dn"] for row in rows[1:]], axis=0).tolist(),
                 max_clipped_rgb_fraction=np.max([row["roi_ceiling_fraction"] for row in rows], axis=0).tolist())


def burst_noise(pixels, box, times):
    rois = [crop(p,box).astype(np.float32) for p in pixels]
    lags, averages = [], []
    for n in (1,2,4,8):
        if len(rois)>n:
            statistics = []
            for a,b in zip(rois,rois[n:]):
                delta = b-a
                statistics.append((delta.std(axis=(0,1)),delta.mean(axis=(0,1))))
            lags.append(dict(lag_frames=n, median_lag_ms=float(1000*np.median(times[n:]-times[:-n])),
                             median_difference_std_dn=np.median([std for std,_ in statistics],axis=0).tolist(),
                             signed_mean_difference_dn=np.mean([mean for _,mean in statistics],axis=0).tolist()))
        blocks = [frame_pair(a,b)[0] for a,b in zip(rois[::2],rois[1::2])] if n==2 else [
            rois[i] if n==1 else np.mean(rois[i:i+n],axis=0) for i in range(0,len(rois)-n+1,n)]
        if len(blocks)>=2:
            differences = [(b-a).std(axis=(0,1)) for a,b in zip(blocks[::2],blocks[1::2])]
            noise = np.median(differences,axis=0)/np.sqrt(2)
            averages.append(dict(frames_per_average=n, nonoverlapping_block_pairs=len(differences), noise_dn=noise.tolist()))
    return dict(lags=lags, averaging=averages,
                averaging_method="Spatial SD of paired nonoverlapping block-mean differences divided by sqrt(2)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="command", required=True)
    for name in ("simulate", "analyze", "replay-stack", "review",
                 "white-balance", "exposure", "gain", "one-push", "stability", "noise-burst", "dark", "flat"):
        mode = modes.add_parser(name)
        mode.add_argument("--output-root", type=Path, required=True)
        mode.add_argument("--flake-roi", type=int, nargs=4)
        mode.add_argument("--substrate-roi", type=int, nargs=4)
        if name in ("simulate", "analyze", "replay-stack", "review"):
            mode.add_argument("image", type=Path)
            if name == "simulate":
                mode.add_argument("--rgb", type=float, nargs=3, required=True)
            else:
                mode.add_argument("--stats-roi", type=int, nargs=4)
            if name == "analyze":
                mode.add_argument("--dark", type=Path)
            if name == "replay-stack":
                mode.add_argument("--log-sigmas", type=float, nargs="+")
        else:
            mode.add_argument("--objective", type=int, choices=(5, 10, 20, 50, 100), required=True,
                              help="Label for the objective selected by the operator")
            if name == "stability":
                length = mode.add_mutually_exclusive_group()
                length.add_argument("--frames", type=int, default=120)
                length.add_argument("--duration", type=float, help="Seconds of per-stream sampling")
                mode.add_argument("--save-every", type=int, default=30, help="Keep first, last and every Nth RGB frame")
            elif name == "noise-burst":
                mode.add_argument("--frames", type=int, choices=range(20,129), default=64, metavar="20–128")
                mode.set_defaults(duration=None, save_every=1)
            elif name in ("white-balance", "exposure", "dark"):
                mode.add_argument("--frames", type=int, choices=range(2, 17), default=3, metavar="2–16")
            else:
                mode.add_argument("--frames", type=int, choices=range(2, 9), default=3)
            mode.add_argument("--confirm-exclusive-control", action="store_true")
            mode.add_argument("--stats-roi", type=int, nargs=4)
            mode.add_argument("--illumination", help="Operator record of illuminator, power and aperture")
            mode.add_argument("--pose", type=float, nargs=4, metavar=("X_MM", "Y_MM", "Z_UM", "R_DEG"))
            mode.add_argument("--rotation-code", type=int, help="Unit code accompanying the rotary readback")
            mode.add_argument("--gamma-record", help="Gamma or other external processing displayed by the operator")
            mode.add_argument("--interval", type=float, default=0., help="Seconds between retained samples")
            if name == "white-balance":
                mode.add_argument("--rb", type=int, nargs=2, help="One red code and one blue code, tested separately")
                mode.add_argument("--red-codes", type=int, nargs="+")
                mode.add_argument("--blue-codes", type=int, nargs="+")
            elif name == "exposure":
                mode.add_argument("--ms", type=float, nargs="+", required=True)
            mode.add_argument("--expect-scene", choices=SCENE_PRESETS,
                              help="Require the scene preset in delivered metadata")
            mode.add_argument("--expect-wb", type=int, nargs=3)
            mode.add_argument("--expect-gain", type=int)
            mode.add_argument("--expect-ms", type=float)
            if name in ("white-balance", "exposure"):
                mode.add_argument("--return-baseline", action="store_true",
                                  help="Save a final burst at the starting settings")
            if name == "gain":
                mode.add_argument("--codes", type=int, nargs="+", required=True)
            elif name == "stability":
                mode.add_argument("--reopen", action="store_true")
    args = parser.parse_args(argv)
    if getattr(args, "expect_wb", None) is not None:
        args.expect_wb = tuple(args.expect_wb)
    if args.command == "noise-burst" and (args.stats_roi is None or args.interval != 0):
        parser.error("Use --stats-roi on a uniform patch and continuous delivery for noise-burst")
    if (args.flake_roi is None) != (args.substrate_roi is None):
        parser.error("Supply both ROI boxes or omit both")
    if args.command == "review":
        from flakefinder.analysis.evidence_plots import color_figures
        source = args.image / "results.json" if args.image.is_dir() else args.image
        out = local_run_path("color_figures", args.output_root)
        out.mkdir(parents=True)
        color_figures(source, out, read_recipe(source))
        print(out.resolve())
        return
    if args.command in ("analyze", "replay-stack"):
        out = local_run_path(args.command, args.output_root)
        out.mkdir(parents=True)
        if args.command == "analyze":
            image = read_image(args.image)
            result = sample_stats(image, args)
            if args.dark:
                dark = read_image(args.dark)
                if image.shape != dark.shape or image.dtype != dark.dtype:
                    raise ValueError("Dark and illuminated images must share shape and bit depth")
                result["dark_source"] = str(args.dark.resolve())
                result["dark"] = sample_stats(dark, args)
                result["dark_subtracted_roi_mean_dn"] = (np.array(result["roi_mean_rgb"]) -
                    result["dark"]["roi_mean_rgb"]).tolist()
        else:
            journal = read_recipe(args.image)
            if args.log_sigmas and not all(0 < sigma <= 10 for sigma in args.log_sigmas):
                parser.error("Use positive LoG sigma values up to 10 pixels")
            result = dict(frames=[])
            for row in journal.get("frames", journal.get("rows", [])):
                full = row.get("full_frame_path") or row.get("full_path") or row.get("full_image")
                roi = row.get("roi_path") or row.get("roi_image") or row.get("path")
                path = full or roi
                if not path:
                    continue
                pixels = read_image(args.image.parent/path)
                options = args
                if not args.stats_roi and full and journal.get("roi_xywh"):
                    options = SimpleNamespace(**{**vars(args), "stats_roi": journal["roi_xywh"]})
                analyzed = dict(record=row, region="full" if full else "stored ROI", **sample_stats(pixels, options))
                if args.log_sigmas:
                    roi = crop(pixels, options.stats_roi)
                    analyzed["offline_log_energy"] = {str(sigma): log_energy(roi, sigma) for sigma in args.log_sigmas}
                result["frames"].append(analyzed)
            if not result["frames"]:
                raise ValueError("The journal has no saved image paths")
        write_json(out/"results.json", dict(source=str(args.image.resolve()), **result))
        print(out.resolve())
        return
    if args.command == "simulate":
        if not all(0 < value <= 8 for value in args.rgb):
            parser.error("Use RGB multipliers greater than zero and at most 8")
        original = read_image(args.image)
        if original.dtype != np.uint8:
            parser.error("The saved-RGB multiplier simulation requires an 8-bit image")
        before = describe(original, args.flake_roi, args.substrate_roi)
        simulated = np.clip(np.rint(original*np.array(args.rgb)), 0, 255).astype(np.uint8)
        out = local_run_path("simulated_wb", args.output_root)
        out.mkdir(parents=True)
        save_png(out/"simulated.png", simulated)
        write_json(out/"results.json", dict(source=str(args.image.resolve()), multipliers=args.rgb,
                   original=before, simulated=describe(simulated, args.flake_roi, args.substrate_roi)))
        print(out.resolve())
        return
    if args.command == "exposure" and (len(args.ms) > 8 or not all(.1 <= ms <= 1000 for ms in args.ms)):
        parser.error("Use up to eight exposures in the range 0.1..1000 ms")
    if args.command == "white-balance":
        sweep = (args.red_codes or []) + (args.blue_codes or [])
        if (args.rb is None) == (not sweep):
            parser.error("Supply --rb or a --red-codes/--blue-codes sweep")
        if max(len(args.red_codes or []), len(args.blue_codes or [])) > 5:
            parser.error("Use at most five codes per channel")
        if any(not 0 <= code <= 799 for code in (args.rb or sweep)):
            parser.error("Use R/B codes in 0..799")
    if args.command == "gain" and (len(args.codes) > 4 or not all(100 <= code <= 6400 for code in args.codes)):
        parser.error("Use up to four gain codes in 100..6400")
    if not 0 <= args.interval <= 60:
        parser.error("Use an interval in 0..60 seconds")
    if args.command == "stability" and (
            not 2 <= args.frames <= 10000 or args.save_every < 1
            or (args.duration is not None and not .01 <= args.duration <= 1800)):
        parser.error("Use 2..10000 frames or a duration of 0.01..1800 s, and a positive --save-every")
    if socket.gethostname().casefold() != "bolotin18" or not args.confirm_exclusive_control:
        parser.error("Stationary hardware tests require BOLOTIN18 and exclusive camera control")
    out = local_run_path(args.command, args.output_root)
    out.mkdir(parents=True)
    print(out.resolve(), flush=True)
    result = dict(status="incomplete", started_utc=datetime.now(timezone.utc).isoformat(),
                  test=args.command, objective_operator_selected=args.objective, settings=[],
                  illumination_operator_recorded=args.illumination, xyzr_operator_recorded=args.pose,
                  rotation_unit_code=args.rotation_code,
                  gamma_operator_recorded=args.gamma_record, stats_roi=args.stats_roi)
    try:
        acquire = stability if args.command == "stability" else stationary
        if args.command == "stability" and args.duration is None:
            saved_frames = min(args.frames, args.frames//args.save_every + 2)
            if disk_usage(out).free < saved_frames*(2880*2048*3+1024**2)+128*1024**2:
                raise RuntimeError("Insufficient local disk space for the retained stability frames")
        if args.command == "noise-burst":
            if disk_usage(out).free < args.frames*(2880*2048*3+1024**2)+128*1024**2:
                raise RuntimeError("Insufficient local disk space for the original RGB burst")
            pending = []
            try:
                with NikonCamera() as camera:
                    stability(camera,args,out,result,pending=pending)
            finally:
                rows = result["settings"][0]["frames"] if result["settings"] else []
                for row,pixels in zip(rows,pending):
                    write_tiff(out/row["image"],pixels,row["metadata"])
            times = np.array([row["metadata"]["received_monotonic_s"] for row in rows])
            result["noise_burst"] = burst_noise(pending,args.stats_roi,times)
        else:
            with NikonCamera() as camera:
                acquire(camera, args, out, result)
        if getattr(args, "reopen", False):
            with NikonCamera() as camera:
                acquire(camera, args, out, result)
            before, after = [entry["frames"][0] for entry in result["settings"]]
            keys = ("exposure_us", "gain", "exposure_mode", "trigger_mode", "width", "height",
                    "roi_left", "roi_top", "mode", "color")
            result["reopened_profile_matches"] = (
                all(before["metadata"][key] == after["metadata"][key] for key in keys)
                and before["white_balance_rgb"] == after["white_balance_rgb"]
                and before["processing"] == after["processing"])
        if args.command == "exposure":
            result["exposure_response"] = exposure_response(result["settings"])
        if args.command in ("dark", "flat"):
            frames = result["settings"][0]["frames"]
            tiles = np.mean([row["tile_mean_rgb"] for row in frames], axis=0)
            result["mean_tile_rgb_dn"] = tiles.tolist()
            if args.command == "flat":
                mean = tiles.mean(axis=(0, 1))
                result["tile_peak_to_peak_pct_rgb"] = [float(100*d/m) if m else None
                                                        for d, m in zip(np.ptp(tiles.reshape(-1, 3), axis=0), mean)]
        result["status"] = "complete"
    except BaseException as exc:
        result.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        write_json(out/"results.json", result)


def exposure_response(settings):
    """Fit the delivered DN response only over distinct, unclipped exposures."""
    fits = []
    for channel in range(3):
        groups = {}
        for setting in settings:
            for row in setting["frames"]:
                if row["roi_ceiling_fraction"][channel] < .001 and row["roi_floor_fraction"][channel] < .01:
                    groups.setdefault(setting["exposure_us"]/1000, []).append(row["roi_mean_rgb"][channel])
        t = sorted(groups)
        if len(t) < 3:
            fits.append(dict(exposures_ms=t, status="insufficient_unclipped_levels"))
            continue
        y = np.array([np.mean(groups[ms]) for ms in t])
        slope, intercept = np.polyfit(t, y, 1)
        fits.append(dict(exposures_ms=t, mean_dn=y.tolist(), slope_dn_per_ms=float(slope),
                         fitted_intercept_dn=float(intercept),
                         residual_dn=(y - (slope*np.array(t)+intercept)).tolist()))
    return fits


if __name__ == "__main__":
    main()
