"""Fit spectral crosses and compare physically independent validation splits."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import minimize_scalar

from flakefinder.imaging.images import read_image
from flakefinder.optics.calibration import CalibrationGroup,fit_independent,fit_shared
from flakefinder.optics.datasets import read_json
from flakefinder.optics.defocus_estimation import EmpiricalModel
from flakefinder.optics.edge_profiles import fringe_metrics
from flakefinder.optics import edge_profiles
from flakefinder.optics.prepare import write_rows


@dataclass
class Sweep:
    record: dict
    data: dict

    @property
    def band(self):
        return self.record["wavelength_nm"]

    @property
    def x(self):
        return self.data["x_px"]

    @property
    def heights(self):
        return np.unique(self.data["z_um"])

    def mean_profiles(self, edges, channel):
        raw = self.data["raw"][:,edges][...,channel]
        clip = self.data["clipping_fraction"][:,edges,channel]
        p = raw.shape[-1]//6
        background = np.median(raw[...,-p:],axis=-1,keepdims=True)
        quality = (clip < .05)&(background[...,0]>4)
        normalized = raw/np.maximum(background,1)
        z_values = self.data["z_um"]
        result = np.full((len(self.heights),len(edges),raw.shape[-1]),np.nan)
        for i,z in enumerate(self.heights):
            for j in range(len(edges)):
                use = (z_values==z)&quality[:,j]
                if use.any():
                    result[i,j] = np.median(normalized[use,j],axis=0)
        return result


def load_sweeps(prepared):
    sweeps = []
    for row in read_json(prepared/"prepared.json"):
        if "profile" in row:
            with np.load(prepared/row["profile"],allow_pickle=False) as arrays:
                sweeps.append(Sweep(row,{k:arrays[k] for k in arrays.files}))
    return sweeps


def usable_edges(sweep, channel):
    y = sweep.data["raw"][...,channel]
    clip = sweep.data["clipping_fraction"][...,channel]
    gap = abs(np.median(y[...,:14],axis=-1)-np.median(y[...,-14:],axis=-1))
    enough = np.mean((clip<.05)&(gap>=3),axis=0)>=.55
    return np.flatnonzero(enough)


def spectral_groups(sweeps):
    banks = defaultdict(list)
    for sweep in sweeps:
        if sweep.band is not None and sweep.record["objective"] == 50:
            banks[sweep.band].append(sweep)
    groups,evidence = [],[]
    for band,choices in sorted(banks.items()):
        ch = 2 if band<490 else 1 if band<590 else 0
        ordered = sorted(choices,key=lambda s: (-len(s.heights),s.record["manifest"]))
        train = ordered[0]
        use = usable_edges(train,ch)
        names = train.data["edge_names"]
        vertical = np.array([i for i in use if names[i].startswith("vertical")],int)
        horizontal = np.array([i for i in use if names[i].startswith("horizontal")],int)
        if len(vertical)<2 or not len(horizontal):
            evidence.append(dict(band_nm=band,reason="Insufficient valid edges in both orientations",train=train.record["sweep"]))
            continue
        y = train.mean_profiles(vertical,ch)
        fit_heights = np.arange(len(y))%2==0
        fit_heights[-1] = True
        mean = np.nanmedian(y,axis=1)
        valid = np.isfinite(mean).all(axis=1)
        fit_heights &= valid
        if fit_heights.sum()<4:
            evidence.append(dict(band_nm=band,reason="Insufficient unclipped fit heights",train=train.record["sweep"]))
            continue
        b = mean[fit_heights]
        x = train.x[::2]
        origin = float(np.median(train.heights[fit_heights]))
        ratio = float(np.median(b[:,:len(train.x)//6]))
        group = CalibrationGroup(str(band),band/1000,train.record["na_nominal"],train.heights[fit_heights],
                                 x,float(np.mean(train.data["pitch_um"][vertical])),b[:,::2],ratio,origin)
        groups.append((group,train,ordered[1:],ch,vertical,horizontal,fit_heights&valid))
    return groups,evidence


def peak_score(y,x):
    dx = np.mean(np.diff(x))
    derivative = gaussian_filter1d(y,1./dx,order=2,axis=-1,mode="nearest")/dx**2
    crop = abs(x) < max(1.,x[-1]-3)
    return np.mean(derivative[...,crop]**2,axis=-1)


def compare_group(group,train,repeats,ch,training_edges,excluded_edges,fit_heights,models):
    table,curves,packs = [],[],{}
    fixed = train.mean_profiles(training_edges,ch)
    complete = np.isfinite(fixed[fit_heights]).all(axis=(0,2))
    empirical_edges = training_edges[complete]
    if len(empirical_edges):
        library = EmpiricalModel(train.x,train.heights[fit_heights],fixed[fit_heights][:,complete,:,None])
        pooled = EmpiricalModel(train.x,train.heights[fit_heights],
                                np.mean(fixed[fit_heights][:,complete,:,None],axis=1,keepdims=True))
    else:
        library = pooled = None
    external = [(s,usable_edges(s,ch),np.full(len(s.heights),True),"excluded_sweep") for s in repeats]
    for sweep,edges,mask,split in [
            (train,training_edges,~fit_heights,"excluded_z"),
            (train,excluded_edges,np.full(len(train.heights),True),"excluded_orientation"),*external]:
        if not len(edges):
            continue
        target = sweep.mean_profiles(edges,ch)
        finite = np.isfinite(target).all(axis=2)
        z = sweep.heights
        common = np.isin(sweep.data["edge_names"][edges],train.data["edge_names"][empirical_edges])
        for key,params in models.items():
            predicted = np.stack([group.prediction(*params[:4],z=z,pitch=p,
                                                   x=sweep.x-(params[4] if len(params)==5 else 0))
                                  for p in sweep.data["pitch_um"][edges]],axis=1)
            add_comparison(table,curves,packs,sweep,group.key,split,key,z,edges,mask&finite.any(axis=1),target,predicted)
        if library and np.any(common):
            positions = [list(train.data["edge_names"][empirical_edges]).index(name)
                         for name in sweep.data["edge_names"][edges[common]]]
            prediction = library.predict(z)[:,positions][...,0]
            valid = np.any(np.isfinite(prediction).all(axis=2),axis=1)
            add_comparison(table,curves,packs,sweep,group.key,split,"D_interpolation",z,edges[common],mask&valid,
                           target[:,common],prediction)
        if pooled and np.any(~common):
            prediction = np.repeat(pooled.predict(z)[...,0],np.count_nonzero(~common),axis=1)
            valid = np.any(np.isfinite(prediction).all(axis=2),axis=1)
            add_comparison(table,curves,packs,sweep,group.key,split,"D_pooled_edges",z,edges[~common],mask&valid,
                           target[:,~common],prediction)
    return table,curves,packs


def add_comparison(table,curves,packs,sweep,band,split,model,z,edges,mask,target,predicted):
    key = f"series_{len(packs):03d}"
    packs[key+"_measured"] = target
    packs[key+"_prediction"] = predicted
    packs[key+"_z"] = z
    packs[key+"_x"] = sweep.x
    sample = abs(sweep.x)<=.83*sweep.x[-1]
    for h,e in zip(*np.where(mask[:,None]&np.isfinite(target).all(axis=-1)&np.isfinite(predicted).all(axis=-1))):
        name = sweep.data["edge_names"][edges[e]]
        pitch = float(sweep.data["pitch_um"][edges[e]])
        y,p = target[h,e],predicted[h,e]
        observed,estimated = (fringe_metrics(sweep.x*pitch,f) for f in (y,p))
        table.append(dict(sweep=sweep.record["sweep"],band_nm=band,split=split,model=model,series=key,
                          edge=name,z_um=z[h],rms_relative=float(np.sqrt(np.mean((y[sample]-p[sample])**2))),
                          **{k+"_measured":v for k,v in observed.items()},
                          **{k+"_predicted":v for k,v in estimated.items()}))
        curves.append(dict(sweep=sweep.record["sweep"],band_nm=band,split=split,model=model,edge=name,z_um=z[h],
                           log_measured=peak_score(y,sweep.x),log_predicted=peak_score(p,sweep.x)))


def inverse_tests(sweeps, archive=None):
    comparisons = []
    spectral = defaultdict(list)
    white = defaultdict(list)

    @lru_cache(maxsize=24)
    def single_image_profiles(filename, x_px, channel):
        image = read_image(archive/filename)
        geometry = edge_profiles.cross_edges(image,channel=channel)
        return {edge.name:edge_profiles.sample(image,edge,np.asarray(x_px)) for edge in geometry}

    for sweep in sweeps:
        if sweep.band:
            spectral[sweep.band].append(sweep)
        elif "objective-points/" in sweep.record["manifest"]:
            white[sweep.record["objective"]].append(sweep)
    for options in [*spectral.values(),*white.values()]:
        if len(options)<2:
            continue
        ordered = sorted(options,key=lambda s: (-len(s.heights),s.record["manifest"],s.record["direction"]))
        train = ordered[0]
        for test in ordered[1:]:
            band = train.band
            channels = [2 if band<490 else 1 if band<590 else 0] if band else range(3)
            for ch in channels:
                names = train.data["edge_names"]
                trained = usable_edges(train,ch)

                @lru_cache(maxsize=30)
                def library(common):
                    if len(common)<2:
                        return None,None
                    usable = train.data["clipping_fraction"][:,common,ch].max(axis=1)<.05
                    if np.unique(train.data["z_um"][usable]).size<4:
                        return None,None
                    reference = train.data["raw"][usable][:,common][...,ch,None]
                    noise = train.data["repeat_profile_noise_dn"][common,ch]
                    noise_dn = float(np.median(noise[np.isfinite(noise)])) if np.isfinite(noise).any() else None
                    return EmpiricalModel(train.x,train.data["z_um"][usable],reference),noise_dn

                for i,z in enumerate(test.data["z_um"]):
                    path = test.data["source_image"][i]
                    if archive is not None:
                        profiles = single_image_profiles(path,tuple(test.x),ch if band else None)
                    else:
                        profiles = dict(zip(test.data["edge_names"],zip(test.data["raw"][i],
                                                                       test.data["clipping_fraction"][i],strict=True),strict=True))
                    common = tuple(int(k) for k in trained if names[k] in profiles and profiles[names[k]][1][ch]<.05)
                    model,noise = library(common)
                    support = model.z if model is not None else train.heights
                    base = dict(calibration=train.record["sweep"],test=test.record["sweep"],frame=path,
                                wavelength_nm=band,objective=test.record["objective"],channel="RGB"[ch],measured_um=z,
                                in_support=bool(support[0]<=z<=support[-1]),edges=len(common),
                                geometry_mode="target frame" if archive is not None else "target sweep reference")
                    if model is None:
                        comparisons.extend(dict(base,gain_offset=a,accepted=False,flags="insufficient_unclipped_common_edges")
                                           for a in (False,True))
                        continue
                    observed = np.stack([profiles[names[k]][0][...,ch,None] for k in common])
                    for affine in (False,True):
                        fit = model.estimate(observed,allow_affine=affine,noise_dn=noise)
                        comparisons.append(dict(base,gain_offset=affine,estimated_um=fit["z_um"],
                                                error_um=fit["z_um"]-z,shift_px=fit["shift_px"],rms_dn=fit["rms_dn"],
                                                interval_width_um=np.ptp(fit["match_interval_um"]),
                                                accepted=fit["accepted"] and base["in_support"],
                                                flags="|".join(fit["flags"] + ([] if base["in_support"] else ["outside_support"]))))
    return comparisons


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("prepared",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--archive",type=Path,help="Extract each query profile using only its own original RGB image")
    args = p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    sweeps = load_sweeps(args.prepared)
    groups,rejections = spectral_groups(sweeps)
    print(f"{len(sweeps)} prepared sweeps, {len(groups)} eligible physical groups",flush=True)
    independent = []
    info = []
    for g,*_ in groups:
        params,diags = fit_independent(g)
        independent.append(params)
        info.append(dict(params=params.tolist(),**diags))
        print(f"{g.key} nm independent {params.round(3)}",flush=True)
    shared,shared_diagnostics = fit_shared([r[0] for r in groups],independent)
    table,curves,packs,fit_rows = [],[],{},[]
    for i,((g,train,repeats,ch,used,excluded,mask),params) in enumerate(zip(groups,independent,strict=True)):
        constrained = [g.nominal_na*shared[0],shared[1],*shared[2+2*i:4+2*i]]
        registration = minimize_scalar(lambda x:np.mean((g.prediction(*constrained,x=g.x_px-x)-g.normalized)**2),
                                       bounds=(-3.,3.),method="bounded")
        models = dict(A_independent=params,B_shared=constrained,B_with_lateral_shift=[*constrained,registration.x])
        metrics,log,arrays = compare_group(g,train,repeats,ch,used,excluded,mask,models)
        for measurement in metrics:
            measurement["series"] = f"{g.key}_{measurement['series']}"
        table.extend(metrics)
        curves.extend(log)
        packs.update({g.key+"_"+k:v for k,v in arrays.items()})
        fit_rows.append(dict(band_nm=int(g.key),train=train.record["sweep"],heldout_sweeps=[s.record["sweep"] for s in repeats],
                             band_ratio=g.ratio,origin_stage_um=g.origin_um,fit_z=g.z_stage_um.tolist(),channel="RGB"[ch],
                             independent=info[i],shared=constrained,lateral_shift_px=float(registration.x)))
    split_rms = {split:{m:float(np.median([r["rms_relative"] for r in table if r["split"]==split and r["model"]==m]))
                        for m in ("B_shared","B_with_lateral_shift")}
                 for split in sorted({r["split"] for r in table})}
    keep_shift = all(r["B_with_lateral_shift"] < r["B_shared"] for r in split_rms.values())
    (args.output/"fit.json").write_text(json.dumps(dict(bands=fit_rows,rejected=rejections,
        shared=dict(na_scale=float(shared[0]),illumination_fill=float(shared[1]),**shared_diagnostics),
        lateral_shift_trial=dict(retained=keep_shift,heldout_median_rms=split_rms),
        camera_calibrated_status="unavailable at matching spectral profiles; C model withheld"),indent=2),encoding="utf-8")
    write_rows(args.output/"profile-validation.csv",table)
    write_rows(args.output/"log-validation.csv",curves)
    np.savez_compressed(args.output/"profile-validation.npz",**packs)
    inverse = inverse_tests(sweeps,args.archive)
    write_rows(args.output/"single-frame-defocus.csv",inverse)
    print(f"{len(table)} profile predictions and {len(inverse)} single-exposure matches",flush=True)


if __name__ == "__main__":
    main()
