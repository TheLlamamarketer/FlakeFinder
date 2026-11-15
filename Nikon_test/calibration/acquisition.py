"""Step-and-settle stacks and coarse/fine calibration using a persistent stream."""

from pathlib import Path
import re
import time
import warnings

import numpy as np

from .analysis import StackAnalyzer
from .camera import ConstantSettings
from .config import snapshot, z_positions
from .crosses import detect_crosses
from .focus import score
from .geometry import centering_move, fit_plane
from .images import write_json, write_tiff


def abort_preserving_error(z):
    try:
        z.abort()
    except Exception as exc:
        warnings.warn(f"Z abort failed: {exc}", RuntimeWarning)


def validate_sweep(z, positions):
    positions = list(positions)
    if len(positions) < 2 or not all(a < b for a, b in zip(positions, positions[1:])):
        raise ValueError("Stack positions must increase monotonically")
    raw = [z.check_target(p)[0] for p in positions]
    if len(set(raw)) != len(raw):
        raise ValueError("Z step is smaller than controller resolution")
    if z.settings.z_tolerance_um*2 >= min(np.diff(positions)):
        raise ValueError("Z tolerance must be less than half the smallest step")
    z.check_target(positions[0] - z.settings.backlash_um)


def sweep(camera, z, positions, repeats, timeout, settings_guard, consume):
    validate_sweep(z, positions)
    if not isinstance(repeats, int) or not 1 <= repeats <= 100:
        raise ValueError("Repeats must be in [1,100]")
    if z.settings.backlash_um:
        z.move_um(positions[0] - z.settings.backlash_um)
    sweep_started = time.perf_counter()
    for requested in positions:
        move_started = time.perf_counter()
        actual = z.move_um(requested)
        move_settle_s = time.perf_counter()-move_started
        for repeat in range(repeats):
            frame_started = time.perf_counter()
            frame = camera.fresh_frame(timeout) if repeat == 0 else camera.next_frame(timeout)
            frame_wait_s = time.perf_counter()-frame_started
            settings_guard.check(frame)
            readback = z.position_um()
            if abs(readback-actual) > z.settings.z_tolerance_um or abs(readback-requested) > z.settings.z_tolerance_um:
                raise RuntimeError("Z changed during frame acquisition")
            metadata = {**frame.metadata, "requested_z_um": requested, "z_um": readback, "repeat": repeat,
                        "move_and_settle_s": move_settle_s if repeat == 0 else 0.0,
                        "frame_wait_decode_s": frame_wait_s,
                        "elapsed_sweep_s": time.perf_counter()-sweep_started}
            consume(frame, readback, metadata)


def validate_focus_motion(z, objective, seed):
    """Validate both scan resolutions and the full possible fine range up front."""
    objective.validate(acquisition=True)
    for phase in ("coarse", "fine"):
        half = getattr(objective, phase+"_half_range_um")
        step = getattr(objective, phase+"_step_um")
        validate_sweep(z, z_positions(seed-half, seed+half, step))
    reach = objective.coarse_half_range_um+objective.fine_half_range_um
    z.check_target(seed-reach-z.settings.backlash_um)
    z.check_target(seed+reach)


def capture_stack(camera, z, objective, positions, repeats, timeout, directory):
    directory = Path(directory)
    validate_sweep(z, positions)
    guard = ConstantSettings()
    guard.check(camera.next_frame(timeout))  # Fail before any motion if exposure is automatic.
    manifest = {"schema_version": 1, "status": "incomplete", "z_units": "um",
                "objective": objective.magnification, "frames": [],
                "constant_settings_checked": True, "initial_z_um": z.position_um(),
                "configuration": snapshot(objective, z.settings)}
    write_json(directory/"stack.json", manifest)

    def consume(frame, actual, metadata):
        filename = f"frame_{len(manifest['frames']):05d}.tif"
        write_started = time.perf_counter()
        write_tiff(directory/filename, frame.pixels, metadata)
        metadata["tiff_write_s"] = time.perf_counter()-write_started
        manifest["frames"].append({"path": filename, "z_um": actual, "metadata": metadata})
        write_json(directory/"stack.json", manifest)
        print(f"Saved {filename}: z={actual:.6g} um", flush=True)

    try:
        sweep(camera, z, positions, repeats, timeout, guard, consume)
        manifest["status"] = "complete"
        manifest["final_z_um"] = z.position_um()
        write_json(directory/"stack.json", manifest)
    except BaseException as exc:
        abort_preserving_error(z)
        write_json(directory/"failure.json", {"error": str(exc), "type": type(exc).__name__})
        raise
    return manifest


def centre_cross(camera, xy, objective, timeout, guard, max_iterations=4):
    """Bounded feedback around a taught expected position; missing sites skip."""
    for iteration in range(max_iterations+1):
        frame = camera.fresh_frame(timeout)
        guard.check(frame)
        crosses = detect_crosses(frame.pixels, objective)
        centre = (np.array(frame.pixels.shape[1::-1])-1)/2
        if not crosses:
            return None, "missing_or_damaged_cross"
        cross = min(crosses, key=lambda c: np.linalg.norm([c.x-centre[0], c.y-centre[1]]))
        offset = np.array([cross.x, cross.y])-centre
        if np.linalg.norm(offset) > 0.25*min(frame.pixels.shape[:2]):
            return None, "no_cross_near_expected_centre"
        if np.linalg.norm(offset) <= 3:
            return frame, None
        if iteration == max_iterations:
            return None, "centering_did_not_converge"
        displacement = centering_move(offset, objective.pixel_to_stage_um)
        xy.move_um(np.asarray(xy.position_um())+displacement)


def calibrate_site(camera, z, objective, directory, timeout=10, repeats=3,
                   save_stack=False, reference=None, guard=None):
    """Score all visible crosses; refine and verify the cross nearest the centre.

    Keeps just ROI bests and one full reference. Final focused TIFF is a new
    measured exposure at the selected height, not a synthetic focus composite.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    objective.validate(acquisition=True)
    guard = guard or ConstantSettings()
    initial_z = z.position_um()
    validate_focus_motion(z, objective, initial_z)
    reference = reference or camera.fresh_frame(timeout)
    guard.check(reference)
    crosses = detect_crosses(reference.pixels, objective)
    if not crosses:
        result = {"status": "skipped", "reason": "missing_or_damaged_cross"}
        write_json(directory/"site.json", result)
        return result
    centre = (np.array(reference.pixels.shape[1::-1])-1)/2
    central = min(crosses, key=lambda c: np.linalg.norm([c.x-centre[0], c.y-centre[1]]))
    if np.linalg.norm(np.array([central.x, central.y])-centre) > 0.25*min(reference.pixels.shape[:2]):
        result = {"status": "skipped", "reason": "no_cross_near_centre"}
        write_json(directory/"site.json", result)
        return result
    write_tiff(directory/"reference.tif", reference.pixels, reference.metadata)
    write_json(directory/"configuration.json", snapshot(objective, z.settings))
    journal = {"status": "incomplete", "objective": objective.magnification, "z_units": "um",
               "constant_settings_checked": True, "frames": []}
    write_json(directory/"stack.json", journal)
    measured = []

    def phase(name, positions):
        analyzer = StackAnalyzer(reference.pixels, objective, crosses)

        def consume(frame, actual, metadata):
            metadata = {**metadata, "phase": name}
            analyzer.add(frame.pixels, actual, metadata)
            if save_stack:
                filename = f"{name}_{len(journal['frames']):05d}.tif"
                write_tiff(directory/filename, frame.pixels, metadata)
                journal["frames"].append({"path": filename, "z_um": actual, "metadata": metadata})
                write_json(directory/"stack.json", journal)
            measured.append({"phase": name, "z_um": actual, "frame_number": metadata["frame_number"]})

        sweep(camera, z, positions, repeats, timeout, guard, consume)
        return analyzer, analyzer.save(directory/name)

    try:
        coarse_positions = z_positions(initial_z-objective.coarse_half_range_um,
                                       initial_z+objective.coarse_half_range_um, objective.coarse_step_um)
        # Also preflight every possible fine range before moving.
        z.check_target(coarse_positions[0]-objective.fine_half_range_um-z.settings.backlash_um)
        z.check_target(coarse_positions[-1]+objective.fine_half_range_um)
        _, coarse = phase("coarse", coarse_positions)
        focus = coarse["crosses"][central.id]["focus"]
        if not focus["accepted"]:
            result = {"status": "rejected", "reason": "coarse_focus_unreliable", "focus": focus}
        else:
            peak = focus["z_um"]
            fine_positions = z_positions(peak-objective.fine_half_range_um,
                                         peak+objective.fine_half_range_um, objective.fine_step_um)
            fine_analyzer, fine = phase("fine", fine_positions)
            focus = fine["crosses"][central.id]["focus"]
            result = {"status": "rejected", "reason": "fine_focus_unreliable", "focus": focus}
            if focus["accepted"]:
                if z.settings.backlash_um:
                    z.move_um(focus["z_um"]-z.settings.backlash_um)
                actual = z.move_um(focus["z_um"])
                verification = []
                final_frame = None
                for repeat in range(repeats):
                    final_frame = camera.fresh_frame(timeout) if repeat == 0 else camera.next_frame(timeout)
                    guard.check(final_frame)
                    if abs(z.position_um()-actual) > z.settings.z_tolerance_um:
                        raise RuntimeError("Z drifted during final verification")
                    tracks = list(fine_analyzer.tracker.extract(final_frame.pixels))
                    roi = tracks[central.id][1]
                    if roi is None:
                        raise RuntimeError("Central cross lost during verification")
                    verification.append(score(roi, objective.metric))
                best_score = max(focus["scores"])
                ratio = float(np.median(verification)/max(best_score, 1e-20))
                verified = ratio >= 0.8
                filename = "focused.tif" if verified else "verification_failed.tif"
                write_tiff(directory/filename, final_frame.pixels,
                           {**final_frame.metadata, "z_um": actual, "verification_ratio": ratio})
                result = {"status": "accepted" if verified else "rejected",
                          "reason": None if verified else "focus_not_repeatable_on_return",
                          "focus": focus, "actual_z_um": actual, "verification_ratio": ratio,
                          "verification_scores": verification, "focused_image": filename,
                          "central_cross_id": central.id}
        journal["status"] = "complete" if save_stack else "images_not_retained"
        write_json(directory/"stack.json", journal)
        result.update(initial_z_um=initial_z, final_z_um=z.position_um(), measurements=measured,
                      objective=objective.magnification)
        write_json(directory/"site.json", result)
        return result
    except BaseException as exc:
        abort_preserving_error(z)
        write_json(directory/"failure.json", {"error": str(exc), "type": type(exc).__name__, "measurements": measured})
        raise


def validate_plan(plan, z, xy, objective):
    if plan.get("units") != "um" or not plan.get("sites"):
        raise ValueError("Plan must declare units: um and contain sites")
    if len(plan["sites"]) > 10000:
        raise ValueError("Plan exceeds 10000 sites")
    ids = set()
    for site in plan["sites"]:
        name = site["id"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name) or name in ids:
            raise ValueError("Site IDs must be unique, safe filenames")
        ids.add(name)
        xy.check_target([site["x_um"], site["y_um"]])
        seed = site["z_seed_um"]
        validate_focus_motion(z, objective, seed)


def calibrate_plan(camera, z, xy, objective, plan, directory, timeout=10, repeats=3, save_stack=False):
    objective.validate(acquisition=True)
    if objective.pixel_to_stage_um is None:
        raise ValueError("A measured pixel_to_stage_um matrix is required to centre crosses")
    validate_plan(plan, z, xy, objective)
    guard = ConstantSettings()
    guard.check(camera.next_frame(timeout))
    directory = Path(directory)
    summary = {"objective": objective.magnification, "status": "incomplete", "sites": [], "plan": plan}
    write_json(directory/"run.json", summary)
    try:
        for site in plan["sites"]:
            print(f"Site {site['id']}: XY=({site['x_um']}, {site['y_um']}) um", flush=True)
            z.move_um(site["z_seed_um"])
            xy.move_um([site["x_um"], site["y_um"]])
            reference, reason = centre_cross(camera, xy, objective, timeout, guard)
            if reason:
                result = {"status": "skipped", "reason": reason}
            else:
                result = calibrate_site(camera, z, objective, directory/site["id"], timeout,
                                        repeats, save_stack, reference, guard)
            result.update(id=site["id"], stage_xy_um=xy.position_um())
            summary["sites"].append(result)
            write_json(directory/"run.json", summary)
        accepted = [s for s in summary["sites"] if s["status"] == "accepted"]
        summary["plane"] = fit_plane([s["stage_xy_um"] for s in accepted],
                                       [s["focus"]["z_um"] for s in accepted],
                                       [s["focus"]["sigma_um"] for s in accepted]) if len(accepted) >= 4 else {"status": "need_at_least_four_points"}
        summary["plane"]["site_ids"] = [s["id"] for s in accepted]
        summary["plane"]["xy_units"] = "stage um"
        summary["status"] = "complete"
        write_json(directory/"run.json", summary)
        from .report import write_run_report
        write_run_report(directory, summary)
        return summary
    except BaseException as exc:
        abort_preserving_error(z)
        write_json(directory/"failure.json", {"error": str(exc), "type": type(exc).__name__, "completed_sites": len(summary["sites"])})
        raise
