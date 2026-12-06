"""Replay signed cross edges from saved original RGB crops."""

import argparse
from dataclasses import dataclass,replace
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

from flakefinder.imaging.images import read_image
from flakefinder.optics.datasets import read_json
from flakefinder.optics.directional import NAMES,DirectionalModel,camera_normal_geometry,components,direction_bins
from flakefinder.optics.directional_physics import TERMS,fit,predict
from flakefinder.optics.edge_profiles import sample
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.same_cross import REFERENCE,align_xy,consensus_outline,fit_edges,photometry
from flakefinder.optics.validate import load_sweeps


CASES = {
    "white": ("objective-points/50/A0_stack/","objective-points/50/A1_stack/",1,.540),
    "540": ("164516853/","164310649/",1,.540),
    "560": ("164821161/",None,1,.560),
    "600": ("165527524/","154100971/",0,.600),
}
X = np.linspace(-2.2,2.2,111)


@dataclass
class Stack:
    sweep: object
    z: np.ndarray
    profiles: np.ndarray
    raw: np.ndarray
    singles: np.ndarray
    pixels: np.ndarray
    images: np.ndarray
    backgrounds: np.ndarray
    offset: np.ndarray
    alignment_index: int | None
    sampling: dict


def original(root,sweep,channel):
    manifest = root/sweep.record["manifest"]
    source = read_json(manifest)
    box = source["roi_xywh"]
    by_name = {Path(f["path"]).name:f for f in source["frames"]}
    pixels = []
    checked = 0
    for path in sweep.data["source_image"]:
        rgb = read_image(root/path)
        if rgb.shape!=(box[3],box[2],3) or rgb.dtype!=np.uint8:
            raise ValueError(f"{path} differs from its logged RGB24 crop")
        record = by_name[Path(path).name]
        if companion := record.get("full_frame_path"):
            full = read_image(manifest.parent/companion)
            md = record["metadata"]
            x,y,w,h = box
            if (full.shape!=(md["height"],md["width"],3) or full.dtype!=rgb.dtype
                    or not np.array_equal(full[y:y+h,x:x+w],rgb)):
                raise ValueError(f"{path} differs from those sensor pixels in its full-frame companion")
            checked += 1
        pixels.append(rgb[...,channel])
    fields = ("width","height","roi_left","roi_top","mode","color","binning")
    frame_settings = {tuple(f["metadata"].get(k) for k in fields) for f in source["frames"]}
    if len(frame_settings)!=1:
        raise ValueError(f"{sweep.record['manifest']} mixes saved sampling modes")
    sampling = dict(zip(fields,frame_settings.pop(),strict=True))
    if box[0]+box[2]>sampling["width"] or box[1]+box[3]>sampling["height"]:
        raise ValueError("The exported ROI falls outside the recorded sensor dimensions")
    sampling.update(crop_xywh=box,objective=source["objective"],full_frame_companions_checked=checked,
                    evidence="original saved crop matched logged native ROI")
    return np.asarray(pixels),sampling


def at_heights(sweep,images):
    return np.asarray([images[sweep.data["z_um"]==z].mean(axis=0) for z in sweep.heights])


def selection(z):
    return np.union1d(np.arange(0,len(z),2),[len(z)-1])


def pick(sweeps,token):
    matches = [s for s in sweeps if token in s.record["manifest"] and s.record["direction"]=="forward"]
    if len(matches)!=1:
        raise ValueError(f"Expected one forward sweep matching {token!r}, found {len(matches)}")
    return matches[0]


def extract_geometry(root,sweep,channel):
    raw,_ = original(root,sweep,channel)
    images = at_heights(sweep,raw)
    train = selection(sweep.heights)
    near = train[np.argmin(abs(sweep.heights[train]-np.median(sweep.heights)))]
    anchor = images[near]
    middle = train[abs(sweep.heights[train]-sweep.heights[near])<=1.65]
    consensus,mask,fine = consensus_outline(images[middle],2)
    edges = fit_edges(consensus,mask)
    bins = direction_bins([e.normal_xy for e in edges])
    if not np.array_equal(np.bincount(bins,minlength=4),np.full(4,2)):
        raise ValueError("The fixed contour must provide two separated edges per signed direction")
    return anchor,mask,fine,edges,bins


def sample_edges(image,edges,pitches,xy):
    moved = [replace(e,center_xy=tuple(np.array(e.center_xy)+xy)) for e in edges]
    return np.asarray([sample(image[...,None],e,X/pitch)[0][:,0]
                       for e,pitch in zip(moved,pitches,strict=True)])


def stack(root,sweep,channel,anchor,edges,pitches,reference_z,*,holdout=False):
    pixels,audit = original(root,sweep,channel)
    means = at_heights(sweep,pixels)
    candidates = np.arange(len(means)) if holdout else selection(sweep.heights)
    i = int(candidates[np.argmin(abs(sweep.heights[candidates]-reference_z))])
    xy,_ = align_xy(anchor,means[i],silhouette_only=True)
    background = np.array([photometry(img) for img in pixels])
    value = np.asarray([sample_edges(img,edges,pitches,xy) for img in pixels])
    # Keep raw DN and substrate-scaled profiles side by side. White-light
    # comparisons use green to avoid the clipped red plateau in the archive.
    clip = np.mean(value>=254.5,axis=(0,2))
    audit.update(profile_ceiling_fraction_by_edge=clip.tolist(),xy_registration_px=xy.tolist(),
                 image_offset_from_single_reserved_z_um=float(sweep.heights[i]))
    if np.any(clip>.01):
        raise ValueError("Clipping on a selected edge/channel")
    return Stack(sweep,sweep.heights,at_heights(sweep,value/background[:,None,None]),at_heights(sweep,value),
                 value/background[:,None,None],pixels,means,at_heights(sweep,background),xy,i if holdout else None,audit)


def plateaus(y):
    a = np.median(y[...,X<-1.65],axis=-1)
    b = np.median(y[...,X>1.65],axis=-1)
    return a,b,a-b


def plateau_normalized(y):
    a,b,step = plateaus(y)
    tolerance = np.maximum(.035,.25*abs(step))
    inner = abs(np.median(y[...,:5],axis=-1)-np.median(y[..., (X>-1.9)&(X<-1.65)],axis=-1))
    outer = abs(np.median(y[...,-5:],axis=-1)-np.median(y[..., (X>1.65)&(X<1.9)],axis=-1))
    usable = (abs(step)>.06)&(inner<tolerance)&(outer<tolerance)
    return (y-b[...,None])/np.where(usable,step,np.nan)[...,None]


def score_table(rows,split,model,observed,predicted,z,edges,bins,pitch,x=X):
    mask = abs(x)<=1.25
    sigma = pitch/np.diff(x)[0]
    p = np.stack([gaussian_filter1d(observed[:,j],s,order=2,axis=-1) for j,s in enumerate(sigma)],axis=1)
    q = np.stack([gaussian_filter1d(predicted[:,j],s,order=2,axis=-1) for j,s in enumerate(sigma)],axis=1)
    log_a,log_b = np.mean(p[...,mask]**2,axis=-1),np.mean(q[...,mask]**2,axis=-1)
    err = np.sqrt(np.mean((observed[...,mask]-predicted[...,mask])**2,axis=-1))
    if len(x)==len(X):
        contrast = plateaus(observed)[2]
        shape = plateau_normalized(observed)
        shape_p = plateau_normalized(predicted)
        shape_rms = np.sqrt(np.mean((shape[...,mask]-shape_p[...,mask])**2,axis=-1))
    else:
        contrast = np.full(err.shape,np.nan)
        shape_rms = np.full(err.shape,np.nan)
    log_scale = np.maximum(1e-14,np.max(log_a,axis=0))
    for i,value in enumerate(z):
        for j,e in enumerate(edges):
            rows.append(dict(split=split,model=model,edge=e.name,direction=NAMES[bins[j]],z_um=value,
                             rms_substrate=err[i,j],rms_relative_step=err[i,j]/max(abs(contrast[i,j]),.06),
                             plateau_normalized_rms=shape_rms[i,j],log_observed=log_a[i,j],log_predicted=log_b[i,j],
                             log_error_at_curve_scale=(log_b[i,j]-log_a[i,j])/log_scale[j]))


def run_pair(root,prepared,band,reference_token=None,repeat_token=None):
    sweeps = load_sweeps(prepared)
    primary,repeat,channel,wave = CASES[band]
    if reference_token:
        primary,repeat = reference_token,repeat_token
    reference = pick(sweeps,primary)
    if reference.record["objective"]!=50:
        raise ValueError("This directional replay is calibrated for the 50× objective")
    second = pick(sweeps,repeat) if repeat else None
    geometry = reference if band=="white" or reference_token else pick(sweeps,REFERENCE)
    identity = read_json(root/reference.record["manifest"])
    for candidate in (geometry,second):
        if candidate is None:
            continue
        other = read_json(root/candidate.record["manifest"])
        for key in ("mounting_id","stage_mm","stage_rotation_deg","objective","roi_xywh"):
            if identity.get(key)!=other.get(key):
                raise ValueError(f"{candidate.record['manifest']} differs from the reference in {key}")
    anchor,mask,fine,edges,bins = extract_geometry(root,geometry,0)
    matrix = np.asarray(reference.record["pixel_to_stage_um"])
    normals = np.array([e.normal_xy for e in edges])
    _,pitch = camera_normal_geometry(matrix,normals)
    z0 = float(np.median(reference.heights))
    work = stack(root,reference,channel,anchor,edges,pitch,z0)
    check = None
    if second:
        check = stack(root,second,channel,anchor,edges,pitch,z0,holdout=True)
    return work,check,edges,bins,matrix,pitch,wave,mask,fine,anchor


def comparable_scores(rows,label,split):
    table = [r for r in rows if r["model"]==label and r["split"]==split]
    return np.array([np.median([r["rms_substrate"] for r in table]),
                     np.sqrt(np.mean([r["log_error_at_curve_scale"]**2 for r in table]))])


def single_image_tests(lib,sweep,heights,scope,anchor,edges,pitch,alpha):
    rows = []
    matchers = {name:lib.joint_matcher(alpha,pitch,directional=name!="Pooled")
                for name in ("Pooled","Directional empirical")}
    for i in np.flatnonzero(np.isin(sweep.sweep.data["z_um"],heights)):
        stage_z = sweep.sweep.data["z_um"][i]
        frame = sweep.pixels[i]
        registered = None
        failure = ""
        try:
            xy,_ = align_xy(anchor,frame,silhouette_only=True)
            registered = sample_edges(frame,edges,pitch,xy)/photometry(frame)
        except ValueError as exc:
            failure = str(exc)
        for mode,profiles in (("Single-frame XY",registered),("Single-frame joint XY/Z",registered),
                              ("Sweep-level XY",sweep.singles[i])):
            for name in ("Pooled","Directional empirical"):
                base = dict(model=name,scope=scope,registration=mode,z_measured_um=stage_z,frames=1,edges=len(edges))
                if profiles is None:
                    rows.append(dict(base,z_estimated_um=None,error_um=None,accepted=False,flags=failure))
                    continue
                query = profiles[...,None]
                result = (matchers[name](query) if mode=="Single-frame joint XY/Z" else
                          lib.estimate(query,alpha,directional=name!="Pooled"))
                rows.append(dict(base,z_estimated_um=result["z_um"],error_um=result["z_um"]-stage_z,
                                 accepted=result["accepted"],flags="|".join(result["flags"]),
                                 xy_correction_px=result.get("xy_correction_px"),
                                 interval_width_um=np.ptp(result["match_interval_um"])))
    return rows


def fit_and_test(root,prepared,band,out,fitted=None,reference_token=None,repeat_token=None):
    work,check,edges,bins,matrix,pitch,wave,mask,fine,anchor = run_pair(root,prepared,band,reference_token,repeat_token)
    normals = np.array([e.normal_xy for e in edges])
    alpha = np.arctan2(*(normals[:,::-1].T))
    train = selection(work.z)
    withheld = np.setdiff1d(np.arange(len(work.z)),train)
    a = np.array([np.flatnonzero(bins==i)[0] for i in range(4)])
    b = np.array([np.flatnonzero(bins==i)[1] for i in range(4)])
    z0 = np.median(work.z)
    plateau = plateaus(work.profiles[train])
    ratio = float(np.median(plateau[0])/np.median(plateau[1]))
    pair = None
    aligned = None
    outside = np.array([],int)
    if check is not None:
        keep = (check.z>=work.z[0])&(check.z<=work.z[-1])
        outside = np.flatnonzero(~keep)
        outside = outside[outside!=check.alignment_index]
        keep[check.alignment_index] = False
        indices = np.flatnonzero(keep)
        if len(indices)>1:
            pair = indices
        peaks = [read_json(root/item.sweep.record["manifest"]).get("focus",{}).get("log_energy",{}).get("forward",{})
                 for item in (work,check)]
        if all(r.get("accepted") for r in peaks):
            change = peaks[1]["z_um"]-peaks[0]["z_um"]
            corrected = check.z-change
            indices = np.flatnonzero((corrected>=work.z[0])&(corrected<=work.z[-1]))
            indices = indices[indices!=check.alignment_index]
            if len(indices)>1:
                aligned = (indices,corrected[indices],float(change))
    parts = [
        ("held-out edges and Z",a,withheld,b),
        ("held-out edges and Z",b,withheld,a),
        ("held-out edges",a,train,b),
        ("held-out edges",b,train,a),
        ("held-out Z",np.arange(8),withheld,np.arange(8)),
    ]
    rows = []
    estimates = []

    def evaluate(split,subset,z,target,indices,model,physical=False,recorded=None):
        for label in ((model["label"],) if physical else ("Pooled","Directional empirical")):
            prediction = predict(model["parameters"],wave,z-z0,X,matrix,normals[indices],ratio) if physical else (
                model.predict(z,alpha[indices],directional=label!="Pooled")[...,0])
            score_table(rows,split,label,target,prediction,z if recorded is None else recorded,np.array(edges,dtype=object)[indices],
                        bins[indices],pitch[indices])

    for split,subset,heights,indices in parts:
        lib = DirectionalModel(X,work.z[train],work.profiles[train][:,subset,:,None],bins[subset])
        evaluate(split,subset,work.z[heights],work.profiles[heights][:,indices],indices,lib)
    if pair is not None:
        lib = DirectionalModel(X,work.z,work.profiles[...,None],bins)
        evaluate("complete repeat",np.arange(8),check.z[pair],check.profiles[pair],np.arange(8),lib)
        if aligned:
            ids,z,_ = aligned
            evaluate("repeat with LoG reference",np.arange(8),z,check.profiles[ids],np.arange(8),lib,
                     recorded=check.z[ids])
        estimates.extend(single_image_tests(lib,check,check.z[pair],"complete repeat",anchor,edges,pitch,alpha))
    lib = DirectionalModel(X,work.z[train],work.profiles[train,...,None],bins)
    estimates.extend(single_image_tests(lib,work,work.z[withheld],"held-out Z",anchor,edges,pitch,alpha))
    fits = {}
    saved = {}
    if fitted:
        old = read_json(fitted)
        if (old["reference"]!=work.sweep.record["sweep"] or old["training_z_um"]!=work.z[train].tolist()
                or not np.allclose(old["matrix"],matrix) or not np.isclose(old["material_ratio"],ratio)):
            raise ValueError("The saved fit differs from this geometry, dataset or training split")
        saved = old["models"] if old.get("directional_geometry")=="fixed to A per split" else {"A":old["models"]["A"]}

    def fit_case(label,terms,parents=None):
        fits[label] = {}
        for name,subset in (("all",np.arange(8)),("first",a),("second",b)):
            bas = fits["A"][name]["parameters"] if label!="A" else None
            if parents:
                bas = dict(bas,**{t:fits[p][name]["parameters"][t] for p in parents for t in TERMS[p]})
            result = saved.get(label,{}).get(name)
            if result is None:
                fixed = {k:bas[k] for k in ("outline_um","dx_camera_px","dy_camera_px")} if bas else None
                result = fit(wave,work.z[train]-z0,X[::2],matrix,normals[subset],
                             work.profiles[train][:,subset,::2],ratio,terms,baseline=bas,fixed=fixed)
            fits[label][name] = result
            model = dict(label=label,parameters=result["parameters"])
            for split,used,heights,indices in parts:
                if np.array_equal(used,subset):
                    evaluate(split,subset,work.z[heights],work.profiles[heights][:,indices],indices,model,True)
            if name=="all" and pair is not None:
                evaluate("complete repeat",subset,check.z[pair],check.profiles[pair],subset,model,True)
            if name=="all" and len(outside):
                evaluate("repeat outside support",subset,check.z[outside],check.profiles[outside],subset,model,True)
            if name=="all" and aligned:
                ids,z,_ = aligned
                evaluate("repeat with LoG reference",subset,z,check.profiles[ids],subset,model,True,recorded=check.z[ids])
        print(f"{band}: fitted {label}",flush=True)

    for label,terms in TERMS.items():
        fit_case(label,terms)
    splits = ["held-out edges and Z","held-out Z"]
    if pair is not None:
        splits.append("complete repeat")
    qualifying = [label for label in ("B","C","D") if all(
        np.all(comparable_scores(rows,label,split)<.95*comparable_scores(rows,"A",split)) for split in splits)]
    if len(qualifying)>=2:
        fit_case("E",tuple(t for label in qualifying for t in TERMS[label]),qualifying)
    write_rows(out/"metrics.csv",rows)
    write_rows(out/"defocus.csv",estimates)
    d,f,s = plateaus(work.profiles)
    plateau = plateau_normalized(work.profiles)
    pack = dict(x_um=X,z_um=work.z,normal_xy=normals,bins=bins,edge_names=[e.name for e in edges],
                profiles_dn=work.raw,profiles_substrate=work.profiles,profiles_plateau=plateau,
                components_substrate=components(work.profiles[...,None],bins)[...,0],
                components_plateau=components(plateau[...,None],bins)[...,0],
                interior=d,exterior=f,material_step=s,mask=mask,fine=fine,anchor=anchor)
    np.savez_compressed(out/"profiles.npz",**pack)
    info = dict(band=band,wavelength_used_um=wave,wavelength_is_proxy=band=="white",matrix=matrix.tolist(),
                common_focus_coordinate_origin_um=float(z0),material_ratio=ratio,reference=work.sweep.record["sweep"],
                repeat=check.sweep.record["sweep"] if check else None,sampling=work.sampling,
                repeat_sampling=check.sampling if check else None,models=fits,
                combined_gate="At least two variants reduce both RMS and LoG by 5% on each primary split",
                directional_geometry="fixed to A per split",
                combined_qualifiers=qualifying,repeat_log_offset_um=aligned[2] if aligned else None,
                reference_token=reference_token,repeat_token=repeat_token,
                training_z_um=work.z[train].tolist(),omitted_z_um=work.z[withheld].tolist(),
                repeat_scored_z_um=check.z[pair].tolist() if pair is not None else [])
    (out/"fit.json").write_text(json.dumps(info,indent=2),encoding="utf-8")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("prepared",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--band",choices=CASES,required=True)
    p.add_argument("--reuse-fit",type=Path,help="Re-score a saved fit against the same archive and calibration split")
    p.add_argument("--reference",help="Unique manifest substring for a new calibration sweep")
    p.add_argument("--repeat",help="Unique manifest substring for its independent repeat")
    args = p.parse_args(argv)
    if args.repeat and not args.reference:
        p.error("--repeat requires --reference")
    args.output.mkdir(parents=True,exist_ok=False)
    fit_and_test(args.archive,args.prepared,args.band,args.output,args.reuse_fit,args.reference,args.repeat)


if __name__=="__main__":
    main()
