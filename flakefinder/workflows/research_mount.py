"""Initialize a campaign mounting and reuse its measured focus surface."""
import argparse
from datetime import datetime, timezone
from types import SimpleNamespace
import time
import uuid

import numpy as np
from scipy.spatial import ConvexHull

from flakefinder import sessions
from flakefinder.calibration.chip_edges import assess_edge
from flakefinder.calibration.geometry import fit_plane
from flakefinder.calibration.map_recipe import check_xy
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


def prediction(record, pose, mag, mode):
    if (pose["stage_rotation_unit_code"] != record["rotation_unit"]
            or abs(pose["stage_rotation_deg"] - record["rotation"]) > .02):
        raise RuntimeError("Rotation differs from the initialized mounting")
    check_xy(pose["stage_mm"], {"xy_bounds_mm": record["xy_bounds_mm"]})
    scope = record["optical_focus"].get(f"{mag}:{mode}")
    xy = np.asarray(pose["stage_mm"]) - np.asarray(scope["xy_offset_mm"] if scope else [0., 0.])
    hull = np.asarray(record["coverage"])
    if np.any(hull[:, :2] @ xy + hull[:, 2] > 1e-8):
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


def initialize(args):
    record = record_path(args.campaign, args.mount)
    if args.dry_run:
        print(dict(mount=args.mount, output=str(record), objective_sequence=[5, 50],
                   acquisition="reviewed 5x overview, ranked perimeter, eight 50x focus sites"))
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
    recovery = rf".\ff.cmd research-init {args.mount} --campaign {args.campaign}"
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
            seed = np.asarray(state["overview_seed_mm"])
            xy_bounds = np.asarray(state["xy_bounds_mm"])
            z5, z50, offset = state["z5_um"], state["z50_um"], state["switch_delta_um"]
        else:
            seed = input_values("Enter approximate chip edge coordinates XMIN XMAX YMIN YMAX in Tango mm. "
                                "These need only locate the four edges within the overview search corridors.", 4).reshape(2, 2)
            xy_bounds = input_values("Enter cleared XMIN XMAX YMIN YMAX in Tango mm for 5x XY navigation.", 4).reshape(2, 2)
            z5 = limit_axis(input_values("Enter cleared 5x ZMIN ZMAX in micrometers.", 2))
            z50 = limit_axis(input_values("Enter cleared 50x ZMIN ZMAX in micrometers for the perimeter, plus the 50x focus sweeps.", 2))
            offset = input_values("Enter the verified Nikon Z change from 5x to 50x on this instrument "
                                  "in micrometers. The December 7 pilot measured about -10.", 1)[0]
        if (not np.all(np.diff(seed, axis=1) > 0) or not abs(offset) <= 50
                or not z5[0] <= start["z_um"] <= z5[1]
                or not z50[0] <= start["z_um"]+offset <= z50[1]):
            raise ValueError("Check geometry and objective-entry Z against the approved ranges")
        center = np.asarray(original["stage_mm"])
        if not np.all((seed[:, 0] <= center) & (center <= seed[:, 1])):
            raise ValueError("Start at a location inside the approximate chip outline")
        times = state["timings_s"]
        geometry = {"xy_bounds_mm": xy_bounds.tolist()}
        sites = [pos.tolist() for _, pos in grid(rectangle(seed + [-.75, .75]), NAV_MATRIX,
                                                FRAME_WH, .25, camera_axes=True)]
        if len(sites) > 144:
            raise ValueError("Overview exceeds the attended 144-tile budget. Check the approximate outline.")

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

        for point in sites:
            check_xy(point, geometry)
        state.update(status="overview", start=original, xy_bounds_mm=geometry["xy_bounds_mm"],
                     overview_seed_mm=seed.tolist(), z5_um=z5, z50_um=z50, switch_delta_um=offset)
        write_json(path, state)
        research.confirm(f"Identify the active {args.mount} mounting and confirm the reviewed XY envelope is "
                         f"clear for {len(sites)} overview tiles at 5x and interlocked 5x/50x switches. "
                         f"50x remains at fixed XY. XY {xy_bounds.tolist()}, Z 5x {z5}, 50x {z50}.")
        first = first_scene_frame(camera, 80)
        guard = ConstantSettings()
        guard.check(first)
        if list(first.pixels.shape[:2][::-1]) != FRAME_WH.tolist():
            raise RuntimeError("Overview requires the calibrated native camera geometry")
        journal = overview / "run.json"
        run = research.read(journal) if journal.is_file() else dict(status="incomplete", tiles=[], plan=dict(
            start=dict(original, mounting_id=mount_id), sites=sites,
            pixel_to_stage_um=NAV_MATRIX.tolist(), parcentric_vs_50_um=[0., 0.],
            polygon_xy_mm=rectangle(seed).tolist(), recipe=dict(frame_wh=FRAME_WH.tolist())))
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
        research.confirm(f"Review the detected outline and ranked sides in {outline / 'targets.png'}. "
                         "Approve the automatic perimeter focus route on this mounting.")
        rows = [dict(xy=row["measured_xy_mm"], z=row["focus_um"], sigma=row["sigma_um"],
                     id=row["id"], side=row["side"]) for row in state["attempts"] if row["status"] == "focused"]
        completed = {row["slot"] for row in state["attempts"] if row["status"] == "focused"}
        rejected = {row["id"] for row in state["attempts"] if row["status"] == "rejected"}
        groups = {}
        for row in ranked["candidate_slots"]:
            groups.setdefault(row["side"], []).append(row)
        target_rows = {row["id"]: row for row in targets["edges"] + targets["alternatives"]}
        lens50 = NAV_MATRIX / 10
        for side, slots in groups.items():
            ordered = [slots[0], slots[-1], *slots[1:-1]]
            accepted = sum(row["side"] == side for row in rows)
            for slot in ordered:
                if accepted == 2:
                    break
                slot_id = slot["candidate"]
                if slot_id in completed:
                    continue
                for choice in slot["image_evidence"]:
                    if choice["status"] != "supported" or choice["id"] in rejected:
                        continue
                    candidate = target_rows[choice["id"]]
                    dest = np.asarray(choice["refined_xy_mm"]) - NAV_TO_FIFTY_MM
                    check_xy(dest, geometry)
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
                        accepted += 1
                    except RejectedSite as exc:
                        row.update(status="rejected", reason=str(exc))
                        times["rejected_sites"] += time.monotonic() - tick
                    times["z_acquisition"] += time.monotonic() - tick
                    write_json(path, state)
                    objective(50, 5)
                    if row["status"] == "focused":
                        break
                if accepted == 2:
                    break
        move_xy(center)
    if len({point["side"] for point in rows}) != 4:
        raise RuntimeError("The perimeter fit needs measurements from all four sides")
    model = fit_plane([point["xy"] for point in rows], [point["z"] for point in rows],
                      [point["sigma"] for point in rows])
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


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mount", choices=("cross-chip", "flake-chip"))
    cli.add_argument("--campaign", default="2026-12-11")
    cli.add_argument("--remount", action="store_true", help="Record a fresh physical mounting")
    cli.add_argument("--dry-run", action="store_true")
    return initialize(cli.parse_args(argv))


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
