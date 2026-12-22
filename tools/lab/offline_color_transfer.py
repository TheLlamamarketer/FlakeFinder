"""Replay aperture-dependent color and separate sensor- from specimen-fixed structure."""

import argparse
import json
from pathlib import Path, PureWindowsPath

import cv2
import numpy as np

from flakefinder.analysis.report import pyplot
from flakefinder.analysis.flake_candidates import fit_substrate, valid_pixels
from flakefinder.detection.compare_views import register_views
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from tools.lab.dec21_broadband_50x import load
from tools.lab.dec21_color_physics import read_csv


ROOT = Path("results/2026-12-16")


def aperture_data(cache):
    rows = []
    for r in read_csv(ROOT/"terrace-contrasts.csv"):
        if "annotated-20x-iris-full" not in r["source"] or r["region"] not in ("1L eroded mask","2L eroded mask"):
            continue
        measured = json.loads(r["contrast_rgb_pct"])
        clip = json.loads(r["clipped_rgb_fraction"])
        scatter = np.sqrt(np.diag(json.loads(r["spatial_covariance_pp2"])))
        for c, channel in enumerate("RGB"):
            if clip[c] <= .001:
                rows.append(dict(objective=20, visit=PureWindowsPath(r["source"]).parts[-2], iris=float(r["iris_mm"]),
                                 layer=int(r["region"][0]), channel=channel, measured=measured[c],
                                 heterogeneity_pp=float(scatter[c]), reference="local annotated oxide"))
    prior = load(cache/"dec21-aperture-ladder/aperture-model-validation.json")
    for k, r in enumerate(prior["cases"]):
        for layer, colors in enumerate(r["measured_rgb_contrast_pct"], 1):
            for c, channel in enumerate("RGB"):
                if colors[c] is not None:
                    rows.append(dict(objective=50, visit=f"{k} {r['iris']}", iris=float(r["iris"].split()[0]),
                                     layer=layer, channel=channel, measured=colors[c], heterogeneity_pp=None,
                                     reference="oxide surface derived from reserved tiles"))
    return rows


def predictions(cache):
    groups = {}
    for row in aperture_data(cache):
        groups.setdefault((row["objective"],row["layer"],row["channel"]),[]).append(row)
    rows = []
    for group in groups.values():
        iris = np.array([r["iris"] for r in group])
        target = np.array([r["measured"] for r in group])
        for held in sorted(set(iris)):
            test = iris == held
            fit = ~test
            if len(set(iris[fit])) < 2:
                continue
            for model, x in (("constant", np.zeros_like(iris)),
                             ("log iris", np.log(iris/2.4)),
                             ("saturating aperture", iris**2/(iris**2+2.4**2))):
                a = np.c_[np.ones(iris.size),x]
                # Weight aperture settings equally. A repeated same-field visit
                # does not create another independent aperture.
                weights = np.array([1/np.count_nonzero(iris[fit]==i) for i in iris[fit]])**.5
                p = np.linalg.lstsq(a[fit]*weights[:,None],target[fit]*weights,rcond=None)[0]
                residuals = a[fit]@p-target[fit]
                settings = len(set(iris[fit]))
                rms = float(np.sqrt(np.mean(np.square(residuals)))) if settings>=3 else None
                for r,y in zip((r for i,r in enumerate(group) if test[i]),a[test]@p,strict=True):
                    rows.append(r|dict(model=model,predicted=float(y),signed_residual_pp=float(y-r["measured"]),
                                       train_residual_rms_pp=rms, training_apertures=sorted(set(iris[fit]))))
    return rows


def spatial_transfer(history):
    root = history/"2026-12-04/Studies/Linear and darkfield qualification"
    records=[]
    for objective in (20, 50):
        folder, = root.glob(f"linear{objective}-flatfield-*")
        for region in ("independent","terraces"):
            location=folder/region
            metadata=load(location/"manifest.json")
            if metadata["imaging_profile"]["processing"]["scene"] != 80:
                raise ValueError(f"{location} is outside verified Linear mode")
            matrix=np.asarray(metadata["pixel_to_stage_um"])
            sites=metadata["sites"]
            ref=next(s for s in sites if s["id"]=="center-before")
            # Use two native frames per site for a reproducible registration diagnostic.
            def read(site):
                frames=[read_image(location/p)[...,1].astype(np.float32) for p in site["images"][:2]]
                mean=np.mean(frames,axis=0)
                keep=(mean>12)&(mean<245)
                scale=np.median(mean[keep])
                relative=mean/scale-1
                return relative,keep,relative-cv2.GaussianBlur(relative,(0,0),16)

            prior, prior_good, texture=read(ref)
            targets=sorted((s for s in sites if s["id"]!=ref["id"]),
                           key=lambda s: np.linalg.norm(np.subtract(s["stage_mm"],ref["stage_mm"])))
            for site in targets[:8]:
                actual,good,detail=read(site)
                shift=np.linalg.solve(matrix,1000*np.subtract(site["stage_mm"],ref["stage_mm"]))
                transform=np.column_stack((np.eye(2),shift))
                move=lambda x: cv2.warpAffine(x,transform,actual.shape[::-1])
                moving=prior_good&(move(good.astype(np.float32))>.999)
                fixed=prior_good&good
                def corr(a,b,mask):
                    if mask.sum()<100 or min(a[mask].std(),b[mask].std())<1.e-6:
                        return None
                    return float(np.corrcoef(a[mask][::5],b[mask][::5])[0,1])
                records.append(dict(objective=objective, region=region, site=site["id"], stage_delta_px=shift.tolist(),
                                    overlap_fraction=float(moving.mean()), texture_sensor_corr=corr(texture,detail,fixed),
                                    texture_specimen_corr=corr(texture,move(detail),moving),
                                    full_sensor_corr=corr(prior,actual,fixed), full_specimen_corr=corr(prior,move(actual),moving),
                                    sensor_texture_rms_pp=float(100*np.sqrt(np.mean((texture-detail)[fixed]**2))),
                                    matched_specimen_texture_rms_pp=float(100*np.sqrt(np.mean((texture-move(detail))[moving]**2)))))
    return records


def objective_revisit(history, out):
    root = history/"2026-12-07/Studies/flake-0002-183320"
    records = load(root/"progress.json")["records"]
    calibration = load(ROOT/"objective-matrices.json")["objectives"]
    images, props, components, registrations, pitches = {}, {}, {}, {}, {}
    methods = ("fixed red threshold", "red–green hysteresis")
    for objective, iris in ((20,2.4),(50,1.6),(100,1.6)):
        record, = [r for r in records if r["kind"]=="image" and r["objective"]==objective and
                   r["mode"]==1 and r["aperture_mm"]==iris]
        journal = load(root/f"{objective}x-BF/focus/stack.json")
        if any(f["metadata"]["recorded_camera_profile"]["processing"]["scene"] != 80 for f in journal["frames"]):
            raise ValueError(f"{objective}× revisit is outside Linear mode")
        image = read_image(root/record["file"])
        images[objective] = image
        if objective != 20:
            smaller = 20 if objective == 50 else 50
            proof = register_views(image,images[smaller],np.full(image.shape[:2],255,np.uint8),{},exclude_bottom=0)
            expected = smaller/objective
            if (proof is None or proof["inliers"]<20 or proof["inlier_rmse_target_px"]>1.5 or
                    abs(proof["pixel_scale_relative_to_reference"]/expected-1)>.05):
                raise ValueError(f"Unverified revisit geometry {objective}× to {smaller}×: {proof}")
            proof["inlier_reference_coverage"] = float(proof["inlier_reference_coverage"])
            registrations[objective] = proof
        valid = valid_pixels(image, None, None, None).astype(bool)
        anchor = np.median(image[::8,::8][valid[::8,::8]],axis=0)
        substrate,_ = fit_substrate(image, valid, anchor)
        if substrate is None:
            raise ValueError(f"No oxide plane in {objective}× revisit")
        contrast = image.astype(np.float32)/substrate-1
        # Discovery uses a red deficit only. A revisit confirms geometry; no
        # layer numbers are assigned with the changed WB/objective profile.
        if str(objective) in calibration:
            matrix = np.asarray(calibration[str(objective)]["pixel_to_stage_um"])
            pitch = np.sqrt(abs(np.linalg.det(matrix)))
        else:
            pitch = pitches[smaller]*registrations[objective]["pixel_scale_relative_to_reference"]
        pitches[objective] = float(pitch)
        filtered = cv2.GaussianBlur(contrast, (0,0), max(.5, .45/pitch))
        signed = filtered[...,1]-filtered[...,0]
        for method in methods:
            if method == "fixed red threshold":
                seed = (contrast[...,0]<-.035)&valid
                core = seed
            else:
                # Grow connected, weakly chromatic support from a stronger
                # color core. Compare this with the red-only baseline.
                seed = (signed>.014)&(filtered[...,0]<-.012)&valid
                core = (signed>.028)&(filtered[...,0]<-.024)&valid
            seed = cv2.morphologyEx(seed.astype(np.uint8),cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
            _, labels, stats, centers = cv2.connectedComponentsWithStats(seed,8)
            components[method,objective] = labels
            props[method,objective] = []
            core_count = np.bincount(labels[core], minlength=len(stats))
            for i in np.flatnonzero((stats[1:,cv2.CC_STAT_AREA]*pitch**2>=5)&(core_count[1:]>=9))+1:
                x,y,w,h,n = map(int,stats[i])
                if max(w,h)*pitch<=5 or n/(w*h)<.18 or n>labels.size*.08:
                    continue
                mask = labels[y:y+h,x:x+w]==i
                values = contrast[y:y+h,x:x+w][mask]
                props[method,objective].append(dict(id=int(i), center=centers[i].tolist(), area_um2=n*pitch**2,
                                             extent_um=max(w,h)*pitch, bbox=[x,y,w,h],
                                             measured_rgb_contrast_pct=(100*np.median(values,axis=0)).tolist()))
    pointer = next(r["pixel"] for r in records if r["kind"]=="registration" and r["objective"]==20)
    result = []
    for method in methods:
        aim = min(props[method,20],key=lambda r:np.linalg.norm(np.asarray(r["center"])-pointer))
        for upper,lower in ((50,20),(100,50)):
            matrix = np.asarray(registrations[upper]["matrix_reference_to_target"])
            original = components[method,lower] == aim["id"]
            probes=[]
            for candidate in props[method,upper]:
                xy = matrix[:,:2]@candidate["center"]+matrix[:,2]
                if np.linalg.norm(xy-aim["center"])>max(50., max(aim["bbox"][2:])):
                    continue
                mapped = cv2.warpAffine((components[method,upper]==candidate["id"]).astype(np.uint8),matrix,
                                        original.shape[::-1],flags=cv2.INTER_NEAREST)>0
                overlap=float((original&mapped).sum()/max(1,(original|mapped).sum()))
                probes.append((overlap,candidate))
            if not probes:
                result.append(dict(method=method,discovery_objective=lower,revisit_objective=upper,matched=False))
                break
            overlap, hit = max(probes,key=lambda item:item[0])
            result.append(dict(method=method,discovery_objective=lower,revisit_objective=upper,matched=overlap>=.25,
                               overlap_iou=overlap, discovery=aim, revisit=hit, registration=registrations[upper]))
            aim=hit
    counts={method:{m:len(props[method,m]) for m in (20,50,100)} for method in methods}
    write_json(out/"objective-revisit.json",dict(proposals_per_field=counts, pitch_um=pitches,
               scale_source="20× and 50× stage calibration; 100× from measured 100× to 50× image scale",
               confirmed_geometry=result, scope="Previously targeted candidate. No independent layer assignment or whole-field labels."))
    fig,axes=pyplot().subplots(1,3,figsize=(11,3.8),layout="constrained")
    selected=[r for r in result if r["method"]==methods[-1] and "discovery" in r]
    target={selected[0]["discovery_objective"]:selected[0]["discovery"]} if selected else {}
    target.update({r["revisit_objective"]:r["revisit"] for r in selected if "revisit" in r})
    for m, ax in zip((20,50,100),axes,strict=True):
        ax.imshow(images[m])
        if m in target:
            footprint = components[methods[-1],m]==target[m]["id"]
            ax.contour(footprint, levels=[.5], colors="#2aa982", linewidths=.9)
        ax.set(title=f"{m}× · {2.4 if m==20 else 1.6:g} mm",xticks=[],yticks=[])
    fig.suptitle("Provisional flake · red–green proposals at registered revisits")
    fig.savefig(out/"objective-revisit.png",dpi=150)
    pyplot().close(fig)


def run(history, cache, out):
    color=predictions(cache)
    spatial=spatial_transfer(history)
    write_rows(out/"empirical-aperture-transfer.csv",color)
    write_rows(out/"spatial-coordinate-controls.csv",spatial)
    results={}
    for objective in (20,50):
        rows=[r for r in color if r["objective"]==objective]
        results[objective]={m:float(np.sqrt(np.mean([r["signed_residual_pp"]**2 for r in rows if r["model"]==m])))
                            for m in ("constant","log iris","saturating aperture")}
    write_json(out/"empirical-aperture-scores.json",results)
    fig,axes=pyplot().subplots(1,3,figsize=(12,4),layout="constrained")
    for ax, objective in zip(axes[:2],(20,50),strict=True):
        for layer,color_code in ((1,"#3569ab"),(2,"#ac531f")):
            data=[r for r in color if r["objective"]==objective and r["channel"]=="R" and
                  r["layer"]==layer and r["model"]=="saturating aperture"]
            if objective == 20:
                ax.errorbar([r["iris"] for r in data], [r["measured"] for r in data],
                            yerr=[r["heterogeneity_pp"] for r in data], fmt="o", color=color_code, capsize=2,
                            label=f"{layer}L measured ± spatial SD")
            else:
                ax.scatter([r["iris"] for r in data],[r["measured"] for r in data],c=color_code,label=f"{layer}L measured")
            ax.scatter([r["iris"] for r in data],[r["predicted"] for r in data],c=color_code,marker="x",
                       label=f"{layer}L omitted setting")
        ax.set(xlabel="Iris (mm)",ylabel="Red contrast (%)",title=f"{objective}× · same terrace")
        ax.legend(frameon=False,fontsize=8)
    for region, marker in (("independent","o"),("terraces","^")):
        rows=[r for r in spatial if r["region"]==region and r["texture_sensor_corr"] is not None and
              r["texture_specimen_corr"] is not None]
        axes[-1].scatter([r["texture_sensor_corr"] for r in rows],[r["texture_specimen_corr"] for r in rows],marker=marker,label=region)
    axes[-1].plot([-1,1],[-1,1],c=".7",lw=1)
    axes[-1].set(xlabel="Sensor-aligned correlation",ylabel="Specimen-aligned correlation",title="High-pass dither structure")
    axes[-1].legend(frameon=False,fontsize=8)
    fig.savefig(out/"empirical-color-transfer.png",dpi=150)
    pyplot().close(fig)
    objective_revisit(history,out)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--cache",type=Path,default=Path("results/offline-optics-followup/inputs"))
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    run(args.history,args.cache,args.output)
