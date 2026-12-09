"""Run bounded single-site optical experiments through the attended service."""
import argparse
from contextlib import contextmanager, nullcontext
import json
import re
from types import SimpleNamespace
import uuid

import numpy as np

from flakefinder.calibration.config import MotionSettings, NIKON_Z_UNITS_PER_UM as SCALE
from flakefinder.calibration.map_recipe import XY_TOL_MM
from flakefinder.hardware.camera import (ConstantSettings, NikonCamera, first_scene_frame,
    processing_codes, verified_exposure, white_balance_codes)
from flakefinder.hardware.motion import TangoXY, verify_tango_port
from flakefinder.hardware.optics import imaging_optics, set_aperture
from flakefinder.hardware.z_diagnostics import read_property
from flakefinder.imaging.images import write_json, write_png
from flakefinder.runtime import attended, checkpoint, event, observed, operator_input, progress
from flakefinder.workflows.focus_experiment import collect, read_active_objective, real_z, validate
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


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("experiment", choices=PLANS)
    p.add_argument("site", help="Stable site ID for resume")
    p.add_argument("--campaign", default="2026-12-09")
    p.add_argument("--aperture", type=float, choices=(1.2, 2., 2.4),
                   help="Use another qualified setting for a separate filtered repeat site")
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


def pending(plan, manifest):
    return [s for s in plan if manifest["steps"].get(s[0], {}).get("status") != "complete"]


def confirm(message):
    if operator_input(message + "\nType YES in this viewer to proceed.").strip().upper() != "YES":
        raise RuntimeError("Operator declined this step")


@contextmanager
def instruments(magnification, *, with_camera=False):
    cfg = MotionSettings()
    verify_tango_port(cfg.xy_port)
    limits = SimpleNamespace(z_min=None, z_max=None, tolerance=.02, command_units_per_um=SCALE,
                             timeout=10., settle=.1)
    with real_z(limits, connect=True) as z, TangoXY(cfg) as xy:
        def verify():
            owner = z.owner
            actual = read_active_objective(owner)
            if (actual[1] != magnification or read_property(owner.Device, "Connected") != 1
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
            yield camera, z, pose, verify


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


def stack(folder, camera, z, verify, verified_pose, context, center, spacing, *, science=False):
    folder.mkdir()
    slot, mag = verify()
    args = SimpleNamespace(allow_motion=True, objective=mag, objective_slot=slot, step=spacing,
                           half_range=None, start_z=round(center-1.2, 8), end_z=round(center+1.2, 8),
                           z_min=z.args.z_min, z_max=z.args.z_max, command_units_per_um=SCALE,
                           tolerance=z.args.tolerance, settle=z.args.settle, timeout=z.args.timeout,
                           sigma=1., repeats=2, roi=context["roi_xywh"], require_five=True,
                           focus_metric="opencv_cached", crop_only=True, target_type=context["target_type"],
                           full_frames=science, all_full_frames=science, upward_only=science)
    validate(args)
    result = collect(camera, z, args, folder, context=context, verify_xy=verified_pose)
    if result["status"] != "complete":
        raise RuntimeError(f"Stack stopped at {folder}")
    return result


def transfer_trial(folder,camera,z,verified_pose,context,guard,initial_pixels,initial_z):
    # The independent bracket has already been saved. Its focus is the
    # conventional fallback and the reference for scoring the trial.
    from flakefinder.optics.research_autofocus import adaptive, estimate, load_calibration
    path = folder/"adaptive.json"
    calibration_error = None
    try:
        frozen = load_calibration()
    except (OSError, ValueError, KeyError) as exc:
        calibration_error = str(exc)
    probes = []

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
        image = f"{label}.png"
        write_png(folder/image,pixels,frame.metadata)
        fit = dict(estimate_or_reject(pixels),measured_z_um=height)
        probes.append(dict(path=image, requested_z_um=target, readback_z_um=height, estimate=fit))
        write_json(path,dict(status="incomplete",probes=probes))
        return fit

    first = estimate_or_reject(initial_pixels)
    limits = context["approved_z_um"]
    supported = lambda target: limits[0] <= rounded_height(target) <= limits[1] and abs(target-initial_z)<=.75
    result = adaptive(first,observe,initial_z,supported)
    if result["status"]=="conventional-fallback":
        result["fallback"] = observe(context["reference_focus_um"],"bracket-fallback")
    write_json(path,dict(result,initial_estimate=first,initial_z_um=initial_z,
                         reference_focus_um=context["reference_focus_um"],probes=probes))


def stationary(folder, camera, z, verified_pose, context, offsets, guard):
    folder.mkdir()
    path = folder / "frames.json"
    result = dict(status="incomplete", context=context, frames=[])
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
        name = f"frame-{i+1:02d}.png"
        write_png(folder/name, pixels, frame.metadata)
        result["frames"].append(dict(path=name, requested_offset_um=offset, target_um=requested,
                                     z_before_um=before, pose=after, metadata=frame.metadata,
                                     ceiling_rgb_fraction=(pixels == 255).mean(axis=(0, 1)).tolist()))
        write_json(path, result)
        if len(offsets) == 4:
            trial = folder/f"trial-{i+1:02d}"
            trial.mkdir()
            transfer_trial(trial,camera,z,verified_pose,context,guard,pixels,before)
    result["status"] = "complete"
    write_json(path, result)


def filtered_exposure(camera, frame, roi):
    signal = float(np.percentile(crop(frame.pixels,roi)[...,1],95))
    if 30 <= signal <= 200:
        return frame
    exposure = frame.metadata["exposure_us"]
    factor = min(16.,110/max(1.,signal))
    target = int(np.clip(round(exposure*factor/1000)*1000,1000,950_000))
    if target != exposure:
        frame = verified_exposure(camera,target,initial=frame)
    return frame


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
        saved = qualified_reference(path) if product == "reference" else read(path)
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


def acquire(args, plan, folder, manifest, attempts):
    name, aperture, illumination = plan
    experiment = args.experiment
    mag = 100 if experiment == "bf-df" else 50
    mode = 2 if illumination == "darkfield" else 1
    is_cross = experiment in ("transfer", "filtered-cross")
    if experiment in ("filtered", "filtered-cross", "bf-df"):
        confirm(f"Select and verify {illumination} using the established lab controls, with no XY move.")
    with instruments(mag) as (_, _, pose, _):
        initial = pose()
    if manifest["site_pose"] is not None:
        check_xy(initial, manifest["site_pose"])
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
    center = rounded_height(initial["z_um"])
    bounds = acquisition_bounds(center, args.verified_z_range)
    if args.verified_z_range is None:
        confirm(f"{experiment}/{args.site} {name} at {mag:g}x. Verify the centered target, {illumination}, "
                f"aperture {aperture if aperture else 'current'}, and clearance. Approve bounded Z "
                f"{bounds[0]:.2f} to {bounds[1]:.2f} um at fixed XY {initial['stage_mm']}.")
    write_json(folder/"preflight.json",dict(initial_pose=initial,approved_z_um=bounds,verified_z_range_um=args.verified_z_range,
                                          experiment=experiment,
                                          site=args.site,step=name,aperture_mm=aperture,illumination=illumination))
    if aperture is not None:
        (folder/"aperture").mkdir()
        set_aperture(folder/"aperture", aperture, expected_pose=initial)

    with instruments(mag, with_camera=True) as (camera, z, pose, verify):
        check_pose(pose(), initial)
        z.args.z_min, z.args.z_max = bounds
        optics = imaging_optics(z.owner)
        if not optics or optics["observation_mode"] != mode or (aperture is not None and optics["aperture_mm"] != aperture):
            raise RuntimeError("Nikon optics do not match the approved mode and aperture")
        observed("optics", optics)
        checkpoint("before camera setting verification")
        frame = first_scene_frame(camera, 80)
        exposure = frame.metadata["exposure_us"]
        if experiment in ("layers", "diffraction") or name == "white-after":
            exposure = manifest.get("fixed_exposure_us", exposure)
        previous_exposure = None
        for attempt in attempts:
            reference = qualified_reference(attempt/"reference/stack.json")
            if reference is not None:
                previous_exposure = reference["reference_metadata"]["exposure_us"]
                break
        if previous_exposure is not None:
            exposure = previous_exposure
        frame = verified_exposure(camera, exposure, initial=frame)
        if frame.pixels.ndim != 3 or frame.pixels.dtype != np.uint8 or frame.metadata["mode"] != 1:
            raise RuntimeError("Expected full-frame RGB24")
        roi = centered_roi(frame, 512 if is_cross else 1024)
        if illumination == "560-nm" and previous_exposure is None:
            frame = filtered_exposure(camera,frame,roi)
            exposure = frame.metadata["exposure_us"]
        guard = ConstantSettings()
        guard.check(frame)
        context = dict(**initial, target_type="cross" if is_cross else "flake",
                       objective=mag, optics=optics, illumination=illumination, approved_z_um=bounds,
                       reference_metadata=frame.metadata, roi_xywh=roi)
        signature = {key: frame.metadata[key] for key in ("gain", "mode", "color", "width", "height")}
        signature.update(processing=processing_codes(frame.metadata), wb=list(white_balance_codes(frame.metadata)))
        if experiment != "bf-df" and manifest.get("camera_signature", signature) != signature:
            raise RuntimeError("Camera settings changed between conditions")
        write_png(folder/"observation.png", crop(frame.pixels, roi), frame.metadata)
        write_json(folder/"observation.json", context)

        def verified_pose():
            current = pose()
            check_xy(current, initial)
            if imaging_optics(z.owner) != optics:
                raise RuntimeError("Optical settings changed during acquisition")
            return current

        reference_folder = folder/"reference"
        focus = None
        saved_reference = next(completed_products(attempts, "reference", "stack.json", frame, context), None)
        if saved_reference:
            reference_folder, ref = saved_reference
            focus = focus_height(ref)
        if focus is None:
            ref = stack(reference_folder, camera, z, verify, verified_pose, context, center, .2)
            focus = focus_height(ref)
        context["reference_focus_um"] = focus
        scientific = experiment in ("diffraction", "filtered", "filtered-cross")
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
                stack(product_folder, camera, z, verify, verified_pose, context,
                      rounded_height(focus), .1, science=True)
            else:
                stationary(product_folder, camera, z, verified_pose, context,
                           OFFSETS if experiment == "transfer" else (0.,)*5, guard)
        initial_now = verified_pose()
        final = z.move(initial["z_um"], expected_z=initial_now["z_um"])
        result = dict(status="complete", site_pose=initial, reference_focus_um=focus,
                      final_z_um=final, context=context, exposure_us=exposure, camera_signature=signature,
                      reference_path=reference_folder.relative_to(folder.parent).as_posix(),
                      product_path=product_folder.relative_to(folder.parent).as_posix())
    write_json(folder/"result.json", result)
    return result


def main(argv=None):
    command_parser = parser()
    args = command_parser.parse_args(argv)
    if args.verified_z_range is not None:
        low, high = args.verified_z_range
        if args.experiment == "bf-df":
            command_parser.error("--verified-z-range is for the 50x brightfield experiments")
        if not np.isfinite([low, high]).all() or low >= high:
            command_parser.error("--verified-z-range requires two finite, increasing Nikon Z values")
    check_id(args.site)
    root = campaign_path(args.campaign) / args.experiment / args.site
    path = root / "manifest.json"
    recovery = f".\\ff.cmd research-acquire {args.experiment} {args.site} --campaign {args.campaign}"
    if args.verified_z_range is not None:
        recovery += f" --verified-z-range {low!r} {high!r}"
    manifest = read(path) if path.exists() else dict(schema=1, experiment=args.experiment, site=args.site,
                campaign=args.campaign, site_pose=None, steps={}, recovery=recovery)
    plan = PLANS[args.experiment]
    if args.aperture is not None:
        if args.experiment not in ("filtered", "filtered-cross"):
            parser().error("--aperture is only for a separately named filtered repeat")
        plan = [(key,args.aperture,band) for key,_,band in plan]
        recovery += f" --aperture {args.aperture:g}"
    if "plan" in manifest and manifest["plan"] != [list(step) for step in plan]:
        parser().error("This site has a different recorded plan. Use a new site ID.")
    manifest.update(plan=plan,recovery=recovery)
    if args.dry_run:
        print(json.dumps(dict(output=str(root), requested=plan, pending=pending(plan, manifest),
                              start_offsets_um=OFFSETS if args.experiment=="transfer" else [],
                              clearance_half_range_um=CLEARANCE, verified_z_range_um=args.verified_z_range,
                              recovery=recovery), indent=2))
        return 0
    if not attended():
        raise RuntimeError("Launch via ff.cmd research-acquire for service ownership and viewer approval")
    root.mkdir(parents=True, exist_ok=True)
    event("dataset_destination", path=str(root))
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
    print(f"Completed or already saved: {path}", flush=True)
    return 0
