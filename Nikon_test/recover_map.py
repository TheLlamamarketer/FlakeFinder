"""Build an objective-specific cross focus map. See RECOVER_MAP.md."""
import argparse
from contextlib import contextmanager
import csv
import json
from pathlib import Path
import socket
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Nikon_test.calibration.camera import ConstantSettings, NikonCamera
from Nikon_test.calibration.config import MotionSettings
from Nikon_test.calibration.crosses import detect_crosses
from Nikon_test.calibration.focus_experiment import read_active_objective, real_z, save_png
from Nikon_test.calibration.images import read_image, write_json
from Nikon_test.calibration.local_output import local_run_path
from Nikon_test.calibration.map_products import mosaic, render
from Nikon_test.calibration.map_recipe import (PROFILES, Z_SCALE, Z_TOL, example, measured_matrix,
                                              objective_for, prepare, read_recipe)
from Nikon_test.calibration.motion import TangoXY
from Nikon_test.calibration.recover_scan import collect
from Nikon_test.calibration.z_diagnostics import read_property


def checked_rotation(xy, expected_units=None):
    units = xy.rotation_unit_code()
    if units not in (2, 3) or (expected_units is not None and units != expected_units):
        raise RuntimeError(f"Unexpected Tango rotation unit code {units}")
    if xy.rotation_status() == "M":
        raise RuntimeError("Tango rotation axis is moving")
    return xy.axes_native(3)[2], units


@contextmanager
def devices(cfg, dll, moving, live=True):
    if socket.gethostname().casefold() != cfg["host"].casefold():
        raise ValueError(f'Configured microscope host {cfg["host"]}, current host {socket.gethostname()}')
    from serial.tools.list_ports import comports
    if not any(p.device.casefold() == cfg["xy_port"].casefold() and
               "tango" in ((p.description or "")+(p.hwid or "")).casefold() for p in comports()):
        raise RuntimeError(f'{cfg["xy_port"]} does not identify as Tango USB')
    lo, hi = cfg["z_bounds_um"] or (None, None)
    args = SimpleNamespace(z_min=lo, z_max=hi, tolerance=Z_TOL, command_units_per_um=Z_SCALE,
                           timeout=10, settle=cfg["settle_s"])
    settings = MotionSettings(xy_port=cfg["xy_port"], xy_baud=cfg["xy_baud"])
    with real_z(args, connect=True) as z, TangoXY(settings) as xy:
        expected_angle = cfg.get("stage_rotation_deg")
        if expected_angle is not None:
            angle, units = checked_rotation(xy, cfg.get("stage_rotation_unit_code", 3))
            if not np.isfinite(expected_angle) or abs(angle-expected_angle) > .02:
                raise RuntimeError(f"Map recipe requires rotation readback {expected_angle}, read {angle} (dim {units})")
        slot, mag = read_active_objective(z.owner)
        if mag != cfg["objective"]:
            raise ValueError(f'Expected {cfg["objective"]}x; Nikon reports {mag:g}x in slot {slot}')

        def verify():
            nose = z.owner.Nosepiece
            if (read_property(nose,"Position") != slot or read_property(z.drive,"IsMounted") != 1
                    or read_property(z.owner.Device,"Connected") != 1 or read_property(z.owner,"IsLocked") != 0
                    or (moving and (read_property(nose,"IsInterlockEnabled") != 1
                                    or read_property(nose,"IsNosepieceControlError") != 0))):
                raise RuntimeError("Nikon objective slot, drive, connection, lock or interlock check failed")

        verify()
        from Nikon_test.calibration.map_preview import MapPreview
        with (MapPreview(dll) if live else NikonCamera(dll)) as camera:
            yield camera, xy, z, verify, slot


def observe(cfg, args, out):
    with devices(cfg, args.dll, False) as (camera, xy, z, verify, slot):
        guard = ConstantSettings()
        start_xy, start_z = xy.position_native(), z.position()
        frame = camera.fresh_frame()
        guard.check(frame)
        verify()
        pos, height = xy.position_native(), z.position()
        if np.max(np.abs(np.subtract(pos,start_xy))) > .0005 or abs(height-start_z) > Z_TOL:
            raise RuntimeError("Stage changed during the observation")
        if list(frame.pixels.shape[1::-1]) != cfg["frame_wh"]:
            raise ValueError("Frame dimensions differ from the recipe")
        record = dict(stage_mm=pos, z_um=height, objective=cfg["objective"], slot=slot,
                      frame_wh=cfg["frame_wh"], metadata=frame.metadata)
        if cfg.get("stage_rotation_deg") is not None:
            angle, units = checked_rotation(xy, cfg.get("stage_rotation_unit_code", 3))
            if abs(angle-cfg["stage_rotation_deg"]) > .02:
                raise RuntimeError("Rotation changed during the observation")
            record["stage_rotation_deg"] = angle
            record["stage_rotation_unit_code"] = units
        if args.save_frame:
            save_png(out/"observation.png", frame.pixels)
        if cfg["template"] or cfg["objective"] == 50:
            crosses = detect_crosses(frame.pixels, objective_for(cfg,args.recipe.parent))
            mid = (np.array(cfg["frame_wh"])-1)/2
            crosses.sort(key=lambda c: np.linalg.norm([c.x-mid[0],c.y-mid[1]]))
            if crosses:
                record.update(pixel=[crosses[0].x,crosses[0].y], correlation=crosses[0].correlation)
        write_json(out/"observation.json",record)
        print("XY mm",pos,"Z um",height,"cross pixel",record.get("pixel"),"objective",cfg["objective"])


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    init = sub.add_parser("init", help="Create a local editable recipe")
    init.add_argument("objective", type=int, choices=PROFILES)
    init.add_argument("recipe", type=Path)
    crop = sub.add_parser("template", help="Crop a full-resolution reference image, X Y W H in pixels")
    crop.add_argument("source", type=Path)
    crop.add_argument("box", type=int, nargs=4)
    crop.add_argument("output", type=Path)
    mat = sub.add_parser("matrix", help="Solve signed pixel-to-stage matrix from three same-cross observations")
    mat.add_argument("observations", type=Path, nargs=3)
    replay = sub.add_parser("replay50", help="Score the November 18 50x cross archive without hardware")
    replay.add_argument("archive", type=Path)
    for name in ("observe","plan","pilot","scan"):
        cmd = sub.add_parser(name)
        cmd.add_argument("recipe", type=Path)
        if name != "plan":
            cmd.add_argument("--output-root", type=Path)
            cmd.add_argument("--dll", type=Path)
        if name == "observe":
            cmd.add_argument("--save-frame", action="store_true")
        if name in ("plan", "pilot", "scan"):
            cmd.add_argument("--stride", type=int, help="Select every Nth row and column, starting at A")
            cmd.add_argument("--sigma", type=float, help="LoG sigma in pixels")
            cmd.add_argument("--repeats", type=int, choices=(2,), help="Two frames per Z height (default)")
            cmd.add_argument("--rough-single-frame", action="store_true",
                             help="Use one exposure only during coarse focus search")
        if name in ("pilot","scan"):
            cmd.add_argument("--xy-settle", type=float, help="Override Tango stable-readback seconds")
            cmd.add_argument("--z-settle", type=float, help="Stable-readback seconds. Continuous pairing uses the 0.1 s recipe.")
            cmd.add_argument("--preview", action=argparse.BooleanOptionalAction, default=True,
                             help="Live controls and continuous pairs in supported settings (default)")
            cmd.add_argument("--approve-motion", action="store_true",
                             help="Operator approves this exact path, exclusive control and sample clearance")
    rpt = sub.add_parser("report", help="Rebuild products from an existing or interrupted acquisition")
    rpt.add_argument("run", type=Path)
    tiles = sub.add_parser("tiles", help="Export the stitched mosaic at calibrated native sampling in 1024-pixel tiles")
    tiles.add_argument("run", type=Path)
    comp = sub.add_parser("compare", help="Compare corresponding cells on the same mounted grid")
    comp.add_argument("reference", type=Path)
    comp.add_argument("other", type=Path)
    comp.add_argument("output", type=Path)
    return p


def compare(args):
    a,b = [read_recipe(d/"run.json") for d in (args.reference,args.other)]
    ca, cb = a["recipe"], b["recipe"]
    if not ca.get("grid_id") or ca["grid_id"] != cb.get("grid_id") or ca["objective"] == cb["objective"]:
        raise ValueError("Use different objectives and a matching grid_id identifying the mounting and row/column labels")
    radius = min(cell_radius_um(ca),cell_radius_um(cb))
    other = {s["id"]:s for s in b["sites"] if s["status"] == "accepted"}
    with args.output.open("x", newline="",encoding="utf8") as f:
        writer = csv.writer(f)
        writer.writerow(["site","ref_objective","other_objective","ref_z_um","other_z_um","delta_z_um",
                         "combined_error_um","xy_separation_um","status"])
        for s in a["sites"]:
            t = other.get(s["id"])
            if t is None or s["status"] != "accepted" or s["id"].endswith("_return"):
                continue
            sep = np.linalg.norm(np.subtract(t["cross_xy_um"], s["cross_xy_um"]))
            ok = sep < radius
            writer.writerow([s["id"],ca["objective"],cb["objective"],s["height_um"],t["height_um"],
                             t["height_um"]-s["height_um"] if ok else "",
                             np.hypot(t["error_um"],s["error_um"]) if ok else "",sep,
                             "matched" if ok else "check_grid_registration"])


def cell_radius_um(cfg):
    origin = np.array(cfg["origin_mm"])
    col = np.array(cfg["column_neighbor_mm"])-origin
    row = np.array(cfg["row_neighbor_mm"])-origin
    return 400*np.linalg.svd(np.column_stack((col,row)), compute_uv=False).min()


def main(argv=None):
    args = parser().parse_args(argv)
    if args.cmd == "replay50":
        from Nikon_test.calibration.map_replay import replay50
        print(json.dumps(replay50(args.archive), indent=2))
        return
    if args.cmd == "init":
        with args.recipe.open("x", encoding="utf8") as f:
            json.dump(dict(example(args.objective),grid_id=None),f,indent=2)
        return
    if args.cmd == "template":
        im = read_image(args.source)
        x,y,w,h = args.box
        if min(x,y) < 0 or min(w,h) < 9 or x+w > im.shape[1] or y+h > im.shape[0]:
            raise ValueError("Choose a complete, centered cross crop inside the image")
        tile = im[y:y+h,x:x+w]
        if tile.std() == 0 or args.output.suffix.lower() != ".png":
            raise ValueError("Choose a crop with contrast and a new .png output name")
        save_png(args.output,tile)
        return
    if args.cmd == "matrix":
        rows = [read_recipe(p) for p in args.observations]
        if len({(r["objective"],r["slot"],tuple(r["frame_wh"])) for r in rows}) != 1:
            raise ValueError("Use the same objective, slot and camera frame geometry for all observations")
        if any("pixel" not in r for r in rows):
            raise ValueError("Every observation must identify the same complete cross")
        print(json.dumps(measured_matrix([r["stage_mm"] for r in rows],[r["pixel"] for r in rows])))
        return
    if args.cmd == "compare":
        return compare(args)
    if args.cmd == "report":
        dest = local_run_path("products",args.run)
        render(args.run,read_recipe(args.run/"run.json"),dest)
        print(dest)
        return
    if args.cmd == "tiles":
        run = read_recipe(args.run/"run.json")
        good = [s for s in run["sites"] if s["status"] == "accepted" and not s["id"].endswith("_return")]
        if not good:
            raise ValueError("No accepted images to stitch")
        dest = local_run_path("mosaic_tiles",args.run)
        dest.mkdir(exist_ok=False)
        layout = mosaic(args.run, dest, good, run["recipe"], tile_size=1024)
        write_json(dest/"layout.json",layout)
        print(dest)
        return
    cfg = read_recipe(args.recipe)
    if args.cmd in ("plan", "pilot", "scan"):
        cfg["repeats"] = 2
        if args.rough_single_frame:
            cfg["rough_single_frame"] = True
    for option,key in (("xy_settle","xy_settle_s"),("z_settle","settle_s"),("repeats","repeats"),
                       ("stride","stride"),("sigma","sigma_px")):
        if getattr(args,option,None) is not None:
            cfg[key] = getattr(args,option)
    if args.cmd != "observe":
        obj, sites, radius = prepare(cfg,args.recipe.parent,args.cmd=="pilot")
        print(f'{cfg["objective"]}x, {len(sites)} visits; first {sites[0]["id"]}, last {sites[-1]["id"]}. '
              f'Cell capture radius {radius:.2f} um. Z bounds {cfg["z_bounds_um"]} um.')
        if args.cmd == "plan":
            for s in sites:
                print(f'  {s["id"]}  X={s["x_um"]/1000:.6f}  Y={s["y_um"]/1000:.6f} mm')
            return
        if not args.approve_motion:
            raise ValueError("Review plan, exclusive control and clearance, then supply --approve-motion at the instrument")
    out = local_run_path("cross_map_"+args.cmd,args.output_root)
    out.mkdir(parents=True,exist_ok=False)
    print(f"Local output: {out.resolve()}", flush=True)
    try:
        if args.cmd == "observe":
            return observe(cfg,args,out)
        with devices(cfg,args.dll,True,args.preview) as (camera,xy,z,verify,slot):
            run = collect(cfg, obj, sites, radius, out, camera, xy, z, verify, slot, args.cmd == "pilot",
                          camera if args.preview else None)
        summary = render(out,run,out/"products")
        print(f'{summary["accepted"]}/{len(sites)} accepted. Timings and checks in {out/"products"/"summary.json"}')
        if run["status"] == "stopped":
            print("Stopped by operator. Partial results compiled.")
            return 0
        if args.cmd == "pilot":
            check = summary["return_check"]
            print("A-B-A repeatability:",json.dumps(check))
            if not check.get("within_one_fine_step"):
                print("Review the skipped sites or return discrepancy before using this recipe for a scan.")
                return 2
        if not summary["accepted"]:
            print("No measured heights. Check the site reasons and focus curves in run.json.")
            return 2
    except BaseException as exc:
        write_json(out/"failure.json",dict(error=f"{type(exc).__name__}: {exc}"))
        raise


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
