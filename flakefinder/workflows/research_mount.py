"""Initialize a campaign mounting and reuse its measured focus surface."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
import time
import uuid

import numpy as np
from scipy.spatial import ConvexHull, QhullError

from flakefinder import sessions
from flakefinder.calibration.chip_edges import assess_edge
from flakefinder.calibration.geometry import fit_plane
from flakefinder.calibration.map_recipe import XY_TOL_MM, check_xy
from flakefinder.hardware.camera import ConstantSettings, first_scene_frame
from flakefinder.hardware.motion import jog_xy
from flakefinder.hardware.optics import imaging_optics
from flakefinder.hardware.z_diagnostics import read_property
from flakefinder.imaging.images import write_json, write_tiff
from flakefinder.runtime import attended, checkpoint, operator_input, progress
from flakefinder.ui.viewer_stage import switch_objective
from flakefinder.workflows import chip_initialization
from flakefinder.workflows import optical_research as research
from flakefinder.workflows.predicted_raster import grid

# Measured on BOLOTIN18 during the December 7 chip-initialization pilot.
NAV_MATRIX = np.array([[-.97409297349, .05292120210], [.03780771201, 1.00517256293]])
NAV_PIXEL_FOR_FIFTY = np.array([1372.95025, 1059.30846])
FRAME_WH = np.array([2880, 2048])
NAV_TO_FIFTY_MM = NAV_MATRIX @ (NAV_PIXEL_FOR_FIFTY - (FRAME_WH - 1) / 2) / 1000


class RejectedSite(ValueError):
    """Only optical rejection can advance to an alternative site."""


def utc():
    return datetime.now(timezone.utc).isoformat()


def input_values(prompt, size):
    try:
        values = np.asarray(list(map(float, operator_input(prompt).split())))
    except ValueError as exc:
        raise ValueError("Enter numeric readbacks separated by spaces in the viewer") from exc
    if values.shape != (size,) or not np.isfinite(values).all():
        raise ValueError(f"Expected {size} finite values")
    return values


def rectangle(limits):
    (x0, x1), (y0, y1) = limits
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])


def limit_axis(values):
    if values[0] >= values[1]:
        raise ValueError("The lower motion bound must precede the upper bound")
    return values.tolist()


def record_path(campaign, name):
    research.check_id(name)
    return research.campaign_path(campaign) / "mounts" / name / "mount.json"


def active_mount(campaign, name):
    path = record_path(campaign, name)
    active = path.parents[1] / "active.json"
    if not (active.is_file() and path.is_file()):
        raise RuntimeError(f"Run research-init {name} for this campaign first")
    record = research.read(path)
    if research.read(active)["id"] != record["id"] or record["status"] != "complete":
        raise RuntimeError("The requested mounting is not the active, completed initialization")
    return record


def prediction(record, pose, mag, mode, *, allow_outside=False):
    if (pose["stage_rotation_unit_code"] != record["rotation_unit"]
            or abs(pose["stage_rotation_deg"] - record["rotation"]) > .02):
        raise RuntimeError("Rotation differs from the initialized mounting")
    check_xy(pose["stage_mm"], {"xy_bounds_mm": record["xy_bounds_mm"]})
    scope = record["optical_focus"].get(f"{mag}:{mode}")
    xy = np.asarray(pose["stage_mm"]) - np.asarray(scope["xy_offset_mm"] if scope else [0., 0.])
    hull = np.asarray(record["coverage"])
    if np.any(hull[:, :2] @ xy + hull[:, 2] > 1e-8):
        if allow_outside:
            return dict(status="outside_hull", predicted_z_um=None,
                        z_bounds_um=scope["z_bounds_um"] if scope else None)
        raise RuntimeError("Site is outside the calibrated surface hull")
    if scope is None:
        return dict(status="unmeasured_optical_offset", predicted_z_um=None)
    model = record["surface"]
    row = np.r_[xy - model["origin_xy"], 1]
    sigma = float(np.sqrt(max(0, row @ np.asarray(model["covariance"]) @ row) + scope["sigma_um"] ** 2))
    height = float(row @ model["coefficients"] + scope["z_offset_um"])
    if not scope["z_bounds_um"][0] <= height <= scope["z_bounds_um"][1]:
        raise RuntimeError("Predicted focus lies outside the mounting clearance")
    return dict(status="surface" if sigma <= .5 else "uncertain", predicted_z_um=height,
                prediction_sigma_um=sigma, z_bounds_um=scope["z_bounds_um"])


def perimeter_fit(rows):
    return fit_plane([point["xy"] for point in rows], [point["z"] for point in rows],
                     [point["sigma"] for point in rows])


def manual_surface(recipe):
    """Reproduce the hand-taught plane or the manual remount fit with a fixed anchor."""
    z_values = np.asarray(recipe["z_bounds_um"], float)
    if z_values.shape != (2,) or not np.isfinite(z_values).all():
        raise ValueError("Supply finite ZMIN and ZMAX")
    z_bounds = limit_axis(z_values)
    rotation = float(recipe["stage_rotation_deg"])
    units = recipe["stage_rotation_unit_code"]
    if not np.isfinite(rotation) or units not in (2,3):
        raise ValueError("Record the rotation readback and its native code (2) or degree code (3)")
    rows = recipe["points"]
    method = recipe["method"]
    anchor = None
    if method == "perimeter":
        if {row["side"] for row in rows} != {"left", "right", "top", "bottom"}:
            raise ValueError("Teach all four sides of the physical perimeter")
    elif method == "anchored":
        anchor = recipe["anchor"]
        if len(rows) < 3 or not np.isfinite(anchor["sigma_um"]) or anchor["sigma_um"] <= 0:
            raise ValueError("Teach at least three probes and record the anchor bracket uncertainty")
    else:
        raise ValueError("Manual method must be perimeter or anchored")
    def pose(row):
        xy = np.asarray(row["xy_mm"], float)
        if xy.shape != (2,) or not np.isfinite(xy).all():
            raise ValueError("Teach a finite XY position for each focus pose")
        height = float(row["z_um"])
        if not z_bounds[0] <= height <= z_bounds[1]:
            raise ValueError("Manual pose lies outside the recorded Z interval")
        return [*xy, height]

    points = np.asarray([pose(row) for row in rows])
    footprint = points[:, :2]
    center = points[:, :2].mean(0)
    design = np.c_[points[:, :2] - center, np.ones(len(points))]
    heights = points[:, 2]
    if anchor is not None:
        x, y, z = pose(anchor)
        center = np.array([x, y])
        footprint = np.vstack((footprint, center))
        design = points[:, :2] - center
        heights = heights - z
    if len(np.unique(footprint, axis=0)) != len(footprint):
        raise ValueError("Manual fit positions must be distinct")
    fit, _, rank, _ = np.linalg.lstsq(design, heights, rcond=None)
    if rank != design.shape[1] or len(rows) <= rank:
        raise ValueError("Manual observations require independent spatial and residual support")
    residuals = heights - design @ fit
    covariance = np.linalg.inv(design.T @ design) * (residuals @ residuals / (len(rows)-rank))
    if anchor is not None:
        fit = np.r_[fit, z]
        covariance = np.pad(covariance, ((0,1),(0,1)))
        # A fixed-anchor error changes both the intercept and the fitted slopes.
        anchor_effect = np.r_[-np.linalg.lstsq(design, np.ones(len(rows)), rcond=None)[0], 1.]
        covariance += anchor["sigma_um"]**2 * np.outer(anchor_effect, anchor_effect)
    try:
        hull = ConvexHull(footprint)
    except QhullError as exc:
        raise ValueError("Manual observations do not enclose a scan footprint") from exc
    bounds = np.column_stack((footprint.min(axis=0), footprint.max(axis=0)))
    return dict(status="complete", qualification="provisional_edge_only",
                surface=dict(status="fit", method=method, origin_xy=center.tolist(), coefficients=fit.tolist(),
                             covariance=covariance.tolist(), residuals_um=residuals.tolist(),
                             rms_um=float(np.sqrt(np.mean(residuals**2))), inliers=[True]*len(rows)),
                surface_sites=rows, manual_anchor=anchor, coverage=hull.equations.tolist(),
                coverage_area_mm2=hull.volume, rotation=rotation, rotation_unit=units,
                xy_bounds_mm=bounds.tolist(), optical_focus={"50:1":dict(z_bounds_um=z_bounds,
                                   xy_offset_mm=[0.,0.], z_offset_um=0., sigma_um=0.)})


def register_manual(args):
    source = args.manual_survey.resolve()
    raw = source.read_bytes()
    survey = json.loads(raw)
    state = manual_surface(survey)
    digest = sha256(raw).hexdigest()
    images = []
    for row in survey["points"]:
        if "image" not in row:
            continue
        image = (source.parent/row["image"]).resolve()
        if image.parent != source.parent or not image.is_file():
            raise ValueError(f"Survey native image is missing or outside its viewer directory: {row['image']}")
        images.append(dict(path=str(image), sha256=sha256(image.read_bytes()).hexdigest()))
    state.update(manual_image_sources=images, physical_mounting_label=survey.get("mounting_label"))
    record = record_path(args.campaign, args.mount)
    active = record.parents[1] / "active.json"
    label = getattr(args, "model_label", None)
    if label is not None:
        if args.remount:
            raise ValueError("A comparison surface must use the existing physical mounting")
        research.check_id(label)
        previous = active_mount(args.campaign, args.mount)
        if state["rotation_unit"] != previous["rotation_unit"] or abs(state["rotation"]-previous["rotation"]) > .02:
            raise RuntimeError("The comparison survey differs from the active physical mounting")
        state.update(id=previous["id"], name=args.mount, utc=utc(), label=label, manual_survey=str(source),
                     manual_survey_sha256=digest)
        model = record.parent/previous["id"]/"surface-comparisons"/label
        if not args.dry_run:
            model.mkdir(parents=True, exist_ok=False)
            (model/"manual-survey.json").write_bytes(raw)
            write_json(model/"surface.json",state)
        print(f"Comparison surface: {model}")
        return 0
    if args.dry_run:
        print(dict(output=str(record), source=str(source), **state))
        return 0
    if record.is_file() and not args.remount:
        previous = research.read(record)
        if (previous.get("manual_survey_sha256") == digest and active.is_file()
                and research.read(active)["id"] == previous["id"]):
            print(f"Already registered: {record}")
            return 0
        raise RuntimeError("This mounting already has a surface. Use --remount for a new mounting record.")
    pending = research.read(active) if active.is_file() and not args.remount else {}
    existing_id = pending.get("id") if pending.get("name") == args.mount else None
    evidence = record.parent/existing_id if existing_id else None
    if evidence is not None and (evidence/"progress.json").is_file():
        interrupted = research.read(evidence/"progress.json").get("start")
        if interrupted and (interrupted["stage_rotation_unit_code"] != state["rotation_unit"] or
                abs(interrupted["stage_rotation_deg"]-state["rotation"]) > .02):
            raise RuntimeError("The manual survey differs from the interrupted automatic mounting rotation")
    state.update(id=existing_id or f"{args.mount}-{uuid.uuid4().hex[:12]}", name=args.mount, utc=utc(),
                 manual_survey=str(source), manual_survey_sha256=digest)
    record.parent.mkdir(parents=True, exist_ok=True)
    evidence = record.parent/state["id"]
    evidence.mkdir(exist_ok=bool(existing_id))
    (evidence/"manual-survey.json").write_bytes(raw)
    write_json(evidence/"surface.json", state)
    write_json(record,state)
    write_json(active,dict(id=state["id"], name=args.mount, utc=state["utc"]))
    print(f"Registered manual surface: {record}")
    return 0


def record_surface_holdout(args, root, manifest):
    """Qualify the frozen edge surface from independent native 50x BF focus."""
    mount = active_mount(args.campaign, args.mount)
    checks = mount.setdefault("interior_checks", {})
    compared = [(file, research.read(file)) for file in
                (record_path(args.campaign,args.mount).parent/mount["id"]/"surface-comparisons").glob("*/surface.json")]
    taught = [row.get("xy_mm", row.get("xy")) for row in mount.get("surface_sites", [])]
    if mount.get("manual_anchor"):
        taught.append(mount["manual_anchor"]["xy_mm"])
    for step, entry in manifest["steps"].items():
        if entry["status"] != "complete":
            continue
        result = research.read(root / entry["attempt"] / "result.json")
        ctx = result["context"]
        if (ctx["objective"] != 50 or ctx["optics"]["observation_mode"] != 1
                or ctx.get("mounting_id") != mount["id"]):
            continue
        xy = np.asarray(ctx["stage_mm"])
        for path, model in compared:
            training = [r["xy_mm"] for r in model["surface_sites"]]
            if model.get("manual_anchor"):
                training.append(model["manual_anchor"]["xy_mm"])
            hull_model = np.asarray(model["coverage"])
            row = dict(xy_mm=xy.tolist(), measured_um=result["reference_focus_um"], status="independent")
            if np.any(np.linalg.norm(np.asarray(training)-xy,axis=1) <= 2*XY_TOL_MM):
                row["status"] = "training_position"
            elif np.any(hull_model[:,:2]@xy + hull_model[:,2] >= -1e-8):
                row["status"] = "outside_interior_hull"
            else:
                surface = model["surface"]
                expected = float(np.r_[xy-surface["origin_xy"],1]@surface["coefficients"])
                row.update(predicted_um=expected, measured_minus_plane_um=row["measured_um"]-expected)
            model.setdefault("interior_checks", {}).setdefault(args.site, {})[step] = row
            write_json(path,model)
        if taught and np.any(np.linalg.norm(np.asarray(taught)-xy,axis=1) <= 2*XY_TOL_MM):
            continue
        hull = np.asarray(mount["coverage"])
        if np.any(hull[:, :2] @ xy + hull[:, 2] >= -1e-8):
            mount.setdefault("outside_hull_checks",{}).setdefault(args.site,{})[step] = dict(
                xy_mm=xy.tolist(), measured_um=result["reference_focus_um"], status="outside_interior_hull")
            continue
        error = float(result["reference_focus_um"] - prediction(mount, ctx, 50, 1)["predicted_z_um"])
        checks.setdefault(args.site, {})[step] = dict(xy_mm=xy.tolist(), measured_minus_plane_um=error)
    samples = [row for site in checks.values() for row in site.values()]
    tolerance_um = .50
    mount["qualification"] = ("interior_verified" if samples and
                              all(abs(row["measured_minus_plane_um"]) <= tolerance_um for row in samples)
                              else "provisional_edge_only")
    write_json(record_path(args.campaign, args.mount), mount)
    site_rows = checks.get(args.site,{})
    errors = [abs(row["measured_minus_plane_um"]) for row in site_rows.values()]
    if not errors:
        status = "not_independent"
    elif max(errors)>tolerance_um:
        status = "failed_holdout"
    elif mount["qualification"]!="interior_verified":
        status = "previous_holdout_failed"
    else:
        status = "qualified"
    verdict = dict(status=status,qualification=mount["qualification"],mounting_id=mount["id"],
                   holdout_limit_um=tolerance_um,site_max_error_um=max(errors) if errors else None,
                   independent_checks=len(samples))
    write_json(root/"surface-verification.json",verdict)
    return verdict


def initialize(args):
    record = record_path(args.campaign, args.mount)
    if args.dry_run:
        print(dict(mount=args.mount, output=str(record), objective_sequence=[5, 50],
                   acquisition="5x overview and ranked perimeter within checked travel, eight 50x focus sites"))
        return 0
    if not attended():
        raise RuntimeError("Launch via ff.cmd research-init for the attended observer")
    active_path = record.parents[1] / "active.json"
    active = research.read(active_path) if active_path.is_file() else {}
    if record.is_file() and not args.remount and active.get("id") == research.read(record)["id"]:
        active_mount(args.campaign, args.mount)
        print(f"Already initialized: {record}")
        return 0
    if not args.remount and record.is_file() and active.get("name") != args.mount:
        raise RuntimeError("The previous mounting is inactive. Use --remount to record the newly installed chip.")
    recovery = rf".\ff.cmd research-init {args.mount} --campaign {args.campaign} --automatic"
    previous_id = active.get("id") if not args.remount and active.get("name") == args.mount else None
    mount_id = previous_id or f"{args.mount}-{uuid.uuid4().hex[:12]}"
    out = record.parent / mount_id
    out.mkdir(parents=True, exist_ok=True)
    path = out / "progress.json"
    state = research.read(path) if path.is_file() else dict(
        status="preflight", id=mount_id, name=args.mount, utc=utc(), attempts=[], recovery=recovery,
        timings_s=dict(xy=0., objective=0., z_acquisition=0., overview_acquisition=0.,
                       image_processing=0., rejected_sites=0.))
    write_json(active_path, dict(id=mount_id, name=args.mount, utc=utc()))
    write_json(path, state)
    overview = out / "overview"
    overview.mkdir(exist_ok=True)
    with research.instruments(None, with_camera=True, with_xy=True) as (camera, z, pose, _, xy):
        start = pose()
        if imaging_optics(z.owner) is None or imaging_optics(z.owner)["observation_mode"] != 1:
            raise RuntimeError("Start initialization in 5x brightfield")
        original = state.get("start", start)
        if "start" in state:
            research.check_xy(start, {**original, "stage_mm": start["stage_mm"]})
            xy_bounds = np.asarray(state["xy_bounds_mm"])
            z5, z50, offset = state["z5_um"], state["z50_um"], state["switch_delta_um"]
        if "start" not in state or args.review_xy:
            xy_bounds = input_values(
                "Enter the 5x travel rectangle XMIN XMAX YMIN YMAX in Tango mm. "
                "Include the chip and its surroundings in this travel area so the overview can find the edges.", 4
            ).reshape(2, 2)
        saved_seed = state.get("overview_seed_mm")
        seed = np.asarray(saved_seed) if saved_seed is not None else None
        search_xy = np.asarray(state.get("overview_search_xy_mm", xy_bounds))
        area = seed + [-.75, .75] if seed is not None else search_xy
        if not np.all(np.diff(area, axis=1) > 0):
            raise ValueError("Supply a finite XY rectangle with increasing bounds")
        sites = [pos.tolist() for _, pos in grid(rectangle(area), NAV_MATRIX, FRAME_WH, .25,
                                                camera_axes=seed is not None)]
        if len(sites) > 144:
            raise ValueError("Overview exceeds the attended 144-tile budget. Use a smaller travel rectangle.")
        if "start" not in state:
            z5 = limit_axis(input_values("Enter cleared 5x ZMIN ZMAX in micrometers.", 2))
            z50 = limit_axis(input_values("Enter cleared 50x ZMIN ZMAX in micrometers for the perimeter, plus the 50x focus sweeps.", 2))
            offset = input_values("Enter the verified Nikon Z change from 5x to 50x on this instrument "
                                  "in micrometers. The December 7 pilot measured about -10.", 1)[0]
        if (not abs(offset) <= 50
                or not z5[0] <= start["z_um"] <= z5[1]
                or not z50[0] <= start["z_um"]+offset <= z50[1]):
            raise ValueError("Check geometry and objective-entry Z against the approved ranges")
        center = np.asarray(original["stage_mm"])
        if seed is not None and not np.all((seed[:, 0] <= center) & (center <= seed[:, 1])):
            raise ValueError("Start at a location inside the approximate chip outline")
        times = state["timings_s"]
        geometry = {"xy_bounds_mm": xy_bounds.tolist()}

        def check_live(expected):
            current = pose()
            check_xy(current["stage_mm"], geometry)
            research.check_xy(current, {**start, "stage_mm": current["stage_mm"]})
            objective = research.read_active_objective(z.owner)[1]
            if objective != expected:
                raise RuntimeError("Active objective differs from the expected navigation state")
            mode = read_property(z.owner.Presets, "ObservationMode")
            if mode != 1:
                raise RuntimeError("Brightfield optical mode changed during initialization")
            bounds = z5 if objective == 5 else z50
            if not bounds[0] <= current["z_um"] <= bounds[1]:
                raise RuntimeError("Live Z outside the reviewed initialization range")
            return current

        def move_xy(target):
            check_xy(target, geometry)
            before = check_live(5)
            t0 = time.monotonic()
            for axis, goal in enumerate(target):
                checkpoint(f"Initialize {args.mount}: 5x XY navigation")
                delta = goal - xy.position_native()[axis]
                if abs(delta) > .0005:
                    jog_xy(xy, axis, delta, xy_bounds.ravel())
                after = check_live(5)
                if abs(after["z_um"] - before["z_um"]) > .02:
                    raise RuntimeError("Unexpected Z motion during 5x navigation")
            times["xy"] += time.monotonic() - t0
            return check_live(5)

        def objective(source, target):
            t0 = time.monotonic()
            before = check_live(source)
            expected = before["z_um"] + (offset if target == 50 else -offset)
            bounds = z50 if target == 50 else z5
            if not bounds[0] + .1 <= expected <= bounds[1] - .1:
                raise RuntimeError("Predicted objective entry leaves the reviewed Z clearance")
            nose = z.owner.Nosepiece
            slots = {read_property(lens, "Position"): read_property(lens, "Magnification")
                     for lens in nose.Objectives}
            reverse = {value: key for key, value in slots.items()}
            checkpoint(f"Initialize {args.mount}: interlocked {source}x to {target}x switch")
            switch_objective(nose, z, slots, reverse[source], reverse[target], before["z_um"])
            after = check_live(target)
            research.check_pose(after, {**before, "z_um": expected}, tolerance=.08)
            z.args.z_min, z.args.z_max = bounds
            times["objective"] += time.monotonic() - t0

        for point in [start["stage_mm"], center, *sites]:
            check_xy(point, geometry)
        state.update(status="overview", start=original, xy_bounds_mm=geometry["xy_bounds_mm"],
                     overview_search_xy_mm=search_xy.tolist(), z5_um=z5, z50_um=z50, switch_delta_um=offset)
        write_json(path, state)
        first = first_scene_frame(camera, 80)
        guard = ConstantSettings()
        guard.check(first)
        if list(first.pixels.shape[:2][::-1]) != FRAME_WH.tolist():
            raise RuntimeError("Overview requires the calibrated native camera geometry")
        journal = overview / "run.json"
        run = research.read(journal) if journal.is_file() else dict(status="incomplete", tiles=[], plan=dict(
            start=dict(original, mounting_id=mount_id), sites=sites,
            pixel_to_stage_um=NAV_MATRIX.tolist(), parcentric_vs_50_um=[0., 0.],
            polygon_xy_mm=rectangle(seed).tolist() if seed is not None else None,
            recipe=dict(frame_wh=FRAME_WH.tolist())))
        if run["plan"]["sites"] != sites:
            raise RuntimeError("The saved overview route differs from the verified route")
        if "metadata" in run and run["status"] != "complete":
            guard = ConstantSettings()
            guard.check(SimpleNamespace(metadata=run["metadata"]))
            guard.check(first)
        run.setdefault("metadata", first.metadata)
        for index, tile in enumerate(run["tiles"]):
            if not all((overview / image).is_file() for image in tile["images"]):
                raise RuntimeError(f"Missing original overview tile {index+1}")
        for index, point in enumerate(sites[len(run["tiles"]):], len(run["tiles"])+1):
            progress(f"5x overview {index}/{len(sites)}")
            here = move_xy(point)
            tick = time.monotonic()
            frame = camera.fresh_frame()
            guard.check(frame)
            research.check_pose(check_live(5), here)
            image = f"tile-{index:03d}-{uuid.uuid4().hex[:6]}.tif"
            write_tiff(overview / image, frame.pixels, frame.metadata)
            times["overview_acquisition"] += time.monotonic() - tick
            run["tiles"].append(dict(images=[image], actual=here))
            write_json(journal, run)
        if run["status"] != "complete":
            run["status"] = "complete"
            write_json(journal, run)
        tick = time.monotonic()
        if "outline_path" in state:
            outline = out / state["outline_path"]
            ranked = research.read(outline / "initialization-plan.json")
        else:
            outline = out / f"outline-{uuid.uuid4().hex[:6]}"
            with sessions.database() as db:
                if not db.execute("SELECT id FROM mounts WHERE id=?", (mount_id,)).fetchone():
                    session = sessions.start(db, f"December research {args.campaign}")
                    sessions.register(db, session, args.mount, mount_id, "operator-confirmed mounting", center.tolist())
                ranked = chip_initialization.plan(db, mount_id, overview, outline, reserves=2)
            state["outline_path"] = outline.name
            times["image_processing"] += time.monotonic() - tick
            write_json(path, state)
        targets = research.read(outline / "targets.json")
        corners = np.asarray(targets["corners_xy_mm"])
        if not ranked["approximate_xy_inside_outline"]:
            raise RuntimeError("The initial location is outside the detected chip")
        rows = [dict(xy=row["measured_xy_mm"], z=row["focus_um"], sigma=row["sigma_um"],
                     id=row["id"], side=row["side"]) for row in state["attempts"] if row["status"] == "focused"]
        completed = {row["slot"] for row in state["attempts"] if row["status"] == "focused"}
        rejected = {row["id"] for row in state["attempts"] if row["status"] == "rejected"}
        groups, destinations, outside = {}, {}, {}
        for row in ranked["candidate_slots"]:
            groups.setdefault(row["side"], []).append(row)
            for choice in row["image_evidence"]:
                if choice["status"] != "supported" or choice["id"] in rejected:
                    continue
                dest = np.asarray(choice["refined_xy_mm"]) - NAV_TO_FIFTY_MM
                try:
                    check_xy(dest, geometry)
                except ValueError:
                    outside[choice["id"]] = dest.tolist()
                else:
                    destinations[choice["id"]] = dest
        state["perimeter_outside_xy_mm"] = outside
        write_json(path, state)
        sides_available = {row["side"] for row in rows}
        sides_available.update(row["side"] for row in ranked["candidate_slots"]
                               if row["candidate"] not in completed
                               and any(choice["id"] in destinations for choice in row["image_evidence"]))
        missing_sides = sorted(set(groups) - sides_available)
        if missing_sides:
            raise RuntimeError(f"No supported perimeter sites within the cleared XY range on "
                               f"{', '.join(missing_sides)}. See {path} and {outline / 'targets.png'}. "
                               "If a wider rectangle is clear, resume with --review-xy to record it.")
        progress(f"Perimeter route checked against saved XY travel. Outline saved in {outline / 'targets.png'}.")
        target_rows = {row["id"]: row for row in targets["edges"] + targets["alternatives"]}
        lens50 = NAV_MATRIX / 10
        def measure(side, slot_id, choice):
            candidate = target_rows[choice["id"]]
            dest = destinations[choice["id"]]
            sample_dir = out / "edge" / f'{choice["id"]}-{uuid.uuid4().hex[:6]}'
            sample_dir.mkdir(parents=True)
            row = dict(id=choice["id"], side=side, slot=slot_id, target_xy_mm=dest.tolist(),
                       status="started", path=sample_dir.relative_to(out).as_posix())
            state["attempts"].append(row)
            write_json(path, state)
            progress(f"50x edge focus {side}: {choice['id']}")
            move_xy(dest)
            objective(5, 50)
            tick = time.monotonic()
            try:
                before = check_live(50)
                optics = imaging_optics(z.owner)
                if not optics:
                    raise RuntimeError("Missing perimeter optics readback")
                frame = first_scene_frame(camera, 80)
                local_guard = ConstantSettings()
                local_guard.check(frame)
                context = dict(before, mounting_id=mount_id, optics=optics, illumination="broadband",
                               target_type="flake", reference_metadata=frame.metadata,
                               approved_z_um=z50, roi_xywh=research.centered_roi(frame, 1024))

                def fixed():
                    current = check_live(50)
                    if imaging_optics(z.owner) != optics:
                        raise RuntimeError("Optical settings changed during perimeter acquisition")
                    research.check_xy(current, before)
                    return current

                seed_z = min(rows, key=lambda point: np.linalg.norm(np.subtract(
                    point["xy"], dest)))["z"] if rows else before["z_um"]
                coarse = None
                if rows:
                    coarse = research.bounded_focus(sample_dir / "nearby-focus", camera, z, fixed, context,
                                                    local_guard, seed_z, half=1.6, step=.4)
                if coarse is None or coarse["status"] != "complete":
                    coarse = research.bounded_focus(sample_dir / "coarse", camera, z, fixed, context,
                                                    local_guard, seed_z, half=8., step=.8)
                if coarse["status"] != "complete":
                    raise RejectedSite("Coarse focus did not produce a usable bracket")
                focus_seed = coarse["verified"]["readback_z_um"]
                focused = camera.fresh_frame()
                evidence_started = time.monotonic()
                tangent = np.asarray(candidate["tangent_xy"])
                outward = np.array([-tangent[1], tangent[0]])
                if outward @ (dest - corners.mean(axis=0)) < 0:
                    outward *= -1
                edge = assess_edge(focused.pixels, (FRAME_WH - 1) / 2, lens50, tangent, outward,
                                   half_span=350, half_tangent=190)
                times["image_processing"] += time.monotonic() - evidence_started
                write_json(sample_dir / "edge.json", edge)
                if edge["status"] != "supported":
                    raise RejectedSite("The 50x image lacks a straight chip boundary")
                if not z50[0] <= focus_seed-1.2 <= focus_seed+1.2 <= z50[1]:
                    raise RejectedSite("Focused edge is too near the cleared Z limit")
                context["roi_xywh"] = [int(edge["pixel"][0])-180, int(edge["pixel"][1])-180, 360, 360]
                yield_pose = lambda: research.read_active_objective(z.owner)
                journal = research.stack(sample_dir / "fine-short", camera, z, yield_pose, fixed, context,
                                         focus_seed, .2, half=.8, repeats=1)
                try:
                    height = research.focus_height(journal)
                except RuntimeError:
                    journal = research.stack(sample_dir / "fine", camera, z, yield_pose, fixed, context,
                                             focus_seed, .2)
                    try:
                        height = research.focus_height(journal)
                    except RuntimeError as exc:
                        raise RejectedSite(str(exc)) from exc
                fit = journal["focus"][journal["selected_focus_curve"]]
                sigma = max(fit["forward"]["sigma_um"], fit["reverse"]["sigma_um"],
                            fit["direction_difference_um"] / 2)
                rows.append(dict(xy=before["stage_mm"], z=height, sigma=sigma, id=choice["id"],
                                 side=side))
                row.update(status="focused", measured_xy_mm=before["stage_mm"], focus_um=height, sigma_um=sigma)
            except RejectedSite as exc:
                row.update(status="rejected", reason=str(exc))
                times["rejected_sites"] += time.monotonic() - tick
            times["z_acquisition"] += time.monotonic() - tick
            write_json(path, state)
            objective(50, 5)
            return row["status"] == "focused"

        ordered_slots = {side: [slots[0], slots[-1], *slots[1:-1]] if len(slots) > 1 else slots
                         for side, slots in groups.items()}
        used = rejected | {row["id"] for row in rows}
        for side, slots in ordered_slots.items():
            accepted = sum(row["side"] == side for row in rows)
            for slot in slots:
                if accepted >= 2:
                    break
                slot_id = slot["candidate"]
                if slot_id in completed:
                    continue
                for choice in slot["image_evidence"]:
                    if choice["id"] not in destinations or choice["id"] in used:
                        continue
                    used.add(choice["id"])
                    if measure(side, slot_id, choice):
                        accepted += 1
                        break

        # A local focus peak does not qualify the side. Retry only missing sides
        # and retain every accepted height as input to the original robust fit.
        while len({point["side"] for point in rows}) == 4:
            model = perimeter_fit(rows)
            if model["status"] != "fit":
                break
            supported = {point["side"] for point, keep in zip(rows, model["inliers"], strict=True) if keep}
            replacement = next(((side, slot["candidate"], choice)
                                for side, slots in ordered_slots.items() if side not in supported
                                for slot in slots for choice in slot["image_evidence"]
                                if choice["id"] in destinations and choice["id"] not in used), None)
            state["perimeter_fit_status"] = dict(missing_sides=sorted(set(groups)-supported), model=model)
            write_json(path, state)
            if replacement is None:
                break
            used.add(replacement[2]["id"])
            measure(*replacement)
        move_xy(center)
    if len({point["side"] for point in rows}) != 4:
        raise RuntimeError("The perimeter fit needs measurements from all four sides")
    model = perimeter_fit(rows)
    if model["status"] != "fit":
        raise RuntimeError(f"Perimeter surface fit failed: {model['status']}")
    inliers = [point for point, keep in zip(rows, model["inliers"]) if keep]
    if len({point["side"] for point in inliers}) != 4:
        raise RuntimeError("The accepted perimeter fit does not cover all four sides")
    coverage = ConvexHull([point["xy"] for point in inliers])
    state.update(status="complete", surface=model, qualification="provisional_edge_only",
                 surface_sites=rows, coverage=coverage.equations.tolist(), coverage_area_mm2=coverage.volume,
                 rotation=start["stage_rotation_deg"], rotation_unit=start["stage_rotation_unit_code"],
                 optical_focus={"50:1": dict(z_bounds_um=z50, xy_offset_mm=[0., 0.],
                                             z_offset_um=0., sigma_um=0.)})
    write_json(path, state)
    write_json(record, state)
    print(f"Initialized {args.mount}: {record}")
    return 0


def acquire_interior_grid(args):
    from flakefinder.calibration.map_recipe import example, prepare, window
    from flakefinder.hardware.camera import require_scene
    from flakefinder.workflows.recover_map import devices
    from flakefinder.workflows.recover_scan import collect
    from flakefinder.workflows.research_mosaic import verified_matrix

    mount = active_mount(args.campaign,args.mount)
    taught = research.read(args.interior_grid)
    if (taught["rotation"][1] != mount["rotation_unit"] or
            abs(taught["rotation"][0]-mount["rotation"]) > .02):
        raise ValueError("The taught cross grid has a different mounting rotation")
    if not all(name in taught for name in ("origin","row","column")):
        raise ValueError("Teach the origin and both far crosses in the manual viewer")
    edges = [np.asarray(taught[k]["xy_mm"]) for k in ("origin","column","row")]
    origin, column, row = edges
    hull_area = mount["coverage_area_mm2"]
    route_area = abs(float(np.linalg.det(np.column_stack((column-origin,row-origin)))))
    coverage_fraction = route_area/hull_area
    if coverage_fraction < .35:
        raise ValueError(f"Taught grid spans {coverage_fraction:.0%} of the calibrated hull. "
                         "Teach farther crosses in the same row and column (multiples of four spacings).")
    matrix, source = verified_matrix(50,4,FRAME_WH,args.calibration)
    if matrix is None:
        raise ValueError("The 50× interior route needs a saved verified calibration")
    size = args.grid_size
    scope = mount["optical_focus"]["50:1"]
    lo = max(taught["z_bounds_um"][0],scope["z_bounds_um"][0])
    hi = min(taught["z_bounds_um"][1],scope["z_bounds_um"][1])
    cfg = dict(example(50),rows=size,columns=size,origin_mm=origin.tolist(),
               column_neighbor_mm=(origin+(column-origin)/(size-1)).tolist(),
               row_neighbor_mm=(origin+(row-origin)/(size-1)).tolist(),pixel_to_stage_um=matrix.tolist(),
               xy_bounds_mm=mount["xy_bounds_mm"],z_bounds_um=[lo,hi],seed_z_um=taught["origin"]["z_um"],
               stage_rotation_deg=mount["rotation"],stage_rotation_unit_code=mount["rotation_unit"])
    objective,sites,radius = prepare(cfg,args.interior_grid.parent)
    for site in sites:
        pose = dict(stage_mm=[site["x_um"]/1000,site["y_um"]/1000],stage_rotation_deg=mount["rotation"],
                    stage_rotation_unit_code=mount["rotation_unit"])
        site["seed_z_um"] = prediction(mount,pose,50,1)["predicted_z_um"]
        window(site["seed_z_um"],cfg["coarse_half_um"],cfg["coarse_step_um"],(lo,hi))
    center = next(s for s in sites if s["row"]==s["column"]==size//2)
    sites = [dict(center,id="central_before"),*sites,dict(center,id="central_after")]
    if args.dry_run:
        print(dict(sites=sites,calibration=source,z_bounds_um=[lo,hi],hull_area_fraction=coverage_fraction))
        return 0
    if not attended():
        raise RuntimeError("Launch the holdout grid through the attended service")
    output = record_path(args.campaign,args.mount).parent/mount["id"]/f"interior-grid-{uuid.uuid4().hex[:8]}"
    output.mkdir()
    comparisons = [research.read(p) for p in (output.parent/"surface-comparisons").glob("*/surface.json")]
    write_json(output/"frozen-models.json",dict(active=mount,comparisons=comparisons,taught=taught,
                                              hull_area_fraction=coverage_fraction,calibration=source))
    with devices(cfg,None,True) as (camera,xy,z,verify,slot):
        if slot != 4 or (imaging_optics(z.owner) or {}).get("observation_mode") != 1:
            raise RuntimeError("Verify the calibrated 50× brightfield objective")
        require_scene(camera.fresh_frame().metadata,80)
        run = collect(cfg,objective,sites,min(radius,75.),output,camera,xy,z,verify,slot)
    measurements = []
    for site in run["sites"]:
        if site["status"]!="accepted":
            continue
        xy = np.asarray(site["cross_xy_um"])/1000
        for model in (mount,*comparisons):
            hull = np.asarray(model["coverage"])
            rows = model.get("surface_sites",[])
            taught_xy = [r.get("xy_mm",r.get("xy")) for r in rows]
            if model.get("manual_anchor"):
                taught_xy.append(model["manual_anchor"]["xy_mm"])
            entry = dict(site=site["id"],model=model.get("label","active"),xy_mm=xy.tolist(),measured_um=site["height_um"])
            if np.any(hull[:,:2]@xy+hull[:,2] >= -1e-8):
                entry["status"] = "outside_interior_hull"
            elif any(p is not None and np.linalg.norm(xy-p)<=2*XY_TOL_MM for p in taught_xy):
                entry["status"] = "training_position"
            else:
                surface = model["surface"]
                estimate = float(np.r_[xy-surface["origin_xy"],1]@surface["coefficients"])
                entry.update(status="independent",predicted_um=estimate,residual_um=site["height_um"]-estimate)
            measurements.append(entry)
    summaries = []
    for model in (mount,*comparisons):
        label = model.get("label","active")
        residuals = [row["residual_um"] for row in measurements
                     if row["model"] == label and row["status"] == "independent"
                     and row["site"] not in ("central_before","central_after")]
        summaries.append(dict(model=label, independent_sites=len(residuals),
                              rms_um=float(np.sqrt(np.mean(np.square(residuals)))) if residuals else None))
    enough_sites = all(summary["independent_sites"] >= size**2 for summary in summaries)
    write_json(output/"holdouts.json",dict(measurements=measurements,models=summaries,requested_sites=size**2))
    print(output)
    return 0 if run["status"]=="complete" and enough_sites else 2


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mount", choices=("cross-chip", "flake-chip"))
    cli.add_argument("--campaign", default="2026-12-11")
    cli.add_argument("--remount", action="store_true", help="Record a fresh physical mounting")
    cli.add_argument("--model-label", help="Freeze a manual comparison on the current mounting without activating it")
    cli.add_argument("--review-xy", action="store_true", help="Enter updated 5x travel clearance on resume")
    selection = cli.add_mutually_exclusive_group()
    selection.add_argument("--manual-survey", type=Path, help="Register recorded 50x manual focus poses without motion")
    selection.add_argument("--automatic", action="store_true", help="Run the separate automatic-edge experiment")
    selection.add_argument("--interior-grid",type=Path,help="Measure an independent viewer-taught interior grid")
    cli.add_argument("--grid-size",type=int,choices=(3,5),default=3)
    cli.add_argument("--calibration",type=Path,help="Verified objectives.json for the interior grid")
    cli.add_argument("--dry-run", action="store_true")
    args = cli.parse_args(argv)
    if args.interior_grid:
        return acquire_interior_grid(args)
    if args.manual_survey:
        return register_manual(args)
    if not args.automatic:
        cli.error("Supply --manual-survey FILE for scan preparation or --automatic for the edge benchmark")
    return initialize(args)


def record_transfer(args, root, manifest):
    """Report differences on the same feature and qualify only replicated offsets."""
    mount = active_mount(args.campaign, args.mount)
    rows = []
    for name, _, _ in manifest["plan"]:
        entry = manifest["steps"][name]
        result = research.read(root / entry["attempt"] / "result.json")
        bracket = research.read(root / result["reference_path"] / "stack.json")
        fit = bracket["focus"][bracket["selected_focus_curve"]]
        rows.append(dict(step=name, objective=result["context"]["objective"],
                         z_um=result["reference_focus_um"], xy_mm=result["site_pose"]["stage_mm"],
                         z_bounds_um=result["context"]["approved_z_um"],
                         sigma_um=max(fit[d]["sigma_um"] for d in ("forward", "reverse"))))
    baseline = next(row for row in rows if row["objective"] == 50)
    for row in rows:
        row["offset_um"] = row["z_um"] - baseline["z_um"]
        row["xy_offset_mm"] = np.subtract(row["xy_mm"], baseline["xy_mm"]).tolist()
    write_json(root / "objective-offsets.json", dict(mounting_id=mount["id"], site=args.site, rows=rows))
    samples = {}
    for path in root.parent.glob("*/objective-offsets.json"):
        visit = research.read(path)
        if visit["mounting_id"] != mount["id"]:
            continue
        returns = [row for row in visit["rows"] if row["objective"] == 50]
        if len(returns) != 2 or abs(returns[1]["offset_um"]) > .20 or np.linalg.norm(returns[1]["xy_offset_mm"]) > .003:
            continue
        for row in visit["rows"]:
            if row["objective"] != 50:
                samples.setdefault(row["objective"], []).append(row)
    for mag, sample in samples.items():
        if len(sample) < 2:
            continue
        offsets = np.array([row["offset_um"] for row in sample])
        lateral = np.array([row["xy_offset_mm"] for row in sample])
        if np.ptp(offsets) > .5 or np.max(np.ptp(lateral, axis=0)) > .01:
            continue
        lo = max(row["z_bounds_um"][0] for row in sample)
        hi = min(row["z_bounds_um"][1] for row in sample)
        if lo < hi:
            mount["optical_focus"][f"{mag}:1"] = dict(z_offset_um=float(np.median(offsets)),
                xy_offset_mm=np.median(lateral, axis=0).tolist(), sigma_um=max(
                    float(np.std(offsets, ddof=1)), max(row["sigma_um"] for row in sample)),
                z_bounds_um=[lo, hi], visits=len(sample))
    write_json(record_path(args.campaign, args.mount), mount)


def record_mode_pair(args, root, manifest):
    """Keep independent BF and DF brackets and qualify replicated relative shifts."""
    mount = active_mount(args.campaign, args.mount)
    rows = {}
    for step, entry in manifest["steps"].items():
        result = research.read(root / entry["attempt"] / "result.json")
        ctx = result["context"]
        rows[step] = dict(z_um=result["reference_focus_um"], xy_mm=ctx["stage_mm"],
                          clearance_um=ctx["approved_z_um"], optics=ctx["optics"])
    delta = rows["darkfield"]["z_um"] - rows["brightfield"]["z_um"]
    shifts = np.subtract(rows["darkfield"]["xy_mm"], rows["brightfield"]["xy_mm"])
    write_json(root / "mode-offset.json", dict(mounting_id=mount["id"], site=args.site, rows=rows,
                                              df_minus_bf_um=delta, df_minus_bf_xy_mm=shifts.tolist()))
    repeats = {}
    for group in ("bf-df", "bf-df-stack"):
        for path in (root.parent.parent / group).glob("*/mode-offset.json"):
            visit = research.read(path)
            if visit["mounting_id"] != mount["id"]:
                continue
            key = tuple(np.round(visit["rows"]["brightfield"]["xy_mm"], 3))
            if np.linalg.norm(visit["df_minus_bf_xy_mm"]) <= .001:
                repeats[key] = visit
    values = [row["df_minus_bf_um"] for row in repeats.values()]
    if len(values) >= 2 and np.ptp(values) <= .35:
        lo = max(row["rows"]["darkfield"]["clearance_um"][0] for row in repeats.values())
        hi = min(row["rows"]["darkfield"]["clearance_um"][1] for row in repeats.values())
        shift = float(np.median(values))
        spread = max(.08, float(np.std(values, ddof=1)))
        mount["illumination_offsets"] = {"100:2":dict(df_minus_bf_um=shift, sigma_um=spread,
                                                       distinct_sites=len(values))}
        bf = mount["optical_focus"].get("100:1")
        if bf and lo < hi:
            mount["optical_focus"]["100:2"] = dict(bf, z_offset_um=bf["z_offset_um"]+shift,
                                                   sigma_um=float(np.hypot(bf["sigma_um"], spread)),
                                                   z_bounds_um=[lo, hi])
        write_json(record_path(args.campaign, args.mount), mount)
