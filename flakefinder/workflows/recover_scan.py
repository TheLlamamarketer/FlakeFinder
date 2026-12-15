"""One mounted objective, one persistent stream, sequential bounded XY and Z movements."""
import json
from dataclasses import replace
from datetime import datetime, timezone
from time import perf_counter

import cv2
import numpy as np

from flakefinder.ui.map_preview import OperatorStop
from flakefinder.hardware.camera import ConstantSettings, Frame
from flakefinder.calibration.crosses import CrossTracker, detect_crosses
from flakefinder.imaging.focus import estimate_focus
from flakefinder.workflows.focus_experiment import Z_FEEDBACK_MAX_AGE_S, log_energy, save_png
from flakefinder.calibration.geometry import fit_plane
from flakefinder.imaging.images import gray, write_json, write_tiff
from flakefinder.trace import span
from flakefinder.calibration.map_recipe import XY_TOL_MM, Z_SCALE, Z_TOL, check_xy, snapped_z, window
from flakefinder.hardware.motion import jog_xy


SHORT_DWELL_MAX_UM = 0.3
CONTINUOUS_BLOCK_SIZE = 6
CONTINUOUS_CAMERA = dict(width=2880, height=2048, color=1, exposure_mode=2,
                         trigger_mode=0, shutter_delay_us=22933)


def continuous_camera(metadata):
    return (all(metadata.get(key) == value for key, value in CONTINUOUS_CAMERA.items())
            and (metadata.get("exposure_us"), metadata.get("gain")) in ((40000, 100), (60000, 200)))


def sweep_frame_selection(objective, metadata, *, continuous_requested, streaming):
    if not continuous_requested:
        return "stationary_pair", "stationary_requested"
    if objective != 50:
        return "stationary_pair", "objective_not_qualified"
    if not streaming:
        return "stationary_pair", "continuous_stream_unavailable"
    if not continuous_camera(metadata):
        return "stationary_pair", "camera_profile_not_qualified"
    return "continuous_pair", "verified_50x_profile"


def check_order(metadata):
    ids = [(m["frame_number"], m["sdk_end_time64"]) for m in metadata]
    if any(not 0 < (b[0]-a[0]) % 65536 < 32768 or b[1] <= a[1] for a,b in zip(ids,ids[1:])):
        raise RuntimeError("Repeated or reversed camera frames")


class SiteRejected(Exception):
    """Optical rejection only. Instrument errors stop the whole scan."""


def plane_for(sites):
    good = [s for s in sites if s.get("status") == "accepted"]
    if len(good) < 4:
        return {"status": "need_at_least_four_points"}
    fit = fit_plane([s["cross_xy_um"] for s in good], [s["height_um"] for s in good],
                    [s["error_um"] for s in good])
    fit["site_ids"] = [s["id"] for s in good]
    return fit


def predict(sites, xy_um, cfg):
    good = [s for s in sites if s.get("status") == "accepted"]
    if not good:
        return cfg["seed_z_um"], "taught"
    near = min(good, key=lambda s: np.linalg.norm(xy_um-s["cross_xy_um"]))
    peak = near["height_um"]
    source = "nearest_cross"
    plane = plane_for(good)
    if plane["status"] == "fit":
        a, b, c = plane["coefficients"]
        peak = np.dot([a, b], xy_um-plane["origin_xy"]) + c
        reach = cfg["coarse_half_um"]
        peak = np.clip(peak, near["height_um"]-reach, near["height_um"]+reach)
        source = "plane"
    seed = float(np.clip(round(peak*Z_SCALE)/Z_SCALE, *cfg["z_bounds_um"]))
    return snapped_z(seed,cfg["z_bounds_um"]), source


class Scan:
    def __init__(self, cfg, objective, radius, out, camera, xy, z, verify_controller, stream):
        self.cfg, self.obj, self.radius, self.out = cfg, objective, radius, out
        self.camera, self.xy, self.z, self.verify = camera, xy, z, verify_controller
        self.stream, self.guard = stream, ConstantSettings()
        self.started = perf_counter()
        self.xy_mm = np.array(xy.position_native(), float)
        self.z_um = z.position()
        self.matrix = np.asarray(objective.pixel_to_stage_um)
        self.site = {}
        self.motion_started = False
        self.preview = None
        self.continuous_sweep = False

    def configure_sweep(self, metadata):
        selection, reason = sweep_frame_selection(
            self.cfg["objective"], metadata, continuous_requested=self.cfg["settle_s"] == .1,
            streaming=self.preview is self.camera,
        )
        self.continuous_sweep = selection == "continuous_pair"
        self.event("sweep_configuration", sweep_frame_selection=selection, sweep_selection_reason=reason)
        print(f"Z sweep: {selection} ({reason})", flush=True)
        return dict(sweep_frame_selection=selection, sweep_selection_reason=reason,
                    continuous_sweep_block_size=CONTINUOUS_BLOCK_SIZE if self.continuous_sweep else None,
                    first_in_range_max_move_um=SHORT_DWELL_MAX_UM if self.continuous_sweep else None)

    def event(self, kind, **data):
        row = dict(site=self.site.get("id"), elapsed_s=perf_counter()-self.started, kind=kind, **data)
        with span("journal.serialize", kind=kind):
            line = json.dumps(row, allow_nan=False)+"\n"
        with span("journal.write", kind=kind):
            self.stream.write(line)
            self.stream.flush()

    def checked_xy(self):
        if self.preview:
            self.preview.checkpoint()
        with span("motion.controller_checks"):
            self.verify()
        with span("motion.xy_read"):
            actual = np.array(self.xy.position_native(), float)
        check_xy(actual, self.cfg)
        if max(abs(actual-self.xy_mm)) > XY_TOL_MM:
            raise RuntimeError(f"Unexpected XY: expected {self.xy_mm} mm, read {actual}")
        return actual

    def position(self):
        xy = self.checked_xy()
        z = self.z.position()
        self.z.check(z)
        if abs(z-self.z_um) > Z_TOL:
            raise RuntimeError(f"Unexpected Z: expected {self.z_um} um, read {z}")
        return xy, z

    def move_xy(self, target, *, checked_start=None):
        check_xy(target, self.cfg)
        current = self.position()[0] if checked_start is None else np.asarray(checked_start)
        for axis in (0, 1):
            delta = target[axis]-current[axis]
            if abs(delta) <= XY_TOL_MM:
                continue
            self.event("xy_command", axis=axis, from_mm=current.tolist(), delta_mm=delta)
            self.motion_started = True
            start = perf_counter()
            _, requested, actual = jog_xy(self.xy, axis, delta, np.ravel(self.cfg["xy_bounds_mm"]),
                                          self.cfg.get("xy_settle_s", .2), start=current)
            self.xy_mm = np.array(requested)
            self.event("xy_settled", actual_mm=actual, seconds=perf_counter()-start)
            current, _ = self.position()

    def move_z(self, target):
        with span("cycle.pre_move_verification"):
            self.checked_xy()
        self.z.check(target)
        self.event("z_command", target_um=target)
        self.motion_started = True
        start = perf_counter()
        with span("cycle.z_move", target_um=target):
            actual = self.z.move(target, expected_z=self.z_um)
        self.z_um = target
        self.event("z_settled", actual_um=actual, seconds=perf_counter()-start)

    def frames(self, captures, phase, *, verified_pose=None, read_position=None, exposure_metadata=None, unguarded=False):
        from flakefinder.runtime import checkpoint
        checkpoint(f'before {phase} frame group')
        if self.preview:
            self.preview.label = f'{self.site.get("id","startup")} {phase} {self.z_um:.2f} um'
        observed = []
        batch_started = perf_counter()
        for capture in captures:
            start = perf_counter()
            with span("cycle.frame_selection", capture=capture):
                if capture == "fresh" and not unguarded:
                    frame = self.camera.fresh_frame(10) if exposure_metadata is None else self.camera.fresh_frame(
                        10,exposure_metadata=exposure_metadata)
                else:
                    frame = self.camera.next_frame(10)
            with span("cycle.frame_validation", frame_number=frame.metadata["frame_number"]):
                self.guard.check(frame)
                if verified_pose is not None and not continuous_camera(frame.metadata):
                    raise RuntimeError("Fast sweep camera profile changed")
                if list(frame.pixels.shape[1::-1]) != self.cfg["frame_wh"]:
                    raise RuntimeError("Frame dimensions differ from calibrated camera mode")
            observed.append((capture, frame, perf_counter()-start))
        if verified_pose is None:
            with span("cycle.post_frame_verification") as timing:
                xy, z = (read_position or self.position)()
                timing["z_um"] = z
        else:
            xy, z = verified_pose
        batch_seconds = perf_counter()-batch_started
        if len(observed) > 1 and verified_pose is None:
            self.event("frame_pair_readback", phase=phase, seconds=batch_seconds, xy_mm=xy.tolist(), z_um=z)
        for capture, frame, frame_seconds in observed:
            self.event("frame", frame_number=frame.metadata["frame_number"], phase=phase,
                       fresh=capture != "repeat", capture=capture, shared_readback=len(observed)>1,
                       pose_source="in_range_before_capture" if verified_pose is not None else "after_capture",
                       sdk_end_time64=frame.metadata.get("sdk_end_time64"),
                       received_monotonic_s=frame.metadata.get("received_monotonic_s"),
                       seconds=batch_seconds if len(observed)==1 else frame_seconds,
                       xy_mm=xy.tolist(), z_um=z)
        return [(frame, xy, z) for _, frame, _ in observed]

    def frame(self, capture="fresh", phase="centering"):
        return self.frames((capture,), phase)[0]

    def center(self, nominal):
        previous = None
        for attempt in range(5):
            frame, xy, _ = self.frame()
            mid = (np.array(frame.pixels.shape[1::-1])-1)/2
            candidates = []
            start = perf_counter()
            crosses = detect_crosses(frame.pixels, self.obj)
            self.event("template_search", seconds=perf_counter()-start, detections=len(crosses))
            for cross in crosses:
                offset = np.array([cross.x, cross.y])-mid
                delta_um = self.matrix @ offset
                feature = 1000*xy + delta_um
                if np.linalg.norm(feature-nominal) < self.radius:
                    candidates.append((cross, offset, delta_um))
            if len(candidates) != 1:
                if attempt:
                    raise RuntimeError("Cross identity lost after centering move; inspect transform, stage and image")
                raise SiteRejected("ambiguous_cross" if candidates else "missing_or_damaged_cross")
            cross, offset, delta = candidates[0]
            distance = float(np.linalg.norm(delta))
            self.event("centering", offset_px=offset.tolist(), correction_um=delta.tolist(),
                       correlation=cross.correlation)
            if np.linalg.norm(offset) <= 3 or max(abs(delta)) <= 1000*XY_TOL_MM:
                self.site.update(center_offset_px=offset.tolist(), correlation=cross.correlation)
                return CrossTracker(frame.pixels, [cross], self.obj.tracking_radius_px,
                                    self.obj.tracking_threshold), cross
            if previous is not None and distance > previous + 1000*XY_TOL_MM:
                raise RuntimeError("Centering error increased; inspect the signed pixel-to-stage calibration")
            if attempt == 4:
                raise SiteRejected("centering_did_not_converge")
            previous = distance
            self.move_xy(xy + delta/1000)

    def sample(self, tracker, phase, target, observation):
        return self.sample_group(tracker, phase, target, (observation,))

    def captures(self, phase, first):
        single = phase.startswith("coarse") and self.cfg.get("rough_single_frame", False)
        return (first,) if single else (first, "repeat")

    def sample_group(self, tracker, phase, target, observations):
        frame, xy, actual = observations[0]
        metadata = [f.metadata for f, _, _ in observations]
        if len(metadata) == 2:
            check_order(metadata)
        start = perf_counter()
        rois = []
        with span("analysis.roi_track"):
            for item, _, _ in observations:
                _, roi, correlation, shift = next(tracker.extract(item.pixels))
                if roi is None:
                    raise SiteRejected(f"cross_tracking_lost_during_{phase}")
                rois.append((roi, correlation, shift))
        roi, correlation, shift = rois[0]
        with span("analysis.log_energy"):
            sigma = self.cfg.get("sigma_px", 1.)
            if len(rois) == 2:
                averaged = cv2.addWeighted(gray(roi), .5, gray(rois[1][0]), .5, 0)
                score = log_energy(averaged, sigma)
                correlation = min(correlation, rois[1][1])
            else:
                score = log_energy(roi, sigma)
        self.event("score", phase=phase, target_um=target, z_um=actual, log_energy=score,
                   frame_number=frame.metadata["frame_number"],
                   frame_numbers=[m["frame_number"] for m in metadata], track=correlation,
                   shift_px=list(shift), seconds=perf_counter()-start)
        if phase == "verification" and len(rois) == 2:
            if max(abs(a-b) for a,b in zip(shift, rois[1][2])) > 1:
                raise SiteRejected("image_pair_shift_on_verification")
            pixels = cv2.addWeighted(frame.pixels, .5, observations[1][0].pixels, .5, 0)
            frame = Frame(pixels, dict(frame.metadata, pixel_average_sources=metadata))
        return score, actual, xy, shift, frame

    def sample_height(self, tracker, phase, target):
        """Acquire a pair after a stationary move outside a continuous block."""
        with span("cycle.height", phase=phase, target_um=target):
            if target != self.z_um:
                self.move_z(target)
            return self.sample_group(tracker, phase, target, self.frames(self.captures(phase, "fresh"), phase))

    def continuous_height(self, tracker, phase, target, feedback, xy, previous):
        with span("cycle.height", phase=phase, target_um=target):
            started = perf_counter()
            self.preview.checkpoint()
            if perf_counter()-feedback[1] > Z_FEEDBACK_MAX_AGE_S:
                # Camera scheduling can consume the validity window for a pair.
                # Refresh the Z reference without repeating the motion command.
                with span("motion.feedback_refresh"):
                    feedback = (self.z.position(), perf_counter())
                self.event("feedback_refresh", actual_um=feedback[0])
            self.event("z_command", target_um=target)
            self.motion_started = True
            actual = self.z.move_from_feedback(target, feedback=feedback, expected_z=self.z_um)
            feedback = (actual, perf_counter())
            self.z_um = target
            self.event("z_in_range", actual_um=actual)
            captures = self.captures(phase, "continuous_first_in_range")
            observations = self.frames(captures, phase, verified_pose=(xy, actual))
            metadata = [f.metadata for f, _, _ in observations]
            if previous is not None:
                check_order([previous, metadata[0]])
            sample = self.sample_group(tracker, phase, target, observations)
            self.event("continuous_height", phase=phase, frames=len(observations),
                       seconds=perf_counter()-started)
            return sample, feedback, metadata[-1]

    def sweep_samples(self, tracker, phase, positions):
        feedback = previous = xy = None
        steps = 0
        for target in positions:
            distance = abs(target-self.z_um)
            if self.continuous_sweep and 0 < distance <= SHORT_DWELL_MAX_UM + 1e-9:
                if steps == 0:
                    if feedback is None or perf_counter()-feedback[1] > Z_FEEDBACK_MAX_AGE_S:
                        xy, z = self.position()
                        feedback = (z, perf_counter())
                    self.event("continuous_block_start", phase=phase)
                try:
                    sample, feedback, previous = self.continuous_height(tracker, phase, target, feedback, xy, previous)
                except SiteRejected:
                    self.position()
                    raise
                steps += 1
                if steps == CONTINUOUS_BLOCK_SIZE:
                    xy, z = self.position()
                    feedback = (z, perf_counter())
                    self.event("continuous_block_end", phase=phase, moves=steps)
                    steps = 0
            else:
                if steps:
                    self.position()
                    self.event("continuous_block_end", phase=phase, moves=steps)
                    steps = 0
                feedback = previous = None
                sample = self.sample_height(tracker, phase, target)
            yield target, sample
        if steps:
            self.position()
            self.event("continuous_block_end", phase=phase, moves=steps)

    def sweep(self, tracker, phase, positions):
        targets, measured, scores = [], [], []
        for target, (score, actual, *_) in self.sweep_samples(tracker, phase, positions):
            targets.append(target)
            measured.append(actual)
            scores.append(score)
        fit = estimate_focus(measured, scores, sample_groups=targets)
        self.site[phase] = fit
        if not fit["accepted"]:
            raise SiteRejected(phase+"_"+",".join(fit["flags"]))
        return fit

    def visit(self, site, seed):
        cfg = self.cfg
        nominal = np.array([site["x_um"], site["y_um"]])
        coarse = window(seed, cfg["coarse_half_um"], cfg["coarse_step_um"], cfg["z_bounds_um"])
        self.move_xy(nominal/1000)
        self.move_z(snapped_z(seed,cfg["z_bounds_um"]))
        tracker, cross = self.center(nominal)
        try:
            peak = self.sweep(tracker, "coarse", coarse)["z_um"]
        except SiteRejected:
            fit = site.get("coarse", {})
            if fit.get("flags") != ["peak_at_stack_boundary"]:
                raise
            edge = fit["sampled_z_um"]
            try:
                shifted = window(edge, cfg["coarse_half_um"], cfg["coarse_step_um"], cfg["z_bounds_um"])
            except ValueError as exc:
                raise SiteRejected("coarse_boundary_at_approved_limit") from exc
            if not min(shifted) < edge < max(shifted):
                raise
            peak = self.sweep(tracker, "coarse_shifted", shifted)["z_um"]
        try:
            fine = window(peak, cfg["fine_half_um"], cfg["fine_step_um"], cfg["z_bounds_um"])
        except ValueError as exc:
            raise SiteRejected(str(exc)) from exc
        forward = self.sweep(tracker, "forward", fine)
        reverse = self.sweep(tracker, "reverse", reversed(fine))
        gap = abs(forward["z_um"] - reverse["z_um"])
        site["direction_gap_um"] = gap
        # The reverse sweep ended at fine[0]. Revisit the forward peak from below.
        target = snapped_z(forward["z_um"],cfg["z_bounds_um"])
        score, actual, xy, shift, frame = self.sample_height(tracker, "verification", target)
        ratio = score/max(forward["scores"])
        site["verification_ratio"] = ratio
        if ratio < .8:
            raise SiteRejected("focus_not_repeatable_on_return")
        mid = (np.array(frame.pixels.shape[1::-1])-1)/2
        offset = np.array([cross.x, cross.y])+shift-mid
        path = site["id"]+".tif"
        start = perf_counter()
        write_tiff(self.out/path, frame.pixels, frame.metadata)
        self.event("tiff_write", seconds=perf_counter()-start)
        site.update(status="accepted", stage_xy_um=(1000*xy).tolist(),
                    cross_xy_um=(1000*xy + self.matrix@offset).tolist(),
                    height_um=forward["z_um"], image_z_um=actual, image=path,
                    error_um=float(np.hypot(gap, forward["sigma_um"])),
                    direction_gap_exceeds_step=gap > cfg["fine_step_um"],
                    image_metadata=frame.metadata)

    def fixed_visit(self, site):
        """Measure a predicted height with one pair and no focus search or XY correction."""
        nominal = np.array([site["x_um"], site["y_um"]])
        self.move_xy(nominal/1000)
        self.move_z(site["fixed_z_um"])
        pair = self.frames(("fresh", "repeat"), "verification")
        first, xy, _ = pair[0]
        mid = (np.array(self.cfg["frame_wh"])-1)/2
        crosses = [cross for cross in detect_crosses(first.pixels, self.obj)
                   if np.linalg.norm(1000*xy + self.matrix@([cross.x, cross.y]-mid) - nominal) < self.radius]
        if len(crosses) != 1:
            raise SiteRejected("predicted_frame_does_not_uniquely_identify_cross")
        tracker = CrossTracker(first.pixels, crosses, self.obj.tracking_radius_px, self.obj.tracking_threshold)
        score, actual, xy, shift, frame = self.sample_group(
            tracker, "verification", site["fixed_z_um"], pair)
        cross = crosses[0]
        measured_xy = 1000*xy + self.matrix@(np.array([cross.x, cross.y])+shift-mid)
        path = site["id"]+".tif"
        write_tiff(self.out/path, frame.pixels, frame.metadata)
        site.update(status="measured", image_z_um=actual, score=score, image=path,
                    image_metadata=frame.metadata, cross_xy_um=measured_xy.tolist())
        reference = site.get("reference")
        if reference and np.linalg.norm(measured_xy-reference["cross_xy_um"]) <= self.radius:
            site.update(score_ratio=score/reference["score"],
                        actual_minus_reference_um=actual-reference["height_um"])


def collect(cfg, obj, sites, radius, out, camera, xy, z, verify, slot, pilot=False, preview=None,
            *, reference_camera=None, reviewed_start=None):
    from types import SimpleNamespace

    from flakefinder.imaging.images import read_image
    template = out/"template.png"
    save_png(template, read_image(obj.template))
    obj = replace(obj, template=str(template))
    cfg = dict(cfg, repeats=2)
    run = dict(status="incomplete", started_utc=datetime.now(timezone.utc).isoformat(),
               recipe=cfg, objective_slot=slot, pilot=pilot, capture_radius_um=radius,
               metric="LoG energy", sigma_px=cfg.get("sigma_px", 1.), height_approach="increasing Z",
               command_units_per_um=Z_SCALE, z_readback_tolerance_um=Z_TOL,
               xy_readback_tolerance_mm=XY_TOL_MM,
               template=template.name, plan=sites, sites=[])
    write_json(out/"run.json", run)
    with (out/"events.jsonl").open("x", encoding="utf8") as stream:
        scan = Scan(cfg, obj, radius, out, camera, xy, z, verify, stream)
        scan.preview = preview
        try:
            initial_xy, initial_z = scan.position()
            if reviewed_start is not None:
                x, y, z_start = reviewed_start
                if np.max(abs(initial_xy-[x, y])) > XY_TOL_MM or abs(initial_z-z_start) > Z_TOL:
                    raise RuntimeError("Live pose differs from the reviewed start")
            initial, _, _ = scan.frame()
            for key in ("exposure_us", "gain"):
                expected = cfg.get("expected_"+key)
                if expected is not None and initial.metadata[key] != expected:
                    raise RuntimeError(f"Expected camera {key}={expected}, read {initial.metadata[key]}")
            if reference_camera is not None:
                scan.guard.check(SimpleNamespace(metadata=reference_camera))
            run.update(initial_xy_mm=initial_xy.tolist(), initial_z_um=initial_z,
                       initial_camera=initial.metadata, **scan.configure_sweep(initial.metadata))
            for planned in sites:
                started = perf_counter()
                site = {**planned, "status":"incomplete"}
                nominal = np.array([site["x_um"], site["y_um"]])
                if "fixed_z_um" in site:
                    seed, source = site["fixed_z_um"], "frozen_plane"
                elif "seed_z_um" in planned:
                    seed, source = planned["seed_z_um"], "reviewed_site_seed"
                elif site["id"].endswith("_return"):
                    seed, source = cfg["seed_z_um"], "taught_return"
                else:
                    seed, source = predict(run["sites"], nominal, cfg)
                site.update(seed_z_um=seed, seed_source=source)
                scan.site = site
                run["sites"].append(site)
                write_json(out/"run.json", run)
                print(f'{site["id"]}: XY {nominal} um, search around {seed:g} um', flush=True)
                try:
                    if source == "frozen_plane":
                        scan.fixed_visit(site)
                    else:
                        scan.visit(site, seed)
                        site["prediction_error_um"] = site["height_um"]-seed
                except SiteRejected as exc:
                    site.update(status="skipped", reason=str(exc))
                site["elapsed_s"] = perf_counter()-started
                site["run_elapsed_s"] = perf_counter()-scan.started
                print(f'  {site["status"]}: {site.get("reason", site.get("height_um"))}', flush=True)
                write_json(out/"run.json", run)
            final_xy, final_z = scan.position()
            run.update(status="complete", final_xy_mm=final_xy.tolist(), final_z_um=final_z)
        except (OperatorStop, KeyboardInterrupt) as exc:
            if isinstance(exc, KeyboardInterrupt) and scan.motion_started:
                z.abort()
            run.update(status="stopped")
            if scan.site.get("status") == "incomplete":
                scan.site.update(status="stopped", reason="operator_stop")
        except BaseException as exc:
            run.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            if scan.motion_started:
                try:
                    z.abort()
                except Exception as abort_exc:
                    run["z_abort_error"] = str(abort_exc)
            raise
        finally:
            run["ended_utc"] = datetime.now(timezone.utc).isoformat()
            write_json(out/"run.json", run)
    return run
