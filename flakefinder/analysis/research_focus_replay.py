"""Replay archived December 7 cross transfer images and rejected live probes."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from flakefinder.analysis.optical_research import recorded_image
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics import research_autofocus as autofocus
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.research_physical import shadow


def read(path):
    return json.loads(path.read_bytes())


def optical_context(metadata):
    # Both transfer experiments left the verified aperture/cassette at the
    # 2 mm brightfield training setup. Metadata is taken from each PNG/header.
    return dict(objective=50,optics=dict(observation_mode=1,aperture_mm=2.,cassette_position=1),
                reference_metadata=metadata)


def read_metadata(path):
    with Image.open(path) as image:
        return json.loads(image.info["Description"])


def inputs(root):
    neighbor = read(root/"neighbor-tests/transfer-live.json")
    for site in neighbor["sites"]:
        label = site["label"]
        folder = root/"neighbor-tests"/label
        z_ref = site["reference_um"]
        for frame in read(folder/"reference/stack.json")["frames"]:
            yield ("reference-stack",label,recorded_image(folder/"reference",frame),
                   frame["z_um"]-z_ref,frame["metadata"],None)
        for i,trial in enumerate(site["trials"]):
            extra = trial["models"]["frozen"]["status"]
            for j,z in enumerate(trial["probe_z_um"],1):
                path = folder/f"{'-1' if i==0 else '+1'}-probe-{j}.png"
                yield ("failed-live-transfer",label,path,z-z_ref,read_metadata(path),extra)
    measured = read(root/"plus-minus-10um/result.json")
    post = read(root/"plus-minus-10um/post-test-focus/stack.json")["focus"]["log_energy"]
    reference = np.mean([post[d]["z_um"] for d in ("forward","reverse") if post[d]["accepted"]])
    for probe in measured["probes"]:
        path = root/"plus-minus-10um"/f"{probe['label']}.png"
        mode = "outside-range" if abs(probe["defocus_um"])>1 else "local-control"
        yield (mode,"original-cross",path,probe["pose"]["z_um"]-reference,read_metadata(path),
               "accepted" if probe["models"]["directional"]["accepted"] else "rejected")


def replay(root,out):
    out.mkdir(parents=True,exist_ok=False)
    frozen = autofocus.load_calibration()
    rows=[]
    for group,site,path,truth,md,previous in inputs(root):
        raw = read_image(path)
        # Far probes retain the full sensor. The calibrated cross ROI is central.
        if raw.shape[:2]!=(512,512):
            y,x = (np.array(raw.shape[:2])-512)//2
            raw=raw[y:y+512,x:x+512]
        context=optical_context(md)
        estimates=autofocus.estimate(raw,context,frozen)
        try:
            estimates["physical-shadow"] = shadow(raw,context,frozen)
        except (ValueError,OSError) as exc:
            estimates["physical-shadow"] = dict(accepted=False,flags=[str(exc)])
        try:
            from flakefinder.optics.research_calibration import gold_shadow
            estimates["physical-gold-shadow"] = gold_shadow(raw,context,frozen)
        except (ValueError,OSError) as exc:
            estimates["physical-gold-shadow"] = dict(accepted=False,flags=[str(exc)])
        for model,fit in estimates.items():
            value=fit.get("z_um")
            channel_rms = fit.get("rms_rgb_normalized", [None]*3)
            rows.append(dict(group=group,site=site,source=path.relative_to(root).as_posix(),model=model,
                             true_relative_z_um=float(truth),estimate_um=value,accepted=fit["accepted"],
                             absolute_error_um=None if value is None else abs(value-truth),
                             flags="; ".join(fit["flags"]),weights_rgb=fit.get("weights_rgb"),
                             rms_r=channel_rms[0], rms_g=channel_rms[1], rms_b=channel_rms[2],
                             prior_live_trial=previous))
    write_rows(out/"measurements.csv",rows)
    summary=[]
    for cohort,filter_row in (
            ("B/C stacks, calibrated range", lambda r:r["group"]=="reference-stack" and abs(r["true_relative_z_um"])<=.65),
            ("Failed B/C live probes",lambda r:r["group"]=="failed-live-transfer"),
            ("Far probes",lambda r:r["group"]=="outside-range")):
        for model in sorted({r["model"] for r in rows}):
            selected=[r for r in rows if r["model"]==model and filter_row(r)]
            accepted=[r["absolute_error_um"] for r in selected if r["accepted"]]
            available=[r["absolute_error_um"] for r in selected if r["estimate_um"] is not None]
            channel_rms = {}
            for channel in "rgb":
                key = f"rms_{channel}"
                scores = [row[key] for row in selected if row[key] is not None]
                channel_rms[f"mean_{key}"] = float(np.mean(scores)) if scores else None
            summary.append(dict(cohort=cohort,model=model,count=len(selected),rejected=len(selected)-len(accepted),
                rejection_rate=1-len(accepted)/len(selected),
                accepted_mae_um=float(np.mean(accepted)) if accepted else None,
                all_predictions_mae_um=float(np.mean(available)) if available else None,
                out_of_range_accepted=sum(abs(r["true_relative_z_um"])>.65 and r["accepted"] for r in selected),
                **channel_rms))
    write_rows(out/"summary.csv",summary)
    write_json(out/"summary.json",summary)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path,help="Archived signed-defocus directory")
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    replay(args.archive,args.output)


if __name__=="__main__":
    main()
