"""Recheck spectral transfer with one cross, bracketed training and fixed XY registration."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt,shift

from flakefinder.history import history_path
from flakefinder.optics.calibration import edge_basis,edge_intensity
from flakefinder.optics.datasets import read_json
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.same_cross import (REFERENCE,align_xy,consensus_outline,edge_profiles,fit_edges,fit_models,
                         load_sweep,photometry,verify_identity)


RUNS = {
    440: ("155734232","155038956"),
    460: ("160444199","160052809"),
    540: ("164516853","164310649"),
    560: ("164821161",None),
    580: ("165217248",None),
    600: ("165527524","154100971"),
    620: ("165739518","154626606"),
}


def spectral_profiles(archive, band, runs, matrix, outline_reference):
    channel = 2 if band<490 else 1 if band<590 else 0
    wave = band/1000
    path = lambda run:f"2026-11-30/filter-cross50/{band}-nm/{run}/stack/stack.json"
    reference = load_sweep(archive,path(runs[0]),channel,band)
    train = np.arange(0,len(reference.z),2)
    check = np.setdiff1d(np.arange(len(reference.z)),train)
    if len(train)<4 or len(check)<2:
        raise ValueError("Insufficient heights for a held-out split")
    peak = train[np.argmax(reference.log[train])]
    focus = reference.z[peak]
    anchor = reference.images[peak].mean(axis=0)
    outline_sweep,outline_image,mask,edges = outline_reference
    verify_geometry(outline_sweep,reference)
    outline_xy,_ = align_xy(outline_image,anchor,silhouette_only=True)

    def normalized(image,xy,mask):
        registered = shift(image,-(outline_xy+xy)[::-1],order=1,mode="nearest")
        return registered/photometry(registered,mask)

    x = np.arange(-12,12.01,.5)
    orientation = [[i for i,e in enumerate(edges) if e.name.startswith(k)] for k in ("vertical","horizontal")]
    pitches = np.asarray([np.mean([np.linalg.norm(matrix@edges[i].normal_xy) for i in v]) for v in orientation])

    def profiles(sweep,indices,xy=None):
        values = [normalized(a,align_xy(anchor,a)[0] if xy is None else xy,mask)
                  for a in sweep.images[indices].mean(axis=1)]
        raw = edge_profiles(values,edges,x)
        return np.stack([np.median(raw[:,v],axis=1) for v in orientation],axis=1)

    y = profiles(reference,train)
    interior = np.asarray([normalized(a,align_xy(anchor,a)[0],mask)
                           for a in reference.images[train].mean(axis=1)])
    ratio = float(np.median(interior[:,distance_transform_edt(mask)>10]))
    fits = fit_models(reference.z[train]-focus,y,pitches,x,ratio,wavelength_um=wave,
                      models=("Nominal pupil","Fitted circular pupil","Circular + spherical"))
    sets = [("omitted heights",reference.z[check],profiles(reference,check),0.,True)]
    metadata = dict(training_run=runs[0],repeat_run=runs[1],train_z=reference.z[train].tolist(),
                    camera_dn_ratio=ratio,selection_z=reference.z[check].tolist())
    if runs[1]:
        try:
            repeat = load_sweep(archive,path(runs[1]),channel,band)
            matched = verify_identity(reference,repeat,require_matched_camera=False)
            common = np.flatnonzero((repeat.z>=reference.z[0]-.05)&(repeat.z<=reference.z[-1]+.05))
            if len(common)<=2:
                raise ValueError("Too few overlapping heights after reserving the XY reference")
            slot = int(common[np.argmin(abs(repeat.z[common]-focus))])
            xy,response = align_xy(anchor,repeat.images[slot].mean(axis=0))
            indices = common[common!=slot]
            observed = profiles(repeat,indices,xy)
            sets.append(("matched Z overlap",repeat.z[indices],observed,0.,matched))
            a,b = [s.metadata["focus"]["log_energy"]["forward"] for s in (reference,repeat)]
            metadata.update(repeat_registration_z_um=float(repeat.z[slot]),repeat_shift_xy=xy.tolist(),
                            registration_response=response,matched_camera=matched)
            if a["accepted"] and b["accepted"]:
                delta = b["z_um"]-a["z_um"]
                sets.append(("LoG-referenced overlap",repeat.z[indices],observed,delta,matched))
                metadata["repeat_minus_reference_log_um"] = delta
            else:
                metadata["relative_reference_rejected"] = "At least one archived sharpness peak was unbracketed"
        except ValueError as exc:
            metadata["repeat_rejected"] = str(exc)
    rows = []
    for split,z,measured,shift_z,matched in sets:
        for model,details in fits.items():
            na,fill,z0,phase,normal,spherical,_ = details["parameters"]
            prediction = np.stack([edge_intensity(edge_basis(wave,z-focus-z0-shift_z,na,fill,p,(x-normal)*p,
                                                            spherical=spherical,azimuth=8),ratio,phase)
                                   for p in pitches],axis=1)
            for h,a,b in zip(z,measured,prediction,strict=True):
                rows.append(dict(wavelength_nm=band,split=split,model=model,z_stage_um=h,
                                 camera_settings_match=matched,
                                 rms_relative=float(np.sqrt(np.mean((a-b)**2)))))
    metadata["fits"] = {name:dict(parameters=d["parameters"].tolist(),**d["details"]) for name,d in fits.items()}
    return rows,metadata


def verify_geometry(a,b):
    for key in ("mounting_id","stage_mm","stage_rotation_deg","objective","roi_xywh"):
        if a.metadata[key]!=b.metadata[key]:
            raise ValueError(f"Spectral outline target differs in {key}")


def summary(rows):
    results = []
    for band in sorted({r["wavelength_nm"] for r in rows}):
        source = [r for r in rows if r["wavelength_nm"]==band]
        models = sorted({r["model"] for r in source})
        medians = {split:{m:float(np.median([r["rms_relative"] for r in source if r["model"]==m and r["split"]==split]))
                          for m in models} for split in {r["split"] for r in source}}
        chosen = min(models,key=medians["omitted heights"].get)
        results.extend(dict(wavelength_nm=band,split=split,selected_on_omitted_heights=chosen,
                            nominal_rms_relative=values["Nominal pupil"],selected_rms_relative=values[chosen],
                            heights=sum(r["split"]==split and r["model"]==chosen for r in source))
                       for split,values in sorted(medians.items()))
    return results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("output",type=Path)
    args = p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    matrix = np.array(read_json(history_path(args.archive, "2026-11-30/objectives.json"))["objectives"]["50"]["pixel_to_stage_um"])
    reference = load_sweep(args.archive,REFERENCE,0)
    train = np.arange(0,len(reference.z),2)
    anchor = reference.images[train[np.argmax(reference.log[train])]].mean(axis=0)
    stack = [shift(a,-align_xy(anchor,a)[0][::-1],order=1,mode="nearest")
             for a in reference.images[train].mean(axis=1)]
    shape,mask,_ = consensus_outline(stack,2)
    outline = reference,anchor,mask,fit_edges(shape,mask)
    rows,fits,rejected = [],{},[]
    for band,runs in RUNS.items():
        try:
            out,record = spectral_profiles(args.archive,band,runs,matrix,outline)
        except ValueError as exc:
            rejected.append(dict(wavelength_nm=band,reason=str(exc)))
            print(f"{band} nm: {exc}",flush=True)
            continue
        rows.extend(out)
        fits[str(band)] = record
        print(f"{band} nm: {len(out)} scored profiles",flush=True)
    write_rows(args.output/"spectral-recheck.csv",rows)
    write_rows(args.output/"spectral-summary.csv",summary(rows))
    (args.output/"spectral-recheck.json").write_text(json.dumps(dict(fits=fits,rejected=rejected),indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
