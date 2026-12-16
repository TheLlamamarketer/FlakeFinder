"""Plan and acquire a bounded, resumable predicted-focus RGB raster."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from time import monotonic

import cv2
import numpy as np

from flakefinder.calibration.friday_envelope import resolve
from flakefinder.storage.capture_archive import CaptureArchive
from flakefinder.workflows.focus_experiment import collect
from flakefinder.imaging.focus import STACK_METRICS, stack_score, stack_sigma
from flakefinder.calibration.config import Objective
from flakefinder.calibration.crosses import detect_crosses
from flakefinder.imaging.images import (DEFAULT_SCAN_TIFF_LEVEL, SCAN_TIFF_LEVELS, read_image,
                                        require_scan_tiff, write_json, write_png, write_tiff)
from flakefinder.hardware.camera import ConstantSettings
from flakefinder.calibration.imaging_profile import exposure_predictions
from flakefinder.ui.map_preview import OperatorStop
from flakefinder.calibration.map_recipe import Z_SCALE, Z_TOL, check_xy, example, finite_array, read_recipe, snapped_z
from flakefinder.hardware.motion import wait_at, write_planar_move
from flakefinder.hardware.optics import imaging_optics
from flakefinder.calibration.objective_review import observation, profile, verify_profile
from flakefinder.workflows.recover_scan import Scan, check_order
from flakefinder.workflows.friday import check_pose, read_pose
from flakefinder.workflows.recover_map import devices


LUNCH_SECONDS = 55 * 60
DISK_RESERVE = 512 * 1024**2
FOCUS_STEPS = {5:3.,10:.5,20:.25,50:.2}
COORDINATED_PROFILES = {10: ((1.10, .80), .85, 30000), 20: ((.55, .40), .45, 35000)}


def utc():
    return datetime.now(timezone.utc).isoformat()


def approval(plan):
    encoded = json.dumps(plan, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()[:16]


def intersects(contour, center, frame_wh):
    local = contour - center + frame_wh / 2
    rect = (0, 0, *map(int, frame_wh))
    for a, b in zip(local, np.roll(local, -1, axis=0)):
        if cv2.clipLine(rect, tuple(np.rint(a).astype(int)), tuple(np.rint(b).astype(int)))[0]:
            return True
    return cv2.pointPolygonTest(contour.astype(np.float32), tuple(center), False) >= 0


def grid(polygon, matrix, wh, overlap, *, camera_axes=False):
    origin = polygon.mean(axis=0)
    if not camera_axes:
        # Inscribe a stage-axis rectangle in the transformed sensor footprint.
        # Overlap of those rectangles guarantees at least that coverage even
        # if the actual frame is sheared or rotated relative to the stage.
        wh = wh-1
        world_wh = np.abs(matrix) @ wh
        sensor_span = np.abs(np.linalg.inv(matrix)) @ world_wh
        world_wh *= np.min(wh/sensor_span)
        wh = np.floor(world_wh).astype(int)
        matrix = np.eye(2)
        if np.any(wh < 1):
            raise ValueError("Sensor footprint too small for stage-axis grid")
    projected = np.linalg.solve(matrix, ((polygon-origin)*1000).T).T
    lo, hi = projected.min(axis=0), projected.max(axis=0)
    count = 1 + np.ceil(np.maximum(0, hi-lo-wh)/(wh*(1-overlap))).astype(int)
    if np.prod(count.astype(float)) > 20000:
        raise ValueError("Choose a smaller raster region")
    axes = [np.linspace(a+w/2, b-w/2, n) if n > 1 else [(a+b)/2]
            for a, b, w, n in zip(lo, hi, wh, count)]
    for band, start in enumerate(range(0, count[0], 12)):
        xs = axes[0][start:start+12]
        for row, y in enumerate(axes[1][::1 if band % 2 == 0 else -1]):
            for x in xs[::1 if row % 2 == 0 else -1]:
                center = np.array([x, y])
                if intersects(projected, center, wh):
                    yield band*int(count[1])+row, origin + matrix @ center / 1000


def build(args):
    start = observation(args.start)
    mag = start["objective"]
    if mag not in (5, 10, 20, 50):
        raise ValueError("Raster objectives are 5x, 10x, 20x and 50x")
    lens = read_recipe(args.optics)["objectives"][str(mag)]
    if not lens["ready"] or lens["slot"] != start["slot"] or lens["frame_wh"] != start["frame_wh"]:
        raise ValueError("Verify objective slot, frame geometry and registration")
    focus = read_recipe(args.plane)
    if (focus["mounting_id"] != start["mounting_id"] or focus["stage_rotation_unit_code"] != start["stage_rotation_unit_code"]
            or abs(focus["stage_rotation_deg"]-start["stage_rotation_deg"]) > .02):
        raise ValueError("Use the current chip and rotation's focus plane")
    matrix = finite_array(lens["pixel_to_stage_um"], (2, 2), "objective matrix")
    if np.linalg.cond(matrix) > 100 or not 0 <= args.overlap < .8 or not np.isfinite(args.approach) or args.approach < 0:
        raise ValueError("Use a well-conditioned matrix, 0–79% overlap and a nonnegative Z approach")
    xy, z, envelope = resolve(args, start, "scan")
    cfg = dict(example(mag), frame_wh=start["frame_wh"], xy_bounds_mm=np.asarray(xy).reshape(2, 2).tolist(),
               z_bounds_um=z, stage_rotation_deg=start["stage_rotation_deg"],
               stage_rotation_unit_code=start["stage_rotation_unit_code"])
    candidates = None
    if args.candidates:
        if args.native_area:
            raise ValueError("Candidate coordinates are already in the common reference system")
        marks = read_recipe(args.candidates)
        if (marks["mounting_id"] != start["mounting_id"] or marks["rotation_units"] != start["stage_rotation_unit_code"]
                or abs(marks["rotation"]-start["stage_rotation_deg"]) > .02):
            raise ValueError("Use candidate coordinates from this mounting and rotary pose")
        candidates = marks[args.kind]
        if args.ids:
            lookup = {item["id"]:item for item in candidates}
            candidates = [lookup[name] for name in args.ids]
        if not candidates or len({r["id"] for r in candidates}) != len(candidates):
            raise ValueError("Choose distinct candidate sites from the reviewed overlay")
        polygon = [r["world_xy_mm"] for r in candidates]
    elif args.points:
        points = [observation(path) for path in args.points]
        if any(p["mounting_id"] != start["mounting_id"] or p["slot"] != start["slot"]
               or p["stage_rotation_unit_code"] != start["stage_rotation_unit_code"]
               or abs(p["stage_rotation_deg"]-start["stage_rotation_deg"]) > .02 for p in points):
            raise ValueError("Validation points must be taught on the current mounting, objective and rotation")
        polygon = [p["stage_mm"] for p in points]
    elif args.rect:
        x0, x1, y0, y1 = finite_array(args.rect, (4,), "rectangle")
        if x0 >= x1 or y0 >= y1:
            raise ValueError("Rectangle needs XMIN XMAX YMIN YMAX")
        polygon = [[x0,y0], [x1,y0], [x1,y1], [x0,y1]]
    elif args.polygon:
        polygon = read_recipe(args.polygon)["corners_xy_mm"]
    else:
        polygon = args.vertex
    polygon = finite_array(polygon, (len(polygon), 2), "polygon")
    targeted = bool(args.points or args.candidates)
    if not targeted and (len(polygon) < 3 or cv2.contourArea((polygon-polygon.mean(axis=0)).astype(np.float32)) <= 1e-8):
        raise ValueError("Supply a simple, ordered polygon enclosing an area")
    offset = finite_array(lens["parcentric_vs_50_um"], (2,), "parcentric offset")/1000
    dz = float(lens["parfocal_vs_50_um"])
    if args.native_area or args.points:
        polygon -= offset
    plane = focus["plane"]
    a, b, c = finite_array(plane["coefficients"], (3,), "plane")
    origin = finite_array(plane["origin_xy_mm"], (2,), "plane origin")
    sites = []
    coordinates = enumerate(polygon) if targeted else grid(
        polygon, matrix, np.array(cfg["frame_wh"]), args.overlap, camera_axes=args.grid == "camera")
    step = FOCUS_STEPS[mag]
    if args.focus_half and (not targeted or not 2*step <= args.focus_half <= 20*step
                            or not np.isclose(args.focus_half/step,round(args.focus_half/step))):
        raise ValueError(f"Point stacks require a half-width of 2–20 times the {step:g} um step")
    if args.direction_diagnostic and (not args.focus_half or args.approach <= 0):
        raise ValueError("Direction diagnostics require a focus stack and a reviewed increasing-Z approach")
    template = None
    if args.template:
        read_image(args.template)
        template = dict(path=str(args.template.resolve()),sha256=hashlib.sha256(args.template.read_bytes()).hexdigest())
    for index, (row, world) in enumerate(coordinates, 1):
        target = snapped_z(np.dot([a, b], world-origin)+c+dz, z)
        before = snapped_z(target-args.approach, z) if args.approach else None
        if before is not None and before >= target:
            raise ValueError("Increasing-Z approach must span at least one controller tick")
        candidate = candidates[row] if candidates is not None else None
        sites.append(dict(id=f"tile_{index:05d}", row=row, xy_mm=(world+offset).tolist(),
                          world_xy_mm=world.tolist(), z_um=target, approach_um=before,
                          feature_id=candidate["id"] if candidate else points[row]["feature_id"] if args.points else None,
                          candidate=candidate))
    camera_identity = {key:start["metadata"].get(key) for key in ("device_serial","shutter_delay_us")}
    target_type = {"crosses":"cross","fiducials":"cross","edges":"chip-edge","alternatives":"chip-edge",
                   "flakes":"flake"}.get(args.kind,"generic") if candidates is not None else "generic"
    plan = dict(recipe=cfg, start=start, envelope=envelope, profile=profile(start), sites=sites,
                matched_exposures_us=exposure_predictions(mag,start["metadata"]),
                camera_identity=camera_identity,
                polygon_xy_mm=polygon.tolist(), overlap=args.overlap, pixel_to_stage_um=matrix.tolist(),
                parcentric_vs_50_um=lens["parcentric_vs_50_um"], plane=focus, plane_source=str(args.plane.resolve()), made_utc=utc(),
                focus_half_um=args.focus_half, focus_step_um=step, direction_diagnostic=args.direction_diagnostic,
                focus_metric=args.focus_metric,focus_sigma_px=stack_sigma(mag,target_type,args.focus_sigma,1.),
                focus_target_type=target_type,focus_require_five=args.require_five,
                kind=args.kind if candidates is not None else None, template=template,
                grid_axes=args.grid, png_compression=0 if args.png_compression is None else args.png_compression,
                capture_guard="standard")
    if getattr(args, "image_format", None) == "png" or args.png_compression is not None:
        raise ValueError("New raster plans save TIFF. Convert losslessly after acquisition.")
    plan["image_format"] = "tiff"
    if not (args.focus_half or args.direction_diagnostic):
        plan["tile_storage"] = dict(zstd_level=getattr(args, "tiff_level", DEFAULT_SCAN_TIFF_LEVEL),
                                    average=not targeted and not getattr(args, "keep_frames", False))
    apply_raster_policy(plan, unattended=getattr(args, "unattended", False))
    if args.output.exists():
        raise FileExistsError(args.output)
    check(plan)
    write_json(args.output, plan)
    show(plan)


def apply_raster_policy(plan, *, unattended=False):
    """Select the qualified motion and storage policy before route approval."""
    if not (plan.get("focus_half_um") or plan.get("direction_diagnostic")):
        plan["background_writes"] = True
    if not unattended and not plan.get("kind") and coordinated_plan_supported(plan):
        plan.update(coordinated=True, capture_guard="next", skip_early_frame=True)


def check(plan):
    cfg = plan["recipe"]
    start = plan["start"]
    if not plan.get("envelope") or not plan["sites"] or cfg["objective"] not in (5, 10, 20, 50):
        raise ValueError("Use a current approved envelope and a nonempty supported raster")
    if plan.get("png_compression",3) not in (0,1,3):
        raise ValueError("Unexpected raster PNG compression setting")
    if (plan.get("focus_metric","opencv_cached") not in STACK_METRICS or
            not 0 < plan.get("focus_sigma_px",1.) <= 10):
        raise ValueError("Invalid local autofocus metric or sigma")
    if plan.get("capture_guard","standard") not in ("standard","pinned","next"):
        raise ValueError("Unexpected camera guard selection")
    if plan.get("image_format", "png") not in ("png", "tiff"):
        raise ValueError("Unexpected raster image format")
    storage = plan.get("tile_storage")
    if storage and (plan.get("image_format") != "tiff" or storage["zstd_level"] not in SCAN_TIFF_LEVELS
                    or not isinstance(storage["average"], bool)
                    or plan.get("focus_half_um") or plan.get("direction_diagnostic")):
        raise ValueError("Compressed tile storage requires an ordinary TIFF raster")
    if plan.get("retry_unstable_pair") and (plan.get("image_format") != "tiff"
            or plan.get("focus_half_um") or plan.get("direction_diagnostic")):
        raise ValueError("Stationary pair recovery requires an ordinary TIFF raster")
    if plan.get("background_writes") and (plan.get("focus_half_um") or plan.get("direction_diagnostic")):
        raise ValueError("Background writes require an ordinary raster")
    if plan.get("capture_guard") == "next" and (plan.get("focus_half_um") or plan.get("direction_diagnostic")):
        raise ValueError("Next-frame capture requires an ordinary raster")
    if cfg["objective"] != start["objective"]:
        raise ValueError("Plan objective differs from the starting observation")
    limits = plan["envelope"]["scopes"]["scan"]
    if list(np.ravel(cfg["xy_bounds_mm"])) != limits["xy_mm"] or cfg["z_bounds_um"] != limits["z_um"]:
        raise ValueError("Plan limits differ from its approved envelope")
    if (any(plan["envelope"][key] != start[key] for key in ("mounting_id", "slot", "objective", "stage_rotation_unit_code"))
            or abs(plan["envelope"]["stage_rotation_deg"]-start["stage_rotation_deg"]) > .02):
        raise ValueError("Plan envelope identity differs from the starting observation")
    if plan.get("coordinated") and not coordinated_plan_supported(plan):
        raise ValueError("Coordinated mode requires an ordinary raster within measured motion and exposure limits")
    prev = start["stage_mm"]
    check_xy(prev, cfg)
    snapped_z(start["z_um"], cfg["z_bounds_um"])
    for index, site in enumerate(plan["sites"], 1):
        if site["id"] != f"tile_{index:05d}":
            raise ValueError("Raster tile sequence changed")
        x, y = site["xy_mm"]
        check_xy([x, prev[1]], cfg)
        check_xy([x, y], cfg)
        for z in (site["z_um"], site["approach_um"]):
            if z is not None and abs(snapped_z(z, cfg["z_bounds_um"])-z) > 1e-8:
                raise ValueError("Raster target differs from a representable height")
        if half := plan.get("focus_half_um"):
            approach = site["z_um"]-site["approach_um"] if site["approach_um"] is not None else 0.
            for bound in (site["z_um"]-half-max(approach,plan.get("focus_step_um",.2)), site["z_um"]+half):
                snapped_z(bound, cfg["z_bounds_um"])
            check_xy([x, y], cfg)
        prev = x, y


def coordinated_leg_supported(source, source_z, site, objective, allowance=1e-8):
    xy_max, z_max, _ = COORDINATED_PROFILES[objective]
    delta = abs(np.subtract(site["xy_mm"], source))
    return bool(np.all(delta <= np.asarray(xy_max) + allowance)
                and abs(site["z_um"] - source_z) <= z_max + allowance)


def coordinated_plan_supported(plan):
    objective = plan["recipe"]["objective"]
    if objective not in COORDINATED_PROFILES or plan.get("focus_half_um") or plan.get("direction_diagnostic"):
        return False
    if plan.get("image_format") != "tiff":
        return False
    camera = plan["profile"]
    if camera["exposure_mode"] != 2 or not 0 < camera["exposure_us"] <= COORDINATED_PROFILES[objective][2]:
        return False
    sites = plan["sites"]
    return (all(s["approach_um"] is None for s in sites) and all(
        coordinated_leg_supported(a["xy_mm"], a["z_um"], b, objective)
        for a,b in zip(sites, sites[1:])))


from flakefinder.runtime import Cancelled, atomic_operation, checkpoint, progress


@atomic_operation('before coordinated raster movement')
def move_coordinated(scan, pool, live, site):
    source = np.asarray(live["stage_mm"])
    target = np.asarray(site["xy_mm"])
    z_target = site["z_um"]
    if not coordinated_leg_supported(source, live["z_um"], site, scan.cfg["objective"], allowance=.0005):
        raise ValueError("Live raster move exceeds the measured coordinated limits")
    check_xy(target, scan.cfg)
    scan.z.check(z_target)
    lo, hi = np.minimum(source,target)-.003, np.maximum(source,target)+.003

    def vector():
        delta = target-source
        if np.max(abs(delta)) <= .0005:
            return
        write_planar_move(scan.xy.serial, delta, relative=True)

        def transit():
            actual = np.asarray(scan.xy.position_native())
            check_xy(actual, scan.cfg)
            if np.any((actual < lo) | (actual > hi)):
                raise RuntimeError(f"Unexpected Tango vector transit: {actual}")
            return actual

        wait_at(transit, target, .0005, 4., .05)

    scan.motion_started = True
    task = pool.submit(vector)
    if abs(z_target - live["z_um"]) > Z_TOL:
        scan.z.move(z_target, expected_z=live["z_um"], dwell_s=.1)
    task.result(timeout=5.)
    scan.xy_mm, scan.z_um = target, z_target


def tile_disk_bytes(plan):
    w,h = plan["recipe"]["frame_wh"]
    pair = 2*3*w*h + 2*1024**2
    if not plan.get("focus_half_um"):
        return pair
    heights = 1 + 2*round(plan["focus_half_um"]/plan.get("focus_step_um",.2))
    return 4*pair+6*min(w,512)*min(h,512)*heights*(3 if plan.get("direction_diagnostic") else 1)


def disk_check(out, count, plan, *, copies=1):
    needed = DISK_RESERVE + copies*count*tile_disk_bytes(plan)
    free = shutil.disk_usage(out).free
    if free < needed:
        raise RuntimeError(f"Insufficient disk space: {free/2**30:.2f} GiB free, {needed/2**30:.2f} GiB required")
    return needed


def lunch_budget(plan,run,out,minutes):
    pilot = run.get("pilot")
    if not pilot or pilot["tiles"] < 12:
        raise ValueError("A completed representative 12–20 tile pilot is required")
    variability = pilot.get("p95_tile_s",pilot["max_tile_s"])
    per_tile = max(1.25*pilot.get("mean_cycle_s",pilot["wall_s"]/pilot["tiles"]),
                   1.15*variability, pilot["max_tile_s"])
    reserve = max(60.,2*(pilot.get("setup_s",0.)+pilot.get("finalize_s",0.)))
    time_capacity = max(0,int((60*minutes-reserve)/per_tile))
    disk_capacity = max(0,(shutil.disk_usage(out).free-DISK_RESERVE)//tile_disk_bytes(plan))
    remaining = len(plan["sites"])-len(run["tiles"])
    return dict(seconds_per_tile=per_tile,reserve_s=reserve,remaining=remaining,time_tiles=time_capacity,
                disk_tiles=disk_capacity,fit_tiles=min(remaining,time_capacity,disk_capacity),
                complete_estimate_s=remaining*per_tile+reserve)


def show(plan):
    check(plan)
    sites = plan["sites"]
    cfg = plan["recipe"]
    heights = [z for s in sites for z in (s["z_um"], s["approach_um"]) if z is not None]
    print(f'{cfg["objective"]}x: {len(sites)} tiles, Z {min(heights):.2f}–{max(heights):.2f} um, '
          f'XY {cfg["xy_bounds_mm"]} mm, route checksum {approval(plan)}')
    if plan.get("coordinated"):
        print(f'Coordinated tile moves, {plan["capture_guard"]} frame selection and background TIFF writes.')
    if plan.get("retry_unstable_pair"):
        print("Experimental stationary pair check. At most one extra frame per field.")
    legs = np.abs(np.diff([plan["start"]["stage_mm"], *[s["xy_mm"] for s in sites]],axis=0)) > .0005
    print(f"XY legs {int(legs.sum())}, including {int(legs.all(axis=1).sum())} two-axis transitions. "
          "Measure sustained throughput with the exact-mode pilot.")


def fresh_pose(xy, z, verify):
    started = monotonic()
    pose = read_pose(xy, z, verify)
    if monotonic()-started >= 2:
        raise RuntimeError("XYZ/R feedback took too long to verify the raster pose")
    if not np.isfinite([*pose["stage_mm"],pose["z_um"],pose["stage_rotation_deg"]]).all():
        raise RuntimeError("Raster pose must have finite XYZ/R feedback")
    return pose


def verify_camera(metadata, plan):
    if any(metadata.get(key) != value for key,value in plan["camera_identity"].items()):
        raise RuntimeError("Camera identity or shutter delay differs from the reviewed observation")


def pair_quality(first, second):
    """Provisional stationary-pair screen at one-third camera sampling."""
    h,w = first.shape[:2]
    rgb = [cv2.resize(frame,(max(1,w//3),max(1,h//3)),interpolation=cv2.INTER_AREA)
           for frame in (first,second)]
    scores = []
    for pixels in rgb:
        gray = cv2.cvtColor(pixels,cv2.COLOR_RGB2GRAY).astype(np.float32)
        lap = cv2.Laplacian(cv2.GaussianBlur(gray,(0,0),.8),cv2.CV_32F)
        scores.append(float(np.mean(lap**2)))
    rms_dn = float(cv2.norm(*rgb,cv2.NORM_L2)/np.sqrt(rgb[0].size))
    mean_delta = np.array(cv2.mean(rgb[1])[:3])-cv2.mean(rgb[0])[:3]
    changed_sharpness = max(scores) >= 1.2*max(.1,min(scores))
    return dict(scores=scores,rms_dn=rms_dn,mean_rgb_delta_dn=mean_delta.tolist(),
                stable=not changed_sharpness and rms_dn <= 4. and float(np.max(np.abs(mean_delta))) <= 1.,
                sharpness_disagreement=changed_sharpness)


def stabilize_pair(pair, capture_one, plan):
    before = pair_quality(*(f.pixels for f,_,_ in pair))
    evidence = dict(initial=before, final=before, stable=before["stable"], discarded_frame_number=None)
    if not before["stable"]:
        extra, = capture_one()
        frame = extra[0]
        verify_camera(frame.metadata,plan)
        check_order([f.metadata for f,_,_ in [*pair,extra]])
        final = pair_quality(pair[-1][0].pixels,frame.pixels)
        evidence.update(final=final,stable=final["stable"],
                        discarded_frame_number=pair[0][0].metadata["frame_number"])
        pair = [pair[-1],extra]
    return pair,evidence


def feature_roi(image, plan, site, template):
    h,w = image.shape[:2]
    center = (np.array([w,h])-1)/2
    candidate = site.get("candidate")
    if candidate and "chip_interior_xy_mm" in candidate:
        from flakefinder.calibration.upper_chip_edge import substrate_roi
        if plan["recipe"]["objective"] != 50:
            raise ValueError("The upper-chip strip trial is qualified only for the 50x capture recipe")
        return substrate_roi(image,np.asarray(plan["pixel_to_stage_um"]),candidate["tangent_xy"],
                             np.subtract(candidate["chip_interior_xy_mm"],site["world_xy_mm"]))
    if candidate and "tangent_xy" in candidate:
        tangent = np.linalg.solve(np.asarray(plan["pixel_to_stage_um"]),candidate["tangent_xy"])
        along_x = abs(tangent[0]) > abs(tangent[1])
        rgb = image.transpose(1,0,2) if along_x else image
        length,width = rgb.shape[:2]
        half_length,half_width = min(384,length//3),min(96,width//4)
        middle = width//2
        half_search = min(width//3,240)
        long = rgb[length//2-half_length:length//2+half_length,middle-half_search:middle+half_search]
        profiles = np.array([np.median(b,axis=0) for b in np.array_split(long,12)])
        smoothed = cv2.GaussianBlur(profiles.astype(np.float32),(0,0),1.2,sigmaY=.1)
        response = np.linalg.norm(smoothed[:,6:]-smoothed[:,:-6],axis=2)
        picks = response.argmax(axis=1)+3+middle-half_search
        strengths = response.max(axis=1)
        good = strengths>=8
        if good.sum()<7:
            raise ValueError("50x edge has insufficient RGB transition support")
        samples = np.arange(12)[good]-5.5
        slope,intercept = np.polyfit(samples,picks[good],1)
        residual = np.abs(picks[good]-(slope*samples+intercept))
        if np.median(residual)>8 or abs(slope)*5.5>half_width-40:
            raise ValueError("50x edge is irregular or has competing transitions")
        x,y = round(intercept)-half_width,length//2-half_length
        if not 0 <= x <= width-2*half_width:
            raise ValueError("50x boundary is outside the usable strip")
        roi = [y,x,2*half_length,2*half_width] if along_x else [x,y,2*half_width,2*half_length]
        return roi, dict(pixel=[y+half_length,intercept] if along_x else [intercept,y+half_length],
                         transition_dn=float(np.median(strengths[good])), profile_side="top" if along_x else "left")
    if template is None:
        return None, {}
    # Restrict the matcher to the predicted landing. Distant crosses are not substitutions.
    window = min(w//2,h//2,max(template.shape[:2])+90)
    x,y = np.rint(center-window).astype(int)
    cropped = image[max(0,y):min(h,y+2*window),max(0,x):min(w,x+2*window)]
    obj = Objective(plan["recipe"]["objective"],scales=(1.,),rotation_range_deg=5,rotation_step_deg=5,
                    match_threshold=.62,max_crosses=500)
    hits = detect_crosses(cropped,obj,template_pixels=template)
    near = [(np.array([c.x+max(x,0),c.y+max(y,0)]),c.correlation) for c in hits]
    near = [r for r in near if np.linalg.norm(r[0]-center) <= .72*max(template.shape[:2])]
    if len(near)!=1:
        raise ValueError("No unique cross on the high-magnification landing")
    p,score = near[0]
    rw,rh = min(512,w),min(512,h)
    left,top = np.rint(np.clip(p-np.array([rw,rh])/2,[0,0],[w-rw,h-rh])).astype(int)
    offset = np.asarray(plan["pixel_to_stage_um"])@(p-center)
    return [int(left),int(top),rw,rh],dict(pixel=p.tolist(),correlation=score,landing_offset_um=offset.tolist())


def validate_focus(scan, plan, site, folder, predicted_pair, pose, template=None, ordinary_pair=None):
    half = plan["focus_half_um"]
    cfg = scan.cfg
    try:
        roi, feature = feature_roi(predicted_pair[0][0].pixels,plan,site,template)
    except ValueError as exc:
        return dict(status="rejected",flags=[str(exc)])
    settings = argparse.Namespace(objective=cfg["objective"],objective_slot=plan["start"]["slot"],
                                  sigma=plan.get("focus_sigma_px",1.),focus_metric=plan.get("focus_metric","opencv_cached"),
                                  target_type=plan.get("focus_target_type","generic"),require_five=plan.get("focus_require_five",False),
                                  roi=roi, half_range=half, step=plan.get("focus_step_um",.2), tolerance=Z_TOL, timeout=10.,
                                  z_min=cfg["z_bounds_um"][0], z_max=cfg["z_bounds_um"][1],
                                  upward_only=True, repeats=2, continuous_requested=True, command_units_per_um=Z_SCALE)

    def verify_xy():
        live = fresh_pose(scan.xy, scan.z, scan.verify)
        check_pose(live, dict(pose, z_um=live["z_um"]))
        return live

    destination = folder/"stack"
    destination.mkdir()
    context = {key: plan["start"][key] for key in ("mounting_id", "stage_rotation_unit_code", "stage_rotation_deg")}
    context.update(feature_id=site["feature_id"],stage_mm=pose["stage_mm"],**feature)
    stack = collect(scan.camera, scan.z, settings, destination, context=context,
                    verify_xy=verify_xy)
    if stack["status"] != "complete":
        raise OperatorStop()
    curve_name = stack["selected_focus_curve"]
    curve = stack["focus"][curve_name]["forward"]
    direction = None
    if plan.get("direction_diagnostic"):
        diagnostic = folder/"direction-stack"
        diagnostic.mkdir()
        settings.upward_only = False
        settings.preposition_upward = True
        repeated = collect(scan.camera,scan.z,settings,diagnostic,context=context,verify_xy=verify_xy)
        if repeated["status"] != "complete":
            raise OperatorStop()
        direction = dict(first_up=curve["z_um"],repeat_up=repeated["focus"][curve_name]["forward"]["z_um"],
                         down=repeated["focus"][curve_name]["reverse"]["z_um"],
                         repeat_up_accepted=repeated["focus"][curve_name]["forward"]["accepted"],
                         down_accepted=repeated["focus"][curve_name]["reverse"]["accepted"])
    if not curve["accepted"]:
        return dict(status="rejected", flags=curve["flags"], feature=feature,direction=direction)
    target = snapped_z(curve["z_um"], cfg["z_bounds_um"])
    if site["approach_um"] is not None:
        scan.move_z(snapped_z(target-(site["z_um"]-site["approach_um"]), cfg["z_bounds_um"]))
    scan.move_z(target)
    fitted = scan.frames(("fresh", "repeat"), "fitted")
    check_order([f.metadata for f, _, _ in fitted])
    x,y,w,h = stack["roi_xywh"]
    scores = []
    for pair in (predicted_pair, fitted) + ((ordinary_pair,) if ordinary_pair else ()):
        a,b = [f.pixels[y:y+h,x:x+w] for f, _, _ in pair]
        scores.append(stack_score(cv2.addWeighted(a,.5,b,.5,0),settings.focus_metric,settings.sigma))
    suffix = "tif" if plan.get("image_format") == "tiff" else "png"
    fitted_images = [f"fitted_{index}.{suffix}" for index in range(1, len(fitted)+1)]
    for name, (frame, _, _) in zip(fitted_images, fitted, strict=True):
        if suffix == "tif":
            write_tiff(folder/name, frame.pixels, frame.metadata)
        else:
            write_png(folder/name, frame.pixels, frame.metadata)
    return dict(status="measured", fitted_um=curve["z_um"], fitted_capture_um=fitted[-1][2],
                fitted_images=fitted_images,
                metric=settings.focus_metric,sigma_px=settings.sigma,
                measured_minus_predicted_um=curve["z_um"]-site["z_um"],
                retained_sharpness=scores[0]/scores[1] if scores[1] else None,feature=feature,direction=direction,
                ordinary_retained_sharpness=scores[2]/scores[1] if len(scores)==3 and scores[1] else None)


def archive_tiffs(plan, args):
    requested = getattr(args, "archive_png", None)
    if requested is None:
        return plan.get("image_format") == "tiff" and "tile_storage" not in plan
    return requested


def save_raster_pair(paths, pair, compression):
    started = monotonic()
    for path, (frame, _, _) in zip(paths, pair, strict=True):
        if path.suffix == ".tif":
            write_tiff(path, frame.pixels, frame.metadata)
        else:
            write_png(path, frame.pixels, compression=compression)
    return monotonic()-started


def save_scan_tile(folder, frames, storage, *, stem="rgb"):
    """Store a checked pair mean, or preserve the originals when the pair is unsuitable."""
    averaging = dict(status="disabled")
    images = [(f.pixels, f.metadata) for f in frames]
    if storage["average"] and len(frames) == 2:
        a, b = frames
        try:
            settings = ConstantSettings()
            for frame in frames:
                settings.check(frame)
        except RuntimeError as exc:
            averaging = dict(status="originals_kept", reason=str(exc))
        else:
            if a.pixels.dtype != b.pixels.dtype or a.pixels.shape != b.pixels.shape:
                averaging = dict(status="originals_kept", reason="Frame shape or dtype differs")
            else:
                quality = pair_quality(a.pixels, b.pixels)
                ceiling = max(float(np.max((f.pixels == np.iinfo(f.pixels.dtype).max).mean(axis=(0, 1))))
                              for f in frames)
                averaging = dict(status="originals_kept", quality=quality, maximum_clipped_fraction=ceiling)
                if quality["stable"] and ceiling <= .002:
                    averaging["status"] = "averaged"
                    source = [frame.metadata for frame in frames]
                    metadata = dict(source[0], image_product="mean_of_two_frames", source_frames=source)
                    images = [(cv2.addWeighted(a.pixels, .5, b.pixels, .5, 0), metadata)]
                else:
                    averaging["reason"] = "Unstable pair or clipped channel"
    names = [f"{stem}_mean.tif"] if averaging["status"] == "averaged" else [
        f"{stem}_{n}.tif" for n in range(1, len(images)+1)]
    for name, (pixels, metadata) in zip(names, images, strict=True):
        write_tiff(folder/name, pixels, metadata, zstd_level=storage["zstd_level"])
    return names, [meta for _, meta in images], averaging


def acquire(args):
    plan = read_recipe(args.plan)
    check(plan)
    storage = plan.get("tile_storage")
    if storage:
        require_scan_tiff(storage["zstd_level"])
    code = approval(plan)
    if args.lunch and (plan.get("capture_guard") == "next" or plan.get("retry_unstable_pair")):
        raise PermissionError("Next-frame capture and experimental pair recovery require supervision")
    if args.lunch and (not args.resume or args.pilot or plan.get("direction_diagnostic")):
        raise PermissionError("Lunch requires a completed supervised pilot on this run")
    if not 1 <= args.minutes <= 55 or (args.limit is not None and (not args.resume or args.limit < 1)):
        raise ValueError("Use a 1–55 minute lunch window and a positive reviewed prefix on resume")
    out = args.output
    journal = out/"run.json"
    if args.resume:
        run = read_recipe(journal)
        if run["approval"] != code or run["plan"] != plan or run["status"] == "complete":
            raise ValueError("Resume requires this original incomplete plan and run directory")
    else:
        out.mkdir(parents=True, exist_ok=False)
        run = dict(approval=code, plan=plan, tiles=[], attempts=[], status="new")
    start_index = len(run["tiles"])
    if args.pilot is not None and (args.resume or not 12 <= args.pilot <= 20):
        raise ValueError("A new pilot acquires the first 12–20 tiles")
    targets = plan["sites"][start_index:][:args.pilot or args.limit]
    for expected, tile in zip(plan["sites"][:start_index], run["tiles"], strict=True):
        if expected["id"] != tile["id"] or not all((out/p).is_file() for p in tile["images"]):
            raise ValueError("Resume cannot verify the completed tile prefix")
    cfg = plan["recipe"]
    if not targets:
        raise ValueError("No tiles remain")
    archive_png = archive_tiffs(plan, args)
    flatfield = getattr(args, "flatfield_profile", None)
    if (archive_png or flatfield) and plan.get("image_format") != "tiff":
        raise ValueError("Background processing requires a TIFF acquisition plan")
    disk_check(out, len(targets), plan, copies=1+bool(archive_png)+bool(flatfield))
    tile_budget = None
    reserve = 60.
    if args.lunch:
        estimate = lunch_budget(plan,run,out,args.minutes)
        tile_budget,reserve = estimate["seconds_per_tile"],estimate["reserve_s"]
        total = len(targets)*tile_budget + reserve
        print(f"Lunch budget: {len(targets)} tiles × {tile_budget:.2f} s + {reserve:.0f} s reserve = {total/60:.1f} min")
        if len(targets)>estimate["fit_tiles"]:
            raise ValueError(f'Only {estimate["fit_tiles"]} tiles fit. Review a contiguous prefix and supply --limit, or choose another qualified run.')
    mark = plan.get("template")
    template = None
    if mark:
        path = Path(mark["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != mark["sha256"]:
            raise ValueError("The approved target template changed")
        template = read_image(path)
    expected_pose = run["tiles"][-1]["actual"] if start_index else plan["start"]
    attempt = dict(started_utc=utc(), from_tile=start_index, mode="lunch" if args.lunch else "supervised")
    cycle_intervals = []
    run["attempts"].append(attempt)
    run.update(status="in_progress", operation=None)
    write_json(journal, run)
    begin = monotonic()
    stop_at = begin + 60*args.minutes - reserve if args.lunch else float("inf")
    background = plan.get("background_writes", False)
    writer_context = ThreadPoolExecutor(max_workers=1) if background else nullcontext()
    motion_context = ThreadPoolExecutor(max_workers=1) if plan.get("coordinated") else nullcontext()
    postprocess = None
    try:
        if plan.get("image_format")=="tiff":
            postprocess = CaptureArchive(out, png=archive_png, profile=flatfield)
        with devices(cfg, None, True, getattr(args, "preview", False)) as (camera, xy, z, verify, slot), (
            out/"events.jsonl").open("a", encoding="utf-8") as stream, writer_context as writer, motion_context as motion_pool:
            if slot != plan["start"]["slot"]:
                raise RuntimeError("Objective differs from the approved route")
            check_pose(fresh_pose(xy,z,verify), expected_pose)
            scan = Scan(cfg, argparse.Namespace(pixel_to_stage_um=plan["pixel_to_stage_um"]),
                        0., out, camera, xy, z, verify, stream)
            scan.preview = camera
            initial, _, _ = scan.frame()
            expected_optics = plan["profile"].get("optics")
            live_optics = imaging_optics(getattr(z, "owner", None)) if expected_optics is not None else None
            verify_profile(initial.metadata, plan["profile"], optics=live_optics)
            verify_camera(initial.metadata,plan)
            if postprocess:
                postprocess.check_profile(cfg["objective"],plan["profile"]["illumination"],initial.metadata,optics=live_optics)
            if plan.get("focus_half_um") and plan.get("focus_metric")=="numba":
                stack_score(initial.pixels[:128,:128],"numba",plan["focus_sigma_px"])
            pinned = initial.metadata if plan.get("capture_guard")=="pinned" else None
            if live_optics is not None:
                attempt["optics"] = live_optics
            attempt["setup_s"] = monotonic()-begin
            cycle_start = monotonic()
            previous_commit = cycle_start
            pending = None

            def commit(row, folder, started):
                nonlocal previous_commit
                write_json(folder/"tile.json", row)
                row["tile_s"] = monotonic()-started
                run["tiles"].append(row)
                operation = run["operation"]
                if operation == row["id"]:
                    run["operation"] = None
                try:
                    write_json(journal, run)
                except BaseException:
                    run["tiles"].pop()
                    run["operation"] = operation
                    raise
                committed = monotonic()
                cycle_intervals.append(committed-previous_commit)
                previous_commit = committed
                if postprocess:
                    for image, metadata in zip(row["images"], row.get("image_metadata", row["frames"]), strict=True):
                        postprocess.submit(out/image, metadata=metadata)

            def store(folder, paths, pair, compression):
                if not storage:
                    return {}, save_raster_pair(paths, pair, compression)
                started = monotonic()
                names, metadata, averaging = save_scan_tile(folder, [frame for frame, _, _ in pair], storage)
                return dict(images=[(folder/name).relative_to(out).as_posix() for name in names],
                            image_metadata=metadata, averaging=averaging), monotonic()-started

            def finish_pending(*, wait=True):
                nonlocal pending
                if pending is None:
                    return
                future, row, folder, started = pending
                if not wait and not future.done():
                    return
                pending = None
                product, row["timings_s"]["storage"] = future.result()
                row.update(product)
                commit(row, folder, started)

            try:
                for site in targets:
                    checkpoint(f'before raster tile {site["id"]}')
                    progress(f'Raster tile {len(run["tiles"])+1} / {len(plan["sites"])} | {site["id"]}')
                    finish_pending(wait=False)
                    if monotonic() + (tile_budget or 0) >= stop_at:
                        run["status"] = "time_limit"
                        break
                    if getattr(args, "preview", False):
                        camera.checkpoint()
                    started = monotonic()
                    disk_check(out, 1, plan)
                    scan.site = site
                    run["operation"] = site["id"]
                    write_json(journal, run)
                    live = fresh_pose(xy,z,verify)
                    check_pose(live, expected_pose)
                    check_xy(live["stage_mm"],cfg)
                    z.check(live["z_um"])
                    diagnostic = plan.get("direction_diagnostic")
                    ordinary_from = scan.z_um
                    concurrent = motion_pool is not None and site["id"] != plan["sites"][0]["id"]
                    if concurrent:
                        move_coordinated(scan, motion_pool, live, site)
                        after_xy = monotonic()
                    else:
                        scan.move_xy(np.array(site["xy_mm"]), checked_start=live["stage_mm"])
                        after_xy = monotonic()
                        ordinary_from = scan.z_um
                        for target in (None if diagnostic else site["approach_um"], site["z_um"]):
                            if target is not None and target != scan.z_um:
                                scan.move_z(target)
                    after_z = monotonic()
                    finish_pending()
                    actual = None

                    def verify_capture_pose():
                        nonlocal actual
                        actual = fresh_pose(xy, z, verify)
                        check_pose(actual, dict(plan["start"], stage_mm=site["xy_mm"], z_um=site["z_um"]))
                        check_xy(actual["stage_mm"],cfg)
                        z.check(actual["z_um"])
                        return np.asarray(actual["stage_mm"]), actual["z_um"]

                    options = {"unguarded": True} if plan.get("capture_guard") == "next" else {}
                    if options and plan.get("skip_early_frame"):
                        camera.next_frame(10)
                    pair = scan.frames(("fresh", "repeat"), "raster", read_position=verify_capture_pose,
                                       exposure_metadata=pinned, **options)
                    ordinary_pair = None
                    if diagnostic:
                        ordinary_pair = pair
                        check_order([f.metadata for f, _, _ in ordinary_pair])
                        for frame,_,_ in ordinary_pair:
                            verify_camera(frame.metadata,plan)
                        scan.move_z(site["approach_um"])
                        scan.move_z(site["z_um"])
                        pair = scan.frames(("fresh","repeat"),"controlled_approach",read_position=verify_capture_pose)
                    check_order([f.metadata for f, _, _ in pair])
                    for frame, _, _ in pair:
                        verify_camera(frame.metadata,plan)
                    pair_check = None
                    if plan.get("retry_unstable_pair"):
                        quality_started = monotonic()
                        pair, pair_check = stabilize_pair(pair, lambda: scan.frames(
                            ("repeat",),"raster_stationary_retry",read_position=verify_capture_pose),plan)
                    after_pair = monotonic()
                    folder = out/"tiles"/f'{site["id"]}_{len(run["attempts"]):03d}'
                    folder.mkdir(parents=True, exist_ok=False)
                    suffix = "tif" if plan.get("image_format") == "tiff" else "png"
                    paths = [folder/f"rgb_{n}.{suffix}" for n in range(1, len(pair)+1)]
                    images = [path.relative_to(out).as_posix() for path in paths]
                    row = dict(site, actual=actual, images=images, frames=[f.metadata for f, _, _ in pair],
                               recorded_utc=utc(), timings_s=dict(xy=after_xy-started, z=after_z-after_xy,
                                   frames=after_pair-after_z))
                    if concurrent:
                        row["timings_s"]["coordinated_motion"] = after_xy-started
                    if pair_check is not None:
                        row["pair_quality"] = pair_check
                        row["timings_s"]["pair_quality_and_retry"] = after_pair-quality_started
                    compression = plan.get("png_compression",3)
                    if writer is not None:
                        pending = writer.submit(store, folder, paths, pair, compression), row, folder, started
                        expected_pose = actual
                        continue
                    product, _ = store(folder, paths, pair, compression)
                    row.update(product)
                    if ordinary_pair:
                        for n,(frame,_,_) in enumerate(ordinary_pair,1):
                            path = folder/f"ordinary_{n}.{suffix}"
                            if suffix == "tif":
                                write_tiff(path,frame.pixels,frame.metadata)
                            else:
                                write_png(path,frame.pixels,frame.metadata,compression=compression)
                    row["timings_s"]["storage"] = monotonic()-after_pair
                    if diagnostic:
                        row["ordinary_from_z_um"] = ordinary_from
                    if plan.get("focus_half_um"):
                        row["focus_check"] = validate_focus(scan,plan,site,folder,pair,actual,template,ordinary_pair)
                        row["stack_dir"] = (folder/"stack").relative_to(out).as_posix() if (folder/"stack/stack.json").is_file() else None
                        row["actual"] = fresh_pose(xy, z, verify)
                    commit(row, folder, started)
                    expected_pose = row["actual"]
                finish_pending()
            except BaseException:
                if scan.motion_started:
                    try:
                        z.abort()
                    except Exception as exc:
                        attempt["abort_error"] = str(exc)
                raise
            finalizing = monotonic()
            attempt["active_s"] = finalizing-cycle_start
        attempt["finalize_s"] = monotonic()-finalizing
        if run["status"] == "in_progress":
            if expected_optics is not None and imaging_optics(getattr(z, "owner", None)) != expected_optics:
                raise RuntimeError("Nikon aperture, observation mode or cassette changed during raster acquisition")
            run["status"] = "complete" if len(run["tiles"]) == len(plan["sites"]) else (
                "pilot_complete" if args.pilot else "segment_complete")
    except (KeyboardInterrupt, OperatorStop):
        run["status"] = "stopped"
    except BaseException as exc:
        run["status"] = "failed"
        attempt["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        attempt.update(wall_s=monotonic()-begin, tiles=len(run["tiles"])-start_index, ended_utc=utc())
        if args.pilot and run["status"] in ("pilot_complete", "complete"):
            times = np.array(cycle_intervals)
            rate = attempt["active_s"]/attempt["tiles"]
            run["pilot"] = dict(attempt, mean_cycle_s=rate, median_tile_s=float(np.median(times)),
                                p95_tile_s=float(np.percentile(times,95)), max_tile_s=float(times.max()),
                                subsecond=rate < 1.)
            print(f"Pilot: {rate:.3f} s/tile including pair writes and journal; "
                  f"p95 tile {run['pilot']['p95_tile_s']:.3f} s", flush=True)
        write_json(journal, run)
        if postprocess:
            progress("Checking the lossless image archive")
            outcome = postprocess.finish(complete=run["status"] in ("complete", "pilot_complete", "segment_complete"))
            # The verified archive updates on-disk image references.
            run = read_recipe(journal)
            run["attempts"][-1]["background_processing"] = outcome
            write_json(journal, run)
            if outcome["status"] == "failed":
                print(f'Background processing requires review: {outcome["error"]}', flush=True)
        print(f'{run["status"]}: {len(run["tiles"])}/{len(plan["sites"])} tiles; this attempt {attempt["wall_s"]:.1f} s', flush=True)
    if run["status"] in ("complete", "pilot_complete", "segment_complete"):
        mosaic_ready = len(run["tiles"]) >= 4 and (run["status"] == "complete" or len(run["tiles"]) <= 16)
        if mosaic_ready and plan.get("kind") in (None, "raster"):
            from flakefinder.analysis.monday_products import render
            progress("Registering the saved mosaic tiles")
            products = out / f'products-{len(run["tiles"]):03d}'
            try:
                render(out, products, checkpoint=lambda label: checkpoint(label, segmented=True))
            except Cancelled:
                run['attempts'][-1]['mosaic_status'] = 'stopped'
                write_json(journal, run)
                raise
            except (OSError, RuntimeError, ValueError) as exc:
                run["attempts"][-1]["mosaic_error"] = f"{type(exc).__name__}: {exc}"
                print(f"Acquisition saved; mosaic needs review: {exc}", flush=True)
            else:
                run["attempts"][-1]["mosaic"] = str((products/"registered/mosaic.png").relative_to(out))
            write_json(journal, run)
        return 0
    return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    for name in ("start", "optics", "plane", "output"):
        p.add_argument(name, type=Path)
    p.add_argument("--envelope", type=Path, required=True)
    p.set_defaults(z_bounds=None)
    area = p.add_mutually_exclusive_group(required=True)
    area.add_argument("--rect", type=float, nargs=4)
    area.add_argument("--polygon", type=Path)
    area.add_argument("--vertex", type=float, nargs=2, action="append")
    area.add_argument("--points", type=Path, nargs="+")
    area.add_argument("--candidates", type=Path)
    p.add_argument("--kind", choices=("crosses","edges","alternatives","flakes","fiducials"),default="crosses")
    p.add_argument("--ids", nargs="+")
    p.add_argument("--template", type=Path, help="Verify each high-power landing against this cross template")
    p.add_argument("--native-area", action="store_true", help="Area coordinates are in the active objective")
    p.add_argument("--overlap", type=float, default=.2)
    p.add_argument("--grid", choices=("stage","camera"), default="stage", help="Grid axes (default: stage)")
    p.add_argument("--image-format", choices=("tiff",), help="Lossless original frame format (TIFF)")
    p.add_argument("--tiff-level", type=int, choices=SCAN_TIFF_LEVELS, default=DEFAULT_SCAN_TIFF_LEVEL,
                   help="ZSTD level for scan tiles (1 for speed, default: 5)")
    p.add_argument("--keep-frames", action="store_true", help="Save separate TIFFs instead of averaging the two tile frames")
    p.add_argument("--unattended", action="store_true",
                   help="Prepare a plan that can undergo the attended pilot for unattended acquisition")
    p.add_argument("--png-compression", type=int, choices=(0,1,3),help=argparse.SUPPRESS)
    p.add_argument("--approach", type=float, default=0.)
    p.add_argument("--focus-half", type=float, help="Local focus calibration half-width at each target")
    p.add_argument("--focus-metric",choices=STACK_METRICS,default="opencv_cached")
    p.add_argument("--focus-sigma",type=float)
    p.add_argument("--require-five",action="store_true")
    p.add_argument("--direction-diagnostic",action="store_true")
    p = sub.add_parser("show")
    p.add_argument("plan", type=Path)
    p = sub.add_parser("run")
    p.add_argument("plan", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--approve", help=argparse.SUPPRESS)
    p.add_argument("--pilot", type=int)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--preview", action="store_true", help="Show live acquisition with Pause and Stop run controls")
    p.add_argument("--archive-png", action=argparse.BooleanOptionalAction,
                   help="Convert saved TIFF products to verified PNGs (legacy plans default to PNG archival)")
    p.add_argument("--flatfield-profile", type=Path, help="Create background display PNGs with a compatible validated profile")
    p.add_argument("--lunch", action="store_true")
    p.add_argument("--unattended-permitted", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--limit",type=int,help="Capture this many of the next approved targets")
    p.add_argument("--minutes",type=int,default=LUNCH_SECONDS//60)
    p = sub.add_parser("budget")
    p.add_argument("run",type=Path)
    p.add_argument("--minutes",type=int,default=LUNCH_SECONDS//60)
    p = sub.add_parser("storage")
    p.add_argument("plan",type=Path)
    p.add_argument("destination",type=Path)
    p.add_argument("--archive-png", action=argparse.BooleanOptionalAction)
    p.add_argument("--flatfield-profile", type=Path)
    args = parser.parse_args(argv)
    if args.command == "plan":
        build(args)
    elif args.command == "show":
        show(read_recipe(args.plan))
    elif args.command == "budget":
        run = read_recipe(args.run/"run.json")
        if not 1<=args.minutes<=55:
            parser.error("Use a window from 1 to 55 minutes")
        print(json.dumps(lunch_budget(run["plan"],run,args.run,args.minutes)))
    elif args.command == "storage":
        plan = read_recipe(args.plan)
        check(plan)
        tiles = len(plan["sites"])
        needed = disk_check(args.destination,tiles,plan,
                            copies=1+bool(archive_tiffs(plan, args))+bool(args.flatfield_profile))
        print(f"Storage preflight: {2*tiles} planned original RGB frames, "
              f"{needed/2**30:.2f} GiB required including reserve, "
              f"{shutil.disk_usage(args.destination).free/2**30:.2f} GiB free on {args.destination}")
    else:
        return acquire(args)


if __name__ == "__main__":
    raise SystemExit(main())
