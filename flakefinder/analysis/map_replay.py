"""Exercise the mapper's 50x template, tracking and sampling on original BOLOTIN18 crops."""
from pathlib import PurePosixPath
import json
import zipfile

import cv2
import numpy as np

from flakefinder.calibration.crosses import CrossTracker, detect_crosses
from flakefinder.imaging.focus import estimate_focus
from flakefinder.workflows.focus_experiment import log_energy
from flakefinder.calibration.map_recipe import example, objective_for, window


def replay50(archive):
    cfg = example(50)
    obj = objective_for(cfg, ".")
    with zipfile.ZipFile(archive) as a:
        manifests = [n for n in a.namelist() if "181117_793429" in n and n.endswith("/stack.json")]
        if len(manifests) != 1:
            raise ValueError("Expected the archived 18:11:17 cross stack")
        path = PurePosixPath(manifests[0])
        doc = json.loads(a.read(str(path)))
        if doc["objective"] != 50 or doc["objective_slot"] != 4:
            raise ValueError("Archived objective or slot mismatch")
        def image(name):
            data = cv2.imdecode(np.frombuffer(a.read(str(path.parent/name)),np.uint8),cv2.IMREAD_COLOR)
            return cv2.cvtColor(data,cv2.COLOR_BGR2RGB)
        # Teach the tracker using an independent frame at the initial search seed.
        seed = 638.5
        ref = next(r for r in doc["frames"] if r["target_um"] == seed and r["repeat"] == 2)
        pixels = image(ref["path"])
        crosses = detect_crosses(pixels,obj)
        if len(crosses) != 1:
            raise ValueError(f"Expected one 50x reference cross, detected {len(crosses)}")
        tracker = CrossTracker(pixels,crosses,obj.tracking_radius_px,obj.tracking_threshold)
        rows = []
        for row in doc["frames"]:
            _, roi, corr, _ = next(tracker.extract(image(row["path"])))
            if roi is None:
                raise ValueError(f'Tracking lost at {row["path"]}')
            rows.append(dict(row, energy=log_energy(roi,1.), correlation=corr))

    def fit(direction, positions):
        selected = [r for r in rows if r["direction"] == direction and r["repeat"] < cfg["repeats"]
                    and any(abs(r["target_um"]-p)<1e-7 for p in positions)]
        return estimate_focus([r["z_um"] for r in selected], [r["energy"] for r in selected],
                              sample_groups=[r["target_um"] for r in selected])

    bounds = (637,640)
    coarse = fit("forward",window(seed,cfg["coarse_half_um"],cfg["coarse_step_um"],bounds))
    if not coarse["accepted"]:
        raise ValueError(f'Archive coarse peak rejected: {coarse["flags"]}')
    # Replay only heights actually imaged. Lab fine windows may start on odd 0.05 um ticks.
    seed_fine = round(coarse["z_um"]*10)/10
    fine = window(seed_fine,cfg["fine_half_um"],cfg["fine_step_um"],bounds)
    forward, reverse = fit("forward",fine), fit("reverse",fine)
    return dict(source=str(path), objective=50, tracked_frames=len(rows),
                min_tracking_correlation=min(r["correlation"] for r in rows),
                coarse=coarse, forward=forward, reverse=reverse, replay_fine_seed_um=seed_fine,
                direction_gap_um=abs(forward["z_um"]-reverse["z_um"]) if
                forward["accepted"] and reverse["accepted"] else None)
