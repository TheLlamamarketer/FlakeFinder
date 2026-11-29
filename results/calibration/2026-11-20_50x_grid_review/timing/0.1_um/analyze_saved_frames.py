"""Score the actual short-dwell frame pairs against later frames at the same Z."""
from collections import defaultdict
import json
from pathlib import Path
import statistics
import sys

import cv2
import numpy as np

from Nikon_test.calibration.crosses import CrossTracker, detect_crosses
from Nikon_test.calibration.focus import estimate_focus
from Nikon_test.calibration.focus_experiment import log_energy
from Nikon_test.calibration.map_recipe import objective_for

root=Path(sys.argv[1])
record=json.loads((root/"experiment.json").read_text(encoding="utf-8"))
if record["status"]!="complete":
    raise RuntimeError("Experiment is incomplete")
source=Path(record["source_scan"])
run=json.loads((source/"run.json").read_text(encoding="utf-8"))
obj=objective_for({**run["recipe"],"template":run["template"]},source)

def key(frame):
    return [frame["number"],frame["sdk_end_time64"]]

def image(row):
    bgr=cv2.imdecode(np.fromfile(root/row["file"],np.uint8),cv2.IMREAD_COLOR)
    return cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)

last=record["trials"][-1]
reference=image(next(f for f in last["frames"] if key(f)==last["late_keys"][0]))
expected=np.array(record["initial_cross_xy_px"])-[1184,768]
cross=min(detect_crosses(reference,obj),key=lambda c:np.linalg.norm([c.x,c.y]-expected))
if np.linalg.norm([cross.x,cross.y]-expected)>15:
    raise RuntimeError("Cross changed")
tracker=CrossTracker(reference,[cross],obj.tracking_radius_px,obj.tracking_threshold)
data=defaultdict(list)
for t in record["trials"]:
    if t["sweep"]=="return":
        continue
    frames=t["frames"]
    by_key={tuple(key(f)):f for f in frames}
    early=[by_key[tuple(k)] for k in t["early_keys"]]
    late=[by_key[tuple(k)] for k in t["late_keys"]]
    before=[f for f in frames if f["received_s"]<=t["in_range_s"]][-1]
    def score(row):
        _,roi,correlation,shift=next(tracker.extract(image(row)))
        if roi is None:
            raise RuntimeError(f"Lost cross in {row['file']}")
        return log_energy(roi,1.0)
    measured=[score(f) for f in early]
    stable=[score(f) for f in late]
    preceding=score(before)
    data[t["sweep"]].append(dict(z_um=t["actual_z_um"],target_um=t["target_um"],cycle_s=t["cycle_s"],move_s=t["move_s"],
        early=measured,late=stable,buffered=[preceding,measured[0]],buffered_vs_late_pct=100*abs(preceding/statistics.mean(stable)-1),
        early_vs_late_pct=100*abs(statistics.mean(measured)/statistics.mean(stable)-1),
        early_first_vs_late_pct=100*abs(measured[0]/statistics.mean(stable)-1),
        buffered_s=early[0]["received_s"]-t["in_range_s"]))

analysis={}
for sweep, rows in data.items():
    fits={}
    for selection in ("early","late","buffered"):
        fits[selection]=estimate_focus([r["z_um"] for r in rows for _ in (0,1)],
                                        [s for r in rows for s in r[selection]],
                                        sample_groups=[r["target_um"] for r in rows for _ in (0,1)])
    print(sweep,"median cycle/move",*[round(statistics.median(r[k] for r in rows),3) for k in ("cycle_s","move_s")])
    for name,fit in fits.items():
        print(name,fit["accepted"],round(fit["z_um"],5) if fit["z_um"] else None,
              "vs late",round(fit["z_um"]-fits["late"]["z_um"],5) if fit["z_um"] and fits["late"]["z_um"] else None,fit["flags"])
    for k in ("buffered_vs_late_pct","early_first_vs_late_pct","early_vs_late_pct","buffered_s"):
        print(k,*np.round([statistics.median(r[k] for r in rows),max(r[k] for r in rows)],3))
    analysis[sweep]=dict(fits=fits,samples=rows)
for mode in ("control","fast"):
    rows=[r for name,items in data.items() if name.startswith(mode) for r in items]
    print(mode, len(rows), "median cycle",statistics.median(r["cycle_s"] for r in rows),
          "median move",statistics.median(r["move_s"] for r in rows))
(root/"analysis.json").write_text(json.dumps(analysis,indent=2),encoding="utf-8")
