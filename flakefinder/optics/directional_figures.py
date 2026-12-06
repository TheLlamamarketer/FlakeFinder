"""Summarize signed-edge validation and render full-frame optical comparisons."""

import argparse
from collections import defaultdict
import csv
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt,shift

from flakefinder.imaging.log_backends import reference_response
from flakefinder.optics.datasets import read_json
from flakefinder.optics.directional import COMPONENTS,NAMES,components
from flakefinder.optics.directional_physics import instruments,predict
from flakefinder.optics.directional_replay import CASES,X,run_pair
from flakefinder.optics.diffraction import monochrome,reflection_map
from flakefinder.optics.edge_profiles import sample
from flakefinder.optics.fresnel import measured_pair
from flakefinder.optics.prepare import write_rows


def csv_rows(file):
    with file.open(newline="",encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def available(results):
    return [band for band in CASES if (results/band/"fit.json").is_file()]


def summarize(results):
    scores,defocus,agreement = [],[],[]
    for band in available(results):
        source = results/band
        groups = defaultdict(list)
        for r in csv_rows(source/"metrics.csv"):
            groups[(r["split"],r["model"])].append(r)
        for (split,model),rows in sorted(groups.items()):
            rms = np.array([float(r["rms_substrate"]) for r in rows])
            normalized = np.array([float(r["plateau_normalized_rms"]) for r in rows])
            log = np.array([float(r["log_error_at_curve_scale"]) for r in rows])
            scores.append(dict(band=band,split=split,model=model,profile_count=len(rows),
                               rms_substrate_pct=float(np.median(rms)*100),
                               plateau_normalized_pct=float(np.nanmedian(normalized)*100) if np.isfinite(normalized).any() else None,
                               plateau_valid_count=int(np.isfinite(normalized).sum()),
                               log_curve_rms=float(np.sqrt(np.mean(log**2)))))
        groups.clear()
        for r in csv_rows(source/"defocus.csv"):
            groups[(r["scope"],r.get("registration","Sweep-level XY"),r["model"])].append(r)
        for (split,mode,model),rows in sorted(groups.items()):
            valid = [r for r in rows if r["error_um"]]
            z = np.array([float(r["error_um"]) for r in valid])
            kept = np.array([r["accepted"]=="True" for r in valid],bool)
            defocus.append(dict(band=band,scope=split,registration=mode,model=model,frames=len(rows),
                                estimated=len(valid),accepted=int(kept.sum()),
                                mae_all_um=float(np.mean(abs(z))) if len(z) else None,
                                mae_accepted_um=float(np.mean(abs(z[kept]))) if kept.any() else None))
        with np.load(source/"profiles.npz") as a:
            for n,direction in enumerate(NAMES):
                i,j = np.flatnonzero(a["bins"]==n)
                for t,z in enumerate(a["z_um"]):
                    raw = a["profiles_substrate"][t]
                    shape = a["profiles_plateau"][t]
                    near = abs(a["x_um"])<1.25
                    agreement.append(dict(band=band,z_um=z,direction=direction,first=a["edge_names"][i],second=a["edge_names"][j],
                                          agreement_rms_pct_substrate=100*np.sqrt(np.mean((raw[i,near]-raw[j,near])**2)),
                                          agreement_rms_pct_plateau=100*np.sqrt(np.mean((shape[i,near]-shape[j,near])**2)),
                                          first_step_pct_substrate=100*a["material_step"][t,i],
                                          second_step_pct_substrate=100*a["material_step"][t,j]))
    return scores,defocus,agreement


def draw_components(results,out,plt):
    bands = available(results)
    for normalization in ("substrate","plateau"):
        fig,axes = plt.subplots(len(bands),4,figsize=(11,2*len(bands)),layout="constrained",squeeze=False)
        for row,band in enumerate(bands):
            with np.load(results/band/"profiles.npz") as a:
                distribution = a["components_"+normalization]
                x,z = a["x_um"],a["z_um"]
            odd = distribution[:,1:]
            limit = max(.01,np.nanpercentile(abs(odd),97)) if np.isfinite(odd).any() else .1
            for col,component in enumerate(COMPONENTS):
                ax = axes[row,col]
                opts = dict(cmap="coolwarm",vmin=-limit,vmax=limit) if col else dict(cmap="gray")
                image = ax.pcolormesh(x,z,distribution[:,col],shading="nearest",**opts)
                ax.set_title(component if not row else "")
                if col==0:
                    ax.set_ylabel(f"{'White · green' if band=='white' else band+' nm'}\nMeasured Z (µm)")
                if row==len(bands)-1:
                    ax.set_xlabel("Normal distance (µm)")
                if col in (0,3):
                    fig.colorbar(image,ax=ax,fraction=.048,pad=.02)
        fig.savefig(out/f"components-{normalization}.png",dpi=165)
        plt.close(fig)


def select_asymmetric(summary,band):
    choices = [r for r in summary if r["band"]==band and r["model"] in ("B","C","D","E")
               and r["split"]=="held-out edges and Z"]
    baseline = next(r for r in summary if r["band"]==band and r["model"]=="A" and r["split"]=="held-out edges and Z")
    # Select on withheld training-sweep edges/heights. Repeat rows remain a check.
    def relative_loss(r):
        return (float(r["rms_substrate_pct"])/float(baseline["rms_substrate_pct"])
                +float(r["log_curve_rms"])/float(baseline["log_curve_rms"]))
    return min(choices,key=relative_loss)["model"]


def component_validation(results):
    rows = []
    for band in available(results):
        info = read_json(results/band/"fit.json")
        with np.load(results/band/"profiles.npz") as a:
            ids = np.isin(a["z_um"],info["omitted_z_um"])
            z = a["z_um"][ids]
            bins,normals,x = a["bins"],a["normal_xy"],a["x_um"]
            measured = a["components_substrate"][ids]
        for label,record in info["models"].items():
            y = predict(record["all"]["parameters"],info["wavelength_used_um"],z-info["common_focus_coordinate_origin_um"],
                        x,np.array(info["matrix"]),normals,info["material_ratio"])
            prediction = components(y[...,None],bins)[...,0]
            for i,name in enumerate(COMPONENTS):
                inside = abs(x)<=1.25
                rms = lambda values:float(np.sqrt(np.mean(values[:,i,inside]**2)))*100
                rows.append(dict(band=band,model=label,component=name,measured_rms_pct=rms(measured),
                                 predicted_rms_pct=rms(prediction),residual_rms_pct=rms(measured-prediction)))
    return rows


def focus_plots(results,out,summary,plt):
    fig,axes = plt.subplots(2,2,figsize=(10,6.4),layout="constrained")
    for ax,band in zip(axes.flat,available(results)):
        source = csv_rows(results/band/"metrics.csv")
        key = select_asymmetric(summary,band)
        q = [r for r in source if r["split"]=="held-out Z"]
        z = sorted({float(r["z_um"]) for r in q})
        models = [("A","Observed","log_observed"),("A","Symmetric","log_predicted"),
                  (key,f"Asymmetric ({key})","log_predicted"),
                  ("Directional empirical","Empirical","log_predicted")]
        curves = [np.asarray([np.mean([float(r[column]) for r in q
                                     if r["model"]==m and float(r["z_um"])==height]) for height in z])
                  for m,_,column in models]
        for (_,name,_),c in zip(models,curves,strict=True):
            ax.plot(z,c/max(curves[0]),".-",label=name)
        ax.set(title=band if band=="white" else band+" nm",xlabel="Measured Z (µm)",ylabel="Edge LoG / measured peak")
    axes[0,0].legend(fontsize=8,frameon=False)
    for ax in list(axes.flat)[len(available(results)):]:
        ax.set_visible(False)
    fig.savefig(out/"focus-curves.png",dpi=155)
    plt.close(fig)


def synthesize(labels,p,matrix,wave,z,ratio):
    signed = distance_transform_edt(labels)-distance_transform_edt(~labels)
    signed -= .5*np.sign(signed)
    signed = shift(signed,[2*p["dy_camera_px"],2*p["dx_camera_px"]],order=1,mode="nearest")
    # The rendered mask is locally dilated in camera pixels. In the fitted
    # straight-edge model the same offset is applied in physical micrometres.
    fx,fy = np.gradient(signed)
    norm = np.hypot(fx,fy)
    normal = np.stack((fy,fx),axis=-1)/np.maximum(norm[...,None],1e-8)
    scale = np.linalg.norm(normal@np.linalg.inv(matrix),axis=-1)
    expanded = signed+2*p["outline_um"]*np.where(scale>0,scale,1/np.sqrt(abs(np.linalg.det(matrix))))>0
    field = reflection_map(expanded,measured_pair(ratio,p["phase_rad"]))
    pupil,source = instruments(p)
    return monochrome(field,matrix/2,wave,z-p["z0_um"],pupil,source,samples_per_pixel=2)


def image_log(rows,band,scope,z,images,region,noise_image=None):
    noise = None
    if noise_image is not None:
        noise_response,radius = reference_response(noise_image,1.)
        noise = noise_response[radius:-radius,radius:-radius]**2
    edge = region[radius:-radius,radius:-radius] if noise is not None else None
    for label,image in zip(("Measured","Symmetric","Asymmetric"),images,strict=True):
        response,r = reference_response(image,1.)
        valid = response[r:-r,r:-r]**2
        rows.append(dict(band=band,split=scope,model=label,z_um=float(z),
                         image_log=float(np.mean(valid)),
                         edge_band_log=float(np.mean(valid[region[r:-r,r:-r]]))))
        if label=="Measured" and noise is not None:
            rows.append(dict(band=band,split=scope,model="Measured, pair noise removed",z_um=float(z),
                             image_log=max(0.,float(np.mean(valid-noise))),
                             edge_band_log=max(0.,float(np.mean((valid-noise)[edge])))))


def full_scene(root,prepared,results,out,band,summary,plt,whole_log=None):
    info = read_json(results/band/"fit.json")
    work,check,edges,bins,matrix,pitch,wave,mask,fine,_ = run_pair(
        root,prepared,band,info.get("reference_token"),info.get("repeat_token"))
    selected = select_asymmetric(summary,band)
    ratio,z0 = info["material_ratio"],info["common_focus_coordinate_origin_um"]
    if check and info["repeat_scored_z_um"]:
        target = check
        scope = "Independent repeat"
        z = min(info["repeat_scored_z_um"],key=lambda v:abs(v-z0))
    else:
        target = work
        scope = "Omitted Z"
        z = min(info["omitted_z_um"],key=lambda v:abs(v-z0))
    fitted = [info["models"][key]["all"]["parameters"] for key in ("A",selected)]

    def render(sweep,height):
        i = np.argmin(abs(sweep.z-height))
        observed = shift(sweep.images[i]/sweep.backgrounds[i],-sweep.offset[::-1],order=1,mode="nearest")
        return [observed,*[synthesize(fine,p,matrix,wave,height-z0,ratio) for p in fitted]]

    images = render(target,z)
    measured = images[0]
    fig,axes = plt.subplots(1,5,figsize=(13,3.35),layout="constrained")
    region = abs(distance_transform_edt(mask)-distance_transform_edt(~mask))<=9
    local = np.s_[48:-48,48:-48]
    span = max(.04,float(np.quantile(abs(measured-images[1])[region],.95)))
    hi = max(ratio*1.12,float(np.percentile(measured,98)))
    lo = min(1.,float(np.percentile(measured,3)))
    for i,ax in enumerate(axes):
        data = images[i] if i<3 else measured-images[i-2]
        opts = dict(cmap="gray",vmin=lo,vmax=hi) if i<3 else dict(cmap="coolwarm",vmin=-span,vmax=span)
        im = ax.imshow(data[local],**opts)
        ax.set(xticks=[],yticks=[],title=("Measured","Symmetric",f"Asymmetric ({selected})",
                                         "Symmetric residual","Asymmetric residual")[i])
    fig.colorbar(im,ax=axes[3:],location="bottom",shrink=.75,label="Residual / substrate")
    fig.suptitle(f"Same cross · {band+' nm' if band!='white' else 'white light'} · {z:.2f} µm")
    fig.savefig(out/f"full-image-{band}.png",dpi=170)
    plt.close(fig)
    fig,axes = plt.subplots(4,2,figsize=(8,8),sharex=True,sharey=True,layout="constrained")
    profiles = []
    for d,group in enumerate(np.flatnonzero(bins==i) for i in range(4)):
        for col,j in enumerate(group):
            edge = edges[j]
            values = [sample(image[...,None],edge,X/pitch[j])[0][:,0] for image in images]
            profiles.append(values)
            for y,name in zip(values,("Measured","Symmetric","Asymmetric"),strict=True):
                axes[d,col].plot(X,y,label=name)
            axes[d,col].set(title=f"{NAMES[d]} · {edge.name}")
            if not col:
                axes[d,col].set_ylabel("Intensity / substrate")
            if d==3:
                axes[d,col].set_xlabel("Normal distance (µm)")
    axes[0,0].legend(fontsize=8,frameon=False)
    fig.savefig(out/f"eight-edges-{band}.png",dpi=165)
    plt.close(fig)
    np.savez_compressed(out/f"full-image-{band}.npz",measured=measured,symmetric=images[1],asymmetric=images[2],
                        normal_distance_um=X,profiles=profiles,
                        edge_names=[edges[j].name for i in range(4) for j in np.flatnonzero(bins==i)])
    if whole_log is not None:
        for label,sweep,heights in (("Omitted Z",work,info["omitted_z_um"]),
                                   ("Independent repeat",check,info["repeat_scored_z_um"])):
            for height in heights:
                scene = images if label==scope and height==z else render(sweep,height)
                data_z = sweep.sweep.data["z_um"]
                frames = sweep.pixels[data_z==height]
                noise = None
                if len(frames)==2:
                    d = (frames[0].astype(float)-frames[1])/(2*sweep.backgrounds[np.argmin(abs(sweep.z-height))])
                    noise = shift(d,-sweep.offset[::-1],order=1,mode="nearest")
                image_log(whole_log,band,label,height,scene,region,noise)
    return dict(band=band,z_um=float(z),frame_sweep=target.sweep.record["sweep"],asymmetric_model=selected,
                symmetric_rms=float(np.sqrt(np.mean((measured-images[1])[region]**2))),
                asymmetric_rms=float(np.sqrt(np.mean((measured-images[2])[region]**2))))


def draw_image_log(rows,out,plt):
    bands = [b for b in CASES if any(r["band"]==b for r in rows)]
    fig,axes = plt.subplots(len(bands),2,figsize=(10,2.4*len(bands)),layout="constrained",squeeze=False)
    stats = []
    for i,band in enumerate(bands):
        for j,scope in enumerate(("Omitted Z","Independent repeat")):
            ax = axes[i,j]
            data = [r for r in rows if r["band"]==band and r["split"]==scope]
            if not data:
                ax.set_axis_off()
                continue
            observed = sorted((r for r in data if r["model"]=="Measured"),key=lambda r:r["z_um"])
            z = [r["z_um"] for r in observed]
            y = np.array([r["image_log"] for r in observed])
            scale = y.max()
            ax.plot(z,y/scale,"o-",label="Measured",color="black")
            corrected = {r["z_um"]:r["image_log"] for r in data if r["model"]=="Measured, pair noise removed"}
            adjusted = np.asarray([corrected.get(height,np.nan) for height in z])
            if corrected:
                ax.plot(z,adjusted/scale,":",label="Measured, pair noise removed",color=".45")
            for key,style in (("Symmetric","--"),("Asymmetric","-")):
                model = sorted((r for r in data if r["model"]==key),key=lambda r:r["z_um"])
                p = np.array([r["image_log"] for r in model])
                ax.plot(z,p/scale,"."+style,label=key)
                stats.append(dict(band=band,split=scope,model=key,heights=len(y),
                                  image_log_curve_rms=float(np.sqrt(np.mean(((p-y)/scale)**2))),
                                  noise_adjusted_curve_rms=float(np.sqrt(np.nanmean(((p-adjusted)/scale)**2)))
                                  if corrected else None,
                                  peak_z_error_um=float(z[np.argmax(p)]-z[np.argmax(y)]),
                                  measured_peak_at_boundary=int(np.argmax(y)) in (0,len(y)-1)))
            ax.set(title=f"{band if band=='white' else band+' nm'} · {scope}",
                   xlabel="Measured Z (µm)",ylabel="Image LoG / measured peak")
    axes[0,0].legend(frameon=False,fontsize=8)
    fig.savefig(out/"image-focus-curves.png",dpi=160)
    plt.close(fig)
    write_rows(out/"image-focus-curves.csv",rows)
    write_rows(out/"image-focus-summary.csv",stats)


def main(argv=None):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("prepared",type=Path)
    p.add_argument("results",type=Path)
    p.add_argument("--scenes",nargs="+",choices=CASES)
    p.add_argument("--figure-directory",default="figures")
    p.add_argument("--image-focus",action="store_true",help="Render all held-out heights to validate whole-image LoG")
    args = p.parse_args(argv)
    bands = available(args.results)
    if not bands:
        p.error("No fitted bands in the result directory")
    if args.scenes and set(args.scenes)-set(bands):
        p.error("Requested scene has no fitted band in the result directory")
    out = args.results/args.figure_directory
    out.mkdir(exist_ok=False)
    scores,defocus,agreement = summarize(args.results)
    write_rows(out/"validation-summary.csv",scores)
    write_rows(out/"defocus-summary.csv",defocus)
    write_rows(out/"same-facing-edges.csv",agreement)
    write_rows(out/"component-validation.csv",component_validation(args.results))
    draw_components(args.results,out,plt)
    focus_plots(args.results,out,scores,plt)
    log = [] if args.image_focus else None
    write_rows(out/"scenes.csv",[full_scene(args.archive,args.prepared,args.results,out,band,scores,plt,log)
                                 for band in (args.scenes or bands)])
    if log:
        draw_image_log(log,out,plt)


if __name__=="__main__":
    main()
