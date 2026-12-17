"""Run bounded single-site optical experiments through the attended service."""
import argparse
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import subprocess
import time
from types import SimpleNamespace
import uuid

import numpy as np

from flakefinder.calibration.config import MotionSettings, NIKON_Z_UNITS_PER_UM as SCALE
from flakefinder.calibration.map_recipe import XY_TOL_MM
from flakefinder.hardware.camera import (MAX_EXPOSURE_US, ConstantSettings, NikonCamera, first_scene_frame,
    processing_codes, verified_exposure, white_balance_codes)
from flakefinder.hardware.motion import TangoXY, verify_tango_port
from flakefinder.hardware.optics import aperture_limits, apply_bd_preset, imaging_optics, set_aperture
from flakefinder.hardware.z_diagnostics import read_property
from flakefinder.imaging.focus import estimate_focus
from flakefinder.imaging.flatfield import FlatFields
from flakefinder.imaging.images import require_scan_tiff, write_json, write_tiff
from flakefinder.runtime import attended, checkpoint, event, observed, operator_input, progress
from flakefinder.workflows.focus_experiment import collect, log_energy, read_active_objective, real_z, validate
from flakefinder.workflows.friday import check_pose, read_pose
from flakefinder.workspace import roots

OFFSETS = (-.6, -.3, .3, .6)
CLEARANCE = 2.45
FILTER_SEQUENCE = [("white-before", 2., "broadband"), ("green-560", 2., "560-nm"),
                   ("white-after", 2., "broadband")]
PLANS = {
    "transfer": [("cross-2p0", 2., "broadband")],
    "layers": [(f"{i:02d}-aperture-{v:.1f}", v, "broadband")
               for i, v in enumerate((1.2, 1.6, 2., 2.4, 1.2), 1)],
    "diffraction": [(f"aperture-{v:.1f}", v, "broadband") for v in (1.2, 2., 2.4)],
    "filtered": FILTER_SEQUENCE,
    "filtered-cross": FILTER_SEQUENCE,
    "bf-df": [("brightfield", None, "broadband"), ("darkfield", None, "darkfield")],
}

EXTRA_PLANS = {
    "surface-verify": PLANS["transfer"],
    "aperture-cross": PLANS["layers"],
    "bf-df-stack": PLANS["bf-df"],
    "wide-defocus": (),
    "objective-transfer": (),
    "flatfield": (),
}
MODE_PAIRS = ("bf-df", "bf-df-stack")
APERTURE_SERIES = ("layers", "diffraction", "aperture-cross", "wide-defocus")


def aperture_value(text):
    if str(text).lower() == "max":
        return "max"
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use an aperture opening in mm or max") from exc
    if not np.isfinite(value) or value <= 0 or abs(value * 10 - round(value * 10)) > 1e-8:
        raise argparse.ArgumentTypeError("Aperture must be positive in 0.1 mm increments")
    return value


def aperture_list(text):
    return "full" if text.lower() == "full" else [aperture_value(value) for value in text.split(",")]


def aperture_sequence(selection, limits, *, return_reference=False):
    lo, hi = limits
    if selection == "full":
        start = 1.2 if lo <= 1.2 <= hi else lo
        raw_start, raw_max = round(start * 10), round(hi * 10)
        values = [value / 10 for value in range(raw_start, raw_max+1, 4)] + [hi]
    else:
        values = [hi if value == "max" else value for value in selection]
    unique = list(dict.fromkeys(values))
    if any(not lo <= value <= hi for value in unique):
        raise ValueError(f"Requested aperture outside measured limits {lo:g} to {hi:g} mm")
    return unique + [unique[0]] if return_reference and len(unique) > 1 else unique


def make_plan(args, limits=None):
    if args.experiment == "objective-transfer":
        if getattr(args,"transfer_20_50",False):
            values = (50,20,50)
        else:
            values = (20, 50, 100, 50) if args.mount == "flake-chip" else (5, 10, 20, 50, 100, 50)
        return [(f"{i:02d}-objective-{mag}", None, "broadband") for i, mag in enumerate(values, 1)]
    if args.experiment in ("filtered", "filtered-cross") and args.filter_nm is not None:
        wavelength = args.filter_nm
        return [("white-before", args.aperture, "broadband"),
                (f"filter-{wavelength}", args.aperture, f"{wavelength}-nm"),
                ("white-after", args.aperture, "broadband")]
    source = PLANS.get(args.experiment, EXTRA_PLANS.get(args.experiment))
    if args.apertures is not None:
        if limits is None:
            return []
        values = aperture_sequence(args.apertures, limits, return_reference=args.experiment in
                                   ("layers", "aperture-cross"))
        return [(f"{i:02d}-aperture-{value:g}", value, "broadband") for i, value in enumerate(values, 1)]
    if args.aperture is not None:
        return [(key, args.aperture, band) for key, _, band in source]
    return source



def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("experiment", choices=(*PLANS, *EXTRA_PLANS))
    p.add_argument("site", help="Stable site ID for resume")
    p.add_argument("--campaign", default="2026-12-09")
    p.add_argument("--aperture", type=aperture_value, help="Filtered aperture in mm or max")
    p.add_argument("--apertures", type=aperture_list, help="full or a comma-separated sequence of mm values and max")
    p.add_argument("--automatic-iris", action="store_true",
                   help="Verify and change the mounted epi iris automatically for 20x layers or diffraction")
    p.add_argument("--target", choices=("cross", "flake"))
    p.add_argument("--filter-nm", type=int)
    p.add_argument("--specimen", help="Stable physical specimen ID")
    p.add_argument("--mounting-id", help="Operator label for an unregistered physical mounting")
    p.add_argument("--oxide-nm", type=float, help="Oxide thickness from the physical specimen record")
    p.add_argument("--oxide-source", choices=("nominal","confirmed"))
    p.add_argument("--burst-seconds", type=int, choices=(10, 30, 60), help="High-SNR capture at first and widest layers conditions")
    p.add_argument("--burst-all", action="store_true", help="Capture high-SNR bursts at every aperture")
    p.add_argument("--burst-post-focus", action="store_true", help="Measure focus again after each selected burst")
    p.add_argument("--burst-frames", type=int, help="Optional frame limit per high-SNR capture")
    p.add_argument("--burst-fps", type=float, help="Accepted frame rate cap (default 2; 0 allows bounded backpressure)")
    p.add_argument("--burst-save-every", type=int, help="Compute moments on every frame, retain every Nth original")
    p.add_argument("--burst-tiff-level", type=int, choices=(1,5), help="ZSTD level (default 1 for stationary bursts)")
    p.add_argument("--burst-roi", type=int, nargs=4, metavar=("X", "Y", "W", "H"), help="Retain a native crop instead of the full sensor")
    p.add_argument("--focus-roi", type=int, nargs=4, metavar=("X", "Y", "W", "H"),
                   help="Native region for the focus bracket in a 20x layers series")
    p.add_argument("--exposure-roi", type=int, nargs=4, action="append", metavar=("X", "Y", "W", "H"),
                   help="Important native pixel region to protect during exposure selection")
    p.add_argument("--fixed-exposure", action="store_true", help="Match the first condition's delivered exposure across apertures")
    p.add_argument("--independent-focus", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--defocus-half", type=float, help="Science stack half-range in micrometers for diffraction")
    p.add_argument("--shorten-defocus", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--fast-focus", action="store_true", help="Try a sparse 20× crop bracket before the full bracket")
    p.add_argument("--transfer-20-50",action="store_true",help="Measure a 50× → 20× → 50× brightfield transfer")
    p.add_argument("--automatic-objectives", action="store_true",
                   help="Switch objectives for a verified stationary 50x to 20x to 50x transfer")
    p.add_argument("--objective", type=int, choices=(5, 10, 20, 50, 100))
    p.add_argument("--mount", help="Mounting record name from research-init")
    p.add_argument("--verified-z-range", type=float, nargs=2, metavar=("MIN_UM", "MAX_UM"),
                   help="Reuse a checked Z interval on the current bare-chip setup at 50x")
    p.add_argument("--dry-run", action="store_true", help="Plan only, with no writes or hardware")
    return p


def check_id(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", value):
        raise ValueError(f"Invalid campaign or site ID: {value!r}")


def campaign_path(campaign):
    check_id(campaign)
    root = roots()["data"]
    if root.parent == root:
        raise ValueError("Configure a local acquisition directory below the drive root")
    return root / "research" / campaign


def read(path):
    return json.loads(path.read_bytes())


def repository_revision():
    root = Path(__file__).resolve().parents[2]
    try:
        version = subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True,
                                          stderr=subprocess.DEVNULL,timeout=4).strip()
        changed = subprocess.check_output(["git","status","--porcelain"],cwd=root,text=True,
                                          stderr=subprocess.DEVNULL,timeout=4)
    except (OSError,subprocess.SubprocessError):
        return dict(commit=None,working_tree_dirty=None)
    return dict(commit=version,working_tree_dirty=bool(changed))


def pending(plan, manifest):
    return [s for s in plan if manifest["steps"].get(s[0], {}).get("status") != "complete"]


def wait_for_setup(message):
    if operator_input(message + "\nPress Enter after changing the setup, or enter q to stop.").strip().casefold() == "q":
        raise RuntimeError("Operator declined this step")


@contextmanager
def instruments(magnification, *, with_camera=False, with_xy=False):
    cfg = MotionSettings()
    verify_tango_port(cfg.xy_port)
    limits = SimpleNamespace(z_min=None, z_max=None, tolerance=.02, command_units_per_um=SCALE,
                             timeout=10., settle=.1)
    with real_z(limits, connect=True) as z, TangoXY(cfg) as xy:
        def verify():
            owner = z.owner
            actual = read_active_objective(owner)
            if ((magnification is not None and actual[1] != magnification) or read_property(owner.Device, "Connected") != 1
                    or read_property(owner, "IsLocked") != 0
                    or read_property(owner.Nosepiece, "IsInterlockEnabled") != 1
                    or read_property(owner.Nosepiece, "IsNosepieceControlError") != 0
                    or read_property(z.drive, "IsMounted") != 1):
                raise RuntimeError("Nikon objective, lock, interlock or Z-drive check failed")
            return actual

        def pose():
            current = read_pose(xy, z, verify)
            if not np.isfinite([*current["stage_mm"], current["z_um"], current["stage_rotation_deg"]]).all():
                raise RuntimeError("Nonfinite stage readback")
            return current

        verify()
        with (NikonCamera() if with_camera else nullcontext()) as camera:
            hardware = (camera, z, pose, verify)
            yield (*hardware, xy) if with_xy else hardware


def check_xy(actual, initial):
    check_pose(actual, {**initial, "z_um": actual["z_um"]})


def centered_roi(frame, side):
    h, w = frame.pixels.shape[:2]
    side = min(side, w, h)
    return [(w-side)//2, (h-side)//2, side, side]


def crop(image, box):
    x, y, w, h = box
    return image[y:y+h, x:x+w]


def rounded_height(z):
    return round(z*SCALE)/SCALE


def focus_height(journal):
    focus = journal["focus"][journal["selected_focus_curve"]]
    if (journal["status"] != "complete" or not all(focus[d]["accepted"] for d in ("forward","reverse"))
            or focus["direction_difference_um"] > .20):
        raise RuntimeError("Independent focus bracket rejected. Inspect its saved journal and recenter Z.")
    return (focus["forward"]["z_um"]+focus["reverse"]["z_um"])/2


def wide_positions(center, bounds):
    positive = list(range(0, 13)) + list(range(15, 31, 5)) + list(range(40, 101, 10))
    offsets = [-value for value in positive[:0:-1]] + positive
    lo, hi = bounds
    return [rounded_height(center + offset / 10) for offset in offsets
            if round(rounded_height(center + offset / 10) - .1, 8) >= lo
            and rounded_height(center + offset / 10) <= hi]


def defocus_plan(center, half, spacing, bounds):
    """Reserve the upward approach before budgeting science heights."""
    lo, hi = bounds
    requested = round(half/spacing)
    if not np.isclose(requested*spacing,half):
        raise ValueError("Defocus half-range must be a multiple of the Z step")
    safe = int(np.floor(min(center-lo-spacing,hi-center)/spacing+1e-8))
    count = min(requested,safe)
    if count < 2:
        raise ValueError(f"Defocus around {center:g} µm needs upward approach at {center-(requested+1)*spacing:.2f} µm "
                         f"and upper target at {center+requested*spacing:.2f} µm within {lo:g}..{hi:g} µm. "
                         f"Safe symmetric half-range is {max(0,safe)*spacing:.2f} µm.")
    return dict(center_um=center, requested_half_um=half, actual_half_um=round(count*spacing,8),
                spacing_um=spacing, upward_approach_um=round(center-(count+1)*spacing,8),
                heights=2*count+1, shortened=count<requested)


def stack(folder, camera, z, verify, verified_pose, context, center, spacing, *, science=False, wide=False, half=1.2,
          repeats=2):
    folder.mkdir()
    slot, mag = verify()
    args = SimpleNamespace(allow_motion=True, objective=mag, objective_slot=slot, step=spacing,
                           half_range=None, start_z=round(center-half, 8), end_z=round(center+half, 8),
                           z_min=z.args.z_min, z_max=z.args.z_max, command_units_per_um=SCALE,
                           tolerance=z.args.tolerance, settle=z.args.settle, timeout=z.args.timeout,
                           sigma=1., repeats=repeats, roi=context["roi_xywh"], require_five=True,
                           focus_metric="opencv_cached", crop_only=True, target_type=context["target_type"],
                           full_frames=science, all_full_frames=science, upward_only=science, native_roi=wide or max(context["roi_xywh"][2:]) > 1024)
    validate(args)
    if wide:
        args.science_positions = wide_positions(center, (args.z_min, args.z_max))
        args.repeat_near_focus_bounds = [round(center-1.2, 8), round(center+1.2, 8)]
    result = collect(camera, z, args, folder, context=context, verify_xy=verified_pose)
    if result["status"] != "complete":
        raise RuntimeError(f"Stack stopped at {folder}")
    return result


def bounded_focus(folder, camera, z, verified_pose, context, guard, seed, *, half=.75, step=.25):
    """Use only the start pose and new images to find a bracketed conventional focus."""
    folder.mkdir()
    path = folder / "focus-search.json"
    lo, hi = context["approved_z_um"]
    count = round(half / step)
    targets = sorted({rounded_height(seed + i * step) for i in range(-count, count + 1)
                      if lo <= rounded_height(seed + i * step) <= hi})
    journal = dict(status="incomplete", seed_z_um=seed, bounds_um=[lo, hi], frames=[])
    write_json(path, journal)

    def visit(target, label):
        checkpoint(f"Conventional focus {label}")
        before = verified_pose()
        actual = z.move(target, expected_z=before["z_um"])
        frame = camera.fresh_frame()
        guard.check(frame)
        check_pose(verified_pose(), {**context, "z_um": actual})
        pixels = crop(frame.pixels, context["roi_xywh"])
        filename = f"{label}.tif"
        write_tiff(folder / filename, pixels, frame.metadata)
        row = dict(path=filename, target_um=target, readback_z_um=actual,
                   sharpness=log_energy(pixels, 1., "opencv_cached"), metadata=frame.metadata)
        journal["frames"].append(row)
        write_json(path, journal)
        return row

    rows = [visit(target, f"sample-{i:02d}") for i, target in enumerate(targets, 1)]
    fit = estimate_focus([row["readback_z_um"] for row in rows], [row["sharpness"] for row in rows])
    landing = rounded_height(fit["z_um"]) if fit["accepted"] else None
    if landing is None or not lo <= landing <= hi:
        journal.update(status="rejected", focus=fit)
    else:
        verified = visit(landing, "landing")
        journal.update(status="complete", focus=fit, verified=verified)
    write_json(path, journal)
    return journal


def transfer_trial(folder,camera,z,verified_pose,context,guard,initial_pixels,initial_z):
    from flakefinder.optics.research_autofocus import adaptive, estimate, load_calibration
    path = folder/"adaptive.json"
    calibration_error = None
    try:
        frozen = load_calibration()
    except (OSError, ValueError, KeyError) as exc:
        calibration_error = str(exc)
    probes = []
    started = time.monotonic()

    def estimate_or_reject(pixels):
        if calibration_error is not None:
            return dict(accepted=False, flags=[calibration_error])
        try:
            return estimate(pixels,context,frozen,curves=True)["first-harmonic"]
        except (ValueError, KeyError, ArithmeticError) as exc:
            return dict(accepted=False, flags=[f"Empirical estimator unavailable: {exc}"])

    def observe(target,label):
        checkpoint(f"Autofocus trial {label}")
        now = verified_pose()
        height = z.move(rounded_height(target),expected_z=now["z_um"])
        frame = camera.fresh_frame()
        guard.check(frame)
        check_pose(verified_pose(),{**context,"z_um":height})
        pixels = crop(frame.pixels,context["roi_xywh"])
        image = f"{label}.tif"
        write_tiff(folder/image,pixels,frame.metadata)
        fit = dict(estimate_or_reject(pixels),measured_z_um=height)
        probes.append(dict(path=image, requested_z_um=target, readback_z_um=height, estimate=fit))
        write_json(path,dict(status="incomplete",probes=probes))
        return fit

    first = estimate_or_reject(initial_pixels)
    limits = context["approved_z_um"]
    supported = lambda target: limits[0] <= rounded_height(target) <= limits[1] and abs(target-initial_z)<=.75
    result = adaptive(first,observe,initial_z,supported)
    if result["status"]=="conventional-fallback":
        fallback = bounded_focus(folder / "conventional", camera, z, verified_pose, context, guard, initial_z)
        result["fallback"] = dict(status=fallback["status"], focus=fallback["focus"])
        landed = fallback.get("verified", {}).get("readback_z_um")
        image_count = 1 + len(probes) + len(fallback["frames"])
    else:
        landed = result["verification"]["measured_z_um"]
        image_count = 1 + len(probes)
    reference = context.get("reference_focus_um")
    record = dict(result, initial_estimate=first, initial_z_um=initial_z, reference_focus_um=reference,
                  final_z_um=landed, residual_um=None if landed is None or reference is None else landed-reference,
                  image_count=image_count, elapsed_s=time.monotonic()-started, probes=probes)
    write_json(path, record)
    return record


LAYER_CEILING_LIMIT = .002


def check_layer_exposure(pixels):
    ceiling = (pixels == 255).mean(axis=(0, 1))
    if ceiling.max() > LAYER_CEILING_LIMIT:
        raise RuntimeError(f"Layer exposure clipped by channel {ceiling.tolist()}. Reduce exposure and reacquire.")


def stationary(folder, camera, z, verified_pose, context, offsets, guard):
    folder.mkdir()
    path = folder / "frames.json"
    result = dict(status="incomplete", context=context, frames=[])
    protected = context.get("exposure_roi",[])
    flatfields = FlatFields()
    write_json(path, result)
    previous = None
    for i, offset in enumerate(offsets):
        checkpoint(f"Stationary frame {i+1}/{len(offsets)}")
        current = verified_pose()
        requested = rounded_height(context["reference_focus_um"]+offset)
        before = z.move(requested, expected_z=current["z_um"])
        frame = camera.fresh_frame() if i == 0 or offset != offsets[i-1] else camera.next_frame()
        guard.check(frame)
        ID = frame.metadata["frame_number"]
        if previous is not None and not 0 < (ID-previous) % 65536 < 32768:
            raise RuntimeError("Stationary frames repeated or arrived out of order")
        previous = ID
        after = verified_pose()
        check_pose(after, {**context, "z_um": before})
        pixels = crop(frame.pixels, context["roi_xywh"])
        calibration = flatfields.measurement([frame.metadata],context)
        name = f"frame-{i+1:02d}.tif"
        write_tiff(folder/name, pixels, frame.metadata)
        result["frames"].append(dict(path=name, requested_offset_um=offset, target_um=requested,
                                     z_before_um=before, pose=after, metadata=frame.metadata,
                                     ceiling_rgb_fraction=(pixels == 255).mean(axis=(0, 1)).tolist(),
                                     flatfield=calibration.evidence()))
        if calibration.field is not None:
            result["frames"][-1]["measurement_mean_rgb_dn"] = calibration.saved_pixels(
                pixels,context["roi_xywh"]).mean((0,1), dtype=np.float64).tolist()
        if protected:
            result["frames"][-1]["protected_ceiling_rgb_fraction"] = np.max([
                (crop(frame.pixels,box)==255).mean(axis=(0,1)) for box in protected],axis=0).tolist()
        write_json(path, result)
        if context.get("validate_layer_exposure"):
            for box in context.get("exposure_roi",[context["roi_xywh"]]):
                check_layer_exposure(crop(frame.pixels,box))
        if len(offsets) == 4:
            trial = folder/f"trial-{i+1:02d}"
            trial.mkdir()
            transfer_trial(trial,camera,z,verified_pose,context,guard,pixels,before)
    result["status"] = "complete"
    write_json(path, result)


def filtered_exposure(camera, frame, roi, *, regions=(), evidence=None, fixed=False):
    """Use delivered exposure and retain each native-region probe before changing it."""
    from copy import copy
    original_exposure = frame.metadata["exposure_us"]
    guard = ConstantSettings()
    seen = set()
    rows = []
    if evidence is not None:
        evidence.mkdir()
    boxes = regions or [roi]
    height, width = frame.pixels.shape[:2]
    if any(w < 1 or h < 1 or min(x,y) < 0 or x+w > width or y+h > height for x,y,w,h in boxes):
        raise ValueError("An exposure ROI is outside the native sensor")
    for index in range(8):
        checked = copy(frame)
        checked.metadata = dict(frame.metadata, exposure_us=original_exposure)
        guard.check(checked)
        limits = [crop(frame.pixels, region) for region in boxes]
        levels = [np.percentile(pixels,95,axis=(0,1)).tolist() for pixels in limits]
        signal = min(map(max,levels))
        upper = max(float(np.percentile(pixels, 99.8, axis=(0, 1)).max()) for pixels in limits)
        clipped = max(float((pixels == 255).mean(axis=(0, 1)).max()) for pixels in limits)
        accepted = signal >= 30 and upper < 245 and clipped <= LAYER_CEILING_LIMIT
        exposure = frame.metadata["exposure_us"]
        row = dict(metadata=frame.metadata, roi_p95_rgb_dn=levels, limiting_signal_dn=signal, ceiling_dn=upper,
                   clipped_fraction=clipped, accepted=accepted)
        rows.append(row)
        if evidence is not None:
            for k, pixels in enumerate(limits):
                write_tiff(evidence/f"probe-{index+1:02d}-roi-{k+1:02d}.tif", pixels, frame.metadata)
            write_json(evidence/"exposure.json", dict(regions=regions or [roi], probes=rows, accepted=accepted))
        if accepted:
            return frame
        factor = min(8., 110/max(1., signal), 218/max(1., upper))
        if upper >= 255 or clipped > LAYER_CEILING_LIMIT:
            factor = min(factor, .5)
        target = int(np.clip(round(exposure*factor/1000)*1000, 1000, MAX_EXPOSURE_US))
        seen.add(exposure)
        if fixed or target in seen or index == 7:
            raise RuntimeError("Exposure cannot give usable unclipped signal in the measured regions")
        frame = verified_exposure(camera, target, initial=frame)
    raise AssertionError("Exposure loop must terminate")


def qualified_reference(path):
    if path.is_file():
        record = read(path)
        if record["status"] == "complete":
            try:
                focus_height(record)
            except RuntimeError:
                return None
            return record
    return None


def completed_products(attempts, product, filename, current_frame, context):
    """Yield unchanged, completed data across any number of interrupted attempts."""
    for attempt in attempts:
        directory = attempt/product
        path = directory/filename
        if not path.is_file():
            continue
        saved = qualified_reference(path) if product.startswith("reference") else read(path)
        if saved is None or saved["status"] != "complete":
            continue
        # The acquisition journal, unlike observation.json, includes the bracket
        # that was actually used to place the science stack or stationary burst.
        previous = saved.get("context", saved)
        check_xy(context, previous)
        guard = ConstantSettings()
        guard.check(SimpleNamespace(metadata=previous["reference_metadata"]))
        guard.check(current_frame)
        if any(previous[key] != context[key] for key in ("optics", "roi_xywh", "illumination")):
            raise RuntimeError(f"Optics, ROI or illumination changed since the saved acquisition at {directory}")
        for frame in saved["frames"]:
            for key in ("path", "full_frame_path"):
                if not frame.get(key):
                    continue
                image = directory/frame[key]
                if not image.is_file() and not image.with_suffix(".png").is_file():
                    raise RuntimeError(f"Saved acquisition has a missing native frame: {image}")
        yield directory, saved


def acquisition_bounds(center, verified_range):
    requested = [round(center-CLEARANCE, 8), round(center+CLEARANCE, 8)]
    if verified_range is not None:
        low, high = verified_range
        if not low <= requested[0] <= requested[1] <= high:
            raise RuntimeError(f"Local Z path {requested[0]:.2f} to {requested[1]:.2f} um falls outside "
                               f"the verified range {low:g} to {high:g} um")
    return requested


def clearance_for_step(args, initial, center, surface, mag, mode):
    explicit = args.verified_z_range
    wide = args.experiment == "wide-defocus"
    mounted = surface.get("z_bounds_um") if surface else None
    extended = (getattr(args,"defocus_half",None) or 0) > 2.2
    if extended and explicit is None and mounted is None:
        raise RuntimeError("An extended diffraction stack needs a verified Z interval")
    if extended and surface is None:
        if not explicit[0]<=initial["z_um"]<=explicit[1]:
            raise RuntimeError("The live Z is outside the verified interval")
        return explicit
    if args.experiment=="diffraction" and surface is None and explicit is not None:
        if not explicit[0]<=initial["z_um"]<=explicit[1]:
            raise RuntimeError("The live Z is outside the verified interval")
        nominal = acquisition_bounds(center,None)
        return [max(nominal[0],explicit[0]),min(nominal[1],explicit[1])]
    if surface is None and not wide:
        return acquisition_bounds(center, explicit)
    if explicit is None and (wide or mounted is None):
        from flakefinder.workflows.research_mount import input_values, limit_axis

        # A reviewed interval may be reused across aperture and filter steps
        # only at the same measured pose and for the same optical path.
        reviews = args.clearance_reviews
        key = (mag, mode, wide)
        saved = reviews.get(key)
        if saved:
            try:
                check_xy(initial, saved[0])
            except RuntimeError:
                saved = None
        if saved:
            explicit = saved[1]
        else:
            purpose = "the wide-defocus sweep" if wide else "bounded autofocus and acquisition"
            explicit = limit_axis(input_values(
                f"Enter the verified ZMIN ZMAX in micrometers for {purpose} at "
                f"{mag}x mode {mode}, XY {initial['stage_mm']}. Entering the bounds starts the approved path.", 2))
            reviews[key] = (initial, explicit)
    if explicit is None:
        bounds = mounted
    elif mounted is None:
        bounds = explicit
    else:
        bounds = [max(explicit[0], mounted[0]), min(explicit[1], mounted[1])]
    if not bounds[0] <= initial["z_um"] <= bounds[1]:
        raise RuntimeError("The live Z is outside the verified interval for this objective and mode")
    return bounds


def switch_transfer_objective(mag, bounds, folder, mount, anchor):
    from flakefinder.ui.viewer_stage import switch_objective
    from flakefinder.workflows.research_mount import prediction

    with instruments(None) as (_, z, pose, verify):
        before = pose()
        slot, current = verify()
        optics = imaging_optics(z.owner)
        lo, hi = bounds
        if current not in (20, 50) or not optics or optics["observation_mode"] != 1 or not lo <= before["z_um"] <= hi:
            raise RuntimeError("The live objective, brightfield mode, or Z clearance differs from the transfer setup")
        if prediction(mount, before, current, 1)["status"] == "outside_hull":
            raise RuntimeError("Automatic objective transfer requires a site inside the taught hull")
        if anchor is not None:
            check_xy(before, anchor)
        path = folder / "objective-switch.json"
        journal = dict(status="started", before=before, target=mag, approved_z_um=bounds)
        write_json(path, journal)
        if current != mag:
            nose = z.owner.Nosepiece
            slots = {read_property(lens, "Position"): read_property(lens, "Magnification")
                     for lens in nose.Objectives}
            target_slot = next(key for key, value in slots.items() if value == mag)
            checkpoint(f"Interlocked objective transfer to {mag}x")
            journal["switch"] = switch_objective(nose, z, slots, slot, target_slot, before["z_um"])
        after = pose()
        check_xy(after, before)
        delivered = imaging_optics(z.owner)
        if (verify()[1] != mag or not lo <= after["z_um"] <= hi
                or not delivered or delivered["observation_mode"] != 1):
            raise RuntimeError("Objective transfer did not settle in the verified brightfield interval")
        write_json(path, dict(journal, status="complete", after=after))


def acquire(args, plan, folder, manifest, attempts):
    name, aperture, illumination = plan
    experiment = args.experiment
    is_transfer = experiment == "objective-transfer"
    mag = int(name.split("-")[-1]) if is_transfer else args.objective or (100 if experiment in MODE_PAIRS else 50)
    half, spacing = {5:(8., 1.), 10:(4., .5), 20:(2., .25)}.get(mag, (1.2, .2))
    automatic_transfer = is_transfer and getattr(args, "automatic_objectives", False)
    if automatic_transfer:
        switch_transfer_objective(mag, args.verified_z_range, folder, args.mount_record, manifest["site_pose"])
    elif is_transfer:
        wait_for_setup(f"Switch to {mag}x using the interlocked microscope controls, center the same physical feature "
                "in the field and verify local clearance. Use the approximately centered focus or the last measured height.")
    mode = 2 if illumination == "darkfield" else 1
    is_cross = args.target == "cross" or experiment in ("transfer", "filtered-cross", "aperture-cross", "wide-defocus")
    if experiment in ("surface-verify", "objective-transfer") and args.mount == "cross-chip":
        is_cross = True
    if experiment in ("filtered", "filtered-cross") or (experiment in MODE_PAIRS and args.mount is None):
        wait_for_setup(f"Select and verify {illumination} using the established lab controls, with no XY move.")
    initial_optics = None
    with instruments(mag) as (_, z, pose, _):
        initial = pose()
        if aperture is not None and mag != 50:
            initial_optics = imaging_optics(z.owner)
    if manifest["site_pose"] is not None:
        anchor = manifest["site_pose"]
        if is_transfer:
            check_xy(initial, {**anchor, "stage_mm": initial["stage_mm"]})
            if np.linalg.norm(np.subtract(initial["stage_mm"], anchor["stage_mm"])) > .35:
                raise RuntimeError("The objective-transfer target is too far from the original field")
        else:
            check_xy(initial, anchor)
    for attempt in attempts:
        if (attempt/"preflight.json").is_file():
            check_xy(initial, read(attempt/"preflight.json")["initial_pose"])
            break
    if manifest["site_pose"] is None and experiment == "transfer":
        for other in folder.parents[1].glob("*/manifest.json"):
            saved = read(other).get("site_pose")
            if other.parent.name != args.site and saved is not None:
                if np.linalg.norm(np.subtract(initial["stage_mm"], saved["stage_mm"])) <= 2*XY_TOL_MM:
                    raise RuntimeError("Another transfer site used this XY position")
    mount = getattr(args, "mount_record", None)
    surface = None
    if mount is not None:
        from flakefinder.workflows.research_mount import prediction
        surface = prediction(mount, initial, mag, mode, allow_outside=experiment == "surface-verify")
        observed("surface_prediction", surface)
    prediction_z = surface["predicted_z_um"] if surface else None
    center = rounded_height(initial["z_um"] if automatic_transfer or prediction_z is None else prediction_z)
    bounds = clearance_for_step(args, initial, center, surface, mag, mode)
    write_json(folder/"preflight.json",dict(initial_pose=initial,approved_z_um=bounds,verified_z_range_um=args.verified_z_range,
                                          experiment=experiment, surface_prediction=surface,
                                          mounting_id=mount["id"] if mount else None, site=args.site,step=name,aperture_mm=aperture,illumination=illumination))
    if aperture is not None:
        if mag == 50:
            (folder/"aperture").mkdir()
            set_aperture(folder/"aperture", aperture, expected_pose=initial)
        elif initial_optics is None or initial_optics["aperture_mm"] != aperture:
            if getattr(args, "automatic_iris", False):
                (folder/"aperture").mkdir()
                set_aperture(folder/"aperture", aperture, expected_pose=initial, expected_objective=20)
            else:
                wait_for_setup(f"Set the iris to {aperture:g} mm using the microscope controls. Keep the site and Z fixed.")

    shared_camera = getattr(args,"stream_camera",None)
    with instruments(mag, with_camera=shared_camera is None) as (camera, z, pose, verify):
        if shared_camera is not None:
            camera = shared_camera
        check_pose(pose(), initial)
        z.args.z_min, z.args.z_max = bounds
        optics = imaging_optics(z.owner)
        if mount and experiment in MODE_PAIRS:
            optics = apply_bd_preset(z.owner, mode, pose, initial, bounds)
        if not optics or optics["observation_mode"] != mode or (aperture is not None and optics["aperture_mm"] != aperture):
            raise RuntimeError("Nikon optics do not match the approved mode and aperture")
        observed("optics", optics)
        checkpoint("before camera setting verification")
        frame = first_scene_frame(camera, 80)
        exposure = frame.metadata["exposure_us"]
        if experiment in ("layers", "diffraction", "aperture-cross") or name == "white-after":
            exposure = manifest.get("fixed_exposure_us", exposure)
        previous_exposure = None
        references = ("reference","reference-fast","reference-recovered")
        for attempt in attempts:
            for name_ref in references:
                reference = qualified_reference(attempt/name_ref/"stack.json")
                if reference is not None:
                    previous_exposure = reference["reference_metadata"]["exposure_us"]
                    break
            if previous_exposure is not None:
                break
        if previous_exposure is not None:
            exposure = previous_exposure
        frame = verified_exposure(camera, exposure, initial=frame)
        if frame.pixels.ndim != 3 or frame.pixels.dtype != np.uint8 or frame.metadata["mode"] != 1:
            raise RuntimeError("Expected full-frame RGB24")
        side = 2048 if experiment == "wide-defocus" else 512 if is_cross else 1024
        roi = centered_roi(frame, side)
        if experiment == "layers" and args.objective is not None:
            h, w = frame.pixels.shape[:2]
            roi = [0, 0, w, h]
        focus_roi = getattr(args, "focus_roi", None)
        if focus_roi is not None:
            x, y, width, height = focus_roi
            frame_height, frame_width = frame.pixels.shape[:2]
            if (min(x, y) < 0 or not 16 <= min(width, height) <= max(width, height) <= 1024
                    or x + width > frame_width or y + height > frame_height):
                raise ValueError("The focus ROI must fit inside the native frame with sides of 16..1024 pixels")
        if (getattr(args,"fixed_exposure",False) or getattr(args,"exposure_roi",None)
                or getattr(args,"burst_seconds",None) or illumination.endswith("-nm") or experiment in MODE_PAIRS or (args.apertures is not None and
                (np.max((crop(frame.pixels, roi) == 255).mean(axis=(0, 1))) > .002
                 or np.percentile(crop(frame.pixels, roi)[..., 1], 95) < 30))) and previous_exposure is None:
            original_exposure = frame
            frame = filtered_exposure(camera, frame, roi, regions=getattr(args,"exposure_roi",None) or (),
                                      fixed=getattr(args,"fixed_exposure",False) and "fixed_exposure_us" in manifest,
                                      evidence=folder/"exposure-probes")
            exposure = frame.metadata["exposure_us"]
            if exposure != original_exposure.metadata["exposure_us"]:
                settings_pair = []
                for key, sample in (("initial", original_exposure), ("measurement", frame)):
                    pixels = crop(sample.pixels, roi)
                    write_tiff(folder / f"exposure-{key}.tif", pixels, sample.metadata)
                    settings_pair.append(dict(tag=key, metadata=sample.metadata, zero_rgb_fraction=
                                              (pixels == 0).mean(axis=(0, 1)).tolist(), ceiling_rgb_fraction=
                                              (pixels == 255).mean(axis=(0, 1)).tolist()))
                a, b = [crop(sample.pixels, roi) for sample in (original_exposure, frame)]
                overlap = ((a >= 16) & (a < 245) & (b >= 16) & (b < 245)).mean(axis=(0, 1))
                write_json(folder / "exposure-group.json", dict(same_pose=initial, frames=settings_pair,
                           jointly_unclipped_rgb_fraction=overlap.tolist()))
        guard = ConstantSettings()
        guard.check(frame)
        context = dict(**initial, target_type="cross" if is_cross else "flake",
                       objective=mag, optics=optics, illumination=illumination, approved_z_um=bounds,
                       reference_metadata=frame.metadata, roi_xywh=roi)
        if getattr(args, "specimen", None):
            context["specimen"] = args.specimen
        context["revision"] = manifest.get("revision")
        if getattr(args,"mounting_id",None):
            context["mounting_label"] = args.mounting_id
        if getattr(args,"oxide_nm",None) is not None:
            context["oxide"] = dict(thickness_nm=args.oxide_nm, evidence=args.oxide_source)
        if experiment == "layers":
            context["validate_layer_exposure"] = True
            if getattr(args,"exposure_roi",None):
                context["exposure_roi"] = args.exposure_roi
        if is_cross and experiment in ("transfer", "surface-verify"):
            from flakefinder.optics.research_autofocus import incompatibility, load_calibration
            issue = incompatibility(context, load_calibration())
            context["estimator_preflight"] = issue or "Camera and optical profile matched"
            observed("estimator_preflight", {"status": context["estimator_preflight"]})
        if mount:
            context.update(mounting_id=mount["id"], surface_prediction=surface)
        signature = {key: frame.metadata[key] for key in ("gain", "mode", "color", "width", "height")}
        signature.update(processing=processing_codes(frame.metadata), wb=list(white_balance_codes(frame.metadata)))
        if experiment not in (*MODE_PAIRS, "objective-transfer") and manifest.get("camera_signature", signature) != signature:
            raise RuntimeError("Camera settings changed between conditions")
        write_tiff(folder/"observation.tif", crop(frame.pixels, roi), frame.metadata)
        write_json(folder/"observation.json", context)
        if experiment == "layers":
            for box in context.get("exposure_roi",[roi]):
                check_layer_exposure(crop(frame.pixels, box))

        def verified_pose():
            current = pose()
            check_xy(current, initial)
            if imaging_optics(z.owner) != optics:
                raise RuntimeError("Optical settings changed during acquisition")
            return current

        reference_folder = folder/"reference"
        focus = None
        focus_context = context if focus_roi is None else dict(context, roi_xywh=focus_roi)
        saved_reference = None
        for name_ref in references:
            saved_reference = next(completed_products(attempts,name_ref,"stack.json",frame,focus_context),None)
            if saved_reference is not None:
                break
        if saved_reference:
            reference_folder, ref = saved_reference
            focus = focus_height(ref)
        if is_transfer and mag == 50 and saved_reference is None and name == next(
                item[0] for item in manifest["plan"] if item[0].endswith("-50")):
            source = "transfer" if args.mount == "cross-chip" else "surface-verify"
            path = folder.parents[2] / source / args.site / "manifest.json"
            if path.exists():
                recorded = read(path)
                entry = next((entry for entry in recorded["steps"].values() if entry["status"] == "complete"), None)
                if entry and recorded.get("mounting_id") == mount["id"]:
                    original = read(path.parent / entry["attempt"] / "result.json")
                    candidate = path.parent / original["reference_path"]
                    try:
                        check_xy(initial, original["site_pose"])
                        if any(original["context"][key] != context[key] for key in ("optics", "roi_xywh", "illumination")):
                            raise RuntimeError("Optical settings or field do not match")
                        comparison = ConstantSettings()
                        comparison.check(SimpleNamespace(metadata=original["context"]["reference_metadata"]))
                        comparison.check(frame)
                        ref = qualified_reference(candidate / "stack.json")
                        if ref is not None:
                            focus, reference_folder = focus_height(ref), candidate
                    except (ValueError, RuntimeError) as exc:
                        context["reuse_reference_issue"] = str(exc)
        initial_trial = None
        if focus is None:
            if mount:
                if prediction_z is not None:
                    checkpoint("Move to the verified surface prediction and save the first frame")
                    actual = z.move(center, expected_z=verified_pose()["z_um"])
                else:
                    actual = verified_pose()["z_um"]
                first = camera.fresh_frame()
                guard.check(first)
                check_pose(verified_pose(), {**context, "z_um": actual})
                write_tiff(folder / "surface-first.tif", first.pixels, first.metadata)
                first_record = dict(surface, measured_z_um=actual, metadata=first.metadata)
                if is_cross and experiment in ("transfer", "surface-verify"):
                    from flakefinder.optics.research_autofocus import estimate
                    try:
                        first_record["estimates"] = estimate(crop(first.pixels, roi), context)
                    except (OSError, ValueError, KeyError) as exc:
                        first_record["estimator_error"] = str(exc)
                write_json(folder / "surface-first.json", first_record)
                if experiment == "transfer":
                    trial_folder = folder / "initial-autofocus"
                    trial_folder.mkdir()
                    initial_trial = transfer_trial(trial_folder, camera, z, verified_pose, context, guard,
                                                   crop(first.pixels, roi), actual)
            ref = None
            local_holdout = experiment == "surface-verify" and prediction_z is None
            if bounds[0] <= center-half and center+half <= bounds[1] and (
                    local_holdout or not (surface and surface["status"] != "surface")):
                if getattr(args,"fast_focus",False):
                    fast_folder = folder/"reference-fast"
                    fast = stack(fast_folder,camera,z,verify,verified_pose,focus_context,center,2*spacing,half=half,repeats=1)
                    try:
                        focus = focus_height(fast)
                    except RuntimeError:
                        observed("focus_bracket",{"status":"sparse_rejected","fallback":"full"})
                    else:
                        reference_folder = fast_folder
                if focus is None:
                    ref = stack(reference_folder,camera,z,verify,verified_pose,focus_context,center,spacing,half=half)
                    try:
                        focus = focus_height(ref)
                    except RuntimeError:
                        observed("focus_bracket",{"status":"full_rejected","fallback":"bounded_search"})
            if focus is None:
                # Sample the available interval densely enough to bracket a peak even in a short travel window.
                coarse_spacing = min(.8,max(.1,round((bounds[1]-bounds[0])/8,1)))
                search = bounded_focus(folder / "coarse-search", camera, z, verified_pose, focus_context, guard,
                                       center, half=8., step=coarse_spacing)
                if search["status"] != "complete":
                    raise RuntimeError("Bounded automatic focus search rejected its focus curve")
                seed = rounded_height(search["verified"]["readback_z_um"])
                count = int(np.floor(min(half,seed-bounds[0],bounds[1]-seed)/spacing+1e-8))
                if count<2:
                    raise RuntimeError("Recovered focus is too near the approved limit for five symmetric reference heights")
                reference_folder = folder / "reference-recovered" if ref is not None else reference_folder
                ref = stack(reference_folder, camera, z, verify, verified_pose, focus_context, seed, spacing,
                            half=round(count*spacing,8))
                focus = focus_height(ref)
        if focus_roi is not None:
            context["focus_roi_xywh"] = focus_roi
        context["reference_focus_um"] = focus
        if initial_trial is not None:
            landed = initial_trial["final_z_um"]
            initial_trial.update(reference_focus_um=focus, residual_um=None if landed is None else landed-focus)
            write_json(folder / "initial-autofocus" / "adaptive.json", initial_trial)
        if prediction_z is not None:
            context["surface_error_um"] = prediction_z - focus
        scientific = (experiment in ("diffraction", "filtered", "filtered-cross", "bf-df-stack", "wide-defocus")
                      or (experiment == "aperture-cross" and (aperture >= 2.4 or name == manifest["plan"][-1][0])))
        product, filename = ("diffraction", "stack.json") if scientific else ("samples", "frames.json")
        product_folder, saved = folder/product, None
        for source, product_record in completed_products(attempts, product, filename, frame, context):
            recorded_focus = product_record.get("context", product_record)["reference_focus_um"]
            if abs(recorded_focus - focus) > 1e-8:
                raise RuntimeError(f"Saved measurements have a different independent focus reference: {source}")
            product_folder, saved = source, product_record
            break
        if saved is None:
            if scientific:
                travel = getattr(args,"defocus_half",None)
                science_spacing = .2 if travel and mag==20 else .1
                science_half = travel or 1.2
                if experiment=="diffraction":
                    plan = defocus_plan(rounded_height(focus),science_half,science_spacing,bounds)
                    context["science_z_plan"] = plan
                    observed("science_z_plan",plan)
                    science_half = plan["actual_half_um"]
                stack(product_folder, camera, z, verify, verified_pose, context, rounded_height(focus),
                      science_spacing,half=science_half,science=True,wide=experiment=="wide-defocus")
            else:
                stationary(product_folder, camera, z, verified_pose, context,
                           OFFSETS if experiment == "transfer" else (0.,)*5, guard)
        burst_path = None
        post_burst_focus = None
        duration = getattr(args, "burst_seconds", None)
        if duration and (getattr(args,"burst_all",False) or name in (manifest["plan"][0][0],
                max(manifest["plan"], key=lambda step:step[1] or 0)[0])):
            from flakefinder.workflows.stationary_burst import acquire_burst
            previous = next((p/"high-snr" for p in attempts if (p/"high-snr/burst.json").is_file()
                             and read(p/"high-snr/burst.json")["status"]=="complete"), None)
            if previous is not None:
                old = read(previous/"burst.json")["context"]
                if old["reference_focus_um"] != focus or old["optics"] != optics or old["objective"] != mag:
                    raise RuntimeError("The completed burst does not match the independent focus or optics")
                burst_path = previous
            else:
                burst_path = folder/"high-snr"
                actual = z.move(rounded_height(focus), expected_z=verified_pose()["z_um"])

                def verify_burst():
                    check_pose(verified_pose(), {**context, "z_um": actual})

                verify_burst()
                acquire_burst(camera, burst_path, camera.fresh_frame(), guard, duration=duration,
                              limit=args.burst_frames, fps=2. if args.burst_fps is None else args.burst_fps,
                              retain=args.burst_save_every or 1, roi=args.burst_roi, level=args.burst_tiff_level or 1,
                              verify=verify_burst, context=dict(context, delivered_z_um=actual))
            if args.burst_post_focus:
                check = bounded_focus(folder/"post-burst-focus",camera,z,verified_pose,context,guard,
                                      rounded_height(focus),half=.6,step=.2)
                post_burst_focus = dict(status=check["status"], before_um=focus)
                if check["status"] == "complete":
                    after = check["verified"]["readback_z_um"]
                    post_burst_focus.update(after_um=after, change_um=after-focus)
        initial_now = verified_pose()
        final = z.move(initial["z_um"], expected_z=initial_now["z_um"])
        result = dict(status="complete", site_pose=initial, reference_focus_um=focus,
                      final_z_um=final, context=context, exposure_us=exposure, camera_signature=signature,
                      reference_path=os.path.relpath(reference_folder, folder.parent).replace(os.sep, "/"),
                      product_path=product_folder.relative_to(folder.parent).as_posix())
        if burst_path is not None:
            result["burst_path"] = burst_path.relative_to(folder.parent).as_posix()
        if post_burst_focus is not None:
            result["post_burst_focus"] = post_burst_focus
    write_json(folder/"result.json", result)
    return result


def main(argv=None):
    command_parser = parser()
    args = command_parser.parse_args(argv)
    if args.specimen:
        check_id(args.specimen)
    if args.mounting_id:
        check_id(args.mounting_id)
    if (args.oxide_nm is None) != (args.oxide_source is None) or (args.oxide_nm is not None and
            (not np.isfinite(args.oxide_nm) or args.oxide_nm <= 0)):
        command_parser.error("Supply a positive oxide thickness and its evidence status together")
    burst_options = (args.burst_all, args.burst_frames, args.burst_fps, args.burst_save_every,
                     args.burst_roi, args.burst_tiff_level)
    if (args.burst_seconds and args.experiment != "layers" or
            args.burst_seconds is None and (args.burst_all or args.burst_post_focus or
                                            any(v is not None for v in burst_options[1:]))):
        command_parser.error("High-SNR options require layers --burst-seconds")
    if (args.burst_fps is not None and not 0 <= args.burst_fps <= 30 or
            any(v is not None and v < 1 for v in (args.burst_frames,args.burst_save_every))):
        command_parser.error("Use a frame rate in 0..30 and positive frame/retention counts")
    if args.verified_z_range is not None:
        low, high = args.verified_z_range
        if args.experiment in MODE_PAIRS or (args.experiment == "objective-transfer" and not args.automatic_objectives):
            command_parser.error("--verified-z-range is for single-objective brightfield experiments")
        if not np.isfinite([low, high]).all() or low >= high:
            command_parser.error("--verified-z-range requires two finite, increasing Nikon Z values")
    if args.experiment in MODE_PAIRS and args.objective not in (None, 100):
        command_parser.error("The qualified brightfield/darkfield path uses 100x")
    if args.focus_roi is not None and (args.experiment != "layers" or args.objective != 20):
        command_parser.error("--focus-roi is for a 20x layers series")
    if args.fast_focus and args.focus_roi is None:
        command_parser.error("--fast-focus requires an explicit 20x --focus-roi")
    if args.automatic_objectives and (args.experiment != "objective-transfer" or not args.transfer_20_50
                                      or args.verified_z_range is None):
        command_parser.error("--automatic-objectives requires objective-transfer --transfer-20-50 and --verified-z-range")
    if args.transfer_20_50 and args.experiment!="objective-transfer":
        command_parser.error("--transfer-20-50 requires objective-transfer")
    if args.automatic_iris and (args.experiment not in ("layers", "diffraction") or args.objective != 20):
        command_parser.error("--automatic-iris is for 20x layers or diffraction")
    if args.objective in (5, 10):
        command_parser.error("This acquisition requires the qualified 20x, 50x or 100x imaging path")
    if args.defocus_half is not None and (args.experiment != "diffraction" or not 1 <= args.defocus_half <= 3):
        command_parser.error("Use --defocus-half 1..3 only with diffraction")
    if args.shorten_defocus and args.experiment!="diffraction":
        command_parser.error("--shorten-defocus requires diffraction")
    filtered = args.experiment in ("filtered", "filtered-cross")
    if (args.target is not None or args.filter_nm is not None or args.aperture is not None) and not filtered:
        command_parser.error("--aperture, --target and --filter-nm are for filtered repeats")
    if args.filter_nm is not None and (not 350 <= args.filter_nm <= 850 or args.target is None):
        command_parser.error("Specify a target and a nominal filter between 350 and 850 nm")
    if args.experiment in ("objective-transfer", "flatfield") and args.mount is None:
        command_parser.error("This experiment requires --mount")
    if args.apertures is not None and args.experiment not in APERTURE_SERIES:
        command_parser.error("--apertures is for aperture series")
    if args.experiment in ("aperture-cross", "wide-defocus") and args.apertures is None:
        command_parser.error("Specify --apertures for this experiment")
    if args.experiment == "wide-defocus" and args.mount is None and args.verified_z_range is None:
        command_parser.error("Wide defocus requires a mounting or an explicitly verified --verified-z-range")
    if filtered and args.filter_nm is not None and args.aperture is None:
        args.aperture = 2.
    if args.mount is not None:
        check_id(args.mount)
    check_id(args.site)
    root = campaign_path(args.campaign) / args.experiment / args.site
    path = root / "manifest.json"
    recovery = rf".\ff.cmd research-acquire {args.experiment} {args.site} --campaign {args.campaign}"
    if args.automatic_iris:
        recovery += " --automatic-iris"
    options = dict(mount=args.mount, objective=args.objective, aperture=args.aperture,
                   apertures=args.apertures, target=args.target, filter_nm=args.filter_nm,
                   verified_z_range=args.verified_z_range)
    for key in ("specimen","mounting_id","oxide_nm","oxide_source","burst_seconds","burst_all","burst_frames","burst_fps","burst_save_every","burst_roi","burst_tiff_level",
                "exposure_roi","focus_roi","fast_focus","fixed_exposure","defocus_half",
                "transfer_20_50","automatic_objectives","burst_post_focus"):
        value = getattr(args,key)
        if value is not None and value is not False:
            options[key] = value
    for name, value in options.items():
        if value is not None:
            flag = "--"+name.replace("_","-")
            if value is True:
                recovery += f" {flag}"
                continue
            if name == "exposure_roi":
                recovery += "".join(f" {flag} "+" ".join(map(str, box)) for box in value)
                continue
            if isinstance(value, list):
                value = (" " if name in ("verified_z_range","burst_roi","focus_roi") else ",").join(map(str, value))
            recovery += f' --{name.replace("_", "-")} {value}'
    manifest = read(path) if path.exists() else dict(schema=1, experiment=args.experiment, site=args.site,
                campaign=args.campaign, site_pose=None, steps={}, recovery=recovery)
    recorded_options = dict(manifest.get("configuration", options))
    # Older saved recovery commands explicitly requested independent focus.
    # Each condition now measures its own focus by default.
    recorded_options.pop("independent_focus",None)
    recorded_options.pop("shorten_defocus",None)
    if recorded_options != options:
        changed = sorted(key for key in recorded_options.keys() | options.keys()
                         if recorded_options.get(key) != options.get(key) or
                         (key in recorded_options) != (key in options))
        command_parser.error(f"Recorded configuration differs for {', '.join(changed)}. "
                             f"To resume, use: {manifest.get('recovery',recovery)}. "
                             "Use a new site ID for changed settings.")
    live_resolution = args.apertures is not None or args.aperture == "max" or args.filter_nm is not None
    limits = manifest.get("aperture_limits_mm")
    recorded_plan = manifest.get("plan")
    already_complete = bool(recorded_plan) and not pending(recorded_plan, manifest)
    if args.burst_seconds and not already_complete:
        require_scan_tiff(args.burst_tiff_level or 1)
    if live_resolution and not args.dry_run and not already_complete:
        if not attended():
            raise RuntimeError("Launch via ff.cmd research-acquire for service ownership and observation")
        with instruments(args.objective or 50) as (_, z, pose, _):
            pose()
            measured = list(aperture_limits(z.owner))
        if limits is not None and limits != measured:
            raise RuntimeError("Aperture limits changed from the saved plan")
        limits = measured
    plan = make_plan(args, limits)
    if limits and args.aperture is not None:
        resolved = aperture_sequence([args.aperture], limits)[0]
        plan = [(key, resolved, band) for key, _, band in plan]
    if "plan" in manifest and manifest["plan"] != [list(step) for step in plan]:
        command_parser.error("This site has a different recorded plan. Use a new site ID.")
    manifest.update(plan=plan, recovery=recovery, configuration=options)
    if limits is not None:
        manifest["aperture_limits_mm"] = limits
    if args.dry_run:
        print(json.dumps(dict(output=str(root), requested=plan, pending=pending(plan, manifest),
                              resolve_aperture_on_hardware=live_resolution and limits is None,
                              requested_apertures=args.apertures,
                              configuration=options, start_offsets_um=OFFSETS if args.experiment=="transfer" else [],
                              clearance_half_range_um=CLEARANCE, verified_z_range_um=args.verified_z_range,
                              recovery=recovery), indent=2))
        return 0
    if not attended():
        raise RuntimeError("Launch via ff.cmd research-acquire for service ownership and observation")
    if args.experiment == "flatfield":
        from flakefinder.workflows.research_mosaic import flatfield
        return flatfield(args, recovery)
    args.clearance_reviews = {}
    if args.mount:
        from flakefinder.workflows.research_mount import active_mount
        args.mount_record = active_mount(args.campaign, args.mount)
        mount_id = args.mount_record["id"]
        if manifest.get("mounting_id", mount_id) != mount_id:
            raise RuntimeError("This site is recorded for a different mounting. Use a new site ID.")
        if path.exists() and manifest.get("mounting_id") != mount_id:
            raise RuntimeError("This site has no matching mounting identity. Use a new site ID.")
        manifest["mounting_id"] = mount_id
    root.mkdir(parents=True, exist_ok=True)
    if "revision" not in manifest:
        manifest["revision"] = repository_revision()
    event("dataset_destination", path=str(root))
    queued_steps = pending(plan, manifest)
    with (NikonCamera() if args.burst_seconds and queued_steps else nullcontext()) as camera:
        args.stream_camera = camera
        for item in pending(plan, manifest):
            name = item[0]
            old = manifest["steps"].get(name, {})
            recorded_attempts = old.get("attempts") or ([old["attempt"]] if old.get("attempt") else [])
            prior = [root/name for name in reversed(recorded_attempts)]
            result_path = prior[0]/"result.json" if prior else None
            if result_path and result_path.exists():
                result = read(result_path)
            else:
                folder = root / f"{name}-{uuid.uuid4().hex[:8]}"
                folder.mkdir()
                attempts = recorded_attempts + [folder.name]
                entry = dict(status="running", attempt=folder.name, attempts=attempts)
                manifest["steps"][name] = entry
                write_json(path, manifest)
                try:
                    progress(f"{args.experiment}/{args.site}: {name}")
                    result = acquire(args, item, folder, manifest, prior)
                except BaseException as exc:
                    entry.update(status="stopped", error=f"{type(exc).__name__}: {exc}", recovery=recovery)
                    write_json(path, manifest)
                    print(f"{name} stopped: {exc}\nEvidence: {folder}\nAfter checking physical state: {recovery}", flush=True)
                    raise
            if manifest["site_pose"] is None:
                manifest["site_pose"] = result["site_pose"]
            manifest.setdefault("fixed_exposure_us", result["exposure_us"])
            manifest.setdefault("camera_signature", result["camera_signature"])
            manifest["steps"][name]["status"] = "complete"
            write_json(path, manifest)
        if args.experiment == "objective-transfer":
            from flakefinder.workflows.research_mount import record_transfer
            record_transfer(args, root, manifest)
    if args.experiment == "surface-verify" and args.mount is not None:
        from flakefinder.workflows.research_mount import record_surface_holdout
        verdict = record_surface_holdout(args, root, manifest)
        print(f"Surface verification: {verdict['status']} ({verdict['qualification']}). "
              f"Evidence: {root/'surface-verification.json'}",flush=True)
        if verdict["status"]!="qualified":
            return 2
    if args.experiment in MODE_PAIRS and args.mount is not None:
        from flakefinder.workflows.research_mount import record_mode_pair
        record_mode_pair(args, root, manifest)
    print(f"Completed or already saved: {path}", flush=True)
    return 0
