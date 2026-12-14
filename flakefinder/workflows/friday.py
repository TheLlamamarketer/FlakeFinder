"""Acquire or review the short, supervised Friday calibration measurements."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import numpy as np

from flakefinder.workflows import sample_surface
from flakefinder.hardware.camera import ConstantSettings, processing_codes, verified_exposure, white_balance_codes
from flakefinder.hardware.optics import imaging_optics
from flakefinder.calibration.crosses import detect_crosses
from flakefinder.calibration import friday_envelope
from flakefinder.workflows.focus_experiment import collect, report, save_png, validate
from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.map_recipe import FRIDAY_LOG_SIGMA_PX, XY_TOL_MM, Z_SCALE, Z_TOL, check_xy, example, objective_for, read_recipe
from flakefinder.calibration.objective_review import MAGNIFICATIONS, analyze, figures, observation, profile, verify_profile
from flakefinder.hardware.z_diagnostics import Z_FIELDS, read_property
from flakefinder.workflows.recover_map import checked_rotation, devices


def new_directory(path):
    path.mkdir(parents=True, exist_ok=False)
    return path


def stamp():
    return datetime.now(timezone.utc).isoformat()


def read_pose(xy, z, verify):
    verify()
    r, units = checked_rotation(xy)
    return dict(stage_mm=xy.position_native(), z_um=z.position(), stage_rotation_deg=r,
                stage_rotation_unit_code=units)


def check_pose(actual, expected, tolerance=Z_TOL):
    if (np.max(abs(np.subtract(actual["stage_mm"], expected["stage_mm"]))) > XY_TOL_MM
            or abs(actual["z_um"]-expected["z_um"]) > tolerance
            or actual["stage_rotation_unit_code"] != expected["stage_rotation_unit_code"]
            or abs(actual["stage_rotation_deg"]-expected["stage_rotation_deg"]) > .02):
        raise RuntimeError("Live XYZ or rotation differs from the reviewed observation")


def controller_readback(owner, z):
    def values(obj, fields):
        result = {}
        for name in fields:
            try:
                result[name] = read_property(obj, name)
            except Exception as exc:
                result[name] = dict(unavailable=f"{type(exc).__name__}: {exc}")
        return result

    nose = owner.Nosepiece
    return dict(z=values(z.drive, Z_FIELDS),
                controller=values(owner, ("SystemName", "VersionOfSDK", "IsLocked")),
                nosepiece=values(nose, ("Position", "LowerLimit", "UpperLimit", "IsInterlockEnabled",
                                       "IsNosepieceControlError")),
                objectives=[values(obj, ("Position", "Magnification", "Name", "WorkingDistance",
                                         "NumericalAperture")) for obj in nose.Objectives])


def read_lvsetup(path):
    data = path.read_bytes()
    declaration = re.match(rb'<\?xml[^>]+encoding=["\x27]([^"\x27]+)', data)
    encoding = declaration.group(1).decode("ascii") if declaration else None
    root = ET.fromstring(data.decode(encoding) if encoding else data)
    if root.tag != "LVSetup":
        raise ValueError("Expected a readable LVSetup XML export")
    fields = ("NOSEPIECE/ITEM", "NOSEPIECE/OPTIONAL", "NOSEPIECE/SAFETY",
              "CONTROL/FOCUSDRIVE/ALF", "CONTROL/FOCUSDRIVE/FOCUSCOMPENSATION",
              "CONTROL/FOCUSDRIVE/LOWERLIMITATION", "CONTROL/FOCUSDRIVE/UPPERLIMITATION")
    return {name: [dict(node.attrib) for node in root.findall(name)] for name in fields}


def cross_pixel(pixels, cfg, template):
    cfg = dict(cfg, template=str(template.resolve()))
    crosses = detect_crosses(pixels, objective_for(cfg, template.parent))
    mid = (np.asarray(cfg["frame_wh"])-1)/2
    if not crosses:
        raise ValueError("Cross missing from the observation; inspect the saved field")
    distances = [np.linalg.norm([cross.x-mid[0], cross.y-mid[1]]) for cross in crosses]
    closest = crosses[int(np.argmin(distances))]
    if min(distances) > .35*min(cfg["frame_wh"]):
        raise ValueError("Center the selected cross before teaching; the nearest match is too far off-axis")
    return [closest.x, closest.y]


def pixel_in_frame(pixels, pixel):
    h, w = pixels.shape[:2]
    if not (0 <= pixel[0] < w and 0 <= pixel[1] < h):
        raise ValueError("Pixel coordinates must be in the original full-size image")
    return list(pixel)


def record_point(args):
    cfg = example(args.objective)
    out = new_directory(args.output)
    with devices(cfg, None, False, live=False) as (camera, xy, z, verify, slot):
        before = read_pose(xy, z, verify)
        optical_state = imaging_optics(getattr(z, "owner", None))
        frame = camera.fresh_frame()
        ConstantSettings().check(frame)
        direct_exposure = getattr(args, "exposure_us", None)
        if direct_exposure is not None:
            frame = verified_exposure(camera, direct_exposure, initial=frame)
            ConstantSettings().check(frame)
        if args.exposure_scale != 1 and not args.exposure_from:
            raise ValueError("Exposure scaling requires a recorded reference")
        if args.exposure_from:
            from flakefinder.calibration.imaging_profile import OBJECTIVE_MATCH_US, matched_objective_exposure
            source = observation(args.exposure_from)
            if (source["mounting_id"] != args.mounting or source["illumination"] != args.illumination
                    or source.get("optics") != optical_state):
                raise ValueError("Use the current mounting and unchanged illumination for exposure matching")
            reference = dict(source["metadata"])
            reference["exposure_us"] = round(reference["exposure_us"]*args.exposure_scale)
            requested = matched_objective_exposure(source["objective"],args.objective,reference)
            if (requested is None or frame.metadata["gain"] != source["metadata"]["gain"]
                    or white_balance_codes(frame.metadata) != white_balance_codes(source["metadata"])):
                raise ValueError("Exposure match requires the qualified gain, white balance and exposure range")
            if not .7 <= requested/OBJECTIVE_MATCH_US[args.objective] <= 1.4:
                raise ValueError("Rounded exposure is outside the qualified range")
            original_us = frame.metadata["exposure_us"]
            frame = verified_exposure(camera, requested, initial=frame)
            ConstantSettings().check(frame)
            if frame.metadata["exposure_us"] != requested:
                raise RuntimeError("Delivered exposure differs from the verified match")
            if args.max_clipping is not None:
                ceiling = np.max(np.mean(frame.pixels == 255,axis=(0,1)))
                if ceiling >= args.max_clipping:
                    save_png(out/"clipped-exposure.png",frame.pixels,frame.metadata)
                    if original_us != requested:
                        verified_exposure(camera, original_us, initial=frame)
                    raise ValueError(f"Exposure rejected at {ceiling:.2%} full-frame channel clipping")
        actual = read_pose(xy, z, verify)
        check_pose(actual, before)
        if frame.metadata["color"] != 1 or list(frame.pixels.shape[1::-1]) != cfg["frame_wh"]:
            raise RuntimeError("Use the full DS-Fi3 RGB24 mode")
        record = dict(**actual, utc=stamp(), mounting_id=args.mounting, feature_id=args.feature,
                      illumination=args.illumination, gamma=args.gamma, objective=args.objective,
                      slot=slot, frame_wh=cfg["frame_wh"], metadata=frame.metadata,
                      white_balance_rgb=white_balance_codes(frame.metadata), processing=processing_codes(frame.metadata))
        from flakefinder.calibration.imaging_profile import exposure_predictions

        if optical_state != imaging_optics(getattr(z, "owner", None)):
            raise RuntimeError("Nikon aperture, observation mode or cassette changed during the point")
        if optical_state is not None:
            record["optics"] = optical_state
        if direct_exposure is not None:
            record["requested_exposure_us"] = direct_exposure
        record["matched_exposures_us"] = exposure_predictions(args.objective,frame.metadata)
        if args.exposure_from:
            record.update(exposure_source=str(args.exposure_from.resolve()),requested_exposure_us=requested,
                          exposure_scale=args.exposure_scale)
            print(f"{args.objective}x exposure requested {requested/1000:g} ms; delivered {frame.metadata['exposure_us']/1000:g} ms")
        if args.edge_side:
            from flakefinder.workflows.chip_edge_focus import EDGE_ROIS
            record["stack_roi"] = list(EDGE_ROIS[args.edge_side])
        save_png(out/"observation.png", frame.pixels)
        write_json(out/"observation.json", record)
        if args.controller:
            write_json(out/"controller.json", controller_readback(z.owner, z))
    if args.template:
        record["pixel"] = cross_pixel(frame.pixels, cfg, args.template)
    elif args.pixel:
        record["pixel"] = pixel_in_frame(frame.pixels, args.pixel)
    if args.box:
        x, y, w, h = args.box
        if min(x, y) < 0 or min(w, h) < 17 or x+w > cfg["frame_wh"][0] or y+h > cfg["frame_wh"][1]:
            raise ValueError("Choose a complete cross crop inside the original image")
        save_png(out/"template.png", frame.pixels[y:y+h, x:x+w])
        record["pixel"] = cross_pixel(frame.pixels, cfg, out/"template.png")
    write_json(out/"observation.json", record)
    print({k: record[k] for k in ("objective", "stage_mm", "z_um", "stage_rotation_deg", "stage_rotation_unit_code")})
    print(out.resolve())


def record_stack(args):
    from flakefinder.imaging.focus import stack_sigma

    point = observation(args.point)
    xy_bounds, z_bounds, approval = friday_envelope.resolve(args, point, args.scope, needs_xy=False)
    refine = getattr(args, "refine", False)
    adaptive = bool(approval) and not args.upward_only
    if (getattr(args, "adaptive", False) or refine) and not adaptive:
        raise ValueError("Adaptive focus requires an approved envelope and a bidirectional stack")
    options = SimpleNamespace(allow_motion=True, objective=point["objective"],
                              objective_slot=point["slot"], half_range=args.half, step=args.step,
                              command_units_per_um=Z_SCALE, tolerance=Z_TOL, settle=.4, timeout=10.,
                              sigma=stack_sigma(point["objective"],args.target_type,args.sigma,FRIDAY_LOG_SIGMA_PX),
                              focus_metric=args.focus_metric,target_type=args.target_type,require_five=args.require_five,
                              repeats=args.frames, roi=args.roi, full_frames=args.full_frames,
                              archive_png=getattr(args, "archive_png", False),
                              flatfield_profile=getattr(args, "flatfield_profile", None),
                              upward_only=args.upward_only,
                              continuous_requested=True, average_only=True,
                              z_min=z_bounds[0], z_max=z_bounds[1])
    seed = None
    if getattr(args, "surface_seed", False):
        from flakefinder import sessions
        if not approval:
            raise ValueError("Surface-guided stacks need a reviewed motion envelope")
        with sessions.database() as db:
            seed = sessions.check_observation(db, point["mounting_id"], args.point)
        if seed["status"] != "compatible_observation":
            raise ValueError(f'Surface is unsuitable for this point: {seed["status"]}')
        offset = round((seed["predicted_z_um"]-point["z_um"])*Z_SCALE)/Z_SCALE
        center = point["z_um"]+offset
        options.start_z, options.end_z = center-args.half, center+args.half
        options.half_range = None
    validate(options)
    cfg = dict(example(point["objective"]), z_bounds_um=z_bounds,
               stage_rotation_deg=point["stage_rotation_deg"], settle_s=options.settle,
               stage_rotation_unit_code=point["stage_rotation_unit_code"])
    out = new_directory(args.output)
    with devices(cfg, None, True) as (camera, xy, z, verify, slot):
        if slot != options.objective_slot:
            raise RuntimeError("Objective slot differs from the observed slot")
        actual = read_pose(xy, z, verify)
        check_pose(actual, point)
        expected_profile = profile(point)
        verify_profile(camera.fresh_frame().metadata, expected_profile,
                       optics=imaging_optics(getattr(z, "owner", None)) if "optics" in expected_profile else None)

        def verify_xy():
            verify()
            r, units = checked_rotation(xy)
            pose = dict(stage_mm=xy.position_native(), z_um=point["z_um"], stage_rotation_deg=r,
                        stage_rotation_unit_code=units)
            check_pose(pose, point)
            if approval:
                check_xy(pose["stage_mm"], {"xy_bounds_mm": np.asarray(xy_bounds).reshape(2, 2)})
            return pose

        context = {key: point[key] for key in ("stage_mm", "stage_rotation_deg", "stage_rotation_unit_code",
                                                "mounting_id", "feature_id", "illumination", "gamma")}
        if "optics" in point:
            context["optics"] = point["optics"]
        context["observation"] = str(args.point.resolve())
        if seed is not None:
            context["surface_seed"] = dict(predicted_z_um=seed["predicted_z_um"], start_z_um=options.start_z,
                                           end_z_um=options.end_z)
        if approval:
            context["motion_envelope"] = approval
            verify_xy()
        journal = collect(camera, z, options, out, context=context, verify_xy=verify_xy)
        if "optics" in expected_profile and imaging_optics(getattr(z, "owner", None)) != expected_profile["optics"]:
            journal.update(status="failed", optics_error="Optical readback changed during acquisition")
            write_json(out/"stack.json", journal)
            return 2
        if adaptive:
            from flakefinder.workflows.focus_recovery import plan
            decision = plan(journal, z_bounds, options.step, refine=refine)
            decision["initial_stack"] = "stack.json"
            decision["followup_budget"] = 1
            write_json(out/"adaptive-focus.json", decision)
            if decision["action"] in ("extend", "refine"):
                next_options = SimpleNamespace(**vars(options))
                next_options.half_range = None
                next_options.start_z = decision["start_z_um"]
                next_options.end_z = decision["end_z_um"]
                next_options.step = decision["step_um"]
                validate(next_options)
                check_pose(read_pose(xy, z, verify), point)
                verify_profile(camera.fresh_frame().metadata, expected_profile,
                               optics=imaging_optics(getattr(z, "owner", None)) if "optics" in expected_profile else None)
                followup = new_directory(out/"adaptive-followup")
                decision.update(followup_stack="adaptive-followup/stack.json", followup_status="started")
                write_json(out/"adaptive-focus.json", decision)
                second = collect(camera, z, next_options, followup, context=context, verify_xy=verify_xy)
                if "optics" in expected_profile and imaging_optics(getattr(z, "owner", None)) != expected_profile["optics"]:
                    second.update(status="failed", optics_error="Optical readback changed during acquisition")
                    write_json(followup/"stack.json", second)
                decision["followup_status"] = second["status"]
                if second["status"] == "complete":
                    curve = second["focus"][second["selected_focus_curve"]]
                    decision["followup_accepted"] = all(curve[key]["accepted"] for key in ("forward","reverse"))
                    report(followup, second)
                write_json(out/"adaptive-focus.json", decision)
                if second["status"] != "complete":
                    return 2
    if journal["status"] == "complete":
        report(out, journal)
        print(out.resolve())
        return 0
    return 2


def surface_plan(args):
    if not np.isfinite(args.pitch) or args.pitch <= 0:
        raise ValueError("Supply a positive measured cross spacing in mm")
    data = read_recipe(args.calibration)
    optical = data["objectives"]["50"]
    plan = sample_surface.draft(sparse=True)
    plan["mounting_id"] = data["mounting_id"]
    cfg = plan["recipe"]
    center = observation(args.points/"center")
    xy_bounds, z_bounds, approval = friday_envelope.resolve(args, center, "scan")
    for name, landmark in plan["landmarks"].items():
        folder = args.points/name
        row = observation(folder)
        if (row["mounting_id"] != data["mounting_id"] or row["objective"] != 50 or row["feature_id"] != name
                or row["slot"] != optical["slot"] or row["stage_rotation_unit_code"] != data["stage_rotation_unit_code"]
                or abs(row["stage_rotation_deg"]-data["stage_rotation_deg"]) > .02):
            raise ValueError(f"{name} differs from the 50x teaching setup")
        verify_profile(row["metadata"], optical["profile"], optics=row.get("optics"))
        wh = np.asarray(row["frame_wh"])
        xy = np.asarray(row["stage_mm"]) + np.asarray(optical["pixel_to_stage_um"]) @ (
            np.asarray(row["pixel"]) - (wh-1)/2)/1000
        landmark.update(xy_mm=xy.tolist(), seed_z_um=row["z_um"], observation=str(folder.resolve()))
    cfg.update(template=str(args.template.resolve()), pixel_to_stage_um=optical["pixel_to_stage_um"],
               xy_bounds_mm=np.asarray(xy_bounds).reshape(2, 2).tolist(), z_bounds_um=z_bounds,
               origin_mm=plan["landmarks"]["center"]["xy_mm"],
               column_neighbor_mm=(np.asarray(plan["landmarks"]["center"]["xy_mm"])+[args.pitch, 0]).tolist(),
               row_neighbor_mm=(np.asarray(plan["landmarks"]["center"]["xy_mm"])+[0, args.pitch]).tolist(),
               stage_rotation_deg=data["stage_rotation_deg"], stage_rotation_unit_code=data["stage_rotation_unit_code"])
    plan.update(starting_xy_mm=center["stage_mm"], starting_z_um=center["z_um"],
                expected_white_balance_rgb=optical["profile"]["white_balance_rgb"],
                camera_profile=optical["profile"], illumination=optical["profile"]["illumination"])
    if approval:
        plan["motion_envelope"] = approval
    if args.output.exists():
        raise FileExistsError(args.output)
    plan, _, radius, taught = sample_surface.load_plan(args.output, plan)
    write_json(args.output, plan)
    sample_surface.preview_plan(plan, radius, taught)


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    point = sub.add_parser("point", help="Record one full RGB field and XYZ/R without a move")
    exposure = point.add_mutually_exclusive_group()
    exposure.add_argument("--exposure-from", type=Path, help="Apply the frozen exposure transfer from this observation")
    exposure.add_argument("--exposure-us", type=int, help="Set and verify manual exposure in delivered camera metadata")
    point.add_argument("--exposure-scale",type=float,default=1.)
    point.add_argument("--max-clipping",type=float,choices=(.01,),help="Reject a matched exposure if any channel clips at 1%% or more")
    point.add_argument("--edge-side", choices=("top", "right", "bottom", "left"))
    point.add_argument("objective", type=int, choices=MAGNIFICATIONS)
    point.add_argument("output", type=Path)
    point.add_argument("--mounting", required=True)
    point.add_argument("--feature", required=True)
    point.add_argument("--illumination", required=True)
    point.add_argument("--gamma")
    marks = point.add_mutually_exclusive_group()
    marks.add_argument("--template", type=Path)
    marks.add_argument("--pixel", type=float, nargs=2)
    marks.add_argument("--box", type=int, nargs=4)
    point.add_argument("--controller", action="store_true")
    point.add_argument("--exclusive", action="store_true", required=True)
    stack = sub.add_parser("stack", help="Run a focus stack at a previously recorded point")
    stack.add_argument("--upward-only", action="store_true", help="Measure increasing Z only")
    from flakefinder.imaging.focus import STACK_METRICS, TARGET_TYPES

    stack.add_argument("--sigma", type=float)
    stack.add_argument("--focus-metric", choices=STACK_METRICS, default="opencv_cached")
    stack.add_argument("--target-type", choices=TARGET_TYPES, default="generic")
    stack.add_argument("--require-five", action="store_true")
    stack.add_argument("point", type=Path)
    stack.add_argument("output", type=Path)
    stack.add_argument("--half", type=float, required=True)
    stack.add_argument("--step", type=float, required=True)
    stack.add_argument("--frames", type=int, choices=(1, 2), default=2,
                       help="Frames per height. Saves one pixel-averaged image for a pair (default: 2)")
    stack.add_argument("--z-bounds", type=float, nargs=2)
    stack.add_argument("--envelope", type=Path)
    stack.add_argument("--scope", choices=("local", "scan"), default="local")
    stack.add_argument("--adaptive", action="store_true",
                       help="Require an approved envelope for the automatic bidirectional recovery")
    stack.add_argument("--surface-seed", action="store_true",
                       help="Center the first bracket on the current verified in-hull surface prediction")
    stack.add_argument("--refine", action="store_true",
                       help="Allow one finer follow-up if the initial fits already bracket focus")
    stack.add_argument("--roi", type=int, nargs=4)
    stack.add_argument("--full-frames", action="store_true", help="Also keep one full TIFF per sampled height and direction, averaged for pairs")
    stack.add_argument("--archive-png", action=argparse.BooleanOptionalAction, default=True,
                       help="Verify lossless PNGs in the background (enabled by default)")
    stack.add_argument("--flatfield-profile", type=Path, help="Generate background display PNGs with a compatible profile")
    stack.add_argument("--approve-motion", action="store_true", help=argparse.SUPPRESS)
    obj = sub.add_parser("objectives", help="Fit pixel matrix, XY/Z offsets and focus width offline")
    obj.add_argument("observations", type=Path)
    obj.add_argument("output", type=Path)
    obj.add_argument("--magnifications", type=int, nargs="+", choices=MAGNIFICATIONS, default=MAGNIFICATIONS)
    cfg = sub.add_parser("lvsetup", help="Read a selected current or archived LVSetup XML file")
    cfg.add_argument("xml", type=Path)
    cfg.add_argument("output", type=Path)
    envelope = sub.add_parser("envelope", help="Record operator-cleared limits from a stationary observation")
    envelope.add_argument("point", type=Path)
    envelope.add_argument("output", type=Path)
    envelope.add_argument("--approved-by", default="", help=argparse.SUPPRESS)
    for scope in ("local", "scan"):
        envelope.add_argument(f"--{scope}-xy", type=float, nargs=4)
        envelope.add_argument(f"--{scope}-z", type=float, nargs=2)
    sparse = sub.add_parser("surface-plan", help="Build a sparse plan from fresh centered 50x observations")
    sparse.add_argument("points", type=Path)
    sparse.add_argument("calibration", type=Path)
    sparse.add_argument("template", type=Path)
    sparse.add_argument("output", type=Path)
    sparse.add_argument("--xy-bounds", type=float, nargs=4)
    sparse.add_argument("--z-bounds", type=float, nargs=2)
    sparse.add_argument("--envelope", type=Path)
    sparse.add_argument("--pitch", type=float, required=True, help="Fresh nearest-cross spacing in mm")
    edges = sub.add_parser("edges", help="Resolve optically marked chip sides and optional corner geometry")
    edges.add_argument("points", type=Path)
    edges.add_argument("calibration", type=Path)
    edges.add_argument("output", type=Path)
    edges.add_argument("--objective", type=int, choices=MAGNIFICATIONS, default=5)
    overview = sub.add_parser("overview", help="Stitch original low-power fields at their measured XY")
    overview.add_argument("calibration", type=Path)
    overview.add_argument("output", type=Path)
    overview.add_argument("points", type=Path, nargs="+")
    transfer = sub.add_parser("transfer-review", help="Compare a recorded A–B–A revisit")
    transfer.add_argument("calibration", type=Path)
    transfer.add_argument("output", type=Path)
    transfer.add_argument("points", type=Path, nargs=3, metavar="A_B_A")
    transfer.add_argument("--surfaces", type=Path, nargs=2, metavar=("CHIP_A", "CHIP_B"))
    route = sub.add_parser("route-plan", help="Build a predicted-Z survey or high-magnification revisit")
    route.add_argument("start", type=Path)
    route.add_argument("objectives", type=Path)
    route.add_argument("focus", type=Path)
    route.add_argument("template", type=Path)
    route.add_argument("output", type=Path)
    route.add_argument("--model", choices=("static_plane", "drift_plane", "piecewise_linear"), required=True)
    route.add_argument("--reference", type=Path, help="A fresh accepted stack on the 50x center reference")
    route.add_argument("--local-validation", nargs="+", help="Optional restriction to named passing holdouts")
    route.add_argument("--xy-bounds", type=float, nargs=4)
    route.add_argument("--z-bounds", type=float, nargs=2)
    route.add_argument("--envelope", type=Path)
    route.add_argument("--pitch", type=float, required=True)
    visits = route.add_mutually_exclusive_group(required=True)
    visits.add_argument("--tile", type=float, nargs=2, action="append")
    visits.add_argument("--survey", type=Path, help="Revisit candidates from this completed survey folder")
    route.add_argument("--ids", nargs="+")
    for name in ("route-show", "route-run", "route-evidence"):
        command = sub.add_parser(name)
        command.add_argument("source", type=Path)
        if name == "route-run":
            command.add_argument("output", type=Path)
            command.add_argument("--approve-motion", action="store_true", help=argparse.SUPPRESS)
        elif name == "route-evidence":
            command.add_argument("output", type=Path)
    return root


def main(argv=None):
    root = parser()
    args = root.parse_args(argv)
    if args.command == "point":
        record_point(args)
    elif args.command == "stack":
        return record_stack(args)
    elif args.command == "envelope":
        friday_envelope.create(args)
    elif args.command == "lvsetup":
        if args.output.exists():
            raise FileExistsError(args.output)
        write_json(args.output, dict(source=str(args.xml.resolve()), raw=read_lvsetup(args.xml)))
    elif args.command == "objectives":
        if 50 not in args.magnifications or len(set(args.magnifications)) != len(args.magnifications):
            root.error("Include 50x as the reference and list each objective at most once")
        result = analyze(args.observations, args.magnifications)
        new_directory(args.output)
        write_json(args.output/"objectives.json", result)
        figures(args.observations, args.output, result)
        print(args.output/"objectives.json")
    elif args.command == "surface-plan":
        surface_plan(args)
    elif args.command == "edges":
        from flakefinder.calibration import chip_edges
        result = chip_edges.analyze(args.points, read_recipe(args.calibration), args.objective)
        new_directory(args.output)
        write_json(args.output/"edges.json", result)
        chip_edges.figures(args.output, result)
        print(args.output/"edges.json")
    elif args.command == "overview":
        from flakefinder.analysis.evidence_plots import overview_mosaic
        overview_mosaic(args.output, args.points, read_recipe(args.calibration))
        print(args.output/"mosaic.png")
    elif args.command == "transfer-review":
        from flakefinder.calibration.objective_review import transfer_review
        if args.output.exists():
            raise FileExistsError(args.output)
        write_json(args.output, transfer_review(args.points, read_recipe(args.calibration), args.surfaces))
        print(args.output)
    elif args.command == "route-evidence":
        from flakefinder.analysis.evidence_plots import route_figures
        new_directory(args.output)
        route_figures(args.source, args.output, read_recipe(args.source/"run.json"))
        print(args.output)
    else:
        from flakefinder.workflows import friday_route
        if args.command == "route-plan":
            friday_route.build(args)
        else:
            plan = read_recipe(args.source)
            friday_route.validate(plan, args.source)
            friday_route.show(plan)
            if args.command == "route-run":
                return friday_route.acquire(plan, args.source, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
