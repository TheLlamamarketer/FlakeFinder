"""Stationary DS-Fi3 exposure and white-balance tests, plus a saved-RGB simulation."""

import argparse
from itertools import pairwise
from pathlib import Path
import socket
from time import perf_counter

import numpy as np

from .calibration.camera import ConstantSettings, NikonCamera, white_balance_codes
from .calibration.focus_experiment import save_png
from .calibration.images import read_image, write_json
from .calibration.local_output import local_run_path
from .calibration.recover_scan import check_order


def crop(image, box):
    if box is None:
        return image
    x, y, w, h = box
    if min(x, y) < 0 or min(w, h) < 1 or x+w > image.shape[1] or y+h > image.shape[0]:
        raise ValueError("ROI must be inside the frame (X Y WIDTH HEIGHT)")
    return image[y:y+h, x:x+w]


def describe(pixels, flake=None, substrate=None):
    if pixels.ndim != 3 or pixels.shape[2] != 3 or pixels.dtype != np.uint8:
        raise ValueError("Use an 8-bit RGB image")
    flat = pixels.reshape(-1, 3)
    result = dict(mean_rgb=flat.mean(axis=0).tolist(),
                  p99_rgb=np.percentile(flat, 99, axis=0).tolist(),
                  floor_fraction=(flat == 0).mean(axis=0).tolist(),
                  ceiling_fraction=(flat == 255).mean(axis=0).tolist())
    if flake is not None:
        a = crop(pixels, flake).mean(axis=(0, 1))
        b = crop(pixels, substrate).mean(axis=(0, 1))
        result.update(flake_rgb=a.tolist(), substrate_rgb=b.tolist(),
                      contrast_rgb=[float((f-s)/s) if s > 0 else None for f, s in zip(a, b)])
    return result


def wait_for(camera, exposure, rgb):
    deadline = perf_counter()+8
    matches = 0
    while (remaining := deadline-perf_counter()) > 0:
        frame = camera.next_frame(remaining)
        m = frame.metadata
        matches = matches+1 if (m["exposure_mode"] == 2 and m["exposure_us"] == exposure
                                and white_balance_codes(m) == rgb) else 0
        if matches == 3:
            return frame
    raise RuntimeError(f"Frames did not confirm {exposure} us and RGB white balance {rgb}")


def stationary(camera, args, out, result):
    initial = camera.fresh_frame()
    metadata = initial.metadata
    ConstantSettings().check(initial)
    if metadata["color"] != 1:
        raise ValueError("Select RGB24 before running the color test")
    exposure = metadata["exposure_us"]
    rgb = white_balance_codes(metadata)
    result.update(initial_camera=metadata, initial_white_balance_rgb=rgb)
    if args.command == "exposure":
        if not 100 <= exposure <= 1_000_000:
            raise ValueError("Start at a manual exposure within the available restore range")
        settings = [(exposure, rgb), *((round(ms*1000), rgb) for ms in args.ms)]
    else:
        red, blue = args.rb
        if (red, blue) == (rgb[0], rgb[2]):
            raise ValueError("Choose at least one code different from the starting profile")
        settings = [(exposure, rgb), (exposure, (red, rgb[1], blue))]
    changed = False
    path = out/"results.json"
    try:
        for index, (requested_us, requested_rgb) in enumerate(settings):
            if index:
                changed = True
                if args.command == "exposure":
                    camera.set_exposure(requested_us)
                else:
                    camera.set_white_balance(requested_rgb[0], requested_rgb[2])
            frame = wait_for(camera, requested_us, requested_rgb)
            guard = ConstantSettings()
            frames = [frame, *(camera.next_frame() for _ in range(args.frames-1))]
            check_order([frame.metadata for frame in frames])
            rows = []
            for n, frame in enumerate(frames):
                guard.check(frame)
                m = frame.metadata
                if m["exposure_us"] != requested_us or white_balance_codes(m) != requested_rgb:
                    raise RuntimeError("Delivered frame does not match the requested settings")
                if any(m[key] != metadata[key] for key in
                       ("gain", "mode", "color", "width", "height", "roi_left", "roi_top")):
                    raise RuntimeError("Gain or capture geometry changed across settings")
                image_path = f"setting_{index:02d}_frame_{n:02d}.png"
                stats = describe(frame.pixels, args.flake_roi, args.substrate_roi)
                save_png(out/image_path, frame.pixels)
                rows.append(dict(image=image_path, metadata=m, **stats))
            cadence = [1000*(b["metadata"]["received_monotonic_s"]-a["metadata"]["received_monotonic_s"])
                       for a, b in pairwise(rows)]
            result["settings"].append(dict(exposure_us=requested_us, white_balance_rgb=requested_rgb,
                                           median_interval_ms=float(np.median(cadence)), frames=rows))
            write_json(path, result)
            print(f"{requested_us/1000:g} ms, WB {requested_rgb}: "
                  f"first-frame p99 RGB {rows[0]['p99_rgb']}", flush=True)
    finally:
        if changed:
            try:
                if args.command == "exposure":
                    camera.set_exposure(exposure)
                else:
                    camera.set_white_balance(rgb[0], rgb[2])
                result["restored_white_balance_rgb"] = white_balance_codes(wait_for(camera, exposure, rgb).metadata)
                result["restored_exposure_us"] = exposure
            except Exception as exc:
                result["restore_error"] = str(exc)
                print(f"Camera restore failed: {exc}", flush=True)
                if len(result["settings"]) == len(settings):
                    raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="command", required=True)
    for name in ("simulate", "white-balance", "exposure"):
        mode = modes.add_parser(name)
        mode.add_argument("--output-root", type=Path, required=True)
        mode.add_argument("--flake-roi", type=int, nargs=4)
        mode.add_argument("--substrate-roi", type=int, nargs=4)
        if name == "simulate":
            mode.add_argument("image", type=Path)
            mode.add_argument("--rgb", type=float, nargs=3, required=True)
        else:
            mode.add_argument("--objective", type=int, choices=(5, 10, 20, 50, 100), required=True,
                              help="Label for the objective selected by the operator")
            mode.add_argument("--frames", type=int, choices=range(2, 9), default=3)
            mode.add_argument("--confirm-exclusive-control", action="store_true")
            if name == "white-balance":
                mode.add_argument("--rb", type=int, nargs=2, required=True)
            else:
                mode.add_argument("--ms", type=float, nargs="+", required=True)
    args = parser.parse_args()
    if (args.flake_roi is None) != (args.substrate_roi is None):
        parser.error("Supply both ROI boxes or omit both")
    if args.command == "simulate":
        if not all(0 < value <= 8 for value in args.rgb):
            parser.error("Use RGB multipliers greater than zero and at most 8")
        original = read_image(args.image)
        before = describe(original, args.flake_roi, args.substrate_roi)
        simulated = np.clip(np.rint(original*np.array(args.rgb)), 0, 255).astype(np.uint8)
        out = local_run_path("simulated_wb", args.output_root)
        out.mkdir(parents=True)
        save_png(out/"simulated.png", simulated)
        write_json(out/"results.json", dict(source=str(args.image.resolve()), multipliers=args.rgb,
                   original=before, simulated=describe(simulated, args.flake_roi, args.substrate_roi)))
        print(out.resolve())
        return
    if socket.gethostname().casefold() != "bolotin18" or not args.confirm_exclusive_control:
        parser.error("Stationary hardware tests require BOLOTIN18 and exclusive camera control")
    if args.command == "exposure" and (len(args.ms) > 8 or not all(.1 <= ms <= 1000 for ms in args.ms)):
        parser.error("Use up to eight exposures in the range 0.1..1000 ms")
    if args.command == "white-balance" and any(not 0 <= code <= 799 for code in args.rb):
        parser.error("Use R/B codes in 0..799")
    out = local_run_path(args.command, args.output_root)
    out.mkdir(parents=True)
    print(out.resolve(), flush=True)
    result = dict(status="incomplete", objective_operator_selected=args.objective, settings=[])
    try:
        with NikonCamera() as camera:
            stationary(camera, args, out, result)
        result["status"] = "complete"
    except BaseException as exc:
        result.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        write_json(out/"results.json", result)


if __name__ == "__main__":
    main()
