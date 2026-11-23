"""Stationary component tests and a supervised single-cross comparison."""

from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import socket
from time import perf_counter_ns, sleep

import numpy as np

from Nikon_test.calibration.camera import ConstantSettings, NikonCamera
from Nikon_test.calibration.crosses import CrossTracker, detect_crosses
from Nikon_test.calibration.focus import estimate_focus
from Nikon_test.calibration.focus_experiment import RelativeZ, log_energy, save_png
from Nikon_test.calibration.focus_plot import draw, snapshot
from Nikon_test.calibration.images import write_json
from Nikon_test.calibration.latency_trace import active_trace, span
from Nikon_test.calibration.map_recipe import XY_TOL_MM, Z_SCALE, Z_TOL, check_xy, example, objective_for
from Nikon_test.calibration.recover_scan import Scan
from Nikon_test.calibration.z_diagnostics import generated_module, read_property
from Nikon_test.recover_map import devices
from .replay import cadence, read_json
from .statistics import distribution


LAB_HOST = "BOLOTIN18"
MATCH_SETTINGS = dict(width=2880, height=2048, color=1, exposure_us=60000, exposure_mode=2,
                      gain=200, trigger_mode=0, shutter_delay_us=22933)


def require_host(args):
    if socket.gethostname().casefold() != LAB_HOST.casefold():
        raise PermissionError(f"Hardware benchmark requires {LAB_HOST}; current host is {socket.gethostname()}")
    if not args.confirm_exclusive_control:
        raise PermissionError("Confirm controller and SDK ownership on the lab PC")
    if args.mode == "motion" and args.approve_motion != motion_plan(args.recipe, args.sequence)["approval_code"]:
        raise PermissionError("Review the printed motion envelope with the operator and pass its approval code")


def com_queries(repeats):
    import pythoncom
    from win32com.client import dynamic

    samples = defaultdict(list)
    connected_values = []
    with span("com.initialize"):
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    owner = device = drive = late = funcs = read = None
    try:
        with span("com.load_generated_wrapper"):
            module = generated_module()
        with span("com.open_owner"):
            owner = module.NikonLv()
        with span("com.get_device"):
            device = owner.Device
        if (read_property(device, "IsSimulation") != 0 or read_property(device, "IsAvailable") != 1
                or read_property(owner, "IsLocked") != 0):
            raise RuntimeError("An available, unlocked physical Nikon is required")
        with span("com.get_drive"):
            drive = owner.ZDrive
        if read_property(drive, "IsMounted") != 1:
            raise RuntimeError("Nikon drive is not mounted")
        initial = float(read_property(drive, "Position"))
        unit = str(read_property(drive, "Unit"))
        if not math.isfinite(initial) or unit.strip().casefold() not in ("um", "µm", "μm"):
            raise RuntimeError("Unexpected starting Z or unit")

        # A mounted drive with valid position readback can work even when
        # Device.Connected does not report 1. Sample that flag for diagnostics.
        # Both wrappers reference the same drive in this STA.
        with span("com.wrap_late"):
            late = dynamic.DumbDispatch(drive._oleobj_, "ZDrive")
        funcs = {
            "position_cached": lambda: read_property(drive, "Position"),
            "position_late": lambda: read_property(late, "Position"),
            "position_refetch_drive": lambda: read_property(owner.ZDrive, "Position"),
            "position_raw_typed_dispatch": lambda: drive._oleobj_.InvokeTypes(202, 0, 2, (12, 0), ()),
            "position_pump": lambda: read_property(drive, "Position"),
            "name_lookup": lambda: drive._oleobj_.GetIDsOfNames("Position"),
            "is_mounted": lambda: read_property(drive, "IsMounted"),
            "connected": lambda: read_property(device, "Connected"),
        }
        optional = {
            "typed_position_probe": lambda: read_property(drive, "_Position"),
            "device_last_response": lambda: read_property(device, "LastResponse"),
            "sdk_version": lambda: str(read_property(owner, "VersionOfSDK")),
        }
        probes, unavailable = {}, {}
        for name, read in optional.items():
            try:
                value = read()
                if name == "typed_position_probe":
                    numeric = float(value)
                    if not math.isfinite(numeric):
                        raise ValueError("Typed position is nonfinite")
                    probes[name] = {"value": numeric, "raw_delta_vs_position": numeric-initial}
                    funcs[name] = read
                else:
                    probes[name] = value if name == "sdk_version" else {"length": len(str(value))}
            except (pythoncom.com_error, AttributeError, TypeError, ValueError) as exc:
                unavailable[name] = str(exc)
        for index in range(repeats):
            order = tuple(funcs) if index % 2 == 0 else tuple(reversed(funcs))
            for name in order:
                if name in unavailable:
                    continue
                read = funcs[name]
                try:
                    if name == "position_pump":
                        with span("com.message_pump"):
                            if pythoncom.PumpWaitingMessages():
                                raise RuntimeError("STA received WM_QUIT")
                    with span("com.benchmark", variant=name, iteration=index) as timing:
                        start = perf_counter_ns()
                        value = read()
                        elapsed_ms = (perf_counter_ns()-start)/1e6
                        if name.startswith("position") or name == "typed_position_probe":
                            value = float(value)
                        samples[name].append(elapsed_ms)
                        if isinstance(value, (int, float)) and math.isfinite(value):
                            timing["value"] = value
                except (pythoncom.com_error, AttributeError, TypeError) as exc:
                    if name in ("position_late", "position_raw_typed_dispatch", "name_lookup",
                                "typed_position_probe", "connected"):
                        unavailable[name] = str(exc)
                        continue
                    raise
                if name.startswith("position") and (
                    not math.isfinite(float(value)) or abs(float(value)-initial) > Z_TOL
                ):
                    raise RuntimeError(f"{name} disagrees with stationary Z {initial}: {value!r}")
                if name == "connected":
                    connected_values.append(value)
                if name == "is_mounted" and value != 1:
                    raise RuntimeError(f"Nikon state changed: {name}={value}")
        final = float(read_property(drive, "Position"))
        if not math.isfinite(final) or abs(final - initial) > Z_TOL:
            raise RuntimeError("Z changed during stationary benchmark")
        return dict(initial_z_um=initial, final_z_um=final, units=unit, unavailable=unavailable,
                    connected_values=connected_values, optional_probes=probes,
                    times_ms={k: distribution(v) for k, v in samples.items()})
    finally:
        value = read = funcs = optional = late = drive = device = owner = None
        pythoncom.CoUninitialize()


def camera_stream(args):
    guard = ConstantSettings()
    blocks = []
    initial = None
    trace = active_trace.get()
    with span("camera.stationary_session"), NikonCamera(args.dll) as camera:
        prior = None
        for newest, backlog in ((False, False), (True, False), (True, False), (False, False),
                                (False, True), (True, True), (True, True), (False, True)):
            camera.newest_required = newest
            rows = []
            for index in range(args.frames if not backlog else min(args.frames, 40)):
                if backlog and index in (8, 16):
                    with span("camera.benchmark_consumer_pause"):
                        sleep(.22)
                frame = camera.next_frame()
                delivered_ns = perf_counter_ns()
                guard.check(frame)
                m = frame.metadata
                initial = initial or m
                if prior is not None:
                    check_order([prior, m])
                prior = m
                rows.append(dict(number=m["frame_number"], received_s=m["received_monotonic_s"],
                                 host_return_ns=delivered_ns, sdk_end_time64=m["sdk_end_time64"],
                                 remaining=m["remaining_frames"]))
            all_callbacks = sorted((e for e in trace.events if e["name"] == "camera.callback"
                                    and e["event_type"] == 0), key=lambda e: e["start_ns"])
            callback_by_frame = defaultdict(list)
            for entry in all_callbacks:
                callback_by_frame[entry["frame_number"] % 65536].append(entry)
            for row in rows:
                past = [e for e in callback_by_frame[row["number"]] if e["start_ns"] <= row["host_return_ns"]]
                if past:
                    row["callback_to_return_ms"] = (row["host_return_ns"]-past[-1]["start_ns"])/1e6
            callbacks = [e for e in all_callbacks
                         if rows[0]["host_return_ns"] <= e["start_ns"] <= rows[-1]["host_return_ns"]]
            blocks.append(dict(newest_required=newest, deliberate_backlog=backlog, delivered=cadence([rows]),
                               callback_interval_ms=distribution([(b["start_ns"]-a["start_ns"])/1e6
                                                                   for a,b in zip(callbacks,callbacks[1:])]),
                               callback_to_return_ms=distribution([r["callback_to_return_ms"] for r in rows
                                                                   if "callback_to_return_ms" in r]),
                               frames=rows))
            if blocks[-1]["delivered"]["duplicate_or_reordered"]:
                raise RuntimeError("Delivered camera frame order changed")
    return dict(initial_camera=initial, allocated_buffers=3, blocks=blocks)


def capture_recipe():
    """Read a stationary 50x cross and propose a bounded route for review."""
    cfg = example(50)
    with devices(cfg, None, False, live=False) as (camera, xy, z, verify, _):
        start_xy, start_z = xy.position_native(), z.position()
        frame = camera.fresh_frame()
        ConstantSettings().check(frame)
        camera_settings = {k: frame.metadata[k] for k in MATCH_SETTINGS}
        if any(camera_settings[k] != MATCH_SETTINGS[k] for k in ("width", "height", "color")):
            raise RuntimeError("Use the full-resolution DS-Fi3 RGB24 mode")
        center = (np.array(frame.pixels.shape[1::-1])-1)/2
        crosses = detect_crosses(frame.pixels, objective_for(cfg, Path(__file__).parent))
        if not any(np.linalg.norm([cross.x-center[0], cross.y-center[1]]) <= 150 for cross in crosses):
            raise RuntimeError("Center and visually focus an isolated 50x cross before preparing")
        verify()
        if (max(abs(np.subtract(xy.position_native(), start_xy))) > XY_TOL_MM
                or abs(z.position()-start_z) > Z_TOL):
            raise RuntimeError("Stage moved while reading the starting pose")
    tick = round(start_z*Z_SCALE)
    if not math.isclose(start_z, tick/Z_SCALE, rel_tol=0, abs_tol=1e-8):
        raise RuntimeError(f"Live Z {start_z} is not on a 0.05 um drive tick")
    return dict(start_xy_mm=start_xy, start_z_um=start_z,
                xy_bounds_mm=[[x-.01, x+.01] for x in start_xy],
                z_bounds_um=[(tick-12)/Z_SCALE, (tick+12)/Z_SCALE],
                stage_rotation_deg=None, camera_settings=camera_settings)


def motion_plan(path, sequence):
    source = read_json(path)
    cfg = example(50)
    cfg["repeats"] = 2
    start = float(source["start_z_um"])
    xy = [float(v) for v in source["start_xy_mm"]]
    bounds = [float(v) for v in source["z_bounds_um"]]
    center = round(start * Z_SCALE)
    if (len(bounds) != 2 or not all(math.isfinite(v) for v in [start, *bounds])
            or not math.isclose(start, center/Z_SCALE, rel_tol=0, abs_tol=1e-8)
            or not start-.65 <= bounds[0] < start < bounds[1] <= start+.65):
        raise ValueError("Use the fresh quantized focused Z and cleared bounds within ±0.65 µm")
    cfg.update(xy_bounds_mm=source["xy_bounds_mm"], z_bounds_um=bounds,
               stage_rotation_deg=source.get("stage_rotation_deg"))
    check_xy(xy, cfg)
    # The single fixed centered ROI tracker does not use a pixel-to-stage calibration.
    cfg["pixel_to_stage_um"] = [[1, 0], [0, 1]]

    step_profiles = {
        "commission": ["conservative"],
        "motion": ["settled_first"]*4,
        "first-in-range": ["settled_first", "fast", "fast", "settled_first"],
    }
    if sequence in step_profiles:
        modes = step_profiles[sequence]
        blocks = []
        for i, profile in enumerate(modes):
            sign = -1 if i % 2 else 1
            targets = [(center+offset*sign)/Z_SCALE for offset in (2, 0, -4, 0, 6, 0)]
            blocks.append(dict(name=f"{profile}_{i+1}", profile=profile, direction="step_checks",
                               approach_um=[], measure_um=targets))
        return_route = []
    else:
        blocks = []
        start_at_center = [center-4, center-8, center-12]
        profiles = {
            "frame-selection": ("conservative", "settled_first", "settled_first", "conservative"),
            "paired": ("settled_first", "fast", "fast", "settled_first"),
            "pipeline": ("fast", "fast"),
        }[sequence]
        for i, profile in enumerate(profiles, 1):
            for direction, offsets in (("up", list(range(-12, 13, 4))), ("down", list(range(12, -13, -4)))):
                blocks.append(dict(name=f"{profile}_{i}_{direction}", profile=profile, direction=direction,
                                   approach_um=[v/Z_SCALE for v in start_at_center],
                                   measure_um=[(center+v)/Z_SCALE for v in offsets]))
                start_at_center = []
        return_route = [(center+offset)/Z_SCALE for offset in (-8, -4, 0)]

    previous = center
    route = [v for b in blocks for v in (*b["approach_um"], *b["measure_um"])] + return_route
    for target in route:
        raw = round(target*Z_SCALE)
        if not bounds[0] <= target <= bounds[1] or abs(raw-previous) > 6:
            raise ValueError(f"Point {target} µm is outside the approved range or step exceeds 0.30 µm")
        previous = raw
    if previous != center:
        raise ValueError("Successful route must end at the taught Z")
    camera_settings = source.get("camera_settings", MATCH_SETTINGS)
    if set(camera_settings) != set(MATCH_SETTINGS):
        raise ValueError("Prepare a recipe with complete camera settings")
    if sequence in ("paired", "pipeline") and camera_settings != MATCH_SETTINGS:
        raise ValueError(f"The fast profiles require the validated settings: {MATCH_SETTINGS}")
    result = dict(sequence=sequence, config=cfg, start_xy_mm=xy, start_z_um=start,
                  max_step_um=.3, measured_settings=camera_settings,
                  blocks=blocks, success_return_um=return_route)
    result["approval_code"] = sha256(json.dumps(result, sort_keys=True, allow_nan=False).encode()).hexdigest()[:16]
    return result


class BoundedBenchmarkZ(RelativeZ):
    """Add an in-transit check to the existing relative command and polling."""

    def __init__(self, original, initial):
        super().__init__(original.drive, original.args)
        self.last = initial
        self.transit = None

    def position(self):
        value = super().position()
        self.check(value)
        if self.transit and not self.transit[0]-Z_TOL <= value <= self.transit[1]+Z_TOL:
            raise RuntimeError(f"Unexpected Nikon readback during approved move: {value} µm")
        return value

    def move(self, target, *, expected_z=None, dwell_s=None):
        self.transit = sorted((self.last, target))
        try:
            actual = super().move(target, expected_z=self.last if expected_z is None else expected_z, dwell_s=dwell_s)
            self.last = target
            return actual
        finally:
            self.transit = None


def tracked_score(tracker, frame):
    with span("analysis.roi_track"):
        _, roi, _, _ = next(tracker.extract(frame.pixels))
        if roi is None:
            raise RuntimeError("Reference frame lost the cross")
    with span("analysis.log_energy"):
        return log_energy(roi, 1.), roi


def check_order(metadata):
    ids = [(m["frame_number"], m["sdk_end_time64"]) for m in metadata]
    if any(not 0 < (b[0]-a[0]) % 65536 < 32768 or b[1] <= a[1] for a,b in zip(ids,ids[1:])):
        raise RuntimeError("Repeated or reversed camera frames")


def run_motion(args, out):
    plan = motion_plan(args.recipe, args.sequence)
    if plan["approval_code"] != args.approve_motion:
        raise PermissionError("The plan changed after approval")
    cfg = plan["config"]
    write_json(out/"approved_plan.json", plan)
    obj = objective_for(cfg, Path(__file__).parent)
    result = dict(approval_code=plan["approval_code"], blocks=[], status="incomplete",
                  optics="One operator-centered cross, 50×, grayscale LoG σ=1, two frames")
    result_path = out/"measurements.json"
    with span("lab.session"), devices(cfg, None, True) as (camera, xy, drive, verify, slot), (
        out/"scan_events.jsonl"
    ).open("x", encoding="utf-8") as stream:
        z = BoundedBenchmarkZ(drive, plan["start_z_um"])
        scan = Scan(cfg, obj, 0., out, camera, xy, z, verify, stream)
        scan.preview = camera
        scan.site = {"id": "latency_cross"}
        state = active_trace.get()
        try:
            start_xy, start_z = scan.position()
            if (abs(start_z-plan["start_z_um"]) > Z_TOL
                    or np.max(np.abs(start_xy-plan["start_xy_mm"])) > XY_TOL_MM):
                raise RuntimeError("Return to the exact operator-reviewed fixed-cross start before motion")
            before, _, _ = scan.frame()
            mismatch = {k: before.metadata.get(k) for k, v in plan["measured_settings"].items() if before.metadata.get(k) != v}
            if mismatch:
                raise RuntimeError(f"Camera does not match the reviewed 50× mode: {mismatch}")
            if cfg["stage_rotation_deg"] is not None and abs(xy.rotation_deg()-cfg["stage_rotation_deg"]) > .02:
                raise RuntimeError("Stage rotation changed")
            mid = (np.array(before.pixels.shape[1::-1])-1)/2
            crosses = sorted(detect_crosses(before.pixels, obj), key=lambda c: np.linalg.norm([c.x,c.y]-mid))
            if not crosses or np.linalg.norm([crosses[0].x,crosses[0].y]-mid) > 150:
                raise RuntimeError("Center and visually focus the intended cross before the test")
            tracker = CrossTracker(before.pixels, crosses[:1], obj.tracking_radius_px, obj.tracking_threshold)
            initial_score, _ = tracked_score(tracker, before)
            camera.focus_plot = snapshot(dict(name="initial stationary image", direction="step_checks",
                                              samples=[dict(measured_um=[start_z], scores=[initial_score])]),
                                         cfg["z_bounds_um"])
            result.update(initial_xy_mm=start_xy.tolist(), initial_z_um=start_z, initial_camera=before.metadata,
                          initial_focus_score=initial_score, objective_slot=slot)
            save_png(out/"initial_reference.png", before.pixels)
            write_json(result_path, result)
            pipeline = args.sequence == "pipeline"
            prior_frame = before.metadata
            for block in plan["blocks"]:
                name = block["name"]
                observed = {"name": name, "profile": block["profile"], "direction": block["direction"], "samples": []}
                result["blocks"].append(observed)
                camera.focus_plot = snapshot(observed, cfg["z_bounds_um"])
                scan.short_dwell = block["profile"] == "fast"
                scan.sweep_capture = "fresh" if block["profile"] == "conservative" else "first_after_settle"
                for target in block["approach_um"]:
                    scan.move_z(target)
                with span("lab.sweep", phase=name):
                    for target in block["measure_um"]:
                        samples = list(scan.sample_height(tracker, name, target))
                        actual = [row[1] for row in samples]
                        scores = [row[0] for row in samples]
                        early_meta = [row[-1].metadata for row in samples]
                        check_order([prior_frame, *early_meta])
                        prior_frame = early_meta[-1]
                        row = dict(target_um=target, measured_um=actual, scores=scores, frames=early_meta)
                        observed["samples"].append(row)
                        camera.focus_plot = snapshot(observed, cfg["z_bounds_um"])
                        if pipeline:
                            continue
                        with span("verification.late_pair"):
                            late = scan.frames(("fresh", "repeat"), name+"_late")
                            scored_late = [tracked_score(tracker, frame) for frame, _, _ in late]
                        reference = float(np.mean([v for v, _ in scored_late]))
                        if reference <= 0:
                            raise RuntimeError("Cross has no usable reference sharpness")
                        late_meta = [frame.metadata for frame, *_ in late]
                        check_order([prior_frame, *late_meta])
                        prior_frame = late_meta[-1]
                        row.update(reference_um=[measured for _, _, measured in late],
                                   reference_scores=[v for v,_ in scored_late], reference_frames=late_meta,
                                   pair_error_pct=100*abs(np.mean(scores)/reference-1),
                                   first_error_pct=100*abs(scores[0]/reference-1))
                        camera.focus_plot = snapshot(observed, cfg["z_bounds_um"])
                        file_index = len(observed["samples"])
                        # Persist ROI evidence outside the measured production cycle.
                        for index, sample in enumerate(samples, 1):
                            _, roi = tracked_score(tracker, sample[-1])
                            save_png(out/f"{name}_{file_index:02d}_early{index}.png", roi)
                        for index, (_, roi) in enumerate(scored_late, 1):
                            save_png(out/f"{name}_{file_index:02d}_late{index}.png", roi)
                        write_json(result_path, result)
                        if row["pair_error_pct"] > 5 or row["first_error_pct"] > 10:
                            raise RuntimeError("Gross same-height sharpness mismatch; inspect the captured pairs")
                if block["direction"] != "step_checks":
                    for label, positions, values in (("early", "measured_um", "scores"),
                                                     ("late", "reference_um", "reference_scores")):
                        if label == "early" or not pipeline:
                            with span("analysis.fit", phase=name, type=label):
                                observed[label] = estimate_focus(
                                    [value for row in observed["samples"] for value in row[positions]],
                                    [value for row in observed["samples"] for value in row[values]],
                                    sample_groups=[row["target_um"] for row in observed["samples"] for _ in range(2)])
                camera.focus_plot = snapshot(observed, cfg["z_bounds_um"])
            for target in plan["success_return_um"]:
                scan.move_z(target)
            final_xy, final_z = scan.position()
            state.mark("lab.final_verified", z_um=final_z)
            result.update(status="complete", final_xy_mm=final_xy.tolist(), final_z_um=final_z)
            by_phase = {b["name"]: b for b in result["blocks"]}
            for name, block in by_phase.items():
                if "late" in block and all(block[k]["accepted"] for k in ("early", "late")):
                    block["peak_shift_um"] = block["early"]["z_um"]-block["late"]["z_um"]
                if name.endswith("_up"):
                    reverse = by_phase[name.removesuffix("_up")+"_down"]
                    if block["early"]["accepted"] and reverse["early"]["accepted"]:
                        block["direction_gap_um"] = abs(block["early"]["z_um"]-reverse["early"]["z_um"])
            has_curves = any("early" in b for b in result["blocks"])
            if pipeline:
                frame, _, _ = scan.frame()
                check_order([prior_frame, frame.metadata])
                end_score, _ = tracked_score(tracker, frame)
                save_png(out/"final_reference.png", frame.pixels)
                result["center_return_loG_ratio"] = end_score / initial_score
                accepted = [b["early"]["z_um"] for b in result["blocks"] if b["early"]["accepted"]]
                result["peak_span_um"] = float(np.ptp(accepted)) if len(accepted) == len(result["blocks"]) else None
                quality = result["peak_span_um"] is not None and result["peak_span_um"] <= .10
                quality = quality and abs(result["center_return_loG_ratio"]-1) <= .02
            else:
                quality = all(r["pair_error_pct"] <= 2 for b in result["blocks"] for r in b["samples"])
                if has_curves:
                    quality = quality and all(abs(b.get("peak_shift_um", math.inf)) <= .05 for b in result["blocks"])
                    quality = quality and all(b.get("direction_gap_um", math.inf) <= .10
                                              for b in result["blocks"] if b["direction"] == "up")
            result["image_quality_pass"] = bool(quality)
        except BaseException as exc:
            result.update(status="stopped", error=f"{type(exc).__name__}: {exc}",
                          last_verified_target_um=z.last)
            if scan.motion_started:
                try:
                    with span("motion.abort"):
                        z.abort()
                except Exception as abort_exc:
                    result["abort_error"] = str(abort_exc)
            raise
        finally:
            write_json(result_path, result)
    for block in result["blocks"]:
        if block["samples"]:
            path = out/f"focus_{block['name']}.png"
            save_png(path, draw(snapshot(block, cfg["z_bounds_um"]))[..., ::-1])
    return result
