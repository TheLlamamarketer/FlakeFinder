"""Stationary component tests and a supervised single-cross comparison."""

from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import socket
from time import perf_counter_ns

import numpy as np

from flakefinder.hardware.camera import ConstantSettings, NikonCamera
from flakefinder.calibration.crosses import CrossTracker, detect_crosses
from flakefinder.imaging.images import write_json
from flakefinder.trace import active_trace, span
from flakefinder.calibration.map_recipe import XY_TOL_MM, Z_SCALE, Z_TOL, check_xy, example, objective_for
from flakefinder.workflows.recover_scan import Scan, check_order, continuous_camera
from flakefinder.hardware.nikon_dispatch import FocusDispatch
from flakefinder.hardware.z_diagnostics import open_owner, read_property
from flakefinder.workflows.recover_map import devices
from flakefinder.diagnostics.performance.replay import cadence, read_json
from flakefinder.diagnostics.performance.statistics import distribution


LAB_HOST = "BOLOTIN18"
MATCH_SETTINGS = dict(width=2880, height=2048, color=1, exposure_us=60000, exposure_mode=2,
                      gain=200, trigger_mode=0, shutter_delay_us=22933)


def require_host(args):
    if socket.gethostname().casefold() != LAB_HOST.casefold():
        raise PermissionError(f"Hardware benchmark requires {LAB_HOST}; current host is {socket.gethostname()}")
    if not args.confirm_exclusive_control:
        raise PermissionError("Confirm controller and SDK ownership on the lab PC")
    if args.mode == "motion" and args.approve_motion != motion_plan(args.recipe)["approval_code"]:
        raise PermissionError("Review the printed motion envelope with the operator and pass its approval code")


def com_queries(repeats):
    import pythoncom

    samples = defaultdict(list)
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    owner = device = drive = native = reads = read = None
    try:
        owner = open_owner("direct")
        device = owner.Device
        if (read_property(device, "IsSimulation") != 0 or read_property(device, "IsAvailable") != 1
                or read_property(owner, "IsLocked") != 0):
            raise RuntimeError("An available, unlocked physical Nikon is required")
        drive = owner.ZDrive
        if read_property(drive, "IsMounted") != 1:
            raise RuntimeError("Nikon drive is not mounted")
        native = FocusDispatch(drive)
        unit = str(read_property(drive, "Unit"))
        start_z = float(native.position())
        if not math.isfinite(start_z) or unit.strip().casefold() not in ("um", "µm", "μm"):
            raise RuntimeError("Unexpected starting Z or unit")
        reads = {"position_invoke": native.position,
                 "name_lookup": lambda: native.dispatch.GetIDsOfNames("Position"),
                 "owner_lock": lambda: read_property(owner, "IsLocked"),
                 "drive_mounted": lambda: read_property(drive, "IsMounted"),
                 "connected": lambda: read_property(device, "Connected")}
        connected = []
        for i in range(repeats):
            order = reads if i % 2 == 0 else reversed(reads)
            for name in order:
                read = reads[name]
                with span("com.benchmark", variant=name, iteration=i) as event:
                    started = perf_counter_ns()
                    value = read()
                    samples[name].append((perf_counter_ns()-started)/1e6)
                    event["value"] = value
                if name == "position_invoke" and not abs(float(value)-start_z) <= Z_TOL:
                    raise RuntimeError("Direct readback disagrees with stationary Z")
                if (name == "owner_lock" and value != 0) or (name == "drive_mounted" and value != 1):
                    raise RuntimeError(f"Device state changed during stationary benchmark: {name}={value}")
                if name == "connected":
                    connected.append(value)
        final = float(native.position())
        if not abs(final-start_z) <= Z_TOL:
            raise RuntimeError("Z changed during stationary benchmark")
        return dict(initial_z_um=start_z, final_z_um=final, units=unit, connected_values=connected,
                    member_ids=dict(Position=native.position_id, MoveRelative=native.relative_id,
                                    AbortZ=native.abort_id),
                    times_ms={k: distribution(v) for k, v in samples.items()})
    finally:
        read = reads = native = drive = device = owner = None
        pythoncom.CoUninitialize()


def camera_stream(args):
    """Measure the live mapper's stationary acquisition path once."""
    guard = ConstantSettings()
    trace = active_trace.get()
    rows = []
    initial = prior = None
    with span("camera.stationary_session"), NikonCamera(args.dll) as camera:
        for _ in range(args.frames):
            frame = camera.next_frame()
            delivered_ns = perf_counter_ns()
            guard.check(frame)
            m = frame.metadata
            if prior is not None:
                check_order([prior, m])
            initial = initial or m
            prior = m
            rows.append(dict(number=m["frame_number"], received_s=m["received_monotonic_s"],
                             host_return_ns=delivered_ns, sdk_end_time64=m["sdk_end_time64"],
                             remaining=m["remaining_frames"]))
    counts = defaultdict(int)
    if trace is not None:
        for event in trace.events:
            if event["name"] == "camera.callback":
                counts[event["event_type"]] += 1
    return dict(initial_camera=initial, delivered=cadence([rows]), frame_rows=rows,
                callback_events=dict(counts))


def require_pair_camera(settings):
    if set(settings) == set(MATCH_SETTINGS) and continuous_camera(settings):
        return
    exposure = settings.get("exposure_us")
    time = f"{exposure/1000:g} ms" if exposure is not None else "unknown exposure"
    raise ValueError(
        f"Read {time}, gain {settings.get('gain', 'unknown')}. "
        "The 50x pair test requires full-resolution RGB24, manual exposure, trigger off, "
        "and 40 ms/gain 100 or 60 ms/gain 200. Set the matching exposure in the viewer and check the gain, then prepare again."
    )


def capture_recipe():
    """Read a stationary 50x cross and propose a bounded route for review."""
    cfg = example(50)
    with devices(cfg, None, False, live=False) as (camera, xy, z, verify, _):
        start_xy, start_z = xy.position_native(), z.position()
        frame = camera.fresh_frame()
        ConstantSettings().check(frame)
        camera_settings = {k: frame.metadata[k] for k in MATCH_SETTINGS}
        require_pair_camera(camera_settings)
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


def motion_plan(path):
    source = read_json(path)
    cfg = example(50)
    start = float(source["start_z_um"])
    xy = [float(v) for v in source["start_xy_mm"]]
    bounds = [float(v) for v in source["z_bounds_um"]]
    center = round(start*Z_SCALE)
    if (len(bounds) != 2 or not all(math.isfinite(v) for v in [start, *bounds])
            or not math.isclose(start, center/Z_SCALE, rel_tol=0, abs_tol=1e-8)
            or not start-.65 <= bounds[0] < start < bounds[1] <= start+.65):
        raise ValueError("Use a fresh 0.05 µm starting tick and clearance within ±0.65 µm")
    cfg.update(xy_bounds_mm=source["xy_bounds_mm"], z_bounds_um=bounds,
               stage_rotation_deg=source.get("stage_rotation_deg"), pixel_to_stage_um=[[1, 0], [0, 1]])
    check_xy(xy, cfg)
    targets = [(center+offset)/Z_SCALE for offset in (2, 0, -4, 0, 6, 0)]
    if any(not bounds[0] <= v <= bounds[1] for v in targets):
        raise ValueError("The six-move route exceeds the approved Z interval")
    camera = source.get("camera_settings", {})
    require_pair_camera(camera)
    plan = dict(config=cfg, start_xy_mm=xy, start_z_um=start, targets_um=targets,
                repetitions=["timed_pair", "stationary_reference"], measured_settings=camera,
                controller="installed Nikon IDispatch", max_step_um=.3)
    plan["approval_code"] = sha256(json.dumps(plan, sort_keys=True, allow_nan=False).encode()).hexdigest()[:16]
    return plan


def run_motion(args, out):
    plan = motion_plan(args.recipe)
    if plan["approval_code"] != args.approve_motion:
        raise PermissionError("The plan changed after approval")
    write_json(out/"approved_plan.json", plan)
    cfg = plan["config"]
    obj = objective_for(cfg, Path(__file__).parent)
    result = dict(status="incomplete", approval_code=plan["approval_code"], pairs=[], references=[])
    path = out/"measurements.json"
    write_json(path, result)
    with devices(cfg, None, True) as (camera, xy, z, verify, slot), (
        out/"scan_events.jsonl"
    ).open("x", encoding="utf-8") as stream:
        scan = Scan(cfg, obj, 0., out, camera, xy, z, verify, stream)
        scan.preview = camera
        scan.site = {"id": "latency_cross"}
        try:
            start_xy, start_z = scan.position()
            if (abs(start_z-plan["start_z_um"]) > Z_TOL
                    or np.max(abs(start_xy-plan["start_xy_mm"])) > XY_TOL_MM):
                raise RuntimeError("Return to the reviewed fixed-cross start before moving")
            frame, _, _ = scan.frame()
            if any(frame.metadata.get(k) != v for k,v in plan["measured_settings"].items()):
                raise RuntimeError("The camera mode changed since preparation")
            mid = (np.array(frame.pixels.shape[1::-1])-1)/2
            crosses = sorted(detect_crosses(frame.pixels, obj), key=lambda c: np.linalg.norm([c.x,c.y]-mid))
            if not crosses or np.linalg.norm([crosses[0].x,crosses[0].y]-mid) > 150:
                raise RuntimeError("Center and focus the reviewed cross before moving")
            tracker = CrossTracker(frame.pixels, crosses[:1], obj.tracking_radius_px, obj.tracking_threshold)
            result.update(initial_camera=frame.metadata, objective_slot=slot)
            scan.continuous_sweep = True
            started = perf_counter_ns()
            for target, (score, measured_z, *_) in scan.sweep_samples(tracker, "timed_pair", plan["targets_um"]):
                result["pairs"].append(dict(target_um=target, measured_um=measured_z, score=score))
            result["timed_block_ms"] = (perf_counter_ns()-started)/1e6
            result["mean_height_ms_including_block_checks"] = result["timed_block_ms"]/len(result["pairs"])
            result["pair_target_ms"] = 300
            result["block_budget_pass"] = result["mean_height_ms_including_block_checks"] < result["pair_target_ms"]
            write_json(path, result)

            # Optical reference uses the same target sequence with time to settle.
            # Its cost is excluded from both timed_pair spans and timed_block_ms.
            for target in plan["targets_um"]:
                score, measured_z, *_ = scan.sample_height(tracker, "stationary_reference", target)
                result["references"].append(dict(target_um=target, measured_um=measured_z, score=score))
            final_xy, final_z = scan.position()
            errors = [100*abs(a["score"]/b["score"]-1) if b["score"] > 0 else None
                      for a,b in zip(result["pairs"], result["references"], strict=True)]
            result.update(status="complete", final_xy_mm=final_xy.tolist(), final_z_um=final_z,
                          pair_error_pct=errors, image_quality_pass=all(e is not None and e <= 2 for e in errors))
            write_json(path, result)
        except BaseException as exc:
            result.update(status="stopped", error=str(exc))
            if scan.motion_started:
                try:
                    z.abort()
                except Exception as abort_error:
                    result["abort_error"] = str(abort_error)
            write_json(path, result)
            raise
    return result
