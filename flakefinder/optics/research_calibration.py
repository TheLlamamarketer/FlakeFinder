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
from scipy.optimize import minimize_scalar

from flakefinder.analysis.report import pyplot
from flakefinder.history import history_path
from flakefinder.imaging.images import write_json
from flakefinder.optics import research_physical as legacy
from flakefinder.optics.directional import camera_normal_geometry
from flakefinder.optics.directional_physics import material_edge_from_angles
from flakefinder.optics.fresnel import gold_cross_pair
from flakefinder.optics.prepare import write_rows

BASELINE = dict(na=.49818, fill_2mm=.61987, green_phase_rad=1.78374, focus_um=-.00606,
                contour_um=.21501, chromatic_um_per_um=0., filtered_fill=.61987)
PHASE_COMPARISON = dict(R=-1.676, G=1.850, B=.873)
X = np.arange(-25.,26.)
GOLD_REFLECTION_STATUS = "Gold diffraction prediction withheld pending material and camera validation"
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


def recorded_filters(history, *, all_visits=False, failures=None):
    from flakefinder.analysis.optical_research import recorded_image
    from flakefinder.imaging.images import read_image
    from flakefinder.optics.edge_profiles import cross_edges, sample

    root = history_path(history, "2026-11-30/filter-cross50")
    selected = [(540,"540-nm/164516853","G","fit"), (560,"560-nm/164821161","G","fit"),
                (600,"600-nm/165527524","R","filter-and-site-holdout")]
    if all_visits:
        selected = []
        for path in sorted(root.glob("[0-9][0-9][0-9]-nm/*/stack/stack.json")):
            label = path.parents[1].relative_to(root).as_posix()
            band = int(label[:3])
            channel = "B" if band < 500 else "G" if band < 580 else "R"
            selected.append((band,label,channel,"filter-and-site-holdout"))
    out = []
    for band,label,channel,split in selected:
        def skipped(reason):
            if failures is not None:
                failures.append(dict(visit=label, band_nm=band, channel=channel, reason=reason))
        folder = root/label/"stack"
        journal = folder/"stack.json"
        if not journal.is_file():
            skipped("Missing journal")
            continue
        stack = json.loads(journal.read_bytes())
        fits = stack["focus"]["log_energy"]
        frames = [f for f in stack["frames"] if fits[f["direction"]]["accepted"]]
        if not frames:
            skipped("Both native focus directions rejected")
            continue
        c = "RGB".index(channel)
        relative = np.array([f["z_um"]-fits[f["direction"]]["z_um"] for f in frames])
        anchor = read_image(recorded_image(folder,frames[int(np.argmin(abs(relative)))]))
        edges = cross_edges(anchor,channel=c)
        if len(edges)<4:
            skipped("Fewer than four supported native cross segments")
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
        else:
            skipped("Insufficient unclipped normalized profile points")
    return out


def visits_from(source,history,max_rotations=None, *, all_filters=False, failures=None):
    matrix = np.asarray(json.loads(history_path(history, "2026-11-30/objectives.json").read_bytes())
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
        filtered = recorded_filters(history,all_visits=all_filters,failures=failures)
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
    raise ValueError(GOLD_REFLECTION_STATUS)


def gold_shadow(pixels,context,calibration):
    from flakefinder.optics.research_autofocus import incompatibility

    issue = incompatibility(context,calibration)
    return dict(accepted=False, flags=[issue or GOLD_REFLECTION_STATUS])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.error("The former material fit is retired. Run tools.lab.dec11_reflectance_audit for the fixed-stack comparison.")


if __name__=="__main__":
    main()
