"""Replay fewer samples through the production bidirectional focus fitter."""
import argparse
from pathlib import Path

import numpy as np

from flakefinder.imaging.images import write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.focus_experiment import summarize
from flakefinder.workflows.optical_research import focus_height, read


def outcome(journal, fit):
    try:
        return focus_height(dict(journal,focus=fit))
    except RuntimeError:
        return None


def replay(root, output):
    rows = []
    for path in sorted(root.glob("layers/*/*/reference/stack.json")):
        j = read(path)
        if j["status"]!="complete" or j.get("objective")!=20:
            continue
        full = outcome(j,j["focus"])
        all_frames = j["frames"]
        grid = sorted({f["target_um"] for f in all_frames})
        for stride,repeats in ((1,2),(1,1),(2,2),(2,1)):
            chosen = [f for f in all_frames
                      if f["target_um"] in grid[::stride] and f.get("repeat",0)<repeats]
            if repeats==1:
                chosen = [{k:v for k,v in f.items() if not k.startswith("combined_")} for f in chosen]
            selected = outcome(j,summarize(chosen,require_five=True))
            # Time already logged per frame covers moves, acquisition and scoring.
            # Skipped positions change travel/settling, so this is a replay estimate.
            timing = sum(f.get("acquire_readback_s",0)+f.get("score_s",0) for f in chosen)
            prev = None
            for f in chosen:
                key = (f["direction"],f["target_um"])
                if key != prev:
                    timing += f.get("move_settle_s",0)
                    prev = key
            rows.append(dict(site=path.parents[2].name,step=path.parents[1].name,
                crop=j["roi_xywh"],stride=stride,repeats=repeats,frames=len(chosen),
                accepted=selected is not None,full_um=full,replay_um=selected,
                absolute_difference_um=abs(selected-full) if selected is not None and full is not None else None,
                full_elapsed_s=j.get("elapsed_s"),retained_operation_s=timing))
    output.mkdir(parents=True,exist_ok=True)
    write_rows(output/"focus-brackets.csv",rows)
    summary = []
    for stride,repeats in ((1,2),(1,1),(2,2),(2,1)):
        for roi in ("all","1024_crop"):
            cases = [r for r in rows if (r["stride"],r["repeats"])==(stride,repeats)
                     and (roi=="all" or r["crop"][2:]==[1024,1024])]
            paired = [r["absolute_difference_um"] for r in cases if r["absolute_difference_um"] is not None]
            summary.append(dict(stride=stride,repeats=repeats,roi=roi,count=len(cases),
                rejected=sum(not r["accepted"] for r in cases),
                rescued_full_rejection=sum(r["accepted"] and r["full_um"] is None for r in cases),
                median_delta_um=float(np.median(paired)) if paired else None,
                max_delta_um=max(paired,default=None),
                retained_operation_s=float(np.median([r["retained_operation_s"] for r in cases])) if cases else None))
    write_json(output/"focus-brackets.json",summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    replay(args.archive,args.output)


if __name__=="__main__":
    main()
