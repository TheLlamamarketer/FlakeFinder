"""Plan and run a bounded predicted-Z survey or candidate revisit."""

from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from flakefinder.calibration.crosses import detect_crosses
from flakefinder.workflows.focus_experiment import log_energy
from flakefinder.calibration.friday_envelope import resolve
from flakefinder.imaging.images import gray, read_image, write_json, write_tiff
from flakefinder.calibration.map_recipe import FRIDAY_LOG_SIGMA_PX, check_xy, example, finite_array, objective_for, read_recipe, snapped_z
from flakefinder.calibration.objective_review import observation, verify_profile
from flakefinder.ui.map_preview import OperatorStop
from flakefinder.workflows.recover_scan import Scan, SiteRejected, check_order
from flakefinder.calibration.surface_models import model_set, triangle_interpolator
from flakefinder.workflows.recover_map import devices
from flakefinder.workflows.sample_surface import EvidenceScan, export_crops, verify_rotation


def build(args):
    start = observation(args.start)
    xy_bounds, z_bounds, approval = resolve(args, start, "scan")
    optical = read_recipe(args.objectives)
    comparison = read_recipe(args.focus)
    run = read_recipe(Path(comparison["source"])/"run.json")
    mag = start["objective"]
    calibration = optical["objectives"][str(mag)]
    mode = "revisit" if args.survey else "survey"
    if not calibration["ready"]:
        raise ValueError("Resolve the objective's registration and focus checks before this route")
    if (start["mounting_id"] != optical["mounting_id"] or start["mounting_id"] != run["plan"]["mounting_id"]
            or start["slot"] != calibration.get("slot", start["slot"])
            or start["stage_rotation_unit_code"] != optical["stage_rotation_unit_code"]
            or abs(start["stage_rotation_deg"]-optical["stage_rotation_deg"]) > .02):
        raise ValueError("Use a current observation from the calibrated mounting and rotation")
    verify_profile(start["metadata"], calibration["profile"], optics=start.get("optics"))
    model_stats = comparison["models"].get(args.model)
    if not model_stats or (not model_stats["ready"] and not args.local_validation):
        raise ValueError("Choose a validated model or restrict the route to three passing local holdouts")
    training, refs = comparison["training"], comparison["references"]
    models, _, _ = model_set(training, refs)
    interpolate = models["piecewise_linear"]
    local = None
    if args.local_validation:
        passes = {p["visit"] for p in comparison["optical_checks"] if p["model"] == args.model and p["passed"]}
        matched = {r["id"]: r for r in comparison["rows"] if r["model"] == args.model
                   and r.get("status") == "evaluated" and abs(r["causal_error_um"]) <= .4}
        ids = args.local_validation
        if len(set(ids)) < 3 or not set(ids) <= (passes & matched.keys()):
            raise ValueError("Use at least three distinct sites that passed both paired and causal holdout checks")
        local = triangle_interpolator([matched[key]["xy_mm"] for key in dict.fromkeys(ids)], np.zeros(len(set(ids))))
    offset_mm = np.asarray(calibration["parcentric_vs_50_um"])/1000
    offset_z = calibration["parfocal_vs_50_um"]
    shift = refs[-1]["z_um"]-refs[0]["z_um"]
    if args.reference:
        ref = read_recipe(args.reference/"stack.json")
        ref_plan = run["plan"]["landmarks"]["center"]
        curve = ref["focus"]["log_energy"]
        if (ref["mounting_id"] != start["mounting_id"] or ref["objective"] != 50
                or ref.get("feature_id") != "center" or ref["status"] != "complete"
                or ref.get("stage_rotation_unit_code") != start["stage_rotation_unit_code"]
                or abs(ref["stage_rotation_deg"]-start["stage_rotation_deg"]) > .02
                or np.linalg.norm(np.subtract(ref["stage_mm"], ref_plan["xy_mm"])) > .003
                or not all(curve[key]["accepted"] for key in ("forward", "reverse"))
                or curve["direction_difference_um"] > .20):
            raise ValueError("Use a newly verified stack of the same 50x center reference")
        verify_profile(ref["reference_metadata"], run["plan"]["camera_profile"], optics=ref.get("optics"))
        shift = curve["forward"]["z_um"]-refs[0]["z_um"]
    delta = 0. if args.model == "static_plane" else shift
    if mode == "revisit":
        survey = read_recipe(args.survey/"run.json")
        if (survey["status"] != "complete" or survey["plan"]["mode"] != "survey"
                or survey["plan"]["mounting_id"] != start["mounting_id"]
                or survey["plan"]["recipe"]["objective"] >= mag
                or survey["plan"]["recipe"]["stage_rotation_unit_code"] != start["stage_rotation_unit_code"]
                or abs(survey["plan"]["recipe"]["stage_rotation_deg"]-start["stage_rotation_deg"]) > .02):
            raise ValueError("Use a completed lower-magnification survey from this mounting and rotation")
        lookup = {candidate["id"]: candidate for candidate in survey["candidates"]}
        ids = args.ids or list(lookup)[:3]
        if not ids or len(ids) > 5 or len(set(ids)) != len(ids) or any(key not in lookup for key in ids):
            raise ValueError("Select up to five distinct detected candidate IDs")
        targets = [(key, np.array(lookup[key]["xy_at_50_mm"])+offset_mm) for key in ids]
    else:
        targets = [(f"tile_{i+1:02d}", np.array(xy)) for i, xy in enumerate(args.tile)]
        if not 2 <= len(targets) <= 9:
            raise ValueError("Use 2–9 overlapping survey fields")

    cfg = dict(example(mag), template=str(args.template.resolve()), sigma_px=FRIDAY_LOG_SIGMA_PX,
               frame_wh=calibration["frame_wh"], pixel_to_stage_um=calibration["pixel_to_stage_um"],
               xy_bounds_mm=np.asarray(xy_bounds).reshape(2, 2).tolist(), z_bounds_um=z_bounds,
               stage_rotation_deg=start["stage_rotation_deg"],
               stage_rotation_unit_code=start["stage_rotation_unit_code"])
    sites = []
    for name, xy in targets:
        xy50 = xy-offset_mm
        if not np.isfinite(interpolate(xy50)):
            raise ValueError(f"{name} lies outside the current spatial training footprint")
        if local is not None and not np.isfinite(local(xy50)):
            raise ValueError(f"{name} lies outside the local validation footprint")
        z = snapped_z(models[args.model](xy50)+delta+offset_z, cfg["z_bounds_um"])
        sites.append(dict(id=name, xy_mm=xy.tolist(), z_um=z))
    plan = dict(mode=mode, recipe=cfg, sites=sites, start=start, pitch_mm=args.pitch,
                profile=calibration["profile"], parcentric_vs_50_um=calibration["parcentric_vs_50_um"],
                mounting_id=start["mounting_id"], focus_model=args.model, applied_drift_um=delta,
                local_validation=args.local_validation, source_focus=str(args.focus.resolve()),
                source_survey=str(args.survey.resolve()) if args.survey else None,
                source_center_stack=str(args.reference.resolve()) if args.reference else None)
    if approval:
        plan["motion_envelope"] = approval
    validate(plan, args.output)
    if args.output.exists():
        raise FileExistsError(args.output)
    write_json(args.output, plan)
    show(plan)


def validate(plan, source):
    cfg = plan["recipe"]
    obj = objective_for(cfg, source.parent)
    if not Path(obj.template).is_file():
        raise ValueError("Supply the current objective's saved cross template")
    start = plan["start"]
    check_xy(start["stage_mm"], cfg)
    snapped_z(start["z_um"], cfg["z_bounds_um"])
    bounds = finite_array(cfg["z_bounds_um"], (2,), "approved Z interval")
    finite_array(cfg["stage_rotation_deg"], (), "rotation")
    if not bounds[0] < bounds[1] or not np.isfinite(plan["pitch_mm"]) or plan["pitch_mm"] <= 0:
        raise ValueError("Use an ordered Z envelope and measured cross spacing")
    scale = np.linalg.svd(obj.pixel_to_stage_um, compute_uv=False).min()
    radius = .35*min(1000*plan["pitch_mm"], min(cfg["frame_wh"])*scale)
    half = 2*cfg["coarse_half_um"]+cfg["fine_half_um"]
    ids = set()
    for site in plan["sites"]:
        name = site["id"]
        if not name.isascii() or not name.replace("_", "").isalnum() or name in ids:
            raise ValueError("Use distinct safe site labels")
        ids.add(name)
        xy = finite_array(site["xy_mm"], (2,), name)
        check_xy(xy, cfg)
        snapped_z(site["z_um"], bounds)
        if plan["mode"] == "revisit":
            # Reserve centering corrections and the one possible shifted coarse window.
            check_xy(xy-radius/1000, cfg)
            check_xy(xy+radius/1000, cfg)
            for target in (site["z_um"]-half, site["z_um"]+half):
                snapped_z(target, bounds)
    return obj, radius


def show(plan):
    cfg = plan["recipe"]
    start = plan["start"]
    print(f'{plan["mode"]} · {cfg["objective"]}x · {plan["mounting_id"]} · {plan["focus_model"]}')
    print(f'Start {start["stage_mm"]} mm, Z {start["z_um"]} µm, R {cfg["stage_rotation_deg"]} '
          f'(Tango dim {cfg["stage_rotation_unit_code"]})')
    print(f'XY bounds {cfg["xy_bounds_mm"]} mm, Z bounds {cfg["z_bounds_um"]} µm')
    if envelope := plan.get("motion_envelope"):
        print(f'Bounds reviewed by {envelope["approved_by"]} in {envelope["path"]}')
    previous = start["stage_mm"]
    for site in plan["sites"]:
        x, y = site["xy_mm"]
        print(f'{site["id"]} via [{x:.4f}, {previous[1]:.4f}] to [{x:.4f}, {y:.4f}] mm; '
              f'predicted {site["z_um"]:.2f} µm')
        previous = site["xy_mm"]
    if plan["mode"] == "revisit":
        print("Review bounded centering, coarse search, one possible shifted search and fine verification.")


def detect(pixels, xy_mm, obj, frame_wh):
    mid = (np.asarray(frame_wh)-1)/2
    matrix = np.asarray(obj.pixel_to_stage_um)
    hits = []
    for cross in detect_crosses(pixels, obj):
        pixel = np.array([cross.x, cross.y])
        xy = xy_mm+matrix@(pixel-mid)/1000
        hits.append(dict(pixel=pixel.tolist(), stage_center_mm=xy.tolist(), correlation=cross.correlation))
    return hits


def patch_energy(image, pixel, sigma):
    x, y = map(round, pixel)
    h, w = image.shape[:2]
    if not (64 <= x <= w-64 and 64 <= y <= h-64):
        raise SiteRejected("Cross is too close to the frame boundary")
    return log_energy(image[y-64:y+64, x-64:x+64], sigma)


def capture_pair(scan, site):
    scan.move_xy(np.asarray(site["xy_mm"]))
    scan.move_z(site["z_um"])
    pair = scan.frames(("fresh", "repeat"), "predicted")
    check_order([frame.metadata for frame, _, _ in pair])
    rows = []
    for index, (frame, xy, z) in enumerate(pair):
        filename = f'{site["id"]}_predicted_{index+1}.tif'
        write_tiff(scan.out/filename, frame.pixels, frame.metadata)
        rows.append(dict(image=filename, stage_mm=xy.tolist(), z_um=z, metadata=frame.metadata))
    site["pair"] = rows
    first, xy, _ = pair[0]
    captures = detect(first.pixels, xy, scan.obj, scan.cfg["frame_wh"])
    return pair, captures


def survey_candidates(run, hits, site, pitch_mm):
    offset = np.asarray(run["plan"]["parcentric_vs_50_um"])/1000
    for hit in hits:
        xy50 = np.asarray(hit["stage_center_mm"])-offset
        existing = next((row for row in run["candidates"]
                         if np.linalg.norm(xy50-row["xy_at_50_mm"]) < .25*pitch_mm), None)
        evidence = dict(source_site=site["id"], image=site["pair"][0]["image"], **hit)
        if existing is not None:
            existing["observations"].append(evidence)
        else:
            run["candidates"].append(dict(id=f'candidate_{len(run["candidates"])+1:03d}',
                                          xy_at_50_mm=xy50.tolist(), observations=[evidence]))


def verify_candidate(scan, site, pair, hits):
    nominal = np.asarray(site["xy_mm"])
    nearby = [hit for hit in hits if np.linalg.norm(hit["stage_center_mm"]-nominal)*1000 < scan.radius]
    if len(nearby) != 1:
        raise SiteRejected("Predicted image did not yield one matching candidate")
    hit = nearby[0]
    site["landing_error_um"] = float(1000*np.linalg.norm(hit["stage_center_mm"]-nominal))
    average = (gray(pair[0][0].pixels)+gray(pair[1][0].pixels))*.5
    sigma = scan.cfg["sigma_px"]
    predicted_log = patch_energy(average, hit["pixel"], sigma)
    site.update(x_um=nominal[0]*1000, y_um=nominal[1]*1000)
    scan.visit(site, site["z_um"])
    focused = read_image(scan.out/site["image"])
    check_xy(np.asarray(site["stage_xy_um"])/1000, scan.cfg)
    mid = (np.array(scan.cfg["frame_wh"])-1)/2
    offset_um = np.subtract(site["cross_xy_um"], site["stage_xy_um"])
    focus_pixel = np.linalg.solve(scan.matrix, offset_um)+mid
    focused_log = patch_energy(gray(focused), focus_pixel, sigma)
    error = site["pair"][0]["z_um"]-site["height_um"]
    ratio = predicted_log/focused_log if focused_log > 0 else 0.
    site.update(predicted_minus_measured_um=error, sharpness_ratio=ratio,
                predicted_log=predicted_log, focused_log=focused_log,
                status="verified" if ratio >= .9 else "focus_transfer_miss")


def acquire(plan, path, out):
    from flakefinder.workflows.friday import check_pose, read_pose

    obj, radius = validate(plan, path)
    cfg = plan["recipe"]
    out.mkdir(parents=True, exist_ok=False)
    journal = out/"run.json"
    run = dict(status="incomplete", plan=plan, sites=[], candidates=[], started_utc=datetime.now(timezone.utc).isoformat())
    write_json(journal, run)
    scan = None
    try:
        with (
            devices(cfg, None, True) as (camera, xy, z, verify, slot),
            (out/"events.jsonl").open("x", encoding="utf-8") as output,
        ):
            if slot != plan["start"]["slot"]:
                raise RuntimeError("Active objective slot differs from the approved route")
            check_pose(read_pose(xy, z, verify), plan["start"])
            scan_type = EvidenceScan if plan["mode"] == "revisit" else Scan
            scan = scan_type(cfg, obj, radius, out, camera, xy, z, verify, output)
            scan.preview = camera
            first, _, _ = scan.frame()
            from flakefinder.hardware.optics import imaging_optics
            verify_profile(first.metadata, plan["profile"],
                           optics=imaging_optics(getattr(z, "owner", None)) if "optics" in plan["profile"] else None)
            try:
                if plan["mode"] == "revisit":
                    run.update(scan.configure_sweep(first.metadata))
                    write_json(journal, run)
                for target in plan["sites"]:
                    rotation = verify_rotation(xy, cfg)
                    site = dict(target, status="incomplete", rotation_readback=rotation)
                    scan.site = site
                    run["sites"].append(site)
                    write_json(journal, run)
                    pair, hits = capture_pair(scan, site)
                    write_json(journal, run)
                    try:
                        if plan["mode"] == "survey":
                            survey_candidates(run, hits, site, plan["pitch_mm"])
                            site["status"] = "recorded"
                        else:
                            verify_candidate(scan, site, pair, hits)
                    except SiteRejected as exc:
                        site.update(status="optical_rejection", reason=str(exc))
                    write_json(journal, run)
                run["final_pose"] = read_pose(xy, z, verify)
                run["status"] = "complete"
            except BaseException:
                if scan.motion_started:
                    try:
                        z.abort()
                    except Exception as exc:
                        run["abort_error"] = str(exc)
                raise
    except (KeyboardInterrupt, OperatorStop):
        run["status"] = "stopped"
    except BaseException as exc:
        run.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        run["ended_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(journal, run)
        if isinstance(scan, EvidenceScan) and scan.crops:
            try:
                run["rgb_crop_count"] = export_crops(out, scan.crops)
            except OSError as exc:
                run["rgb_export_error"] = str(exc)
                print(f"RGB export stopped: {exc}", flush=True)
            write_json(journal, run)
    print(journal)
    return 0 if run["status"] == "complete" else 2
