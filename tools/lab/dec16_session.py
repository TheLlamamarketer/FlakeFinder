"""Read the December 16 copied journals and native TIFFs without modifying them."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.layer_profiles import averaged, features, masks_from_archive, ref_data, verify_monolayer
from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.detection.region_layer_map import model_scores
from flakefinder.imaging.images import read_image, write_json
from flakefinder.imaging.flatfield import FlatFields
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.filter_reflectance import analyze_fixed_band, box_stats, correct_band_frames
from flakefinder.workflows.optical_research import read


def completed(root, kind):
    for manifest in sorted((root/kind).glob("*/manifest.json")):
        for step in read(manifest)["steps"].values():
            if step["status"]=="complete":
                path = manifest.parent/step["attempt"]/"result.json"
                yield manifest.parent, read(path)


def contrast_roi(image, oxide, masks):
    base = image[oxide].mean(0)
    if np.min(base)<=0:
        raise ValueError("Nonpositive oxide normalization")
    return [dict(layer=layer,pixels=int(keep.sum()),oxide_rgb_dn=base.tolist(),
                 contrast_rgb_pct=(100*(image[keep].mean(0)/base-1)).tolist(),
                 spatial_sd_rgb_pp=(100*image[keep].std(0)/base).tolist(),
                 clipped_rgb_fraction=(image[keep]==255).mean(0).tolist())
            for layer,keep in masks.items() if keep.any()]


def field_replay(campaign, previous, out, *, focus_root=None):
    _, old = ref_data(previous)
    template = read_image(old[2.4][1][0])
    truth,evidence = masks_from_archive(previous,template.shape[:2])
    x,y,w,h = evidence["boxes"]["0L"]
    truth[y:y+h,x:x+w]=0
    textured = np.full(truth.shape,255,np.uint8)
    cache = {}
    registrations, iris_rows, z_rows = [],[],[]
    for kind in ("layers","diffraction"):
        root = (focus_root or campaign) if kind == "diffraction" else campaign
        for site,result in completed(root,kind):
            if not site.name.startswith("annotated-"):
                continue
            product = site/result["product_path"]
            journal = read(product/("frames.json" if kind=="layers" else "stack.json"))
            items=journal["frames"]
            focus = result["reference_focus_um"]
            paths=[product/r.get("full_frame_path",r["path"]) for r in items]
            rgb=averaged(paths) if kind=="layers" else read_image(paths[min(range(len(items)),key=lambda i:abs(items[i]["z_um"]-focus))])
            proof=register_views(template,rgb,textured,cache,exclude_bottom=0)
            setup=dict(site=site.name, attempt=Path(result["product_path"]).parent.name,
                       iris_mm=float(result["context"]["optics"]["aperture_mm"]),
                       exposure_ms=result["exposure_us"]/1000, focus_um=focus)
            accepted = bool(proof and proof["inliers"]>=20 and proof["inlier_rmse_target_px"]<=2
                            and .95<=proof["pixel_scale_relative_to_reference"]<=1.05
                            and proof["inlier_reference_coverage"]>.03)
            registrations.append(dict(setup,accepted=accepted,evidence=proof))
            if not accepted:
                continue
            mapped=cv2.warpAffine(truth,np.asarray(proof["matrix_reference_to_target"]),rgb.shape[1::-1],
                                  flags=cv2.INTER_NEAREST,borderValue=255)
            oxide=mapped==0
            keep={n:distance_transform_edt(mapped==n)>3 for n in (1,2,5)}
            if oxide.sum()<100 or any(mask.sum()<50 for mask in keep.values()):
                continue
            if kind=="layers":
                iris_rows.extend(dict(setup,**row) for row in contrast_roi(rgb,oxide,keep))
            else:
                for path,entry in zip(paths,items,strict=True):
                    rgb=read_image(path)
                    for row in contrast_roi(rgb,oxide,keep):
                        z_rows.append(dict(setup,**row,offset_um=entry["z_um"]-focus,
                                           direction=entry["direction"],log_energy=entry["log_energy"]))
    write_json(out/"session-field-registration.json",registrations)
    write_rows(out/"session-aperture.csv",iris_rows)
    write_rows(out/"session-defocus.csv",z_rows)
    return iris_rows,z_rows


def spectral_run(campaign, out):
    rows, states = [], []
    fields = FlatFields()
    for path in sorted(campaign.glob("filter_reflectance_*/run.json")):
        run=read(path)
        states.append(dict(run=path.parent.name, status=run["status"],
                           bands=[dict(label=b.get("label"),status=b["status"]) for b in run["bands"]]))
        note=next(path.parent.glob("*important.txt"),None)
        if note is None:
            continue
        physical_560=all(value in note.read_text(encoding="utf-8-sig").lower() for value in ("540nm","560nm"))
        if not physical_560:
            raise ValueError("Check spectral wavelength correction note")
        names=run["configuration"]["names"]
        for folder in sorted(p for p in path.parent.iterdir() if p.is_dir()):
            band=folder.name.split("-")[0]
            if not band.endswith("nm") and not folder.name.startswith("unfiltered-"):
                continue
            groups=[]
            for jp in sorted(folder.glob("*/*.json")):
                g=read(jp)
                if "rois" not in g or "frames" not in g:
                    continue
                try:
                    frames=g["frames"]
                    for frame in frames:
                        stats=box_stats(read_image(folder/frame["file"]),g["rois"])
                        frame.update(mean_dn=stats["mean_dn"],clip=stats["clip"])
                except OSError:
                    continue
                groups.append(g)
            lights=sorted([g for g in groups if g["name"].startswith("light-") and not g["name"].endswith("-return")],
                          key=lambda g:g["exposure_us"])
            darks=[g for g in groups if g["name"].startswith("dark-")]
            repeat=next((g for g in groups if g["name"].endswith("-return")),None)
            if len(lights)<3 or not repeat or any(g["exposure_us"] not in {d["exposure_us"] for d in darks} for g in lights):
                continue
            nominal = int(band[:-2]) if band.endswith("nm") else None
            wavelength=560 if nominal==540 else nominal
            recorded=next((b["status"] for b in run["bands"] if b.get("attempt")==folder.name),"uncommitted")
            correction = correct_band_frames(folder, [*lights, repeat, *darks], fields, run.get("optics"),
                f"{wavelength}nm" if wavelength else "broadband", run.get("filter_placement") if wavelength else None)
            rows.extend(dict(run=path.parent.name,band=folder.name,recorded_nm=nominal,physical_nm=wavelength,
                             journal_status=recorded,exposure_groups=len(lights),
                             flatfield_status=correction["status"],flatfield_sha256=correction.get("sha256"),**row)
                        for row in analyze_fixed_band(lights,darks,repeat,names))
    write_rows(out/"session-spectra.csv",rows)
    write_json(out/"session-spectrum-status.json",states)
    return rows


def burst_controls(campaign,out, *, calibration=None):
    summaries=[]
    paths = set(campaign.glob("**/burst.json"))
    if calibration is not None:
        paths.update(calibration.glob("**/burst.json"))
    for p in sorted(paths):
        j=read(p)
        if j["status"]!="complete":
            continue
        c=j["context"]
        frames=[read_image(f) for f in sorted(p.parent.glob("frame-*.tif"))[:8]]
        if not frames:
            continue
        pixels=np.stack(frames)
        flat=np.median(pixels,axis=0)
        green=flat[...,1]
        level=float(np.median(green))
        noise=np.diff(pixels.astype(np.float32),axis=0).std((1,2)).mean(0)/np.sqrt(2) if len(frames)>1 else None
        source_root = campaign if p.is_relative_to(campaign) else calibration
        summaries.append(dict(source=p.parent.relative_to(source_root).as_posix(), illumination=c.get("illumination"),
                              iris_mm=c.get("optics",{}).get("aperture_mm"),retained=j["saved"],
                              sample_frames=len(frames), fps=j["accepted_fps"],backlog_wait_s=j["backlog_wait_s"],
                              rgb_mean_dn=pixels.mean((0,1,2)).tolist(),rgb_ceiling_fraction=(pixels==255).mean((0,1,2)).tolist(),
                              rgb_noise_pair_dn=noise.tolist() if noise is not None else None,
                              green_field_p95_p05_pct=float(100*np.ptp(np.percentile(green,[5,95]))/level) if level else None))
    write_rows(out/"session-bursts.csv",summaries)


def monolayer_noise(campaign, site, mask_file, out, *, calibration=None):
    mask=np.load(mask_file,allow_pickle=False)
    review=read(out/"separate-monolayer.json")
    shifts={review["mask_reference_iris_mm"]:(0,0)}
    shifts.update({a["iris_mm"]:a["shift_px"] for a in review["alignment"] if a["status"]=="registered"})
    darks={}
    for path in (calibration or campaign).glob("high-snr*/burst.json"):
        journal=read(path)
        if "matched light " in journal["context"].get("illumination",""):
            target=journal["context"]["illumination"].split("matched light ")[-1]
            darks[target]=path
    records=[]
    for path in sorted(site.glob("*/high-snr/burst.json")):
        journal=read(path)
        iris=float(journal["context"]["optics"]["aperture_mm"])
        if iris not in shifts or journal["status"]!="complete":
            continue
        x,y,w,h=journal["roi_xywh"]
        dx,dy=shifts[iris]
        moved=cv2.warpAffine(mask,np.float32([[1,0,dx],[0,1,dy]]),mask.shape[::-1],
                             flags=cv2.INTER_NEAREST,borderValue=255)
        crop=moved[y:y+h,x:x+w]
        keep=[distance_transform_edt(crop==layer)>2 for layer in (0,1)]
        if any(s.sum()<20 for s in keep):
            continue
        dark_path=darks.get(path.parent.relative_to(campaign).as_posix())
        dark=0
        matched=False
        if dark_path:
            dj=read(dark_path)
            lc=journal["context"]["reference_metadata"]["recorded_camera_profile"]
            with (dark_path.parent/"frames.jsonl").open(encoding="utf-8") as stream:
                profiles=[json.loads(line)["metadata"]["recorded_camera_profile"] for line in stream]
            keys=("exposure_us","gain","white_balance_rgb","processing","sensor_mode_code","frame_wh","trigger_mode")
            m=dark_path.parent/dj["moments"]
            if (profiles and all(all(lc.get(k)==p.get(k) for k in keys) for p in profiles)
                    and dj["roi_xywh"]==journal["roi_xywh"] and m.is_file()):
                with np.load(m) as moments:
                    dark=moments["unconditional_mean_dn"]
                matched=True
        series=[[],[]]
        for frame in sorted(path.parent.glob("frame-*.tif")):
            native=read_image(frame)
            corrected=native.astype(np.float32)-dark
            for bucket,selection in zip(series,keep,strict=True):
                bucket.append(corrected[selection])
        a,b=map(np.asarray,series)
        if min(len(a),len(b))<2:
            continue
        for n in (1,2,4,8,16):
            blocks=len(a)//n
            if blocks<2:
                continue
            pooled=[]
            means=[]
            for values in (a,b):
                stack=values[:blocks*n].reshape(blocks,n,*values.shape[1:]).mean(1)
                pooled.append(stack.var(0,ddof=1).mean(0))
                means.append(stack.mean((0,1)))
            if (means[0]<=0).any():
                continue
            noise=np.sqrt((pooled[0]+pooled[1])/2)
            records.append(dict(iris_mm=iris,attempt=path.parent.parent.name,matched_dark_subtracted=matched,
                                frames=len(a),block_frames=n,blocks=blocks,oxide_pixels=int(keep[0].sum()),
                                mono_pixels=int(keep[1].sum()),contrast_rgb_pct=(100*(means[1]/means[0]-1)).tolist(),
                                temporal_noise_rgb_dn=noise.tolist(),
                                temporal_cnr_rgb=np.divide(abs(means[1]-means[0]),noise,
                                                           out=np.zeros(3),where=noise>0).tolist()))
    write_rows(out/"session-monolayer-noise.csv",records)


def monolayer_background(site, mask_file, out):
    profile_set=read(out/"profiles.json")["profiles"]
    mask=np.load(mask_file,allow_pickle=False)
    review=read(out/"separate-monolayer.json")
    shifts={review["mask_reference_iris_mm"]:(0,0)}
    shifts.update({a["iris_mm"]:a["shift_px"] for a in review["alignment"] if a["status"]=="registered"})
    diagnostics=[]
    for path in sorted(site.glob("*/samples/frames.json")):
        result=read(path.parent.parent/"result.json")
        iris=float(result["context"]["optics"]["aperture_mm"])
        if iris not in shifts:
            continue
        dx,dy=shifts[iris]
        oxide=cv2.warpAffine(mask,np.float32([[1,0,dx],[0,1,dy]]),mask.shape[::-1],
                             flags=cv2.INTER_NEAREST,borderValue=255)==0
        profile=profile_set[str(iris)]
        image=averaged([path.parent/r["path"] for r in read(path)["frames"]])
        colors,valid,evidence=features(image,np.asarray(profile["anchor_rgb_dn"])*result["exposure_us"]/profile["exposure_us"])
        scores={}
        for layer,(center,inverse,cutoff) in profile["models"].items():
            score=model_scores(colors[oxide&valid],[(np.asarray(center),np.asarray(inverse),cutoff)])
            scores[layer]=float(np.median(score))
        diagnostics.append(dict(iris_mm=iris,attempt=path.parent.parent.name,valid_oxide=int((oxide&valid).sum()),
                                oxide_rgb_contrast_pct=(100*np.median(colors[oxide&valid],axis=0)).tolist(),
                                training_oxide_rgb_pct=(100*np.asarray(profile["models"]["0"][0])).tolist(),
                                median_scores=scores,background_fit=evidence))
    write_json(out/"session-monolayer-background.json",diagnostics)


def figures(out, aperture, defocus, spectra, repeat):
    p=pyplot()
    fig,axes=p.subplots(2,2,figsize=(11,7),layout="constrained")
    for layer in (1,2,5):
        rows=sorted((r for r in aperture if r["layer"]==layer),key=lambda r:r["iris_mm"])
        if rows:
            axes[0,0].plot([r["iris_mm"] for r in rows],[r["contrast_rgb_pct"][0] for r in rows],"o-",label=f"{layer}L")
    for iris in sorted({r["iris_mm"] for r in defocus}):
        rows=[r for r in defocus if r["iris_mm"]==iris and r["layer"]==1 and "extended" in r["site"]]
        if not rows:
            continue
        groups=defaultdict(list)
        for r in rows:
            groups[round(r["offset_um"],2)].append(r["log_energy"])
        z=sorted(groups)
        score=np.array([np.mean(groups[v]) for v in z])
        axes[0,1].plot(z,score/score.max(),"o-",label=f"{iris:g} mm")
    for channel,color in zip("RGB",("firebrick","forestgreen","royalblue"),strict=True):
        rows=sorted((r for r in spectra if r["physical_nm"] and r["channel"]==channel),key=lambda r:r["physical_nm"])
        if rows:
            axes[1,0].plot([r["physical_nm"] for r in rows],[r["substrate_rate_dn_per_ms"] for r in rows],"o-",color=color,label=channel)
    for site in ("center","far","monolayer"):
        rows=[r for r in repeat if r["site"]==site and r["status"]=="complete"]
        if rows:
            axes[1,1].plot([r["cycle"] for r in rows],[r["corrected_residual_um"] for r in rows],"o-",label=site)
    axes[1,1].axhspan(-.5,.5,color="0.8",alpha=.6)
    for ax,xlabel,ylabel in zip(axes.flat,("Iris (mm)","Offset from fitted focus (um)","Physical filter (nm)","Repeat cycle"),
                               ("Red camera contrast (%)","Normalized focus score","Oxide slope (DN/ms)","Plane residual (um)"),strict=True):
        ax.set(xlabel=xlabel,ylabel=ylabel)
        if ax.get_legend_handles_labels()[0]:
            ax.legend()
    fig.savefig(out/"session-overview.png",dpi=150)
    p.close(fig)
    strongest={}
    for row in spectra:
        wavelength=row["physical_nm"]
        if wavelength and (wavelength not in strongest or row["substrate_rate_dn_per_ms"]>
                           strongest[wavelength]["substrate_rate_dn_per_ms"]):
            strongest[wavelength]=row
    if strongest:
        fig,ax=p.subplots(figsize=(7,4),layout="constrained")
        for region,color in (("A","#3887ff"),("B","#d65de8")):
            points=[(nm,row) for nm,row in sorted(strongest.items()) if row[f"{region}_pct"] is not None]
            ax.plot([nm for nm,_ in points],[r[f"{region}_pct"] for _,r in points],color=color,label=f"Region {region}")
            for nm,row in points:
                ax.errorbar(nm,row[f"{region}_pct"],yerr=row[f"{region}_repeat_se_pp"],fmt="o",color=color,
                            markerfacecolor=color if row["quality"]=="passes" else "white")
        ax.axhline(0,color="gray",linewidth=.7)
        ax.set(xlabel="Physical filter center (nm)",ylabel="Substrate-relative camera contrast (%)",
               title="50x WSe2 · strongest camera channel per band")
        ax.legend()
        fig.savefig(out/"session-spectral-contrast.png",dpi=150)
        p.close(fig)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("previous",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--spectra",type=Path,help="Spectral campaign directory if archived separately")
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    organized = (args.archive / "Layers and aperture").is_dir()
    campaign = args.archive / ("Layers and aperture" if organized else "research/winter-2026")
    spectra_root = args.archive / "Spectra" if organized else campaign
    focus_root = args.archive / "Focus and surface" if organized else campaign
    calibration = args.archive / "Calibration" if organized else campaign
    studies = args.archive / "Studies" if organized else args.archive
    reviews = args.archive / "Reviews/reviews" if organized else campaign / "reviews"
    spectra=spectral_run(args.spectra or spectra_root,args.output)
    aperture,defocus=field_replay(campaign,args.previous,args.output,focus_root=focus_root)
    burst_controls(campaign,args.output,calibration=calibration)
    queue=next(studies.glob("lab-queue-*"))
    repeat=read(queue/"plane-repeatability/status.json")["sites"]
    write_rows(args.output/"session-plane-repeats.csv",repeat)
    figures(args.output,aperture,defocus,spectra,repeat)
    mask=next(reviews.glob("offline-*/independent-mask.npy"))
    site=next((campaign/"layers").glob("verified-mono-*"))
    verify_monolayer(site,args.output/"profiles.json",mask,args.output)
    monolayer_noise(campaign,site,mask,args.output,calibration=calibration)
    monolayer_background(site,mask,args.output)


if __name__=="__main__":
    main()
