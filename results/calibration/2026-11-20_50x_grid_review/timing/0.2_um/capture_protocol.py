"""Compare real sweep cycles at the verified last 50x cross."""
import json
from datetime import datetime
from pathlib import Path
import runpy
import sys
from time import perf_counter
from unittest.mock import patch

import numpy as np

from Nikon_test import recover_map
from Nikon_test.calibration import map_preview
from Nikon_test.calibration.camera import ConstantSettings
from Nikon_test.calibration.crosses import detect_crosses
from Nikon_test.calibration.focus_experiment import save_png
from Nikon_test.calibration.images import write_json
from Nikon_test.calibration.map_recipe import XY_TOL_MM, Z_TOL, check_xy, objective_for

source = Path(sys.argv[1])
previous = runpy.run_path(sys.argv[2])
BurstPreview, key = previous["BurstPreview"], previous["key"]
run = json.loads((source/"run.json").read_text(encoding="utf-8"))
if run["status"] != "complete" or run["sites"][-1]["id"] != "r002_c002":
    raise RuntimeError("Unexpected source grid")
cfg = run["recipe"]
out = Path(r"C:\src\flakefinder")/f"z_short_02um_{datetime.now():%Y%m%d_%H%M%S_%f}"
out.mkdir()
journal = dict(status="preflight", source_scan=str(source), trials=[],
               question="Can one in-range read plus two streamed frames safely replace the dwell and serialize fewer readbacks?",
               protocol="ABBA paired bidirectional 0.2 um curves. A uses 0.1 s dwell and position checks after each frame. B accepts the first in-range read, captures two consecutive frames, then verifies position. Collect later reference frames at each same height. Use existing checked moves.",
               success="Both shorter curves pass the production focus checks, remain within half a 0.2 um step of same-move late references, and save meaningful cycle time.",
               failure="Stop on any motion fault, drift, controller or camera mismatch. Never retry failed motion.")
def save():
    write_json(out/"experiment.json", journal)
save()
print("Output:",out,flush=True)

with patch.object(map_preview,"MapPreview",BurstPreview), recover_map.devices(cfg,None,True,True) as (camera,xy,z,verify,slot):
    verify()
    initial_xy=xy.position_native()
    check_xy(initial_xy,cfg)
    start=z.position()
    z.check(start)
    if slot!=4 or np.max(np.abs(np.subtract(initial_xy,run["final_xy_mm"])))>XY_TOL_MM or abs(start-run["final_z_um"])>Z_TOL:
        raise RuntimeError(f"Unexpected live objective or position: {slot}, {initial_xy}, {start}")
    guard=ConstantSettings()
    first=camera.fresh_frame()
    guard.check(first)
    for name in ("exposure_us","gain","exposure_mode","trigger_mode","width","height","color","shutter_delay_us"):
        if first.metadata[name]!=run["initial_camera"][name]:
            raise RuntimeError(f"Unexpected camera setting {name}")
    obj=objective_for({**cfg,"template":run["template"]},source)
    mid=(np.array(cfg["frame_wh"])-1)/2
    cross=min(detect_crosses(first.pixels,obj), key=lambda c:np.hypot(c.x-mid[0], c.y-mid[1]),default=None)
    if cross is None or np.hypot(cross.x-mid[0],cross.y-mid[1])>100:
        raise RuntimeError("Cross center was not confirmed")
    journal.update(status="running",initial_xy_mm=initial_xy,initial_z_um=start,
                   initial_cross_xy_px=[cross.x,cross.y],settings=first.metadata,slot=slot)
    save()
    levels=[(round(start*20)+4*i)/20 for i in range(-3,4)]
    groups=[("control_forward",.1,True,levels),
            ("fast_reverse",0.,False,levels[::-1]),
            ("fast_forward",0.,False,levels),
            ("control_reverse",.1,True,levels[::-1]),
            ("return",.1,True,[start])]
    for _,_,_,heights in groups:
        for height in heights:
            z.check(height)
    expected=start
    def checked_position(target):
        camera.checkpoint()
        verify()
        point=xy.position_native()
        check_xy(point,cfg)
        actual=z.position()
        z.check(actual)
        if abs(actual-target)>Z_TOL or np.max(np.abs(np.subtract(point,initial_xy)))>XY_TOL_MM:
            raise RuntimeError(f"Unexpected motion or readback at {target}: {actual}, {point}")
        return actual
    for name,dwell,read_each,heights in groups:
        z.args.settle=dwell
        for target in heights:
            idx=len(journal["trials"])+1
            trial=dict(index=idx,sweep=name,dwell_s=dwell,target_um=target,from_um=expected,status="started")
            journal["trials"].append(trial)
            save()
            camera.label=f"{name} {target:.2f} um"
            camera.start_burst()
            try:
                camera.next_frame()
                started=perf_counter()
                if read_each:
                    checked_position(expected)
                else:
                    camera.checkpoint()
                    verify()
                    point=xy.position_native()
                    check_xy(point,cfg)
                    if np.max(np.abs(np.subtract(point,initial_xy)))>XY_TOL_MM:
                        raise RuntimeError("Unexpected XY before move")
                command_start=perf_counter()
                actual=z.move(target, expected_z=expected, dwell_s=dwell)
                in_range=perf_counter()
                early=camera.next_frame()
                guard.check(early)
                if read_each:
                    checked_position(target)
                repeat=camera.next_frame()
                guard.check(repeat)
                final=checked_position(target)
                acquired=perf_counter()
                late=(camera.fresh_frame(),camera.next_frame())
                for f in late:
                    guard.check(f)
                checked_position(target)
                frames=camera.end_burst()
                trial.update(status="complete", cycle_s=acquired-started, move_s=in_range-command_start,
                             move_started_s=command_start, in_range_s=in_range, actual_z_um=actual,
                             post_frames_z_um=final, early_keys=[key(early),key(repeat)], late_keys=[key(f) for f in late],
                             frames=[])
                folder=out/f"sample_{idx:02d}"
                folder.mkdir()
                for i,(received,metadata,pixels) in enumerate(frames):
                    file=folder/f"frame_{i:02d}.png"
                    save_png(file,pixels)
                    trial["frames"].append(dict(received_s=received,file=str(file.relative_to(out)),
                                                number=metadata["frame_number"],sdk_end_time64=metadata["sdk_end_time64"]))
                save()
                expected=target
            except BaseException as exc:
                try:
                    z.abort()
                finally:
                    journal.update(status="failed",error=repr(exc))
                    save()
                raise
        print(name, "complete", len(heights), flush=True)
    journal.update(status="complete", final_xy_mm=xy.position_native(), final_z_um=checked_position(start))
    save()
print("Complete",out,flush=True)
