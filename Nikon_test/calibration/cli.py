"""Command-line application. Hardware is opened only by explicit subcommands."""

import argparse
from dataclasses import asdict
import importlib.metadata
import json
from pathlib import Path
import platform
import sys
import time

import numpy as np

from .config import NIKON_Z_UNITS_PER_UM, MotionSettings, Objective, load_config, z_positions
from .images import new_run_directory, write_json, write_tiff


def parser():
    root = argparse.ArgumentParser(description="Nikon cross-grid focus calibration prototype")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Check Python/dependencies without loading a DLL or moving hardware")
    p = commands.add_parser("view",help="Live DS-Fi3 viewer with selectable focus ROI, explicit PNG snapshots and opt-in stage controls")
    p.add_argument("--backend", choices=("auto", "qt", "opencv"), default="auto",
                   type=lambda name: "qt" if name == "tk" else name,
                   help="Auto tries PyQt6 and falls back to OpenCV")
    p.add_argument("--output",type=Path,help="New snapshot/log directory; defaults to a new local folder")
    p.add_argument("--output-root",type=Path,help="Root for automatically named runs")
    p.add_argument("--stability-seconds",type=int,default=0,help="Measure startup on a stationary scene for 6..60 s after first frame")
    p.add_argument("--xyz",action="store_true",help="Display Nikon Z and Tango XY readback")
    p.add_argument("--xy-port",default="COM7")
    p.add_argument("--xy-baud",type=int,default=9600)
    p.add_argument("--rotation-bounds",type=float,nargs=2,metavar=("RMIN","RMAX"),
                   help="Optional Qt launch limits in the displayed rotary units")
    p.add_argument("--allow-objective-switch",action="store_true",help="Enable objective switches in the PyQt6 viewer")
    p.add_argument("--objective-exposure", action="append", nargs=2, default=[], type=float,
                   metavar=("MAG", "MS"), help="Manual exposure preset applied after a stable switch to this objective")
    p.add_argument("--allow-jog",action="store_true",help="Enable jog buttons after approval and clearance checks")
    p.add_argument("--xy-bounds",type=float,nargs=4,metavar=("XMIN","XMAX","YMIN","YMAX"),help="Approved XY bounds in verified mm")
    p.add_argument("--z-bounds",type=float,nargs=2,metavar=("ZMIN","ZMAX"),help="Approved Nikon Z bounds in um")
    p.add_argument("--xy-step-mm",type=float,default=.01)
    p.add_argument("--z-step-um",type=float,default=.25)
    p.add_argument("--z-command-units-per-um", type=float, choices=(NIKON_Z_UNITS_PER_UM,),
                   help=argparse.SUPPRESS)  # Accept older commands with the verified value.
    p.add_argument("--dll",type=Path)
    p.add_argument("--index",type=int)
    p.add_argument("--timeout",type=float,default=10)
    p.add_argument("--roi-size",type=int,default=256)
    p.add_argument("--metric",choices=("tenengrad","laplacian","brenner"),default="tenengrad")
    p = commands.add_parser("rotate-stage", help="Read or move the Tango rotary axis")
    p.add_argument("--xy-port",default="COM7")
    p.add_argument("--xy-baud",type=int,default=9600)
    p.add_argument("--target-deg",type=float,help="Absolute angle; omit to read position only")
    p.add_argument("--rotation-bounds",type=float,nargs=2,metavar=("RMIN","RMAX"))
    p.add_argument("--confirm-clearance",action="store_true",
                   help="Confirm approved rotary travel and clearance for the full move")
    p = commands.add_parser("cross-height", help="Compare focus heights from saved cross stacks offline")
    p.add_argument("--site", action="append", nargs=2, required=True, metavar=("LABEL", "STACK"),
                   help="Cross label and run folder or stack.json. Repeat for other crosses.")
    p.add_argument("--output", type=Path, help="Optional new report directory")
    p = commands.add_parser("lab-check",help="Follow-up: diagnose Z/XY, intermittent camera errors, freshness and storage; bounded image retention")
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--only",choices=("all","z","xy","camera"),default="all")
    p.add_argument("--seconds",type=float,default=300,help="Uninterrupted camera reliability run duration")
    p.add_argument("--timeout",type=float,default=10)
    p.add_argument("--connect",action="store_true",help="Also test documented Nikon Device.Connect; no movement")
    p.add_argument("--device-index",type=int,help="Explicitly select an enumerated nonsimulator Nikon LV device (not the camera index)")
    p.add_argument("--compare-path",type=Path,help="Compare local TEMP writes with this destination, e.g. the Z: network workspace")
    p.add_argument("--xy-port",default="COM7")
    p.add_argument("--xy-baud",type=int,default=9600)
    p.add_argument("--dll",type=Path)
    p.add_argument("--index",type=int)
    p = commands.add_parser("z-watch",help="Print raw Z readings while you optionally use the hand control; no software motion")
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--backend",choices=("direct","active"),default="direct")
    p.add_argument("--seconds",type=float,default=60)
    p = commands.add_parser("prune-benchmarks",help="Preview or delete completed benchmark TIFFs, preserving informative evidence")
    p.add_argument("source",type=Path)
    p.add_argument("--apply",action="store_true")
    p = commands.add_parser("manual-stack",help="Collect a small focus stack using manual focus controls and entered heights; no software motion")
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--objective",type=int,choices=(5,10,20,50,100),required=True)
    p.add_argument("--positions",type=int,default=9)
    p.add_argument("--no-z",action="store_true",help="Skip Nikon COM entirely; useful after a Z timeout or for camera-only manual stacks")
    p.add_argument("--timeout",type=float,default=10)
    p.add_argument("--dll",type=Path)
    p.add_argument("--index",type=int)
    p.add_argument("--backend",choices=("direct","active"),default="direct")
    p = commands.add_parser("lab-tests", help="Legacy throughput suite; prefer lab-check for the next visit")
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--dll",type=Path)
    p.add_argument("--index",type=int)
    p.add_argument("--timeout",type=float,default=15)
    p.add_argument("--frames",type=int,default=300)
    p.add_argument("--save-frames",type=int,default=60)
    p.add_argument("--ram-frames",type=int,default=8)
    p.add_argument("--ram-budget-mb",type=float,default=256)
    p.add_argument("--fsync",action="store_true",help="Flush each live TIFF write through the OS; slower")
    p.add_argument("--keep-benchmark-images",action="store_true",help="Retain bulk legacy benchmark TIFFs; default deletes successful bulk outputs after measurements")
    p = commands.add_parser("session-summary",help="Summarise a session's saved reports offline")
    p.add_argument("source",type=Path)
    p = commands.add_parser("bundle",help="Package saved session evidence offline, without deleting originals")
    p.add_argument("source",type=Path)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--include-images",action="store_true",help="Include all files, including TIFF/raw frames; potentially large")
    p = commands.add_parser("init-config", help="Write profiles with unmeasured values left null")
    p.add_argument("output", type=Path)
    p = commands.add_parser("inspect-image", help="Read NIS TIFF calibration candidates and camera identity; no hardware")
    p.add_argument("inputs", type=Path, nargs="+")
    p.add_argument("--output", type=Path, help="Optional new JSON file; no profile is modified")
    descriptions = {
        "capture": "Save one real DS-Fi3 frame as an uncompressed TIFF (no motion)",
        "benchmark": "Measure camera delivery and optional TIFF writing (no motion)",
        "stack": "Legacy stationary stack with debug TIFFs; use Nikon_test.run_focus_stack for current acquisition",
        "focus": "Legacy stationary cross focus; use Nikon_test.friday for current acquisition",
        "run": "Legacy stationary cross grid; use Nikon_test.recover_map for current acquisition",
    }
    for name, description in descriptions.items():
        p = commands.add_parser(name, help=description, description=description)
        p.add_argument("--output", type=Path, required=True, help="New run directory (must not exist)")
        p.add_argument("--dll", type=Path)
        p.add_argument("--index", type=int)
        p.add_argument("--timeout", type=float, default=15)
        if name == "capture":
            p.add_argument("--raw", action="store_true", help="Also preserve the full SDK buffer")
        if name == "benchmark":
            p.add_argument("--frames", type=int, default=100)
            p.add_argument("--save-every", type=int, default=0, help="0=no TIFF I/O; 1=save all frames")
        if name in ("stack", "focus", "run"):
            add_profile(p)
            p.add_argument("--allow-motion", action="store_true", help="Enable configured bounded physical motion")
            p.add_argument("--legacy-stationary", action="store_true", help="Explicitly select the historical acquisition path")
            p.add_argument("--repeats", type=int, default=3)
        if name == "stack":
            p.add_argument("--z-start", type=float, required=True)
            p.add_argument("--z-stop", type=float, required=True)
            p.add_argument("--z-step", type=float, required=True)
        if name in ("focus", "run"):
            p.add_argument("--save-stack", action="store_true", help="Retain debug TIFFs in addition to best/focused images")
        if name == "run":
            p.add_argument("--plan", type=Path, required=True)
    p = commands.add_parser("motion-status", help="Read COM Z properties and optionally XY; no movement")
    add_profile(p)
    p.add_argument("--xy", action="store_true")
    p.add_argument("--output",type=Path,help="Optional new directory for complete read-only diagnostics")
    for name in ("detect", "analyze"):
        p = commands.add_parser(name)
        add_profile(p)
        p.add_argument("input", type=Path, help="Image for detect; stack.json for analyze")
        p.add_argument("--output", type=Path, required=True)
    p = commands.add_parser("plan", help="Generate a serpentine grid from measured stage vectors; no hardware")
    p.add_argument("--origin", nargs=2, type=float, required=True, metavar=("X_UM", "Y_UM"))
    p.add_argument("--column-vector", nargs=2, type=float, required=True)
    p.add_argument("--row-vector", nargs=2, type=float, required=True)
    p.add_argument("--rows", type=int, required=True)
    p.add_argument("--columns", type=int, required=True)
    p.add_argument("--z-seed", type=float, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = commands.add_parser("repeatability", help="Summarise repeated site.json measurements of the SAME physical cross")
    p.add_argument("inputs", type=Path, nargs="+")
    p.add_argument("--output", type=Path, required=True)
    return root


def add_profile(p):
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--objective", type=int, choices=(5, 10, 20, 50, 100), required=True)


def doctor():
    from Nikon_test import probing as abi
    import ctypes as C
    result = {"python": sys.version, "platform": platform.platform(), "bits": C.sizeof(C.c_void_p)*8,
              "sdk_abi_sizes": {name: C.sizeof(getattr(abi, name)) for name in ("Device", "Image", "Event", "ImageInfo")},
              "hardware_accessed": False}
    result["dependencies"] = {}
    try:
        from PyQt6 import QtWidgets
        result["live_viewer"] = {"pyqt6_importable": hasattr(QtWidgets, "QApplication"),
                                 "note": "The view command checks window creation before opening hardware."}
    except ImportError as exc:
        result["live_viewer"] = {"pyqt6_importable": False, "error": str(exc)}
    for name in ("numpy", "opencv-python", "tifffile", "matplotlib", "PyQt6", "pywin32", "pyserial", "psutil"):
        try:
            result["dependencies"][name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result["dependencies"][name] = "not installed"
    print(json.dumps(result, indent=2))


def init_config(path):
    profiles = {}
    for magnification in (5, 10, 20, 50, 100):
        profile = asdict(Objective(magnification))
        del profile["magnification"]
        profiles[str(magnification)] = profile
    data = {"objectives": profiles, "motion": asdict(MotionSettings())}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def camera_test(args):
    from .camera import NikonCamera
    if not np.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError("Timeout must be positive and finite")
    if args.command == "benchmark" and (not 2 <= args.frames <= 100000 or args.save_every < 0):
        raise ValueError("Benchmark needs 2..100000 frames and save-every >= 0")
    directory = new_run_directory(args.output)
    timings = []
    previous = None
    skipped = 0
    try:
        with NikonCamera(args.dll, args.index, retain_raw=args.raw) as camera:
            if args.command == "capture":
                frame = camera.next_frame(args.timeout)
                write_tiff(directory/"frame.tif", frame.pixels, frame.metadata)
                write_json(directory/"frame.json", frame.metadata)
                if args.raw:
                    (directory/"frame.bin").write_bytes(frame.raw)
                print(json.dumps(frame.metadata, indent=2))
                return
            camera.next_frame(args.timeout)  # Warm-up excluded from throughput.
            start = time.perf_counter()
            for i in range(args.frames):
                before = time.perf_counter()
                frame = camera.next_frame(args.timeout)
                received = time.perf_counter()
                if previous is not None:
                    gap = (frame.metadata["frame_number"]-previous) % 65536
                    if gap == 0 or gap > 32768:
                        raise RuntimeError("Unexpected camera frame-number discontinuity")
                    skipped += gap-1
                previous = frame.metadata["frame_number"]
                if args.save_every and i % args.save_every == 0:
                    write_tiff(directory/f"frame_{i:05d}.tif", frame.pixels, frame.metadata)
                timings.append({"frame_number": previous, "get_decode_s": received-before,
                                "write_s": time.perf_counter()-received})
            elapsed = time.perf_counter()-start
            result = {"frames": args.frames, "elapsed_s": elapsed, "delivered_fps": args.frames/elapsed,
                      "skipped_camera_frame_numbers": skipped, "save_every": args.save_every,
                      "pixel_MB_per_s": frame.pixels.nbytes*args.frames/elapsed/1e6,
                      "p50_get_decode_s": float(np.median([r["get_decode_s"] for r in timings])),
                      "p95_get_decode_s": float(np.percentile([r["get_decode_s"] for r in timings], 95)),
                      "last_frame": frame.metadata, "timings": timings,
                      "note": "Delivered Python throughput, including selected TIFF writes; not sensor FPS or settled Z-stack rate"}
            write_json(directory/"benchmark.json", result)
            print(f"Delivered {result['delivered_fps']:.3f} fps; skipped frame numbers: {skipped}")
    except BaseException as exc:
        write_json(directory/"failure.json", {"error": str(exc), "type": type(exc).__name__, "timings": timings})
        raise


def main(argv=None):
    args = parser().parse_args(argv)
    if args.command == "rotate-stage":
        from .motion import TangoXY
        from .viewer_stage import verify_tango_port
        moving = args.target_deg is not None
        if moving and (not args.confirm_clearance or args.rotation_bounds is None):
            raise ValueError("A rotary move requires --rotation-bounds and --confirm-clearance")
        verify_tango_port(args.xy_port)
        settings = MotionSettings(xy_port=args.xy_port, xy_baud=args.xy_baud)
        with TangoXY(settings, allow_motion=moving) as stage:
            if not moving:
                code = stage.rotation_unit_code()
                x, y, value = stage.axes_native(3)
                result = dict(initial_xy_native=[x,y], initial_rotation_native=value, rotary_dim_code=code)
                if code == 3:
                    result["initial_rotation_deg"] = value
                else:
                    result["rotation_status"] = "Degree control requires Tango dim 3"
                print(json.dumps(result), flush=True)
                return 0
            start = stage.rotation_position()
            print(json.dumps({"initial_xy_native":start[:2], "initial_rotation_deg":start[2],
                              "target_deg":args.target_deg}), flush=True)
            _, actual = stage.rotate_deg(args.target_deg, args.rotation_bounds, expected=start)
            print(json.dumps({"final_xy_native":actual[:2], "final_rotation_deg":actual[2]}))
        return 0
    if args.command == "view":
        from .live_view import run
        return run(args)
    if args.command == "cross-height":
        from .cross_height import run
        return run(args)
    if args.command == "prune-benchmarks":
        from .retention import prune_benchmarks
        prune_benchmarks(args.source,args.apply)
        return 0
    if args.command in ("lab-check","z-watch","manual-stack"):
        if not np.isfinite(getattr(args,"seconds",1)) or not 0 < getattr(args,"seconds",1) <= 3600:
            raise ValueError("seconds must be in (0,3600]")
        if not np.isfinite(getattr(args,"timeout",1)) or getattr(args,"timeout",1) <= 0:
            raise ValueError("timeout must be positive")
        if args.command == "lab-check":
            from .lab_commission import lab_check
            return lab_check(args)
        if args.command == "z-watch":
            import subprocess
            if args.output.exists():
                raise FileExistsError(args.output)
            cmd = [sys.executable,"-u","-m","Nikon_test.calibration.lab_commission","--worker","watch",
                   "--output",str(args.output.resolve()),"--backend",args.backend,"--seconds",str(args.seconds)]
            try:
                return subprocess.run(cmd,timeout=args.seconds+45).returncode
            except subprocess.TimeoutExpired:
                print("Z watch native call hung; worker terminated. Inspect events.jsonl and hang_trace.txt.",flush=True)
                return 2
        from .manual_stack import collect
        return collect(args)
    if args.command == "doctor":
        doctor()
        return 0
    if args.command in ("lab-tests","session-summary","bundle"):
        from .diagnostics import lab_tests, session_summary, bundle
        if args.command == "lab-tests":
            if args.output.exists():
                raise FileExistsError(args.output)
            try:
                result = lab_tests(args)
            except BaseException as exc:
                import traceback
                # Preserve preflight/open/cleanup failures as well as phase errors.
                if args.output.is_dir():
                    write_json(args.output/"suite_failure.json",{"error":str(exc),"traceback":traceback.format_exc()})
                raise
            return 0 if result["status"]=="complete" else 2
        elif args.command == "session-summary":
            session_summary(args.source)
        else:
            inventory = bundle(args.source,args.output,args.include_images)
            print(f"Bundled {len(inventory)} files into {args.output}")
        return 0
    if args.command == "init-config":
        init_config(args.output)
        return 0
    if args.command == "inspect-image":
        from .metadata import inspect_tiff
        if args.output and args.output.exists():
            raise FileExistsError(args.output)
        result = {"images": [inspect_tiff(path) for path in args.inputs]}
        if args.output:
            write_json(args.output, result)
        print(json.dumps(result, indent=2))
        return 0
    if args.command in ("capture", "benchmark"):
        camera_test(args)
        return 0
    if args.command == "plan":
        from .motion import make_plan
        if args.output.exists():
            raise FileExistsError(args.output)
        write_json(args.output, make_plan(args.origin, args.column_vector, args.row_vector,
                                         args.rows, args.columns, args.z_seed))
        return 0
    if args.command == "repeatability":
        results = [json.loads(p.read_text(encoding="utf-8-sig")) for p in args.inputs]
        if any(r.get("status") != "accepted" for r in results):
            raise ValueError("Repeatability inputs must all be accepted site.json files")
        groups = {}
        for r in results:
            groups.setdefault(str(r["objective"]), []).append(r["focus"]["z_um"])
        output = {}
        for objective, values in groups.items():
            output[objective] = {"n": len(values), "mean_z_um": float(np.mean(values)),
                                 "std_z_um": float(np.std(values, ddof=1)) if len(values) > 1 else None,
                                 "range_um": float(np.ptp(values)), "values_um": values}
        if args.output.exists():
            raise FileExistsError(args.output)
        write_json(args.output, {"same_physical_cross_assumed": True, "objectives": output})
        return 0
    objective, settings = load_config(args.config, args.objective)
    if args.command == "motion-status":
        from .motion import NikonZ, TangoXY
        from .lab_support import error_detail
        results = {}
        try:
            with NikonZ(settings) as z:
                results["z"] = z.status()
        except Exception as exc:
            results["z"] = {"error":error_detail(exc)}
        if args.xy:
            try:
                with TangoXY(settings) as xy:
                    results["xy"] = {"xy_native":xy.position_native(),"configured_units_per_um":settings.xy_units_per_um}
            except Exception as exc:
                results["xy"] = {"error":error_detail(exc)}
        if args.output:
            new_run_directory(args.output)
            write_json(args.output/"motion_status.json",results)
        print(json.dumps(results,indent=2,default=str),flush=True)
        return 2 if any("error" in r for r in results.values()) else 0
    if args.command in ("detect", "analyze"):
        from .crosses import detect_crosses, load_template
        from .images import read_image
        from .geometry import fit_grid
        from .report import detection_overlay
        load_template(objective)  # Validate before creating output.
        directory = new_run_directory(args.output)
        if args.command == "detect":
            image = read_image(args.input)
            crosses = detect_crosses(image, objective)
            result = {"crosses": [c.to_dict() for c in crosses],
                      "grid": fit_grid([[c.x, c.y] for c in crosses])}
            write_json(directory/"detections.json", result)
            detection_overlay(directory/"detections.png", image, crosses)
            print(f"Found {len(crosses)} crosses; grid: {result['grid']['status']}")
        else:
            from .analysis import analyze_manifest
            result = analyze_manifest(args.input, objective, directory)
            print(f"Analysed {len(result['crosses'])} crosses; plane: {result['plane']['status']}")
        return 0
    if not args.allow_motion:
        raise PermissionError("This command moves hardware. Set verified limits and explicitly pass --allow-motion")
    if not args.legacy_stationary:
        current = {"stack": "Nikon_test.run_focus_stack", "focus": "Nikon_test.friday stack",
                   "run": "Nikon_test.recover_map scan"}[args.command]
        raise ValueError(f"Use python -m {current} for current acquisition. Use --legacy-stationary to reproduce the historical procedure.")
    if not np.isfinite(args.timeout) or args.timeout <= 0 or not 1 <= args.repeats <= 100:
        raise ValueError("Timeout must be positive; repeats must be in [1,100]")
    settings.validate(xy=args.command == "run")
    if args.command in ("focus", "run"):
        objective.validate(acquisition=True)
        from .crosses import load_template
        load_template(objective)
    from .camera import NikonCamera
    from .motion import NikonZ, TangoXY
    from .acquisition import capture_stack, calibrate_site, calibrate_plan
    directory = new_run_directory(args.output)
    try:
        with NikonZ(settings, allow_motion=True) as z:
            with NikonCamera(args.dll, args.index) as camera:
                if args.command == "stack":
                    positions = z_positions(args.z_start, args.z_stop, args.z_step)
                    capture_stack(camera, z, objective, positions, args.repeats, args.timeout, directory)
                elif args.command == "focus":
                    result = calibrate_site(camera, z, objective, directory/"site", args.timeout,
                                            args.repeats, args.save_stack)
                    print(f"Focus: {result['status']}")
                elif args.command == "run":
                    plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
                    with TangoXY(settings, allow_motion=True) as xy:
                        result = calibrate_plan(camera, z, xy, objective, plan, directory,
                                                args.timeout, args.repeats, args.save_stack)
                    print(f"Completed {len(result['sites'])} sites")
    except BaseException as exc:
        if not (directory/"failure.json").exists():
            write_json(directory/"failure.json", {"error": str(exc), "type": type(exc).__name__})
        raise
    return 0


def entrypoint():
    try:
        return main()
    except KeyboardInterrupt:
        print("Interrupted; camera cleanup attempted. Inspect the run's failure.json.", file=sys.stderr)
        return 130
    except Exception as exc:
        from .lab_support import error_detail
        detail = error_detail(exc)
        print(json.dumps(detail,indent=2,default=str),file=sys.stderr,flush=True)
        return 1
