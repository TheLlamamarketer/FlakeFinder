"""Run reviewed research mosaics and centered flat-field validation dithers."""
import argparse
from pathlib import Path
import time
import uuid

import numpy as np

from flakefinder.workflows.monday_targets import draw_overview
from flakefinder.calibration.geometry import centering_move
from flakefinder.calibration.map_recipe import check_xy
from flakefinder.hardware.camera import ConstantSettings, acquire_frames, first_scene_frame, verified_exposure
from flakefinder.hardware.motion import jog_xy
from flakefinder.hardware.optics import aperture_limits, apply_bd_preset, imaging_optics, set_aperture
from flakefinder.imaging.images import (DEFAULT_SCAN_TIFF_LEVEL, SCAN_TIFF_LEVELS, require_scan_tiff,
                                        write_json, write_tiff)
from flakefinder.imaging.flatfield import FlatFields
from flakefinder.runtime import attended, checkpoint, event, observed, progress
from flakefinder.workflows import optical_research as research
from flakefinder.workflows.predicted_raster import grid, save_scan_tile
from flakefinder.workflows.research_mount import FRAME_WH, active_mount, input_values, limit_axis, prediction, rectangle
from flakefinder.workspace import roots


def verified_matrix(objective, slot, frame_wh, path=None):
    from flakefinder.history import history_path

    history = roots()["history"]
    paths = [path] if path else [history_path(history, location) for location in (
        "2026-11-30/objectives.json", "2026-11-27/optics-primary/objectives.json",
    )]
    for candidate in paths:
        if not candidate.is_file():
            continue
        record = research.read(candidate).get("objectives",{}).get(str(objective),{})
        if record.get("ready") and record.get("slot") == slot and record.get("frame_wh") == list(frame_wh):
            matrix = np.asarray(record["pixel_to_stage_um"],float)
            centering_move([0,0],matrix)
            return matrix,str(candidate)
    if path:
        raise ValueError("Calibration does not qualify this objective slot and native frame size")
    return None,None


def targets(center, matrix, frame_wh, size, flat, objective=50):
    if flat:
        from flakefinder.workflows.flatfield_review import grid_plan
        template = grid_plan(objective, matrix, frame_wh, center, 3, .22)
        return [(index, np.asarray(site["stage_mm"])) for index, site in enumerate(template["sites"])]
    area = rectangle(np.asarray(center)[:, None] + np.asarray(size)[:, None] * [-.0005, .0005])
    return list(grid(area, matrix, frame_wh, .25, camera_axes=True))


def tile_depth(mount, pose, center, delta_reference, mag, mode):
    here = prediction(mount, pose, mag, mode)
    if here["predicted_z_um"] is not None:
        return here["predicted_z_um"] + delta_reference
    return float(center[2] + np.dot(np.subtract(pose["stage_mm"], center[:2]),
                                    mount["surface"]["coefficients"][:2]))


def acquire(args, recovery, *, flat=False):
    mode = 2 if args.mode == "df" else 1
    objective = args.objective
    mount = active_mount(args.campaign, args.mount)
    if mount.get("qualification") != "interior_verified":
        raise RuntimeError("The fixed edge surface needs a passing independent interior focus before scanning")
    group = "flatfield" if flat else "mosaics"
    root = research.campaign_path(args.campaign)
    out = root / group / args.site
    path = out / "run.json"
    previous = research.read(path) if path.is_file() else None
    frozen = not flat and getattr(args, "frozen", False)
    configured = dict(mounting_id=mount["id"], objective=objective, mode=mode, size_um=args.size_um)
    aperture = getattr(args,"aperture",None)
    if aperture is not None:
        configured["aperture"] = aperture
    match_site = getattr(args,"match",None)
    if match_site:
        configured["matched_site"] = match_site
    if previous and previous["configuration"] != configured:
        raise RuntimeError("The saved route has a different configuration or mounting")
    if previous and bool(previous.get("frozen_route", previous.get("frozen_surface"))) != frozen:
        raise RuntimeError("Resume with the original frozen or adaptive route mode")
    if previous and previous["status"] == "complete":
        print(f"Already complete: {path}")
        return 0
    requested = dict(zstd_level=getattr(args, "tiff_level", None) or DEFAULT_SCAN_TIFF_LEVEL,
                     average=not getattr(args, "keep_frames", False))
    storage = previous.get("tile_storage") if previous else requested
    if flat:
        storage = None
    if storage:
        if previous and (getattr(args, "tiff_level", None) is not None or getattr(args, "keep_frames", False)) and storage != requested:
            raise RuntimeError("Resume with the original mosaic storage settings")
        require_scan_tiff(storage["zstd_level"])
    out.mkdir(parents=True, exist_ok=True)
    event("dataset_destination", path=str(out))
    attempt = out / f"attempt-{uuid.uuid4().hex[:8]}"
    attempt.mkdir()
    print(f"Recovery: {recovery}",flush=True)
    if aperture is not None:
        with research.instruments(20) as (_,z,read_pose,_):
            aperture_start = read_pose()
            aperture = research.aperture_sequence([aperture],aperture_limits(z.owner))[0]
            actual_optics = imaging_optics(z.owner)
        if not actual_optics or actual_optics["observation_mode"]!=1:
            raise RuntimeError("The qualified 20× iris control requires brightfield")
        if actual_optics["aperture_mm"]!=aperture:
            destination = attempt/"aperture"
            destination.mkdir()
            set_aperture(destination,aperture,expected_pose=aperture_start,expected_objective=20)
    with research.instruments(objective, with_camera=True, with_xy=True) as (camera, z, pose, verify_objective, xy):
        start = pose()
        if aperture is not None:
            research.check_pose(start,aperture_start)
        if previous:
            research.check_xy(start, previous["plan"]["start"])
        reference = None
        geometry_reference = None
        if match_site:
            source = root/"mosaics"/match_site/"run.json"
            if not source.is_file():
                raise RuntimeError("The matched source mosaic has no saved route")
            geometry_reference = research.read(source)
            original = geometry_reference["configuration"]
            if (geometry_reference["status"] != "complete" or any(original[key] != configured[key]
                    for key in ("mounting_id","objective","mode","size_um"))):
                raise RuntimeError("Match a completed mosaic with the same mounting, objective, mode and dimensions")
            research.check_xy(start,geometry_reference["plan"]["start"])
        if not flat and mode == 2:
            brightfield = root / "mosaics" / args.site.removesuffix("-df") / "run.json"
            if brightfield.is_file():
                reference = research.read(brightfield)
                expected = dict(configured, mode=1)
                if reference["configuration"] != expected or reference["status"] != "complete":
                    raise RuntimeError("Matched brightfield mosaic has incompatible geometry or mounting")
                research.check_xy(start, reference["plan"]["start"])
        frame_wh = FRAME_WH
        source_route = previous or geometry_reference or reference
        if source_route:
            plan = source_route["plan"]
            matrix = np.asarray(plan["pixel_to_stage_um"])
            matrix_source = plan.get("matrix_source")
        else:
            matrix,matrix_source = verified_matrix(objective,verify_objective()[0],frame_wh,getattr(args,"calibration",None))
            if matrix is None:
                matrix = input_values(f"No matching saved {objective}x calibration. Enter a verified native matrix "
                                      "in micrometers per pixel as M00 M01 M10 M11.",4).reshape(2,2)
        centering_move([0, 0], matrix)
        points = targets(np.asarray(start["stage_mm"]), matrix, frame_wh, args.size_um, flat, objective)
        points = [(row, target.tolist()) for row, target in points]
        if source_route:
            points = source_route["plan"]["sites"]
        if not points or len(points) > 400:
            raise ValueError("Choose a mosaic with 1 to 400 positions")
        for _, target in points:
            prediction(mount, dict(start, stage_mm=target), objective, mode)
        route_xy = np.array([start["stage_mm"], *(target for _, target in points)])
        lo, hi = route_xy.min(0), route_xy.max(0)
        clearance = limit_axis(input_values(
            f"Review clearance for {len(points)} positions and their transit legs at {objective}x, "
            f"XY {lo.tolist()} through {hi.tolist()} mm. Enter the verified ZMIN ZMAX in micrometers "
            "for this route and its focus checks to start.", 2))
        bounds_xy = np.asarray(mount["xy_bounds_mm"])
        if not clearance[0] <= start["z_um"] <= clearance[1]:
            raise RuntimeError("Current Z is outside the reviewed route limits")
        z.args.z_min, z.args.z_max = clearance
        optics = imaging_optics(z.owner)
        if objective == 100:
            optics = apply_bd_preset(z.owner, mode, pose, start, clearance)
        if not optics or optics["observation_mode"] != mode or (aperture is not None and optics["aperture_mm"]!=aperture):
            raise RuntimeError("Set and verify the requested illumination mode")
        observed("optics", optics)
        first = first_scene_frame(camera, 80)
        first = verified_exposure(camera, first.metadata["exposure_us"], initial=first)
        if any(getattr(args,name,None) is not None for name in ("expect_ms","expect_gain","expect_wb")):
            from flakefinder.workflows.color_test import check_requested_profile
            check_requested_profile(first.metadata,args,{})
        if list(first.pixels.shape[:2][::-1]) != frame_wh.tolist():
            raise RuntimeError("The route requires the full calibrated native sensor")
        guard = ConstantSettings()
        guard.check(first)
        from flakefinder.calibration.objective_review import profile, verify_profile
        settings = profile(dict(metadata=first.metadata, illumination=args.mode, optics=optics))
        flatfields = FlatFields()
        measurement_context = dict(optics=optics,objective=objective,band="broadband")
        if previous:
            verify_profile(first.metadata, previous["settings"], optics=optics)
            for tile in previous["tiles"]:
                for frame in tile["images"]:
                    if not (out / frame).is_file():
                        raise RuntimeError(f"Missing original from completed tile: {frame}")
        plan = dict(start=start, sites=points, pixel_to_stage_um=matrix.tolist(), recipe=dict(frame_wh=frame_wh.tolist()),
                    parcentric_vs_50_um=[0., 0.], overlap=.25, matrix_source=matrix_source)
        run = previous or dict(status="incomplete", configuration=configured, plan=plan, tiles=[],
                               settings=settings, recovery=recovery, attempts=[], revision=research.repository_revision())
        if storage:
            run["tile_storage"] = storage
        run["frozen_route"] = frozen
        run["attempts"].append(dict(path=attempt.name, clearance_um=clearance))
        write_json(path, run)

        def verify(target, expected_z=None):
            here = pose()
            check_xy(here["stage_mm"], {"xy_bounds_mm": mount["xy_bounds_mm"]})
            research.check_xy(here, {**start, "stage_mm": target})
            if imaging_optics(z.owner) != optics:
                raise RuntimeError("Optical settings changed during the route")
            if expected_z is not None and abs(here["z_um"] - expected_z) > .02:
                raise RuntimeError("Unexpected Z motion")
            return here

        local = prediction(mount, start, objective, mode)
        observed("surface_prediction", local)
        seed = local["predicted_z_um"] if local["predicted_z_um"] is not None else start["z_um"]
        mode_offset = mount.get("illumination_offsets", {}).get(f"{objective}:{mode}")
        if reference and mode_offset:
            bf_focus = reference["attempts"][-1]["center_focus_um"]
            seed = bf_focus + mode_offset["df_minus_bf_um"]
        if not clearance[0] <= seed <= clearance[1]:
            raise RuntimeError("Center focus estimate is outside the local route clearance")
        context = dict(start, approved_z_um=clearance, roi_xywh=research.centered_roi(first, 1024))
        if frozen and run.get("frozen_surface"):
            old = run["frozen_surface"]
            height, adjustment, planned = old["anchor_z_um"], old["correction_um"], old["tile_z_um"]
        else:
            if frozen and local["predicted_z_um"] is None:
                raise RuntimeError("Frozen scanning requires a measured objective and mode offset")
            focus = research.bounded_focus(attempt / "local-focus", camera, z, lambda: verify(start["stage_mm"]),
                                           context, guard, seed, half=3., step=.5)
            if focus["status"] != "complete":
                raise RuntimeError("The route center did not yield an independent bounded focus bracket")
            height = focus["verified"]["readback_z_um"]
            center = [*start["stage_mm"], height]
            adjustment = 0. if local["predicted_z_um"] is None else height - local["predicted_z_um"]
            planned = [research.rounded_height(tile_depth(mount, dict(start, stage_mm=point), center, adjustment,
                                                          objective, mode)) for _, point in points]
            if frozen:
                run["frozen_surface"] = dict(model=mount["surface"], optical_scope=mount["optical_focus"][f"{objective}:{mode}"],
                                             anchor_xy_mm=start["stage_mm"], anchor_z_um=height,
                                             correction_um=adjustment, tile_z_um=planned)
        from shutil import disk_usage
        remaining = len(points) - len(run["tiles"])
        required = remaining * (3 if flat else 2) * (first.pixels.nbytes + 8192)
        if disk_usage(out).free < required * 1.15:
            raise RuntimeError("Insufficient acquisition-drive space for the remaining original tiles")
        if any(not clearance[0] <= depth <= clearance[1] for depth in planned):
            raise RuntimeError("The surface predicts a tile outside the reviewed Z interval")
        run["attempts"][-1].update(center_focus_um=height, surface_correction_um=adjustment, optics=optics)
        write_json(path, run)
        done = {tile["index"] for tile in run["tiles"]}
        for i, ((row, point), z_target) in enumerate(zip(points, planned, strict=True)):
            if i in done:
                continue
            tick = time.monotonic()
            progress(f"{group} {i+1}/{len(points)}")
            checkpoint("before the reviewed route tile")
            current = pose()
            transit_z = current["z_um"]
            verify(current["stage_mm"], transit_z)
            for axis, goal in enumerate(point):
                delta = goal - xy.position_native()[axis]
                if abs(delta) > .0005:
                    jog_xy(xy, axis, delta, bounds_xy.ravel())
                current = pose()
                verify(current["stage_mm"], transit_z)
            here = verify(point, transit_z)
            local_prediction = prediction(mount, here, objective, mode)
            adjustment_status = "surface_with_local_anchor"
            uncertainty = local_prediction.get("prediction_sigma_um")
            needs_refinement = (uncertainty is not None and uncertainty > .25
                                or uncertainty is None and np.linalg.norm(np.subtract(point, center[:2])) > .15)
            landing = z_target
            if not (flat or frozen) and needs_refinement:
                focus_context = dict(here, approved_z_um=clearance, roi_xywh=context["roi_xywh"])
                trial = research.bounded_focus(attempt / f"tile-{i+1:03d}-focus", camera, z,
                                               lambda: verify(point), focus_context, guard,
                                               z_target, half=.8, step=.2)
                if trial["status"] == "complete":
                    landing = trial["verified"]["readback_z_um"]
                    adjustment_status = "refined"
                else:
                    adjustment_status = "refinement_rejected"
                here = verify(point)
            actual = z.move(landing, expected_z=here["z_um"])
            before = verify(point, actual)
            frames = list(acquire_frames(camera, 3 if flat else 2))
            for frame in frames:
                guard.check(frame)
            after = verify(point, actual)
            if frozen:
                from flakefinder.workflows.predicted_raster import pair_quality
                quality = pair_quality(*(f.pixels for f in frames))
                if not quality["stable"]:
                    observed("focus_quality", {"tile":i+1, "status":"unstable pair", **quality})
                adjustment_status = "frozen_surface"
            if storage:
                names, _, averaging = save_scan_tile(attempt, frames, storage, stem=f"tile-{i+1:03d}")
                paths = [(attempt/name).relative_to(out).as_posix() for name in names]
                product = dict(averaging=averaging)
            else:
                paths = [f"{attempt.name}/tile-{i+1:03d}-{j}.tif" for j in range(len(frames))]
                for image, frame in zip(paths, frames, strict=True):
                    write_tiff(out / image, frame.pixels, frame.metadata)
                product = {}
            levels = [frame.pixels.mean((0, 1)).tolist() for frame in frames]
            calibration = flatfields.measurement((frame.metadata for frame in frames),measurement_context)
            product["flatfield"] = calibration.evidence()
            if calibration.field is not None:
                product["measurement_mean_rgb_dn"] = [calibration.pixels(frame.pixels).mean(
                    (0,1),dtype=np.float64).tolist() for frame in frames]
            run["tiles"].append(dict(index=i, row=row, actual=after, before=before, predicted_z_um=z_target,
                                    focus_status=adjustment_status, prediction_sigma_um=uncertainty,
                                    focus_correction_um=actual-z_target, images=paths,
                                    settings=[frame.metadata for frame in frames],
                                    delivered_z_um=after["z_um"], pair_quality=quality if frozen else None,
                                    mean_rgb_dn=levels, elapsed_s=time.monotonic() - tick, **product))
            write_json(path, run)
    if not flat:
        render = attempt / "registered"
        render.mkdir()
        _, _, _, registered, _, layout, _, links = draw_overview(out, render)
        coordinates = [dict(index=tile["index"], measured_xy_mm=tile["actual"]["stage_mm"],
                            registered_xy_mm=position.tolist())
                       for tile, position in zip(run["tiles"], registered, strict=True)]
        run["registration"] = dict(layout=layout, links=links, tile_centers=coordinates,
                                   image=(render / "mosaic.png").relative_to(out).as_posix())
    else:
        from flakefinder.workflows.flatfield_review import evaluate
        source = out / "validation-input.json"
        write_json(source, dict(objective=objective, pixel_to_stage_um=matrix.tolist(), sites=[
            dict(id=f'tile-{tile["index"]}', stage_mm=tile["actual"]["stage_mm"], images=tile["images"])
            for tile in run["tiles"]]))
        validation = out / "validation.json"
        try:
            evaluate(source, attempt / "flatfield-review")
        except (OSError, ValueError, RuntimeError) as exc:
            write_json(validation, dict(status="review_needed", reason=str(exc)))
        else:
            write_json(validation, dict(status="fit_candidate", product=attempt.name + "/flatfield-review",
                                       independent_validation_required=True))
    run["status"] = "complete"
    write_json(path, run)
    print(out)
    return 0


def flatfield(args, recovery):
    args.objective = args.objective or 50
    args.mode, args.size_um = "bf", None
    return acquire(args, recovery, flat=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("site")
    cli.add_argument("--mount", required=True)
    cli.add_argument("--objective", required=True, choices=(20, 50, 100), type=int)
    cli.add_argument("--size-um", required=True, type=float, nargs=2)
    cli.add_argument("--mode", choices=("bf", "df"), required=True)
    cli.add_argument("--campaign", default="2026-12-11")
    cli.add_argument("--tiff-level", type=int, choices=SCAN_TIFF_LEVELS,
                     help="ZSTD level for scan tiles (1 for speed, default: 5)")
    cli.add_argument("--keep-frames", action="store_true", help="Save separate TIFFs instead of averaging the two tile frames")
    cli.add_argument("--frozen", action="store_true", help="Freeze the qualified surface and route Z after one pre-scan reference")
    cli.add_argument("--match", help="Reuse the exact grid and calibration of a completed mosaic at this objective")
    cli.add_argument("--calibration",type=Path,help="Verified objectives.json; otherwise use the archived calibration")
    cli.add_argument("--aperture",type=research.aperture_value,help="Set and verify an iris in 20× brightfield")
    cli.add_argument("--expect-ms",type=float,help="Verify the delivered reference exposure")
    cli.add_argument("--expect-gain",type=int)
    cli.add_argument("--expect-wb",nargs=3,type=int)
    cli.add_argument("--dry-run", action="store_true")
    args = cli.parse_args(argv)
    if args.expect_wb is not None:
        args.expect_wb = tuple(args.expect_wb)
    research.check_id(args.site)
    research.check_id(args.mount)
    if args.match:
        research.check_id(args.match)
        if args.match == args.site:
            cli.error("Use a different site ID for the matched acquisition")
    if not all(np.isfinite(value) and 0 < value <= 4000 for value in args.size_um):
        cli.error("Supply positive finite dimensions no greater than 4000 um")
    if args.mode == "df" and args.objective != 100:
        cli.error("Darkfield uses the qualified 100x BD objective")
    if args.aperture is not None and (args.objective!=20 or args.mode!="bf"):
        cli.error("--aperture uses qualified 20x brightfield control")
    if args.expect_ms is not None and (not np.isfinite(args.expect_ms) or args.expect_ms<=0):
        cli.error("--expect-ms requires a positive finite exposure")
    recovery = (rf".\ff.cmd research-mosaic {args.site} --mount {args.mount} --objective {args.objective} "
                f"--size-um {args.size_um[0]:g} {args.size_um[1]:g} --mode {args.mode} --campaign {args.campaign}")
    if args.tiff_level is not None:
        recovery += f" --tiff-level {args.tiff_level}"
    if args.keep_frames:
        recovery += " --keep-frames"
    if args.frozen:
        recovery += " --frozen"
    if args.match:
        recovery += f" --match {args.match}"
    if args.calibration:
        recovery += f' --calibration "{args.calibration}"'
    for key in ("aperture","expect_ms","expect_gain","expect_wb"):
        value = getattr(args,key)
        if value is not None:
            formatted = " ".join(map(str,value)) if isinstance(value,list) else str(value)
            recovery += f" --{key.replace('_','-')} {formatted}"
    if args.dry_run:
        print(dict(recovery=recovery, overlap=.25, frames_per_tile=2, verified_at_runtime="mount, pose, optics, route"))
        return 0
    if not attended():
        raise RuntimeError("Launch via ff.cmd research-mosaic for the attended observer")
    return acquire(args, recovery)
