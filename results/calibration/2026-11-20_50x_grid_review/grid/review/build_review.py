"""Preserve per-frame data and derive focus heights from the existing grid."""
from collections import defaultdict
import csv
import json
from pathlib import Path
import statistics
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from Nikon_test.calibration.focus import estimate_focus

root = Path(sys.argv[1])
run = json.loads((root/"run.json").read_text(encoding="utf-8"))
plane = json.loads((root/"products"/"summary.json").read_text(encoding="utf-8"))["plane"]
residuals = dict(zip(plane["site_ids"], plane["residuals_um"]))
dest = root/"products"/"focus_review"
dest.mkdir(exist_ok=False)
samples = defaultdict(list)
with (root/"events.jsonl").open(encoding="utf-8") as stream:
    for line in stream:
        row = json.loads(line)
        if row["kind"] == "score":
            samples[row["site"],row["phase"]].append(row)

def csv_file(name, rows):
    with (dest/name).open("x", newline="",encoding="utf-8") as output:
        writer = csv.DictWriter(output,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

per_frame = []
table = []
replays = {}
fig, axes = plt.subplots(run["recipe"]["rows"],run["recipe"]["columns"],figsize=(12,9),layout="constrained",
                         squeeze=False)
for site in run["sites"]:
    sid = site["id"]
    ax = axes[site["row"],site["column"]]
    point = dict(site=sid,original_status=site["status"],original_reason=site.get("reason",""),
                 original_accepted_um=site.get("height_um"),original_plane_residual_um=residuals.get(sid),
                 coarse_fit_um=site.get("coarse_shifted",site.get("coarse",{})).get("z_um"),
                 review_height_um=None,review_status=None,review_direction_gap_um=None)
    good_directions = {}
    replays[sid] = {}
    for phase in ("coarse","coarse_shifted","forward","reverse","verification"):
        rows=samples.get((sid,phase),[])
        counts=defaultdict(int)
        for row in rows:
            target = row["target_um"]
            counts[target] += 1
            per_frame.append(dict(site=sid,phase=phase,repeat=counts[target],target_z_um=target,
                                 measured_z_um=row["z_um"],log_energy=row["log_energy"],
                                 camera_frame=row["frame_number"],cross_correlation=row["track"],
                                 image_shift_x_px=row["shift_px"][0],image_shift_y_px=row["shift_px"][1]))
        if phase not in ("forward","reverse"):
            continue
        fit=site.get(phase,{})
        point.update({phase+"_original_sample_max_um":fit.get("sampled_z_um"),
                      phase+"_original_fit_um":fit.get("z_um") if fit.get("accepted") else None,
                      phase+"_original_flags":";".join(fit.get("flags",[])),
                      phase+"_alternating_0_um":None,phase+"_alternating_1_um":None})
        if not fit:
            continue
        ax.plot(fit["z_positions_um"],100*np.array(fit["scores"])/max(fit["scores"]),
                "o-",ms=3,label=phase)
        targets=sorted(counts)
        results=[]
        for offset in (0,1):
            subset=[row for row in rows if row["target_um"] in targets[offset::2]]
            replay=estimate_focus([s["z_um"] for s in subset],[s["log_energy"] for s in subset],
                                  sample_groups=[s["target_um"] for s in subset])
            results.append(replay)
            if replay["accepted"]:
                point[f"{phase}_alternating_{offset}_um"]=replay["z_um"]
        replays[sid][phase]=results
        if all(f["accepted"] for f in results):
            good_directions[phase]=statistics.mean(f["z_um"] for f in results)
    if len(good_directions)==2:
        point["review_direction_gap_um"]=abs(good_directions["forward"]-good_directions["reverse"])
    if site["status"]=="accepted":
        point["review_height_um"]=site["height_um"]
        point["review_status"]="verified_original"
    elif good_directions:
        point["review_height_um"]=statistics.mean(good_directions.values())
        point["review_status"]="provisional_bidirectional" if len(good_directions)==2 else "provisional_one_direction"
    else:
        point["review_status"]="no_estimate"
    original_fit=site.get("forward",{})
    if original_fit:
        ax.axvline(point["review_height_um"],color="0.23",linestyle="--",lw=1)
    ax.set_title(f"{sid}   {point['review_height_um']:.3f} um\n{point['review_status'].replace('_',' ')}",fontsize=9)
    ax.set(xlabel="Measured Z (um)",ylabel="Relative LoG score (%)")
    ax.grid(alpha=.25)
    if ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=7)
    table.append(point)
csv_file("grid_heights_review.csv",table)
csv_file("focus_scores_all_frames.csv",per_frame)
fig.savefig(dest/"grid_focus_curves.png",dpi=165)
(dest/"replay.json").write_text(json.dumps(dict(source=str(root),method="two interleaved 0.2 um subsets of the original fine sweeps",
    rows=table,replays=replays),indent=2),encoding="utf-8")
for line in table:
    print(line["site"],line["review_status"],round(line["review_height_um"],5),
          "0.2 um forward offsets:",line["forward_alternating_0_um"],line["forward_alternating_1_um"])
print(len(per_frame),"observations; output",dest)
