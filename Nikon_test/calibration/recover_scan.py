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
from .map_recipe import XY_TOL_MM, Z_SCALE, Z_TOL, check_xy, snapped_z, window
from .viewer_stage import jog_xy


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

    def event(self, kind, **data):
        row = dict(site=self.site.get("id"), elapsed_s=perf_counter()-self.started, kind=kind, **data)
        self.stream.write(json.dumps(row, allow_nan=False)+"\n")
        self.stream.flush()

    def position(self):
        if self.preview:
            self.preview.checkpoint()
        self.verify()
        actual = np.array(self.xy.position_native(), float)
        check_xy(actual, self.cfg)
        z = self.z.position()
        self.z.check(z)
        if max(abs(actual-self.xy_mm)) > XY_TOL_MM or abs(z-self.z_um) > Z_TOL:
            raise RuntimeError(f"Unexpected position: expected {self.xy_mm} mm, {self.z_um} um; read {actual}, {z}")
        return actual, z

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

    def move_z(self, target):
        self.position()
        self.z.check(target)
        self.event("z_command", target_um=target)
        self.motion_started = True
        start = perf_counter()
        actual = self.z.move(target)
        self.z_um = target
        self.event("z_settled", actual_um=actual, seconds=perf_counter()-start)

    def frame(self, fresh=True, phase="centering"):
        if self.preview:
            self.preview.label = f'{self.site.get("id","startup")} {phase} {self.z_um:.2f} um'
        start = perf_counter()
        frame = self.camera.fresh_frame(10) if fresh else self.camera.next_frame(10)
        self.guard.check(frame)
        if list(frame.pixels.shape[1::-1]) != self.cfg["frame_wh"]:
            raise RuntimeError("Frame dimensions differ from calibrated camera mode")
        xy, z = self.position()
        self.event("frame", frame_number=frame.metadata["frame_number"], fresh=fresh,
                   seconds=perf_counter()-start, xy_mm=xy.tolist(), z_um=z)
        return frame, xy, z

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

    def sample(self, tracker, phase, target, fresh):
        frame, xy, actual = self.frame(fresh, phase)
        start = perf_counter()
        cross, roi, correlation, shift = next(tracker.extract(frame.pixels))
        if roi is None:
            raise SiteRejected(f"cross_tracking_lost_during_{phase}")
        score = log_energy(roi, 1.)
        self.event("score", phase=phase, target_um=target, z_um=actual, log_energy=score,
                   frame_number=frame.metadata["frame_number"], track=correlation,
                   shift_px=list(shift), seconds=perf_counter()-start)
        return score, actual, xy, shift, frame

    def sweep(self, tracker, phase, positions):
        targets, measured, scores = [], [], []
        for target in positions:
            self.move_z(target)
            for repeat in range(self.cfg["repeats"]):
                score, actual, *_ = self.sample(tracker, phase, target, repeat == 0)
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
        self.move_z(target)
        score, actual, xy, shift, frame = self.sample(tracker, "verification", target, True)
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


def collect(cfg, obj, sites, radius, out, camera, xy, z, verify, slot, pilot=False, preview=None):
    from .images import read_image
    template = out/"template.png"
    save_png(template, read_image(obj.template))
    obj = replace(obj, template=str(template))
    run = dict(status="incomplete", started_utc=datetime.now(timezone.utc).isoformat(),
               recipe=cfg, objective_slot=slot, pilot=pilot, capture_radius_um=radius,
               metric="LoG energy", sigma_px=1., height_approach="increasing Z",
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
            run.update(initial_xy_mm=initial_xy.tolist(), initial_z_um=initial_z,
                       initial_camera=initial.metadata)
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
