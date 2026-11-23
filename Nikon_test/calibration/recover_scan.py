"""One mounted objective, one persistent stream, sequential bounded XY and Z movements."""
import json
from dataclasses import replace
from datetime import datetime, timezone
from time import perf_counter

import numpy as np

from .map_preview import OperatorStop
from .camera import ConstantSettings
from .crosses import CrossTracker, detect_crosses
from .focus import estimate_focus
from .focus_experiment import log_energy, save_png
from .geometry import fit_plane
from .images import write_json
from .latency_trace import span
from .map_recipe import XY_TOL_MM, Z_SCALE, Z_TOL, check_xy, snapped_z, window
from .viewer_stage import jog_xy


SHORT_DWELL_MAX_UM = 0.3
CONTINUOUS_BLOCK_SIZE = 6
CONTINUOUS_CAMERA = dict(width=2880, height=2048, color=1, exposure_us=40000,
                         exposure_mode=2, gain=100, trigger_mode=0, shutter_delay_us=22933)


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
        self.sweep_capture = "fresh"
        self.short_dwell = False
        self.continuous_sweep = False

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

    def move_xy(self, target):
        check_xy(target, self.cfg)
        for axis in (0, 1):
            current, _ = self.position()
            delta = target[axis]-current[axis]
            if abs(delta) <= XY_TOL_MM:
                continue
            self.event("xy_command", axis=axis, from_mm=current.tolist(), delta_mm=delta)
            self.motion_started = True
            start = perf_counter()
            _, requested, actual = jog_xy(self.xy, axis, delta, np.ravel(self.cfg["xy_bounds_mm"]),
                                          self.cfg.get("xy_settle_s", .2))
            self.xy_mm = np.array(requested)
            self.event("xy_settled", actual_mm=actual, seconds=perf_counter()-start)
            self.position()

    def move_z(self, target, *, short_dwell=False):
        # The existing Nikon move already reads Z before issuing a command.
        with span("cycle.pre_move_verification"):
            if short_dwell:
                self.checked_xy()
            else:
                self.position()
        self.z.check(target)
        self.event("z_command", target_um=target)
        self.motion_started = True
        start = perf_counter()
        with span("cycle.z_move", short_dwell=short_dwell, target_um=target):
            if short_dwell:
                actual = self.z.move(target, expected_z=self.z_um, dwell_s=0.)
            else:
                actual = self.z.move(target)
        self.z_um = target
        kind = "z_in_range" if short_dwell else "z_settled"
        self.event(kind, actual_um=actual, seconds=perf_counter()-start)

    def frames(self, captures, phase, *, verified_pose=None):
        if self.preview:
            self.preview.label = f'{self.site.get("id","startup")} {phase} {self.z_um:.2f} um'
        observed = []
        batch_started = perf_counter()
        for capture in captures:
            start = perf_counter()
            with span("cycle.frame_selection", capture=capture):
                frame = self.camera.fresh_frame(10) if capture == "fresh" else self.camera.next_frame(10)
            with span("cycle.frame_validation", frame_number=frame.metadata["frame_number"]):
                self.guard.check(frame)
                if list(frame.pixels.shape[1::-1]) != self.cfg["frame_wh"]:
                    raise RuntimeError("Frame dimensions differ from calibrated camera mode")
            observed.append((capture, frame, perf_counter()-start))
        with span("cycle.post_frame_verification") as timing:
            xy, z = self.position() if verified_pose is None else verified_pose
            timing["z_um"] = z
        batch_seconds = perf_counter()-batch_started
        if len(observed) > 1:
            self.event("frame_pair_readback", phase=phase, seconds=batch_seconds, xy_mm=xy.tolist(), z_um=z)
        for capture, frame, frame_seconds in observed:
            self.event("frame", frame_number=frame.metadata["frame_number"], phase=phase,
                       fresh=capture != "repeat", capture=capture, shared_readback=len(observed)>1,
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
        frame, xy, actual = observation
        start = perf_counter()
        with span("analysis.roi_track"):
            cross, roi, correlation, shift = next(tracker.extract(frame.pixels))
        if roi is None:
            raise SiteRejected(f"cross_tracking_lost_during_{phase}")
        with span("analysis.log_energy"):
            score = log_energy(roi, self.cfg.get("sigma_px", 1.))
        self.event("score", phase=phase, target_um=target, z_um=actual, log_energy=score,
                   frame_number=frame.metadata["frame_number"], track=correlation,
                   shift_px=list(shift), seconds=perf_counter()-start)
        return score, actual, xy, shift, frame

    def sample_height(self, tracker, phase, target):
        """Measure one height using the same path as a mapping sweep."""
        with span("cycle.height", phase=phase, target_um=target):
            distance = abs(target-self.z_um)
            short_dwell = self.short_dwell and distance <= SHORT_DWELL_MAX_UM + 1e-9
            self.move_z(target, short_dwell=short_dwell)
            if short_dwell:
                captures = ("first_after_in_range",) + ("repeat",) * (self.cfg["repeats"]-1)
                observations = self.frames(captures, phase)
            else:
                # The early-frame comparison after full settling included moves up to 2 um.
                first_capture = self.sweep_capture if distance <= 2.0 else "fresh"
                captures = [first_capture] + ["repeat"] * (self.cfg["repeats"]-1)
                observations = (self.frame(capture, phase) for capture in captures)
            for item in observations:
                yield self.sample(tracker, phase, target, item)

    def continuous_height(self, tracker, phase, target, feedback, xy, previous):
        with span("cycle.height", phase=phase, target_um=target):
            self.preview.checkpoint()
            self.event("z_command", target_um=target)
            self.motion_started = True
            actual = self.z.move_from_feedback(target, feedback=feedback, expected_z=self.z_um)
            feedback = (actual, perf_counter())
            self.z_um = target
            self.event("z_in_range", actual_um=actual)
            observation, = self.frames(("continuous_first_in_range",), phase, verified_pose=(xy, actual))
            metadata = observation[0].metadata
            identity = (metadata["frame_number"], metadata["sdk_end_time64"])
            if previous is not None and (not 0 < (identity[0]-previous[0]) % 65536 < 32768
                                         or identity[1] <= previous[1]):
                raise RuntimeError("Repeated or reversed camera frame in continuous sweep")
            return self.sample(tracker, phase, target, observation), feedback, identity

    def sweep(self, tracker, phase, positions):
        targets, measured, scores = [], [], []
        feedback = previous = xy = None
        steps = 0
        for target in positions:
            distance = abs(target-self.z_um)
            if self.continuous_sweep and 0 < distance <= SHORT_DWELL_MAX_UM + 1e-9:
                if feedback is None:
                    xy, z = self.position()
                    feedback = (z, perf_counter())
                    steps = 0
                    self.event("continuous_block_start", phase=phase)
                try:
                    sample, feedback, previous = self.continuous_height(tracker, phase, target, feedback, xy, previous)
                except SiteRejected:
                    self.position()
                    raise
                observations = (sample,)
                steps += 1
                if steps == CONTINUOUS_BLOCK_SIZE:
                    self.position()
                    self.event("continuous_block_end", phase=phase, moves=steps)
                    feedback = None
            else:
                if feedback is not None:
                    self.position()
                    self.event("continuous_block_end", phase=phase, moves=steps)
                    feedback = None
                previous = None
                observations = self.sample_height(tracker, phase, target)
            for score, actual, *_ in observations:
                targets.append(target)
                measured.append(actual)
                scores.append(score)
        if feedback is not None:
            self.position()
            self.event("continuous_block_end", phase=phase, moves=steps)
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
        self.move_z(target)
        observation = self.frame(phase="verification")
        score, actual, xy, shift, frame = self.sample(tracker, "verification", target, observation)
        ratio = score/max(forward["scores"])
        site["verification_ratio"] = ratio
        if ratio < .8:
            raise SiteRejected("focus_not_repeatable_on_return")
        mid = (np.array(frame.pixels.shape[1::-1])-1)/2
        offset = np.array([cross.x, cross.y])+shift-mid
        path = site["id"]+".png"
        start = perf_counter()
        save_png(self.out/path, frame.pixels)
        self.event("png_write", seconds=perf_counter()-start)
        site.update(status="accepted", stage_xy_um=(1000*xy).tolist(),
                    cross_xy_um=(1000*xy + self.matrix@offset).tolist(),
                    height_um=forward["z_um"], image_z_um=actual, image=path,
                    error_um=float(np.hypot(gap, forward["sigma_um"])),
                    direction_gap_exceeds_step=gap > cfg["fine_step_um"],
                    image_metadata=frame.metadata)


def collect(cfg, obj, sites, radius, out, camera, xy, z, verify, slot, pilot=False, preview=None,
            *, conservative_frames=False, explicit_z_settle=False):
    from .images import read_image
    template = out/"template.png"
    save_png(template, read_image(obj.template))
    obj = replace(obj, template=str(template))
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
            initial, _, _ = scan.frame()
            # Early delivery was checked with the continuous 50x, 60 ms DS-Fi3 stream.
            if (preview is camera and not conservative_frames and cfg["objective"] == 50
                    and cfg["frame_wh"] == [2880, 2048] and cfg["settle_s"] >= .1
                    and initial.metadata.get("exposure_us") == 60000
                    and initial.metadata.get("shutter_delay_us") == 22933):
                scan.sweep_capture = "first_after_settle"
                scan.short_dwell = (not explicit_z_settle and cfg["settle_s"] == .1 and cfg["repeats"] in (1, 2))
            if (preview is camera and not conservative_frames and not explicit_z_settle
                    and cfg["objective"] == 50 and cfg["settle_s"] == .1
                    and all(initial.metadata.get(key) == value for key, value in CONTINUOUS_CAMERA.items())):
                scan.continuous_sweep = cfg["repeats"] == 1
                scan.short_dwell = cfg["repeats"] in (1, 2)
            run.update(initial_xy_mm=initial_xy.tolist(), initial_z_um=initial_z,
                       continuous_sweep_block_size=CONTINUOUS_BLOCK_SIZE if scan.continuous_sweep else None,
                       initial_camera=initial.metadata, sweep_frame_selection=scan.sweep_capture,
                       first_in_range_max_move_um=SHORT_DWELL_MAX_UM if scan.short_dwell else None)
            for planned in sites:
                started = perf_counter()
                site = {**planned, "status":"incomplete"}
                nominal = np.array([site["x_um"], site["y_um"]])
                if site["id"].endswith("_return"):
                    seed, source = cfg["seed_z_um"], "taught_return"
                else:
                    seed, source = predict(run["sites"], nominal, cfg)
                site.update(seed_z_um=seed, seed_source=source)
                scan.site = site
                run["sites"].append(site)
                write_json(out/"run.json", run)
                print(f'{site["id"]}: XY {nominal} um, search around {seed:g} um', flush=True)
                try:
                    scan.visit(site, seed)
                    site["prediction_error_um"] = site["height_um"]-seed
                except SiteRejected as exc:
                    site.update(status="skipped", reason=str(exc))
                site["elapsed_s"] = perf_counter()-started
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
