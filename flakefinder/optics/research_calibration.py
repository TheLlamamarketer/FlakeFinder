"""Progressive straight-edge calibration and material-assumption checks.

The aperture reference and the older joint fit remain frozen comparators.
"""
import argparse
from functools import lru_cache
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from scipy.optimize import least_squares, minimize_scalar

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import write_json
from flakefinder.optics import research_physical as legacy
from flakefinder.optics.directional import camera_normal_geometry
from flakefinder.optics.directional_physics import material_edge_from_angles
from flakefinder.optics.fresnel import gold_cross_pair
from flakefinder.optics.prepare import write_rows

BASELINE = dict(na=.49818, fill_2mm=.61987, green_phase_rad=1.78374, focus_um=-.00606,
                contour_um=.21501, chromatic_um_per_um=0., filtered_fill=.61987)
PHASE_COMPARISON = dict(R=-1.676, G=1.850, B=.873)
OPTICS = {"na":(.40,.64), "fill_2mm":(.25,.79), "focus_um":(-.35,.35),
          "contour_um":(-.1,.4), "green_phase_rad":(-np.pi,np.pi)}
MATERIAL = {"gold_um":(.008,.130), "oxide_um":(0.,.350)}
X = np.arange(-25.,26.)
CROSS_PRIOR = legacy.ASSETS/"research-physical-gold-dec11.json"
APERTURES = (("aperture-1.2mm",1.2,"fit"),("aperture-1.6mm",1.6,"aperture-holdout"),
             ("aperture-2mm",2.,"fit"),("matched-exposure/aperture-2mm",2.,"visit-holdout"),
             ("matched-exposure/aperture-2.4mm",2.4,"fit"))


def masked_rms(error):
    return float(np.sqrt(np.nanmean(error**2)))


def measured_visit(name, split, aperture, wave, channel, z, x, normals, signal):
    if np.isfinite(signal).sum() < 3*4*len(x):
        return None
    with np.errstate(invalid="ignore"):
        per_frame = np.median(signal[...,:8],axis=-1)
    ratios = np.array([np.nanmedian(v) if np.isfinite(v).any() else 1. for v in per_frame.T])
    return legacy.Visit(name,split,aperture,wave,channel,z,x,normals,signal,ratios)


def recorded_white(archive,prefix,aperture,split,channels):
    record = json.loads(archive.read(prefix+"/stack.json"))
    focus = record["focus"]["log_energy"]
    with np.load(io.BytesIO(archive.read(prefix+"/rgb-edge-profiles.npz")),allow_pickle=False) as a:
        direction = a["direction"]
        good = np.isin(direction,[d for d in ("forward","reverse") if focus[d]["accepted"]])
        if not good.any():
            return []
        origin = np.array([focus[d]["z_um"] for d in direction[good]])
        z = a["z_um"][good]-origin
        raw,clips = a["rgb_dn"][good],a["clipped_fraction"][good]
        out = []
        for c in channels:
            signal = legacy.port_normalized(raw[...,c])
            signal[clips[...,c]>=.01] = np.nan
            visit = measured_visit(prefix,split,aperture,legacy.WAVES[c],"RGB"[c],
                                   z,a["distance_camera_px"],a["camera_normal_xy"],signal)
            if visit:
                out.append(visit)
        return out


def recorded_filters(history):
    from flakefinder.analysis.optical_research import recorded_image
    from flakefinder.imaging.images import read_image
    from flakefinder.optics.edge_profiles import cross_edges, sample

    out = []
    for band,label,channel,split in ((540,"540-nm/164516853","G","fit"),
          (560,"560-nm/164821161","G","fit"),(600,"600-nm/165527524","R","filter-and-site-holdout")):
        folder = history/"2026-11-30/filter-cross50"/label/"stack"
        journal = folder/"stack.json"
        if not journal.is_file():
            continue
        stack = json.loads(journal.read_bytes())
        fits = stack["focus"]["log_energy"]
        frames = [f for f in stack["frames"] if fits[f["direction"]]["accepted"]]
        if not frames:
            continue
        c = "RGB".index(channel)
        relative = np.array([f["z_um"]-fits[f["direction"]]["z_um"] for f in frames])
        anchor = read_image(recorded_image(folder,frames[int(np.argmin(abs(relative)))]))
        edges = cross_edges(anchor,channel=c)
        if len(edges)<4:
            continue
        profiles,clips = [],[]
        for frame in frames:
            image = read_image(recorded_image(folder,frame))
            values,clip = zip(*(sample(image[...,c:c+1],e,X) for e in edges),strict=True)
            profiles.append(np.asarray(values)[...,0])
            clips.append(np.asarray(clip)[...,0])
        signal = legacy.port_normalized(np.asarray(profiles))
        signal[np.asarray(clips)>=.01] = np.nan
        visit = measured_visit(label,split,None,band/1000,channel,relative,X,
                               np.asarray([e.normal_xy for e in edges]),signal)
        if visit:
            out.append(visit)
    return out


def visits_from(source,history,max_rotations=None):
    matrix = np.asarray(json.loads((history/"2026-11-30/objectives.json").read_bytes())
                        ["objectives"]["50"]["pixel_to_stage_um"])
    prefix = "optical/2026-12-07/"
    with ZipFile(source) as archive:
        keys = set(archive.namelist())
        aperture = [v for path,opening,split in APERTURES
                    for v in recorded_white(archive,prefix+"aperture/"+path,opening,split,range(3))]
        rotation = []
        angles = range(0,181,10) if max_rotations is None else max_rotations
        for angle in angles:
            label = "000-start" if angle==0 else f"{angle:03d}"
            key = prefix+"rotation/"+label
            if key+"/adaptive-followup/rgb-edge-profiles.npz" in keys:
                key += "/adaptive-followup"
            if key+"/rgb-edge-profiles.npz" not in keys:
                continue
            split = "orientation-holdout" if angle%90 in (20,40) else "visit-holdout" if angle>=90 else "fit"
            rotation.extend(recorded_white(archive,key,2.,split,[1]))
        filtered = recorded_filters(history)
    independent = legacy.site_holdouts(history)
    return aperture,rotation,filtered,independent,matrix


def reproduce(source, history, out):
    visits,matrix = legacy.load_inputs(source,history)
    previous = json.loads(legacy.FIT_FILE.read_bytes())["parameters"]
    train = [v for v in visits if "/aperture/aperture-2mm" in v.name]
    diagnostic = {}
    for visit in train:
        def score(phase):
            return masked_rms(legacy.predict(BASELINE,visit,matrix,phase_rad=phase)-visit.observed)
        grid = np.linspace(-np.pi,np.pi,49)
        ix = np.argmin([score(p) for p in grid])
        low,high = grid[max(ix-1,0)],grid[min(ix+1,len(grid)-1)]
        diagnostic[visit.channel] = float(minimize_scalar(score,bounds=(low,high),method="bounded").x)
    rows=[]
    for visit in visits:
        if "/aperture/" not in visit.name:
            continue
        row=dict(visit=visit.name,channel=visit.channel, aperture_mm=visit.aperture,split=visit.split)
        for label,p,phase in (("old_joint",previous,None),("aperture_baseline",BASELINE,None),
                ("specified_effective_phase",BASELINE,PHASE_COMPARISON[visit.channel]),
                ("refit_effective_phase",BASELINE,diagnostic.get(visit.channel))):
            row[label+"_rms"] = masked_rms(legacy.predict(p,visit,matrix,phase_rad=phase)-visit.observed)
        rows.append(row)
    write_rows(out/"historical-grid-reproduction.csv",rows)
    write_json(out/"historical-parameters.json",dict(aperture_baseline=BASELINE,old_joint=previous,
               diagnostic_phases_given=PHASE_COMPARISON,diagnostic_phases_reproduced=diagnostic))
    return rows


def optical_fit(visits,matrix,max_evaluations):
    keys = list(OPTICS)
    low,high = np.asarray(list(OPTICS.values())).T
    def residual(values):
        p = {**BASELINE,**dict(zip(keys,values,strict=True))}
        return np.concatenate([error[np.isfinite(error)]/np.sqrt(np.isfinite(error).sum())
             for v in visits for error in [legacy.predict(p,v,matrix,phase_rad=p["green_phase_rad"],azimuth=6)-v.observed]])
    def jac(x):
        zero = residual(x)
        delta = np.where(x+.0005<=high,.0005,-.0005)
        return np.column_stack([(residual(x+e)-zero)/h for e,h in zip(np.diag(delta),delta,strict=True)])
    priors = [BASELINE, {**BASELINE,"na":.56,"fill_2mm":.48,"green_phase_rad":1.5},
              {**BASELINE,"na":.47,"fill_2mm":.72,"green_phase_rad":-1.8,"contour_um":.08}]
    fits = [least_squares(residual,[start[k] for k in keys],jac=jac,bounds=(low,high),
                          max_nfev=max_evaluations,ftol=.002,xtol=.002,x_scale="jac") for start in priors]
    best = min(fits,key=lambda result:result.cost)
    return {**BASELINE,**dict(zip(keys,best.x,strict=True))},dict(
        bounds=OPTICS,starts=priors,costs=[f.cost for f in fits],nfev=[f.nfev for f in fits],
        converged=bool(best.success), active_bounds=best.active_mask.tolist(),message=best.message)


def spectral_terms(visits,optics,matrix,responses):
    result=[]
    for v in visits:
        # A filter replay can have a measured sweep under its own nominal wavelength.
        band = "broadband" if v.aperture is not None else f"{round(v.wave*1000)}-nm"
        if band in responses:
            waves,weights,method = legacy.spectral_weights(band,responses)
            weights = weights[:,"RGB".index(v.channel)]
        else:
            waves,weights,method = [v.wave],[1.],"Effective wavelength proxy"
        _,pitch = camera_normal_geometry(matrix,v.normals)
        pad = max(4,int(np.ceil(abs(optics["contour_um"])/pitch.min()))+1)
        support = np.arange(v.x[0]-pad,v.x[-1]+pad+1)
        prepared=[(float(w),float(weight),legacy.optical_terms(optics,float(w),v.aperture,v.z,support,
                  matrix,v.normals,angle_resolved=True,azimuth=8))
                  for w,weight in zip(waves,weights,strict=True) if weight>0]
        if not prepared:
            raise ValueError(f"No measured spectral response for {band}/{v.channel}")
        grids = v.x[None,:]-optics["contour_um"]/pitch[:,None]
        result.append((v,prepared,grids,support,method))
    return result


@lru_cache(maxsize=16384)
def reflect_at(wave,gold,oxide,angle,pol):
    return gold_cross_pair(wave,gold,oxide,transverse_na=angle,polarization=pol)


def physical_prediction(row,gold,oxide):
    _,terms,grids,support,_ = row
    signal,background = 0.,0.
    for wave,weight,basis in terms:
        a,b = material_edge_from_angles(basis,
            lambda angle,pol:reflect_at(wave,gold,oxide,round(float(angle),10),pol),normalize=False)
        signal = signal+weight*a
        background = background+weight*b
    normalized = signal/background[:,None,None]
    return np.stack([[np.interp(grid,support,c) for c in curve]
                     for grid,curve in zip(grids,normalized.swapaxes(0,1),strict=True)],axis=1)


def cross_profiles(profile,z,x,edges,context, *, spectral_responses=None):
    """Apply the reported candidate gold stack without fitting the new image."""
    params = json.loads(CROSS_PRIOR.read_bytes())
    optics = params["optics"]
    gold,oxide = (params["material"][key] for key in ("gold_um","oxide_um"))
    waves,weights,_ = legacy.spectral_weights(context["illumination"], spectral_responses)
    matrix = np.asarray(params["matrix_um_per_px"])
    normals = np.asarray([e.normal_xy for e in edges])
    absolute = np.empty(profile.shape,dtype=float)
    for channel in range(3):
        data = profile[...,channel]
        outside = np.median(data[...,-8:],axis=-1,keepdims=True)
        visit = legacy.Visit("new-cross","holdout",context["optics"]["aperture_mm"],.540,
                             "RGB"[channel],z,x,normals,data,np.ones(len(edges)))
        # Calibration and prediction use the same normalized source-angle Fresnel propagation.
        _,pitch = camera_normal_geometry(matrix,normals)
        pad = max(4,int(np.ceil(abs(optics["contour_um"])/pitch.min()))+1)
        support = np.arange(x[0]-pad,x[-1]+pad+1,.5)
        prepared = [(float(w),float(weight),legacy.optical_terms(optics,float(w),visit.aperture,z,support,
                     matrix,normals,angle_resolved=True))
                    for w,weight in zip(waves,weights[:,channel],strict=True) if weight>0]
        row = visit,prepared,x[None,:]-optics["contour_um"]/pitch[:,None],support,""
        absolute[...,channel] = physical_prediction(row,gold,oxide)*outside
    low = np.median(absolute[...,-8:,:],axis=-2,keepdims=True)
    predicted_step = np.median(absolute[...,:8,:],axis=-2,keepdims=True)-low
    substrate = np.median(profile[...,-8:,:],axis=-2,keepdims=True)
    measured_step = np.median(profile[...,:8,:],axis=-2,keepdims=True)-substrate
    conditional = substrate+(absolute-low)*measured_step/np.where(abs(predicted_step)>.2,predicted_step,np.nan)
    return absolute,conditional


def candidate_stack_seeds(green_visits, phase):
    """Seed each oxide-interference branch by its complex green reflection."""
    ratio = np.median(np.concatenate([v.ratio for v in green_visits]))
    target = np.sqrt(ratio)*np.exp(1j*phase)
    ranked = []
    for gold in np.linspace(.009,.129,32):
        for oxide in np.linspace(.002,.348,91):
            background,covered = gold_cross_pair(.540,gold,oxide)
            ranked.append((abs(covered/background-target),gold,oxide))
    selected = []
    for _,gold,oxide in sorted(ranked):
        if all(np.hypot((gold-a)/.015,(oxide-b)/.035)>1 for a,b in selected):
            selected.append((float(gold),float(oxide)))
        if len(selected)==3:
            break
    return selected


def gold_shadow(pixels,context,calibration):
    from types import SimpleNamespace
    from scipy.interpolate import PchipInterpolator
    from flakefinder.optics import research_autofocus as autofocus
    issue = autofocus.incompatibility(context,calibration)
    if issue:
        return dict(accepted=False,flags=[issue])
    params = json.loads(CROSS_PRIOR.read_bytes())
    raw,angles = autofocus.query_geometry(pixels,calibration["x"])
    measured,_ = autofocus.normalize(raw,"step")
    x,z = calibration["x"],np.linspace(-.65,.65,27)
    normals = np.column_stack((np.cos(angles),np.sin(angles)))
    v = legacy.Visit("gold-shadow","shadow",2.,.540,"G",z,x,normals,None,None)
    row, = spectral_terms([v],params["optics"],np.asarray(params["matrix_um_per_px"]),{})
    knots = physical_prediction(row,params["material"]["gold_um"],params["material"]["oxide_um"])
    contrast = knots-np.median(knots[...,-9:],axis=-1,keepdims=True)
    amplitude = np.median(contrast[...,:9],axis=-1,keepdims=True)
    if np.any(abs(amplitude)<=.01):
        return dict(accepted=False,flags=["Gold Fresnel shadow contrast too small"])
    curve=PchipInterpolator(z,contrast/amplitude,axis=0)
    library=SimpleNamespace(x=x,z=z,predict=lambda query,_:curve(query)[...,None])
    grid,loss,xy=autofocus.loss_curve(library,measured,angles)
    i,fit=autofocus.assess(grid,loss,autofocus.noise_estimate(measured),.095)
    fit["xy_correction_px"]=xy[i].tolist()
    fit["accepted"]=False
    fit["flags"].append("gold_fresnel_shadow_only")
    return fit


def material_fit(rows, start, max_evaluations, physical_seeds):
    bounds=np.asarray(list(MATERIAL.values())).T
    def residual(params):
        return np.concatenate([e[np.isfinite(e)]/np.sqrt(np.isfinite(e).sum())
            for row in rows for e in [physical_prediction(row,*params)-row[0].observed]])
    starts = [*physical_seeds,(.025,.045),(.05,.09),(.085,.17),(.11,.275)]
    if start is not None:
        starts.insert(0,start)
    fits = [least_squares(residual,seed,bounds=bounds,max_nfev=max_evaluations,
                         diff_step=.001,ftol=.001,xtol=.001,x_scale="jac") for seed in starts]
    best = min(fits,key=lambda r:r.cost)
    return best.x,dict(bounds=MATERIAL,starts=[list(seed) for seed in starts],costs=[r.cost for r in fits],
                       parameters=dict(zip(MATERIAL,best.x,strict=True)),nfev=[r.nfev for r in fits],
                       converged=bool(best.success),active_bounds=best.active_mask.tolist(),message=best.message)


def broadband_sensitivity(visits,optics,material,matrix,out):
    """Compare hypothetical passbands, with the green-trained model frozen."""
    wavelengths=np.linspace(.415,.705,13)
    rows=[]
    for width in (0.,.025,.045):
        response = {}
        if width:
            rgb = np.exp(-.5*((wavelengths[:,None]-np.asarray(legacy.WAVES))/width)**2)
            response["broadband"] = dict(wavelength_um=wavelengths,filter_transmission=np.ones(len(wavelengths)),
                                         lamp_spectrum=np.ones(len(wavelengths)),rgb_response=rgb)
        for row in spectral_terms(visits,optics,matrix,response):
            v=row[0]
            rows.append(dict(visit=v.name,channel=v.channel,candidate_band_sigma_um=width,
                             model_rms=masked_rms(physical_prediction(row,*material)-v.observed),
                             scope="Hypothetical sensitivity only; no measured spectra"))
    write_rows(out/"broadband-passband-sensitivity.csv",rows)


def run(source,history,out,responses,max_evaluations):
    out.mkdir(parents=True,exist_ok=False)
    reproduce(source,history,out)
    aperture,rotation,narrow,independent,matrix = visits_from(source,history)
    green = [v for v in aperture if v.channel=="G"]
    colors = [v for v in aperture if v.channel!="G"]
    optic,detail = optical_fit([v for v in green if v.split=="fit"],matrix,max_evaluations)
    write_json(out/"green-optics.json",dict(parameters=optic,**detail))
    items = [*green,*rotation,*narrow,*colors,*independent]
    write_json(out/"geometry-and-inputs.json",dict(
        verified="Straight, patterned cross edges on an adjacent reflective substrate. Measured 50x pixel matrix.",
        gold_thickness="Unknown",adhesion="Unknown material and thickness. Candidate fit assumes no adhesion.",
        oxide_thickness="Unknown on the cross chip. The WSe2 specimen oxide value does not apply.",
        filter_aperture="Unrecorded on the November filtered cross. Uses aperture-fit 2 mm source-fill proxy.",
        modeled_stack="Air / candidate thin Au / candidate SiO2 / Si. The cross chip substrate stack is unverified.",
        matrix_um_per_px=matrix.tolist(),source=str(source),history=str(history),
        visits=[dict(name=v.name,channel=v.channel,split=v.split,aperture_mm=v.aperture,
                     measured_heights=len(v.z),individual_edges=len(v.normals),valid_samples=int(np.isfinite(v.observed).sum()))
                for v in items]))
    steps = (("green-aperture",green),("plus-rotation",rotation),("plus-narrowband",narrow),
             ("plus-broadband-rb",colors))
    packed = spectral_terms(items,optic,matrix,responses)
    trained = set()
    stages, records, scores = [], [], []
    for v in green:
        baseline = legacy.predict(BASELINE,v,matrix,phase_rad=BASELINE["green_phase_rad"])
        updated = legacy.predict(optic,v,matrix,phase_rad=optic["green_phase_rad"])
        print(v.name, "full-stack green baseline/new", masked_rms(baseline-v.observed),
              masked_rms(updated-v.observed), flush=True)
    material = None
    physical_seeds = candidate_stack_seeds([v for v in green if v.split=="fit"],optic["green_phase_rad"])
    for stage, group in steps:
        trained.update(id(v) for v in group if v.split=="fit")
        material, fit = material_fit([row for row in packed if id(row[0]) in trained],material,max_evaluations,physical_seeds)
        stages.append(dict(stage=stage,**fit))
        write_json(out/"progressive-fits.json",stages)
        if stage == "green-aperture":
            write_json(out/"gold-shadow-model.json",dict(optics=optic,material=fit["parameters"],
                       matrix_um_per_px=matrix.tolist(),stage=stage,
                       use="Unverified Au/oxide specimen hypothesis, frozen on green aperture training only"))
            sensitivity = []
            for fill in (.35,.50,BASELINE["filtered_fill"],.80):
                for row in spectral_terms(narrow,{**optic,"filtered_fill":fill},matrix,responses):
                    v = row[0]
                    sensitivity.append(dict(visit=v.name,channel=v.channel,split=v.split,candidate_fill=fill,
                                            rms=masked_rms(physical_prediction(row,*material)-v.observed)))
            write_rows(out/"filter-fill-sensitivity.csv",sensitivity)
            broadband_sensitivity([v for v in aperture if v.split=="aperture-holdout"],optic,material,matrix,out)
        folder=out/stage
        folder.mkdir()
        for i,row in enumerate(packed):
            v,_,_,_,method = row
            model=physical_prediction(row,*material)
            outside=np.median(model[...,-8:],axis=-1,keepdims=True)
            contrast=np.median(model[...,:8],axis=-1,keepdims=True)-outside
            conditional=1+(model-outside)*(v.ratio[None,:,None]-1)/np.where(abs(contrast)>.005,contrast,np.nan)
            score=dict(stage=stage,visit=v.name,channel=v.channel,split=v.split,aperture_mm=v.aperture,
                       spectral_method=method,
                       accepted_heights=len(v.z),edges=len(v.normals),rms_fresnel=masked_rms(model-v.observed),
                       rms_measured_plateau=masked_rms(conditional-v.observed) if np.isfinite(conditional-v.observed).any() else None)
            if v.channel=="G" and v.aperture is not None:
                score["rms_green_effective"]=masked_rms(legacy.predict(optic,v,matrix,phase_rad=optic["green_phase_rad"])-v.observed)
            scores.append(score)
            np.savez_compressed(folder/f"{i:03d}.npz",observed=v.observed,predicted=model,conditional=conditional,
                                z_um=v.z,distance_px=v.x,normal_xy=v.normals,visit=v.name,channel=v.channel,split=v.split)
            if v.split=="aperture-holdout" and v.channel=="G":
                records.append((stage,v,model))
        write_rows(out/"progressive-errors.csv",scores)
        print(stage, fit["parameters"], "training cost", min(fit["costs"]), flush=True)
    fig,axes = pyplot().subplots(1,len(records),figsize=(3.3*len(records),4),layout="constrained",squeeze=False)
    for ax,(stage,v,pred) in zip(axes[0],records,strict=True):
        order=np.argsort(v.z)
        image=ax.pcolormesh(v.x,np.arange(len(order)),(pred-v.observed)[order,0],cmap="coolwarm",vmin=-.3,vmax=.3)
        ax.set(title=stage,xlabel="Normal distance (px)",ylabel="Measured Z samples sorted ascending")
    fig.colorbar(image,ax=axes[0],label="Predicted − measured, substrate units")
    fig.savefig(out/"withheld-aperture-residuals.png",dpi=140)
    pyplot().close(fig)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("history",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--spectral-response",type=Path)
    parser.add_argument("--max-evaluations",type=int,default=10)
    args=parser.parse_args(argv)
    responses=json.loads(args.spectral_response.read_bytes()) if args.spectral_response else {}
    run(args.archive,args.history,args.output,responses,args.max_evaluations)


if __name__=="__main__":
    main()
