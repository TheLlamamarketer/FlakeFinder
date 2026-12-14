"""Guarded signed defocus with a frozen December 7 cross library."""
import argparse
from dataclasses import replace
from hashlib import sha256
import io
import json
from pathlib import Path
from zipfile import ZipFile

import cv2
import numpy as np
from scipy.interpolate import PchipInterpolator

from flakefinder.hardware.camera import recorded_profile
from flakefinder.imaging.images import write_json
from flakefinder.optics.defocus_estimation import match_curve
from flakefinder.optics.directional import DirectionalModel, angular_design
from flakefinder.optics.edge_profiles import cross_edges, sample

ASSET = Path(__file__).resolve().parents[1]/"calibration/assets/research-focus-dec07.npz"
RGB_ASSET = ASSET.with_name("research-focus-dec07-rgb.npz")
BASES = ("pooled","first-harmonic","cardinal")
RGB_MODELS = ("rgb-first-harmonic","rgb-substrate-first-harmonic")
MAX_SHAPE_RMS = .095


def normalize(dn, mode):
    green = np.asarray(dn)[...,1]
    outside = np.median(green[...,-9:],axis=-1)
    step = np.median(green[...,:9],axis=-1)-outside
    valid = (outside > 7) & (abs(step) >= 3)
    scale = step if mode=="step" else outside
    return (green-outside[...,None])/np.where(valid,scale,np.nan)[...,None],valid


def normalize_rgb(dn, mode, clipping):
    dn = np.asarray(dn,dtype=float)
    outside = np.median(dn[...,-9:,:],axis=-2)
    green_step = np.median(dn[...,:9,1],axis=-1)-outside[...,1]
    valid = (outside>7)&(abs(green_step)[...,None]>=3)&(clipping<.01)
    scale = green_step[...,None] if mode=="step" else outside
    return (dn-outside[...,None,:])/np.where(valid,scale,np.nan)[...,None,:]


def signature(meta):
    data = recorded_profile(meta)
    return {k:list(data[k]) if isinstance(data[k],tuple) else data[k]
            for k in ("sensor_mode_code","frame_wh","roi_origin","color_format",
                                "exposure_mode","gain","white_balance_rgb","processing","trigger_mode")}


def load_calibration(path=None):
    if path is None:
        path = RGB_ASSET if RGB_ASSET.is_file() else ASSET
    with np.load(path,allow_pickle=False) as data:
        return {key:data[key] for key in data.files}


def freeze(source, output):
    root = "optical/2026-12-07/"
    with ZipFile(source) as archive:
        rotation = sorted(n.removesuffix("/rgb-edge-profiles.npz") for n in archive.namelist()
                          if n.startswith(root+"rotation/") and n.endswith("/rgb-edge-profiles.npz"))
        aperture = [root+"aperture/"+p for p in ("aperture-2mm","matched-exposure/aperture-2mm")]
        x, grid = np.arange(-25.,26.), np.linspace(-.65,.65,27)
        rows, used = [[] for _ in grid], []
        for prefix in [*aperture,*rotation]:
            record = json.loads(archive.read(prefix+"/stack.json"))
            fits = record["focus"]["log_energy"]
            if not all(fits[d]["accepted"] for d in ("forward","reverse")):
                continue
            if prefix+"/adaptive-followup" in rotation:
                continue
            with np.load(io.BytesIO(archive.read(prefix+"/rgb-edge-profiles.npz")),allow_pickle=False) as a:
                raw = a["rgb_dn"]
                rgb_step = normalize_rgb(raw,"step",a["clipped_fraction"])
                rgb_substrate = normalize_rgb(raw,"substrate",a["clipped_fraction"])
                values, valid = normalize(raw,"step")
                substrate, _ = normalize(raw,"substrate")
                normals = a["camera_normal_xy"]
                angles = np.arctan2(normals[:,1],normals[:,0])
                valid &= a["clipped_fraction"][...,1]<.01
                for direction in ("forward","reverse"):
                    frame = a["direction"]==direction
                    edges = valid[frame].all(0)
                    zs = a["z_um"][frame]-fits[direction]["z_um"]
                    unique, index = np.unique(zs,return_inverse=True)
                    if len(unique)<4 or edges.sum()<4:
                        continue
                    def interpolate(profiles):
                        means = [profiles[frame][index==i][:,edges].mean(0) for i in range(len(unique))]
                        return PchipInterpolator(unique,means,axis=0,extrapolate=False)(grid)
                    shape, contrast = interpolate(values),interpolate(substrate)
                    spectral = []
                    for data in (rgb_step,rgb_substrate):
                        available = np.isfinite(data[frame][:,edges]).all(axis=(0,2))
                        prediction = np.full((len(grid),int(edges.sum()),len(x),3),np.nan)
                        selected = data[frame][:,edges]
                        for edge,channel in zip(*np.where(available),strict=True):
                            means = [selected[index==i,edge,:,channel].mean(0) for i in range(len(unique))]
                            prediction[:,edge,:,channel] = PchipInterpolator(
                                unique,means,axis=0,extrapolate=False)(grid)
                        spectral.append(prediction)
                    for i in range(len(grid)):
                        if np.isfinite(shape[i]).all():
                            rows[i].append((angles[edges],shape[i],contrast[i],spectral[0][i],spectral[1][i]))
                    used.append(prefix.removeprefix(root)+":"+direction)
        result = dict(x=x,z=grid,archive_sha256=sha256(source.read_bytes()).hexdigest(),
                      training=np.array(used),camera_signature=json.dumps(signature(
                          json.loads(archive.read(aperture[0]+"/stack.json"))["reference_metadata"])))
        for norm,k in (("step",1),("substrate",2)):
            for basis in BASES:
                coefficients = []
                for groups in rows:
                    angles = np.concatenate([r[0] for r in groups])
                    shapes = np.concatenate([r[k] for r in groups])
                    design = angular_design(angles,basis)
                    coeff,_,rank,_ = np.linalg.lstsq(design,shapes,rcond=None)
                    if rank != design.shape[1]:
                        raise ValueError(f"Unconstrained {basis} calibration")
                    coefficients.append(coeff[...,None])
                result[f"{norm}_{basis}"] = np.asarray(coefficients,np.float32)
        for norm,k in (("step",3),("substrate",4)):
            coefficients = []
            for groups in rows:
                design = angular_design(np.concatenate([r[0] for r in groups]),"first-harmonic")
                rgb = np.concatenate([r[k] for r in groups])
                channels = []
                for c in range(3):
                    keep = np.isfinite(rgb[...,c]).all(axis=1)
                    coeff,_,rank,_ = np.linalg.lstsq(design[keep],rgb[keep,:,c],rcond=None)
                    channels.append(coeff if rank==design.shape[1] else np.full(coeff.shape,np.nan))
                coefficients.append(np.stack(channels,axis=-1))
            coefficient = np.asarray(coefficients,np.float32)
            use = np.isfinite(coefficient).all(axis=(0,1,2))
            result[f"rgb_{norm}_enabled"] = use
            result[f"rgb_{norm}"] = np.where(use,coefficient,0)
        with np.load(io.BytesIO(archive.read("figures/2026-12-07/angular-model.npz")),allow_pickle=False) as a:
            result.update(legacy_z=a["relative_z_um"],legacy_basis=a["basis"],legacy=a["coefficients"])
    with output.open("xb") as file:
        np.savez_compressed(file,**result)


def query_geometry(pixels,x,*,with_clipping=False,with_edges=False):
    if pixels.ndim != 3 or pixels.shape[2]!=3:
        raise ValueError("Expected RGB cross ROI")
    red = pixels[...,0]
    h,w = red.shape
    contrast = red.astype(np.float32)-pixels[...,1]
    n,_,stats,centers = cv2.connectedComponentsWithStats((contrast>15).astype(np.uint8))
    candidates = [i for i in range(1,n) if stats[i,4]>1400 and
                  np.linalg.norm(centers[i]-[w/2,h/2])<min(h,w)*.24]
    if not candidates:
        raise ValueError("No centered gold-cross silhouette")
    cx,cy = centers[max(candidates,key=lambda i:stats[i,4])]
    best = None
    for theta in (0,-15,15,-30,30,45,-45):
        mat = cv2.getRotationMatrix2D((cx,cy),theta,1)
        mat[:,2] += [w/2-cx,h/2-cy]
        inv = cv2.invertAffineTransform(mat)
        edges = [replace(e,center_xy=tuple(inv[:,:2]@e.center_xy+inv[:,2]),
                         tangent_xy=tuple(inv[:,:2]@e.tangent_xy),normal_xy=tuple(inv[:,:2]@e.normal_xy))
                 for e in cross_edges(cv2.warpAffine(red,mat,(w,h)))]
        rows = []
        for edge in edges:
            try:
                dn,clip = sample(pixels,edge,x)
            except ValueError:
                continue
            if normalize(dn,"step")[1] and clip[1]<.01:
                rows.append((edge,dn,clip))
        if len(rows)<6:
            continue
        normals = np.asarray([e.normal_xy for e,_,_ in rows])
        if np.ptp(normals,axis=0).min()<=1.1 or np.linalg.matrix_rank(normals)!=2:
            continue
        score = len(rows),np.median([abs(float(q[0,0]-q[-1,0])) for _,q,_ in rows])
        if best is None or score>best[0]:
            best = (score,np.asarray([q for _,q,_ in rows]),np.arctan2(normals[:,1],normals[:,0]),
                    np.asarray([clip for _,_,clip in rows]),[edge for edge,_,_ in rows])
            if theta==0 and len(rows)==8:
                break
    if best is None:
        raise ValueError("Insufficient supported cross segments or normals")
    if with_edges:
        return best[4]
    return best[1:4] if with_clipping else best[1:3]


def loss_curve(model,values,angles,weights=None):
    x = model.x
    use = (x>x[0]+1.05)&(x<x[-1]-1.05)
    z = np.linspace(model.z[0],model.z[-1],1+int(np.ceil(np.ptp(model.z)/.01)))
    predictions = model.predict(z,angles)
    if values.ndim == 2:
        values = values[...,None]
    weights = np.ones(values.shape[::2]) if weights is None else weights
    observations = np.nan_to_num(values[:,use,:])
    normalizer = weights.sum()*use.sum()
    shifts = np.array([(u,v) for u in (-.65,0.,.65) for v in (-.65,0.,.65)])
    normals = np.column_stack((np.cos(angles),np.sin(angles)))
    losses = []
    for shift in shifts:
        corrected = x[use][None,:]-(normals@shift)[:,None]
        library = np.stack([
            np.asarray([[np.interp(grid,x,row[:,c]) for c in range(row.shape[-1])]
                        for row in predictions[:,i]]).transpose(0,2,1)
            for i,grid in enumerate(corrected)],axis=1)
        residual = (library-observations)**2*weights[None,:,None,:]
        losses.append(residual.sum(axis=(1,2,3))/normalizer)
    costs = np.asarray(losses)
    choice = np.argmin(costs,axis=0)
    return z,costs[choice,np.arange(len(z))],shifts[choice]


def channel_residuals(model, values, angles, weights, z, shift):
    """Report unweighted RMS on the same supported edges and shared registration."""
    x = model.x
    use = (x > x[0]+1.05) & (x < x[-1]-1.05)
    normal = np.column_stack((np.cos(angles), np.sin(angles)))
    corrected = x[use][None, :] - (normal @ shift)[:, None]
    curves = model.predict(np.array([z]), angles)[0]
    rms = []
    for channel in range(values.shape[-1]):
        supported = np.flatnonzero(weights[:, channel] > 0)
        if not len(supported):
            rms.append(None)
            continue
        residual = [np.interp(corrected[i], x, curves[i, :, channel]) - values[i, use, channel]
                    for i in supported]
        rms.append(float(np.sqrt(np.mean(np.square(residual)))))
    return rms


def noise_estimate(values):
    tails = np.concatenate((np.diff(values[:,:9],n=2,axis=-1),np.diff(values[:,-9:],n=2,axis=-1)),axis=-1)
    return float(max(.006,1.4826*np.median(abs(tails-np.median(tails)))/np.sqrt(6)))


def assess(z,loss,noise,threshold):
    ix,fit = match_curve(z,loss,noise)
    if fit["rms_dn"]>threshold:
        fit["flags"].append("absolute_residual")
    if np.ptp(fit["match_interval_um"])>.22+1e-9:
        fit["flags"].append("unreliable_interval")
    fit["accepted"] = not fit["flags"]
    fit["rms_normalized"] = fit.pop("rms_dn")
    fit["noise_normalized"] = noise
    return ix,fit


def incompatibility(context,a):
    try:
        actual = signature(context["reference_metadata"])
    except (ValueError,KeyError) as exc:
        return str(exc)
    expected = json.loads(str(a["camera_signature"]))
    changes = [f"{key}: {expected.get(key)} → {actual.get(key)}"
               for key in sorted(expected.keys() | actual.keys()) if expected.get(key) != actual.get(key)]
    exposure = context["reference_metadata"]["exposure_us"]
    if not 30_000 <= exposure <= 40_000:
        changes.append(f"exposure_us: calibrated 30000–40000 → {exposure}")
    if changes:
        return "December 7 camera profile mismatch (" + ", ".join(changes) + ")"
    if context["objective"]!=50 or context["optics"]!={"observation_mode":1,"aperture_mm":2.,"cassette_position":1}:
        return "Require the matched 50x brightfield 2.0 mm cassette-1 profile"
    return None


def estimate(pixels,context,a=None,*,curves=False):
    a = load_calibration() if a is None else a
    names = ("legacy",*BASES,"substrate-first-harmonic",*RGB_MODELS)
    issue = incompatibility(context,a)
    if not issue:
        try:
            rgb,angles,clipping = query_geometry(pixels,a["x"],with_clipping=True)
        except ValueError as exc:
            issue = str(exc)
    if issue:
        return {name:dict(accepted=False,flags=[issue]) for name in names}
    results = {}
    for name in names:
        norm = "substrate" if "substrate" in name else "step"
        model = DirectionalModel.__new__(DirectionalModel)
        weights = None
        if name in RGB_MODELS:
            if f"rgb_{norm}" not in a:
                results[name] = dict(accepted=False,flags=["Frozen RGB calibration is unavailable"])
                continue
            values = normalize_rgb(rgb,norm,clipping)
            valid = np.isfinite(values).all(axis=1)&a[f"rgb_{norm}_enabled"]
            supported = valid.sum(axis=0)>=4
            if np.count_nonzero(supported)<2:
                results[name] = dict(accepted=False,flags=["Fewer than two unclipped, supported RGB channels"])
                continue
            noises = np.array([noise_estimate(values[valid[:,c],:,c]) if supported[c] else np.inf
                               for c in range(3)])
            weight_by_channel = np.divide(1,np.maximum(.012,noises)**2)
            weights = valid*weight_by_channel
            # One quiet channel must not wholly suppress independent spectral evidence.
            weights = np.minimum(weights,5*np.min(weight_by_channel[supported]))
            noise = float(np.sqrt(np.average(noises[supported]**2,weights=weights.sum(0)[supported])))
            model._initialize(a["x"],a["z"],a[f"rgb_{norm}"],"first-harmonic")
        else:
            values,_ = normalize(rgb,norm)
            noise = noise_estimate(values)
            if name=="legacy":
                model._initialize(a["x"],a["legacy_z"],a["legacy"],str(a["legacy_basis"]))
            else:
                basis = name.removeprefix("substrate-")
                model._initialize(a["x"],a["z"],a[f"{norm}_{basis}"],basis)
        z,loss,shifts = loss_curve(model,values,angles,weights)
        ix,fit = assess(z,loss,noise,MAX_SHAPE_RMS if norm=="step" else .12)
        fit.update(xy_correction_px=shifts[ix].tolist(),edges=len(rgb))
        if weights is not None:
            fit["weights_rgb"] = (weights.sum(0)/weights.sum()).tolist()
            fit["rms_rgb_normalized"] = channel_residuals(model, values, angles, weights, z[ix], shifts[ix])
        if curves:
            possible = z[loss<=loss.min()+max(.1*loss.min(),fit["noise_normalized"]**2)]
            probes = {}
            for delta in (-.20,.20):
                candidate = possible+delta
                valid = candidate[(candidate>=z[0])&(candidate<=z[-1])]
                if len(valid)>=2:
                    forecasts = model.predict(valid,angles)
                    probes[str(delta)] = float(np.mean(np.var(forecasts,axis=0)))
            fit.update(curve_z_um=z.tolist(),curve_loss=loss.tolist(),probe_spread=probes)
        results[name] = fit
    return results


def adaptive(first,observe,current_z,supported):
    best = first
    issue = set(best.get("flags",[]))
    if (not best.get("accepted") and "absolute_residual" not in issue
            and issue&{"competing_minimum","unreliable_interval","broad_match"}):
        z = np.asarray(first["curve_z_um"])
        loss = np.asarray(first["curve_loss"])
        candidates = z[loss<=loss.min()+max(.1*loss.min(),first["noise_normalized"]**2)]
        choices = [d for d in (-.20,.20) if supported(current_z+d)]
        if len(candidates) and choices:
            stay = lambda d: np.sum((candidates+d>=z[0])&(candidates+d<=z[-1]))
            delta = max(choices,key=lambda d:(stay(d),first.get("probe_spread",{}).get(str(d),0.)))
            second = observe(current_z+delta,"second-probe")
            if "curve_z_um" in second:
                observed_delta = second.get("measured_z_um",current_z+delta)-current_z
                combined = np.interp(z+observed_delta,second["curve_z_um"],second["curve_loss"],left=np.inf,right=np.inf)
                valid = np.isfinite(combined)
                if valid.sum()>=3:
                    _,best = assess(z[valid],(loss[valid]+combined[valid])/2,
                                    max(first["noise_normalized"],second["noise_normalized"]),MAX_SHAPE_RMS)
    if not best.get("accepted"):
        return dict(status="conventional-fallback",estimate=best)
    proposed = current_z-best["z_um"]
    if not supported(proposed):
        return dict(status="conventional-fallback",estimate=best,reason="correction outside bounded trial")
    verified = observe(proposed,"verification")
    good = verified.get("accepted") and abs(verified["z_um"])<=.10
    return dict(status="verified" if good else "conventional-fallback",estimate=best,
                proposed_z_um=proposed,verification=verified)


def evaluate_series(images,frames,context,site,output):
    result,recorded = [],[]
    a = load_calibration()
    for pixels,frame in zip(images,frames,strict=True):
        truth = frame["pose"]["z_um"]-context["reference_focus_um"]
        predictions = estimate(pixels,context,a)
        try:
            from flakefinder.optics.research_physical import shadow
            predictions["physical-shadow"] = shadow(pixels,context,a)
        except (ImportError,FileNotFoundError,ValueError) as exc:
            predictions["physical-shadow"] = dict(accepted=False,flags=[str(exc)])
        try:
            from flakefinder.optics.research_calibration import gold_shadow
            predictions["physical-gold-shadow"] = gold_shadow(pixels,context,a)
        except (ImportError,FileNotFoundError,ValueError) as exc:
            predictions["physical-gold-shadow"] = dict(accepted=False,flags=[str(exc)])
        recorded.append(dict(path=frame["path"],measured_defocus_um=truth,predictions=predictions))
        for model,fit in predictions.items():
            value = fit.get("z_um")
            result.append(dict(site=site,frame=frame["path"],model=model,reference_defocus_um=truth,
                               predicted_defocus_um=value,error_um=None if value is None else value-truth,
                               accepted=fit["accepted"],flags="; ".join(fit["flags"]),
                               rms_normalized=fit.get("rms_normalized"),
                               rms_rgb_normalized=fit.get("rms_rgb_normalized")))
    write_json(output/"autofocus-comparison.json",recorded)
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    freeze(args.export,args.output)
