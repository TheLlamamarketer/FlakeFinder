"""Archive inventory and independent calibration for the unified optical replay."""

import csv
import json
import os
import re
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares, nnls

from flakefinder.catalogue import JOURNALS
from flakefinder.history import history_path
from flakefinder.imaging.images import write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.unified import Instrument, Radiometry, SpectralCalibration, Specimen, band_quadrature, plateau
from tools.lab.dec21_color_physics import read_csv


AUDIT = Path("results/2026-12-21/optical-replay/scientific-audit")
PRIOR = Path("results/offline-optics-followup")
DEC4 = Path("2026-12-04/Studies/Linear and darkfield qualification")


def read(path):
    return json.loads(path.read_bytes())


COVERAGE = (
    ("radiometry", "linear-dark|linear-response|focused-wb|camera_stability|camera-profile|gain|dark-frame|high-snr",
     "Dark-matched Dec04 linearity, WB ratios, Dec16 selected exposure noise", "Scene 16 and 80 retained independently; explore remaining profile-specific gains and low-light floor"),
    ("spatial response", "flatfield|flat-field|vignett|oxide-|dither|background-png",
     "Dec04 dithers; independent prediction against Dec17 bare references", "Profile-specific flat fields; sample-fixed residue cannot be treated as shading"),
    ("spectroscopy", "spectr|filter-|filter_|nm-|reflectance",
     "Dec16/17 audited ladders; Dec04 narrowband qualification; Nov30 edge bands",
     "Missing common exposure, dark or filter identity prevents some quantitative comparisons"),
    ("aperture", "aperture|iris|linear50-long",
     "Dec07 gold and Dec11/15/16/17 WSe2 aperture ladders",
     "No physical pupil images; do not identify iris diameter with NA"),
    ("edge and focus", "rotat|rotary|cross|focus|stack.json|defocus",
     "Nov30 filtered gold; Dec04 rotation; Dec07 full rotary sweep and gold aperture stacks",
     "Replicates share a specimen; rejected focus or unresolved rotation is retained as a qualification failure"),
    ("matched WSe2", "terrace|layer|verified-mono|flake-|wse2|reference-arrival",
     "Matched 20x/50x aperture and terrace measurements; verified mono is a distinct field",
     "A/B, cross-objective colors and most layer labels remain provisional"),
    ("mosaic and native", "mosaic|raster|burst|candidate|source-tiles",
     "Both Dec04 Linear rasters, Dec07 50x mosaic, Dec16 verified and cleared bursts",
     "Legacy scene-16 chip rasters can supply geometry and visual checks; missing independent instance masks"),
)


def inventory(history, out):
    """Scan all archived paths and join the pre-reorganization index by mapped journal path."""
    indexed = read_csv(Path("docs/inventory/datasets.csv"))
    mapped = {history_path(history,r["journal"]).relative_to(history).as_posix():r for r in indexed}
    journals = JOURNALS | {"manifest.json","capture.json","frames.json","burst.json","progress.json",
                            "layout.json","camera_profile.json","matched-response.json","frames.jsonl"}
    counts, records, candidates = {},[],[]
    for folder, dirs, names in os.walk(history):
        dirs.sort()
        names.sort()
        root = Path(folder)
        p = root.relative_to(history)
        if not p.parts or not p.parts[0].startswith("2026-"):
            continue
        day = p.parts[0]
        count = counts.setdefault(day,Counter())
        count["all files"] += len(names)
        count["image files"] += sum(Path(n).suffix.lower() in (".tif",".tiff",".png",".jpg",".bmp") for n in names)
        for name in set(names)&journals:
            path = (p/name).as_posix()
            count["journal files"] += 1
            previous = mapped.get(path,{})
            scene = previous.get("sdk_scene_code","")
            try:
                # The per-frame capture and burst lists are accounted for as journals.
                # Decode the header sample for scene; full gates stay with the replay loaders.
                with (root/name).open("rb") as stream:
                    found = sorted(set(re.findall(rb'"scene"\s*:\s*(\d+)',stream.read(65536))))
                if found:
                    scene = "/".join(x.decode() for x in found)
            except OSError:
                scene = "unreadable"
            topics = [topic for topic,keys,_,_ in COVERAGE if any(k in path.lower() for k in keys.split("|"))]
            row = dict(day=day,journal=path,topics="; ".join(topics),scene_header=scene,
                       index_scene=previous.get("sdk_scene_code"),historical_index=bool(previous),
                       objective_index=previous.get("objective"),historical_journal_sha256=previous.get("sha256_journal"),
                       disposition="candidate evidence; consult coverage and qualification" if topics else "context or unclassified")
            records.append(row)
            if topics:
                candidates.append(row)
    write_rows(out/"archive-journals.csv",sorted(records,key=lambda r:r["journal"]))
    evidence = []
    for topic, _, used, scope in COVERAGE:
        selected = [r for r in candidates if topic in r["topics"].split("; ")]
        evidence.append(dict(component=topic,journals=len(selected),dates=sorted({r["day"] for r in selected}),
                             analyzed=used,open_or_excluded=scope))
    write_rows(out/"dataset-coverage.csv",evidence)
    write_json(out/"archive-inventory.json",dict(by_day=counts,historical_rows=len(indexed),
               resolved_index_rows=sum((history/p).is_file() for p in mapped),journal_records=len(records),
               note="Topic search is inclusive. Scene header hints are not per-frame qualification."))


def radiation(history, out, protocol):
    dec4 = history/DEC4
    qualification = read(dec4/"linear-dark-154816-290875/matched-response.json")
    evidence = read_csv(AUDIT/"narrowband-exposures.csv")
    fits = read_csv(AUDIT/"narrowband-fits.csv")
    runs = {p.name:p for day in ("2026-12-16","2026-12-17") for p in (history/day/"Spectra").iterdir()
            if p.is_dir()}
    profiles={}
    for key in ("dark_matched_session","response_reference_run","response_reference_extra_run"):
        folder=runs[protocol[key]]
        captures=sorted(folder.glob("*/*/capture.json"))
        row=read(captures[0])["frames"][0]["metadata"]["recorded_camera_profile"]
        profiles[key]={k:row[k] for k in ("gain","white_balance_rgb","processing","sensor_mode_code","frame_wh")}
    if any(v!=profiles["dark_matched_session"] for v in profiles.values()) or profiles["dark_matched_session"]["processing"]["scene"]!=80:
        raise ValueError(f"Incompatible oxide spectral calibration profiles: {profiles}")
    rows = []
    for r in evidence:
        if r["run"]!=protocol["dark_matched_session"] or r["fit_used"]!="True" or not r["dark_dn"]:
            continue
        if r["region"] not in ("substrate_left","substrate_right"):
            continue
        signal = float(r["mean_dn"])-float(r["dark_dn"])
        if signal<=0 or not r["repeat_pixel_noise_dn"]:
            continue
        rows.append(dict(wavelength_nm=int(r["wavelength_nm"]),channel=r["channel"],region=r["region"],
                         exposure_ms=float(r["exposure_ms"]),signal_dn=signal,dark_dn=float(r["dark_dn"]),
                         variance_dn2=float(r["repeat_pixel_noise_dn"])**2))
    noise = [[],[]]
    for channel in "RGB":
        select = [r for r in rows if r["channel"]==channel]
        v = np.array([r["variance_dn2"] for r in select])
        a = np.column_stack((np.ones(len(select)),[r["signal_dn"] for r in select]))
        for i,k in enumerate(nnls(a,v)[0]):
            noise[i].append(float(k))
    rates = {}
    for r in fits:
        if r["region"]!="A" or r["fit_status"]!="affine residual tested" or not r["oxide_rate_dn_per_ms"]:
            continue
        wave,ch = int(r["wavelength_nm"]),r["channel"]
        session = r["run"]
        if session==protocol["dark_matched_session"] and int(r["accepted_dark_matched_levels"])>=3:
            priority = 2
        elif session in (protocol["response_reference_run"],protocol["response_reference_extra_run"]):
            priority = 1
        else:
            continue
        rates.setdefault((wave,ch),[]).append((priority,float(r["oxide_rate_dn_per_ms"]),session))
    waves = np.arange(440,621,10)/1000
    bands = np.unique([w for w,_ in rates])/1000
    bare = plateau(Specimen("wse2",90),Instrument(.52,.52),2.4,bands,np.eye(len(bands)))[0]
    table = []
    white = []
    for c in "RGB":
        entries = [(w, max(v)) for (w,ch),v in rates.items() if ch==c]
        nodes = np.array(sorted(w for w,_ in entries))/1000
        chosen = dict(entries)
        response = []
        for wl in nodes:
            priority,value,source = chosen[round(1000*wl)]
            factor = value/bare[np.argmin(abs(bands-wl))]
            response.append(factor)
            table.append(dict(wavelength_nm=round(wl*1000),channel=c,oxide_rate_dn_per_ms=value,
                              estimated_weight=factor,source=source,dark_matched=priority==2))
        # No information outside the measured support. Taper at the outer grid edges.
        white.append(np.interp(waves,np.r_[min(.43,nodes[0]-.01),nodes,max(.63,nodes[-1]+.01)],
                               np.r_[0.,response,0.]))
    weights = np.array(white).T
    weights /= weights.sum(axis=0)
    model = Radiometry(np.zeros(3),np.asarray(noise[0]),np.asarray(noise[1]))
    write_rows(out/"radiometry-rates.csv",table)
    write_rows(out/"radiometry-noise.csv",rows)
    write_json(out/"radiometry.json",dict(dec04_qualification=qualification["fits"],response_camera_profiles=profiles,
               dec04_50x_dark_subtracted=read(dec4/"linear50-spectrum-summary.json"),
               variance_floor_dn2=noise[0],variance_per_dn=noise[1],offset_dn=[0,0,0],
               effective_broadband_wavelength_um=waves.tolist(),effective_weights=weights.tolist(),
               scope="Normalized product proxy inferred from oxide rates. Unknown filter throughput and cross-day profile differences prevent absolute radiometric calibration."))
    return model,waves,weights


def independent_spatial(history,out):
    """Keep translated Linear texture and wavelength-specific blank controls together."""
    from tools.lab.offline_color_transfer import spatial_transfer
    records=spatial_transfer(history)
    write_rows(out/"dither-spatial-controls.csv",records)
    rows=[r for r in read_csv(AUDIT/"controls.csv") if r["role"]=="oxide spatial/repeat control"]
    write_rows(out/"oxide-reference-controls.csv",rows)


def spectral(out, protocol):
    rows = [r for r in read_csv(AUDIT/"spectral-sensitivity.csv") if r["region"]=="1L" and r["measured_local_pct"]]
    obs = [(int(float(r["wavelength_nm"])),float(r["measured_local_pct"]),"WSe2",r["attempt"]) for r in rows]
    rows = [r for r in read_csv(AUDIT/"controls.csv") if r["role"]=="gold spectral fixed-stack comparator"]
    obs += [(int(float(r["wavelength_nm"])),float(r["measured"]),"gold",r["source"]) for r in rows]
    train = np.array([w in protocol["spectral_training_nm"] for w,_,_,_ in obs])
    target = np.array([y for _,y,_,_ in obs])
    gold = np.array([s=="gold" for _,_,s,_ in obs])
    scale = np.where(gold,50.,10.)
    models = {
        "nominal": ((),(),()),
        "shared instrument": ((0.,0.,.35),(-12.,0.,.03),(12.,.30,.64)),
        "shared oxide error": ((0.,0.,.35,0.),(-12.,0.,.03,-15.),(12.,.30,.64,15.)),
        "separate stack thickness": ((0.,0.,.35,0.,0.),(-12.,0.,.03,-15.,-20.),(12.,.30,.64,20.,20.)),
    }

    def amps(p):
        shift,pedestal,cone,mono_offset,gold_offset = (*p,*([0.,0.,.35,0.,0.][len(p):]))
        if len(p)==4:
            gold_offset=mono_offset
        pred = np.empty(len(obs))
        for is_gold in (False,True):
            mask = gold==is_gold
            wavelengths,weight = band_quadrature([x[0]+shift for x,k in zip(obs,mask,strict=True) if k])
            nodes = wavelengths.ravel()
            calibration = SpectralCalibration(shift,pedestal,cone,mono_offset,gold_offset)
            ray = calibration.instrument(.75,2.)
            weight = np.kron(np.eye(len(wavelengths)),weight).T
            specimen = calibration.specimen("gold" if is_gold else "wse2")
            pred[mask] = calibration.predict(specimen,ray,2.,nodes,weight)[0]
        return pred

    measured = []
    fitted = {}
    for model,(initial,low,high) in models.items():
        if initial:
            optimize = lambda x: (amps(x)-target)[train]/scale[train]
            starts=[initial,*np.random.default_rng(16).uniform(low,high,size=(3,len(initial)))]
            fit=min((least_squares(optimize,start,bounds=(low,high),max_nfev=70) for start in starts),
                    key=lambda t:t.cost)
            jack=[]
            for held in sorted({r[0] for r,k in zip(obs,train,strict=True) if k}):
                subset=train&np.array([r[0]!=held for r in obs])
                trial=least_squares(lambda x:(amps(x)-target)[subset]/scale[subset],fit.x,
                                    bounds=(low,high),max_nfev=50)
                jack.append(amps(trial.x))
            fitted[model] = dict(parameters=fit.x.tolist(), bounds=[low,high],
                                 singular_values=np.linalg.svd(fit.jac,compute_uv=False).tolist())
            expected = amps(fit.x)
        else:
            expected = amps([])
            jack=[expected]
        for r,y,fit_used,lower,upper in zip(obs,expected,train,np.min(jack,axis=0),np.max(jack,axis=0),strict=True):
            w,m,material,source = r
            measured.append(dict(specimen=material,wavelength_nm=w,source=source,model=model,
                                 split="train" if fit_used else "holdout",observed_pp=m,predicted_pp=float(y),
                                 residual_pp=float(y-m),training_band_jackknife_min_pp=float(lower),
                                 training_band_jackknife_max_pp=float(upper)))
    for w,m,material,source in obs:
        if w not in protocol["spectral_holdout_nm"]:
            continue
        knots=sorted((x,y) for x,y,s,_ in obs if s==material and x in protocol["spectral_training_nm"])
        x,y=np.transpose(knots)
        prediction=float(np.interp(w,x,y))
        measured.append(dict(specimen=material,wavelength_nm=w,source=source,model="empirical interpolation",
                             split="holdout",observed_pp=m,predicted_pp=prediction,residual_pp=prediction-m,
                             extrapolated=bool(w<x[0] or w>x[-1])))
    write_rows(out/"spectral-benchmark.csv",measured)
    write_json(out/"spectral-fit.json",dict(names=["band shift nm","shared pedestal / oxide","cone NA",
                 "WSe2 oxide offset nm","gold oxide offset nm"],fits=fitted,
                 weight_scales_pp={"gold":50,"WSe2":10},limitations="Shared parameters are tested hypotheses, not certified offsets. Different narrowband profiles and an unknown gold adhesion limit cross-specimen attribution."))
    return measured,fitted
