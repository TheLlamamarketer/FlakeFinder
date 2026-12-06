"""Exercise the actual fast mapper on the current, verified grid cross."""
import json
from pathlib import Path
import sys
from datetime import datetime

import numpy as np
from flakefinder.workflows import recover_map
from flakefinder.hardware.camera import ConstantSettings
from flakefinder.calibration.crosses import detect_crosses
from flakefinder.imaging.images import write_json
from flakefinder.calibration.map_recipe import XY_TOL_MM, Z_TOL, prepare
from flakefinder.workflows.recover_scan import collect
from flakefinder.analysis.map_products import render

source=Path(sys.argv[1])
old=json.loads((source/"run.json").read_text(encoding="utf-8"))
assert old["status"]=="complete" and old["sites"][-1]["id"]=="r002_c002"
cfg=dict(old["recipe"], fine_step_um=.2, repeats=1, seed_z_um=old["final_z_um"])
if cfg.get("template"):
    cfg["template"]=str(source/old["template"])
out=Path(r"C:\src\flakefinder")/f"fast_map_one_frame_{datetime.now():%Y%m%d_%H%M%S_%f}"
out.mkdir()
print("Integration output:",out,flush=True)
with recover_map.devices(cfg,None,True,True) as (camera,xy,z,verify,slot):
    verify()
    xy0=xy.position_native()
    z0=z.position()
    if slot!=4 or np.max(np.abs(np.subtract(xy0,old["final_xy_mm"])))>XY_TOL_MM or abs(z0-old["final_z_um"])>Z_TOL:
        raise RuntimeError("Unexpected starting stage position or objective")
    frame=camera.fresh_frame()
    ConstantSettings().check(frame)
    for key in ("exposure_us","gain","exposure_mode","trigger_mode","width","height","color","shutter_delay_us"):
        if frame.metadata[key]!=old["initial_camera"][key]:
            raise RuntimeError(f"Unexpected camera settings: {key}")
    obj,planned,radius=prepare(cfg,source)
    mid=(np.array(cfg["frame_wh"])-1)/2
    cross=min(detect_crosses(frame.pixels,obj),key=lambda c:np.linalg.norm([c.x-mid[0],c.y-mid[1]]),default=None)
    if cross is None or np.linalg.norm([cross.x-mid[0],cross.y-mid[1]])>25:
        raise RuntimeError("Expected centered cross is missing")
    site=dict(planned[-1],x_um=xy0[0]*1000,y_um=xy0[1]*1000)
    write_json(out/"protocol.json",dict(question="How long does the actual new mapper take on one verified cross?",
              start_xy_mm=xy0,start_z_um=z0,source=str(source),
              success="Standard acceptance and verified PNG with the measured fast path. Return to the recorded starting Z.",
              failure="Preserve partial results and stop on motion or controller faults without an automatic retry."))
    result=collect(cfg,obj,[site],radius,out,camera,xy,z,verify,slot,preview=camera)
    if result["status"]=="complete":
        camera.checkpoint()
        verify()
        read_xy=xy.position_native()
        if np.max(np.abs(np.subtract(read_xy,result["final_xy_mm"])))>XY_TOL_MM:
            raise RuntimeError("Unexpected XY before return")
        try:
            restored=z.move(z0,expected_z=result["final_z_um"])
        except BaseException:
            z.abort()
            raise
        write_json(out/"restored_position.json",dict(xy_mm=xy.position_native(),z_um=restored))
summary=render(out,result,out/"products")
print("Site",result["sites"][0]["status"],"elapsed",result["sites"][0].get("elapsed_s"),
      "prior",old["sites"][-1]["elapsed_s"],"summary",summary["timing_s"],flush=True)
