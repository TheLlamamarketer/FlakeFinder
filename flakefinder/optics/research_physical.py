"""Shared aperture, rotation and spectral Abbe calibration from archived measurements."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from flakefinder.history import history_path
from scipy.interpolate import PchipInterpolator
from scipy.optimize import least_squares

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import write_json
from flakefinder.optics.directional import camera_normal_geometry, direction_bins
from flakefinder.optics.directional_physics import shared_edge_basis, material_edge_from_angles
from flakefinder.optics.edge_profiles import fringe_metrics
from flakefinder.optics.fresnel import wse2_on_oxide
from flakefinder.optics.prepare import write_rows

ASSETS = Path(__file__).resolve().parents[1]/"calibration/assets"
FIT_FILE = ASSETS/"research-physical-dec07.json"
WAVES = (.620,.540,.460)  # Broadband proxies. Measured system spectral weights are unavailable.
X = np.arange(-22.,23.,2.)
BASE = {"na":(.498,.39,.68), "fill_2mm":(.620,.18,.83), "focus_um":(0.,-.45,.45),
        "chromatic_um_per_um":(0.,-9.,9.), "green_phase_rad":(1.784,-3.8,3.8), "contour_um":(0.,-.30,.30),
        "filtered_fill":(.62,.15,.93)}
DIRECTIONAL = {"source_x":(0.,-.66,.66), "source_y":(0.,-.66,.66),
               "coma_x":(0.,-.12,.12), "coma_y":(0.,-.12,.12),
               "astig_0":(0.,-.12,.12), "astig_45":(0.,-.12,.12)}
VARIANTS = {"symmetric":(), "source":("source_x","source_y"), "coma":("coma_x","coma_y"),
            "source-coma":("source_x","source_y","coma_x","coma_y"),
            "source-coma-astigmatism":tuple(DIRECTIONAL)}
FIT_Z = np.array([-.45,0.,.45])


@dataclass(frozen=True)
class Visit:
    name: str
    split: str
    aperture: float | None
    wave: float
    channel: str
    z: np.ndarray
    x: np.ndarray
    normals: np.ndarray
    observed: np.ndarray
    ratio: np.ndarray


def fit_settings(p,wave,aperture):
    fill = p["filtered_fill"] if aperture is None else p["fill_2mm"]*aperture/2
    return dict(na=p["na"], source_na=p["na"]*min(.985,fill),
                imbalance=(p.get("source_x",0.),p.get("source_y",0.)),
                coma_um=(p.get("coma_x",0.),p.get("coma_y",0.)),
                astig_um=(p.get("astig_0",0.),p.get("astig_45",0.)))


def optical_terms(p,wave,aperture,z,x,matrix,normals,**sampling):
    return shared_edge_basis(wave,tuple(np.asarray(z)-p["focus_um"]-p["chromatic_um_per_um"]*(wave-.540)),
                             tuple(x),tuple(np.asarray(matrix).ravel()),tuple(np.asarray(normals).ravel()),
                             **fit_settings(p,wave,aperture),**sampling)


def predict(p,visit,matrix,*,phase_rad=None,**sampling):
    """Measured-plateau diagnostic; default reproduces the December 9 phase law."""
    if phase_rad is None:
        phase_rad = p["green_phase_rad"]*.540/visit.wave  # Published historical comparator only.
    A,B = optical_terms(p,visit.wave,visit.aperture,visit.z,visit.x,matrix,visit.normals,**sampling)
    delta = (np.sqrt(visit.ratio)*np.exp(1j*phase_rad)-1)[None,:,None]
    native = 1+2*np.real(delta*A)+abs(delta)**2*B
    _, pitch = camera_normal_geometry(matrix,visit.normals)
    # The single fitted contour displacement is frozen for every holdout.
    return np.stack([[np.interp(visit.x-p["contour_um"]/d,visit.x,q) for q in curves]
                     for curves,d in zip(native.swapaxes(0,1),pitch,strict=True)],axis=1)


def flake_prediction(p,aperture,z,x,matrix,normals,negative,positive,*,wavelengths,weights):
    """Predict unpolarized flake/oxide profiles from Fresnel priors before RGB integration."""
    spectra,backgrounds = [],[]
    for wave in wavelengths:
        terms = optical_terms(p,wave,aperture,z,x,matrix,normals,angle_resolved=True)
        def coefficients(angle,polarization):
            return tuple(wse2_on_oxide(wave,layer,transverse_na=angle,polarization=polarization)
                         for layer in (positive,negative))
        signal,dc = material_edge_from_angles(terms,coefficients,normalize=False)
        spectra.append(signal)
        backgrounds.append(dc)
    weighted = np.asarray(weights,float)
    if weighted.ndim!=2 or len(weighted)!=len(wavelengths):
        raise ValueError("Supply one channel weight row per wavelength")
    total = np.einsum("wz,wc->zc",backgrounds,weighted)
    if np.any(total<=0):
        raise ValueError("No transmitted background on a requested spectral channel")
    return np.einsum("wzex,wc->zexc",spectra,weighted)/total[:,None,None,:]


def port_normalized(raw):
    outside = np.median(raw[...,-8:],axis=-1)
    return raw/np.where(outside>7,outside,np.nan)[...,None]


def prep_visit(name,split,aperture,wave,channel,z,x,normals,signal,clip,*,collapse):
    chosen = np.flatnonzero(np.max(clip,axis=0)<.01)
    if len(chosen)<4 or not np.isfinite(signal[:,chosen]).all():
        return None
    normals,signal = normals[chosen],signal[:,chosen]
    if collapse:
        groups = [np.flatnonzero(direction_bins(normals)==i) for i in range(4)]
        if any(len(g)==0 for g in groups):
            return None
        signal = np.stack([signal[:,g].mean(axis=1) for g in groups],axis=1)
        normals = np.stack([normals[g].mean(axis=0) for g in groups])
    ratio = np.median(signal[...,:4],axis=(0,2))
    if (ratio<=.05).any() or np.max(abs(ratio-1.))<.06:
        return None
    return Visit(name,split,aperture,wave,channel,z,x,normals,signal,ratio)


def packed_white(archive,prefix,aperture,split,waves):
    record = json.loads(archive.read(prefix+"/stack.json"))
    focus = record["focus"]["log_energy"]
    if not all(focus[d]["accepted"] for d in ("forward","reverse")):
        return []
    with np.load(io.BytesIO(archive.read(prefix+"/rgb-edge-profiles.npz")),allow_pickle=False) as a:
        raw = a["rgb_dn"]
        normals = a["camera_normal_xy"]
        z_grid = FIT_Z
        profiles,clips = [],[]
        for direction in ("forward","reverse"):
            select = a["direction"]==direction
            z = a["z_um"][select]-focus[direction]["z_um"]
            z,idx = np.unique(z,return_index=True)
            if len(z)<4 or z[0]>min(z_grid) or z[-1]<max(z_grid):
                continue
            profiles.append(PchipInterpolator(z,raw[select][idx],axis=0)(z_grid))
            clips.append(a["clipped_fraction"][select][idx].max(0))
        if not profiles:
            return []
        pixels = np.array([np.argmin(abs(a["distance_camera_px"]-x)) for x in X])
        result = []
        for c in waves:
            signal = port_normalized(np.mean(profiles,axis=0)[...,c])
            visit = prep_visit(prefix,split,aperture,WAVES[c],"RGB"[c],z_grid,X,normals,
                               signal[...,pixels],np.max(clips,axis=0)[None,:,c],collapse=True)
            if visit is not None:
                result.append(visit)
        return result


def filtered(archive,history,matrix):
    result = []
    cases = ((540,"540-nm/164516853","G","fit"),(560,"560-nm/164821161","G","fit"),
             (600,"600-nm/165527524","R","filter-and-site-holdout"))
    for band,label,channel,split in cases:
        journal = history_path(history, "2026-11-30/filter-cross50")/label/"stack/stack.json"
        if not journal.is_file():
            continue
        fit = json.loads(journal.read_bytes())["focus"]["log_energy"]["forward"]
        if not fit["accepted"]:
            continue
        with np.load(io.BytesIO(archive.read(f"optical/archived-model/directional/{band}/profiles.npz")),
                     allow_pickle=False) as a:
            z = a["z_um"]-fit["z_um"]
            want = abs(z)<=.85
            if want.sum()<3:
                continue
            normals = a["normal_xy"]
            _,pitch = camera_normal_geometry(matrix,normals)
            y = np.stack([[np.interp(X*p,a["x_um"],row) for row in height]
                          for p,height in zip(pitch,a["profiles_substrate"][want].swapaxes(0,1),strict=True)],axis=1)
            item = prep_visit(label,split,None,band/1000,channel,z[want],X,normals,y,
                              np.zeros(y.shape[:2]),collapse=True)
            if item is not None:
                result.append(item)
    return result


def site_holdouts(history):
    from flakefinder.analysis.dec07_session import focused_stack
    from flakefinder.analysis.optical_research import recorded_image
    from flakefinder.imaging.images import read_image
    from flakefinder.optics.research_autofocus import query_geometry
    visits = []
    for site in ("B","C"):
        try:
            path,j = focused_stack(history_path(history, f"2026-12-07/focus/signed-defocus/neighbor-tests/{site}/reference"))
        except (ValueError,OSError):
            continue
        fit = j["focus"]["log_energy"]["forward"]["z_um"]
        frames = [f for f in j["frames"] if f["direction"]=="forward" and not f["repeat"]]
        ids = sorted({min(range(len(frames)),key=lambda i:abs(frames[i]["z_um"]-fit-z)) for z in FIT_Z})
        samples = []
        for i in ids:
            f = frames[i]
            try:
                raw,angles = query_geometry(read_image(recorded_image(path,f)),np.arange(-25.,26.))
            except ValueError:
                continue
            norm = np.column_stack((np.cos(angles),np.sin(angles)))
            visit = prep_visit(f"Dec07 cross {site}", "cross-site-holdout",2.,.54,"G",
                               np.asarray([f["z_um"]-fit]),X,norm,port_normalized(raw[...,1])[None,:,3:48:2],
                               np.zeros((1,len(raw))),collapse=True)
            if visit is not None:
                samples.append(visit)
        visits.extend(samples)
    return visits


def load_inputs(source,history):
    root = "optical/2026-12-07/"
    calibration = json.loads(history_path(history, "2026-11-30/objectives.json").read_bytes())["objectives"]["50"]
    matrix = np.asarray(calibration["pixel_to_stage_um"])
    with ZipFile(source) as archive:
        cases = (("aperture-1.2mm",1.2,"fit"),("aperture-1.6mm",1.6,"aperture-holdout"),
                 ("aperture-2mm",2.,"fit"),("matched-exposure/aperture-2mm",2.,"visit-holdout"),
                 ("matched-exposure/aperture-2.4mm",2.4,"fit"))
        data = [v for path,opening,split in cases
                for v in packed_white(archive,root+"aperture/"+path,opening,split,range(3))]
        for angle in (0,10,20,30,40,50,60,70,80,90,110,130,160,180):
            label = "000-start" if angle==0 else f"{angle:03d}"
            key = root+"rotation/"+label
            if key+"/adaptive-followup/rgb-edge-profiles.npz" in archive.namelist():
                key += "/adaptive-followup"
            split = "fit"
            if angle%90 in (20,40):
                split = "orientation-holdout"
            elif angle>=90:
                split = "visit-holdout"
            data.extend(packed_white(archive,key,2.,split,[1]))
        data.extend(filtered(archive,history,matrix))
    data.extend(site_holdouts(history))
    return data,matrix


def fit_variant(train,matrix,variant,initial,max_nfev):
    spec = {**BASE,**{name:DIRECTIONAL[name] for name in VARIANTS[variant]}}
    keys = list(spec)
    start,lo,hi = np.asarray(list(spec.values())).T
    start = np.array([initial.get(k,v) for k,v in zip(keys,start,strict=True)])
    def residual(values):
        p = dict(zip(keys,values,strict=True))
        items = []
        for visit in train:
            predicted = predict(p,visit,matrix,azimuth=6)
            # Equalize visit contributions without fitting per-visit phases or Z offsets.
            items.append(((predicted-visit.observed)/max(.15,float(np.median(abs(visit.ratio-1))))).ravel()
                         /np.sqrt(predicted.size))
        return np.concatenate(items)
    def jac(x):
        y = residual(x)
        delta = np.where(x+.0005<=hi,.0005,-.0005)
        return np.column_stack([(residual(x+step)-y)/d for step,d in zip(np.diag(delta),delta,strict=True)])
    seeds = [start]
    if variant == "symmetric":
        conjugate = start.copy()
        conjugate[keys.index("green_phase_rad")] *= -1
        seeds.append(conjugate)
    candidates = [least_squares(residual,np.clip(seed,lo+.001,hi-.001),jac=jac,bounds=(lo,hi),
                                max_nfev=max_nfev,x_scale="jac",ftol=.002,xtol=.002) for seed in seeds]
    fit = min(candidates,key=lambda result:result.cost)
    covariance = np.linalg.pinv(fit.jac.T@fit.jac)
    std = np.sqrt(np.diag(covariance))
    corr = np.divide(covariance,std[:,None]*std,out=np.zeros_like(covariance),where=std[:,None]*std>0)
    return dict(parameters=dict(zip(keys,fit.x,strict=True)),converged=bool(fit.success),status=fit.message,
                nfev=fit.nfev,cost=fit.cost,start_costs=[item.cost for item in candidates],active_bounds=fit.active_mask.tolist(),parameter_order=keys,
                jacobian_singular_values=np.linalg.svd(fit.jac,compute_uv=False).tolist(),
                parameter_correlation=corr.tolist())


def validation(p,visits,matrix,out):
    rows, profile_rows = [],[]
    for i,visit in enumerate(visits):
        predicted = predict(p,visit,matrix,azimuth=8)
        error = predicted-visit.observed
        inferred_grid = np.linspace(-.75,.75,31)
        lookup = predict(p,Visit(**{**vars(visit),"z":inferred_grid}),matrix,azimuth=8)
        for k,z in enumerate(visit.z):
            loss = np.mean((lookup-visit.observed[k])**2,axis=(1,2))
            estimated = inferred_grid[np.argmin(loss)]
            rows.append(dict(visit=visit.name,split=visit.split,channel=visit.channel,aperture_mm=visit.aperture,
                             measured_defocus_um=z,estimated_defocus_um=estimated,defocus_error_um=estimated-z,
                             rms_substrate=float(np.sqrt(np.mean(error[k]**2)))))
            for edge in range(len(visit.normals)):
                for kind,curve in (("measured",visit.observed[k,edge]),("predicted",predicted[k,edge])):
                    profile_rows.append(dict(visit=visit.name,split=visit.split,channel=visit.channel,z_um=z,
                                             edge=edge,kind=kind,**fringe_metrics(visit.x,curve)))
        np.savez_compressed(out/f"visit-{i:02d}.npz",predicted=predicted,observed=visit.observed,
                            residual=error,x_camera_px=visit.x,z_defocus_um=visit.z,
                            normal_xy=visit.normals,conditional_plateau_ratio=visit.ratio,
                            visit=visit.name,split=visit.split,channel=visit.channel)
    write_rows(out/"held-out-and-training.csv",rows)
    write_rows(out/"fringes.csv",profile_rows)
    check = next((v for v in visits if v.split=="aperture-holdout" and v.channel=="G"),visits[0])
    first = predict(p,check,matrix)
    diagnostics = {}
    for key,options in (("source_quadrature",dict(radial=4,azimuth=20)),
                        ("sampling",dict(sampling=8)),("padding",dict(padding_um=32.))):
        diff = predict(p,check,matrix,**options)-first
        diagnostics[key] = dict(rms_change=float(np.sqrt(np.mean(diff**2))),max_change=float(abs(diff).max()))
    write_json(out/"convergence.json",diagnostics)
    fig,ax = pyplot().subplots(1,2,figsize=(10,4),layout="constrained")
    comparison = predict(p,check,matrix,azimuth=8)
    for k,color in enumerate(("tab:blue","tab:orange","tab:green")):
        ax[0].plot(check.x,check.observed[k,0],color=color,label=f"Z {check.z[k]:+.2f} µm")
        ax[0].plot(check.x,comparison[k,0],color=color,linestyle="--")
    ax[0].set(xlabel="Camera-normal distance (px)",ylabel="Substrate-normalized intensity")
    ax[0].legend()
    mesh = ax[1].pcolormesh(check.x,check.z,(comparison-check.observed)[:,0],shading="nearest",cmap="coolwarm")
    fig.colorbar(mesh,ax=ax[1],label="Predicted − measured")
    ax[1].set(xlabel="Camera-normal distance (px)",ylabel="Independent relative Z (µm)")
    fig.savefig(out/"held-out-profiles.png",dpi=140)
    pyplot().close(fig)
    return rows


def spectral_weights(illumination, responses=None):
    """Use recorded spectral responses when supplied, with a labeled proxy otherwise."""
    entry = (responses or {}).get(illumination)
    if entry is not None:
        from flakefinder.optics.diffraction import spectral_quadrature
        waves = np.asarray(entry["wavelength_um"], float)
        weights = spectral_quadrature(waves, entry["filter_transmission"], entry["lamp_spectrum"],
                                      entry["rgb_response"])
        # Skip wavelengths where a fully blocked filter gives no contribution.
        active = np.any(weights > 0, axis=1)
        return waves[active], weights[active], "Measured filter, lamp and RGB spectral weights"
    if illumination == "560-nm":
        return (.560,), np.ones((1,3)), "Nominal 560 nm monochromatic approximation"
    return WAVES, np.eye(3), "620/540/460 nm broadband channel proxies"


def flake_profiles(profile,z,x,edges,context, *, spectral_responses=None):
    """Return conditional-plateau and Fresnel material-contrast overlays in DN."""
    model = json.loads(FIT_FILE.read_bytes())
    p, matrix = model["parameters"], np.asarray(model["matrix"])
    aperture = context["optics"]["aperture_mm"]
    waves, weights, _ = spectral_weights(context["illumination"], spectral_responses)
    predicted = np.full(profile.shape,np.nan)
    conditional = np.full(profile.shape,np.nan)
    for i,edge in enumerate(edges):
        label = edge.name.split("-to-")
        if len(label)!=2:
            continue
        upper,lower = (int(s.removesuffix("L")) for s in label)
        if max(upper,lower)>3:
            continue
        y = flake_prediction(p,aperture,z,x,matrix,np.asarray([edge.normal_xy]),upper,lower,
                             wavelengths=waves,weights=weights)[:,0]
        dn = profile[:,i]
        bg = np.median(dn[:,-9:],axis=1)[:,None,:]
        material = np.median(dn[:,:9],axis=1)[:,None,:]
        bright, dark = np.median(y[:,:9],axis=1)[:,None,:],np.median(y[:,-9:],axis=1)[:,None,:]
        denominator = bright-dark
        predicted[:,i] = y*bg
        conditional[:,i] = bg+(material-bg)*(y-dark)/np.where(abs(denominator)>.003,denominator,np.nan)
    return predicted,conditional


def empirical_validation(visits,out):
    from scipy.interpolate import interp1d

    from flakefinder.optics.directional import DirectionalModel
    select = lambda v: v.aperture==2. and v.wave==.540 and v.channel=="G"
    training = [v for v in visits if v.split=="fit" and select(v)]
    if not training:
        return
    def shape(values):
        low = np.median(values[...,-4:],axis=-1,keepdims=True)
        step = np.median(values[...,:4],axis=-1,keepdims=True)-low
        return (values-low)/np.where(abs(step)>.03,step,np.nan)
    x = training[0].x
    records = []
    for v in training:
        if not np.array_equal(v.x, x):
            continue
        values = shape(v.observed)
        use = np.isfinite(values).all(axis=(1,2))
        heights, groups = np.unique(v.z[use], return_inverse=True)
        if len(heights)>=3:
            mean = np.stack([values[use][groups==index].mean(0) for index in range(len(heights))])
            records.append((v,heights,mean))
    if not records:
        raise ValueError("No empirical visits with complete directional focus support")
    lo = max(heights[0] for _,heights,_ in records)
    hi = min(heights[-1] for _,heights,_ in records)
    if hi <= lo:
        raise ValueError("Empirical training visits have no common defocus interval")
    knots = np.linspace(lo,hi,13)
    normals = np.concatenate([v.normals for v,_,_ in records])
    angles = np.arctan2(normals[:,1],normals[:,0])
    profiles = np.concatenate([interp1d(z,y,axis=0)(knots) for _,z,y in records],axis=1)[...,None]
    grid = np.linspace(lo,hi,37)
    rows = []
    for basis in ("pooled","first-harmonic","cardinal"):
        model = DirectionalModel.from_angles(x,knots,profiles,angles,basis=basis)
        for v in visits:
            if v.split=="fit" or not select(v):
                continue
            if v.x.min()<x[0] or v.x.max()>x[-1]:
                rows.append(dict(visit=v.name,split=v.split,model=basis,status="outside calibrated lateral support"))
                continue
            alpha = np.arctan2(v.normals[:,1],v.normals[:,0])
            actual = shape(v.observed)
            inside = np.flatnonzero((lo<=v.z)&(v.z<=hi)&np.isfinite(actual).any(axis=(1,2)))
            prediction = interp1d(x,model.predict(v.z[inside],alpha)[...,0],axis=-1)(v.x)
            library = interp1d(x,model.predict(grid,alpha)[...,0],axis=-1)(v.x)
            for i,residual in zip(inside,prediction-actual[inside],strict=True):
                loss = np.nanmean((library-actual[i])**2,axis=(1,2))
                estimate = float(grid[np.argmin(loss)])
                rows.append(dict(visit=v.name,split=v.split,model=basis,measured_z_um=v.z[i],
                                 status="scored",
                                 estimated_z_um=estimate,absolute_error_um=abs(estimate-v.z[i]),
                                 plateau_shape_rms=float(np.sqrt(np.nanmean(residual**2)))))
            for i in np.setdiff1d(np.arange(len(v.z)),inside):
                rows.append(dict(visit=v.name,split=v.split,model=basis,measured_z_um=v.z[i],
                                 status="outside calibrated axial support or missing measured profile"))
    write_rows(out/"empirical-matched-holdouts.csv",rows)


def shadow(pixels,context,calibration):
    from flakefinder.optics.research_autofocus import assess, incompatibility, normalize, noise_estimate, query_geometry
    problem = incompatibility(context,calibration)
    if problem:
        return dict(accepted=False,flags=[problem])
    recorded = json.loads(FIT_FILE.read_bytes())
    raw,angles = query_geometry(pixels,calibration["x"])
    measured,_ = normalize(raw,"step")
    metric = np.asarray(recorded["matrix"])
    normals = np.column_stack((np.cos(angles),np.sin(angles)))
    x = calibration["x"]
    z = np.linspace(-.65,.65,53)
    ratio = np.median(raw[:,:9,1],axis=1)/np.median(raw[:,-9:,1],axis=1)
    v = Visit("shadow","shadow",2.,.54,"G",z,x,normals,None,ratio)
    predicted = predict(recorded["parameters"],v,metric)
    contrast = predicted-np.median(predicted[...,-9:],axis=-1,keepdims=True)
    amplitude = np.median(contrast[...,:9],axis=-1,keepdims=True)
    shape = contrast/np.where(abs(amplitude)>.01,amplitude,np.nan)
    if not np.isfinite(shape).all():
        return dict(accepted=False,flags=["physical predicted contrast insufficient"])
    loss = np.mean((measured-shape)**2,axis=(1,2))
    _,fit = assess(z,loss,noise_estimate(measured),.095)
    fit["diagnostic_fit_converged"] = recorded["converged"]
    fit["accepted"] = False
    fit["flags"].append("physical_shadow_only")
    return fit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export",type=Path)
    parser.add_argument("history",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--max-evaluations",type=int,default=16)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    visits,matrix = load_inputs(args.export,args.history)
    train = [v for v in visits if v.split=="fit"]
    if not train:
        parser.error("No complete training conditions")
    print(f"{len(train)} training series, {len(visits)-len(train)} validation series",flush=True)
    write_json(args.output/"inputs.json",dict(source_sha256=sha256(args.export.read_bytes()).hexdigest(),
        matrix=matrix.tolist(),visible_broadband_approximation_um=dict(zip("RGB",WAVES,strict=True)),
        unknown_old_filter_aperture="One shared nuisance illumination fill. This is not a measured setting.",
        visits=[dict(name=v.name,split=v.split,wave_um=v.wave,channel=v.channel,aperture_mm=v.aperture,
                     measured_focus_relative_z_um=v.z.tolist()) for v in visits]))
    empirical_validation(visits,args.output)
    fits,initial = {},{}
    for name in VARIANTS:
        print("Fitting",name,flush=True)
        path = args.output/name
        path.mkdir()
        result = fit_variant(train,matrix,name,initial,args.max_evaluations)
        write_json(path/"fit.json",result)
        if name=="symmetric":
            initial = result["parameters"]
        rows = validation(result["parameters"],visits,matrix,path)
        categories = sorted({(r["split"],r["channel"]) for r in rows})
        fits[name] = dict(converged=result["converged"],cost=result["cost"],scores=[
            dict(split=split,channel=channel,profiles=len(group),
                 rms=float(np.sqrt(np.mean([r["rms_substrate"]**2 for r in group]))),
                 defocus_mae_um=float(np.mean([abs(r["defocus_error_um"]) for r in group])))
            for split,channel in categories
            for group in [[r for r in rows if r["split"]==split and r["channel"]==channel]]])
        write_json(args.output/"validation-summary.json",fits)
    # Freeze a diagnostic model by training cost alone. Holdouts are never adjusted.
    best = min(fits,key=lambda name:fits[name]["cost"])
    selected = json.loads((args.output/best/"fit.json").read_bytes())
    write_json(args.output/"shadow-model.json",dict(**selected,name=best,matrix=matrix.tolist(),
               use="offline diagnostic only; selected on training loss; fit conditional on observed plateaus"))
    print(args.output,flush=True)


if __name__=="__main__":
    main()
