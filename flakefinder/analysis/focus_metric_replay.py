"""Replay measured cross and chip-edge focus stacks without opening hardware."""

import argparse
from collections import defaultdict
import csv
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from matplotlib.backends.backend_pdf import PdfPages

from flakefinder.history import history_path
from flakefinder.imaging.focus import estimate_focus, tenengrad
from flakefinder.imaging.images import gray, read_image, write_json
from flakefinder.imaging.log_backends import numba_kernel, reference_response, score
from flakefinder.analysis.report import pyplot
from flakefinder.workflows.chip_edge_focus import edge_plane
from flakefinder.analysis.autofocus_benchmark import image_path, load_json


SIGMAS = (.75,1.,1.5,2.)
ANALYSIS = Path(__file__).resolve().parents[2]/"results/calibration/2026-11-27_cross_experiment_analysis/edge_only_focus"


def table(path,rows):
    if rows:
        with path.open("x",newline="",encoding="utf-8") as stream:
            writer = csv.DictWriter(stream,fieldnames=sorted(set().union(*rows)))
            writer.writeheader()
            writer.writerows(rows)


def acquisitions(path,doc):
    groups = defaultdict(list)
    if "rows" in doc:
        direction = {1:"forward",-1:"reverse","up":"forward","down":"reverse"}.get(doc["direction"],doc["direction"])
        for i,row in enumerate(doc["rows"]):
            for j,raw in enumerate(row["frames"],1):
                groups[direction,row["target_um"]].append((dict(row,metadata=raw),path.parent/f"height_{i:02d}_{j}.png"))
    else:
        default = "forward" if doc.get("cross_xy_px") else None
        for row in doc["frames"]:
            direction = row.get("direction",default)
            if direction not in ("forward","reverse"):
                raise ValueError("Sweep direction unavailable")
            groups[direction,row["target_um"]].append((row,image_path(path.parent,row["path"])))
    for (direction,target),members in groups.items():
        frames = []
        for row,source in members:
            pixels = read_image(source)
            # The dense 23 Nov series stores full frames and a measured cross center.
            if doc.get("cross_xy_px") and not doc.get("roi_xywh"):
                x,y = np.rint(doc["cross_xy_px"]).astype(int)
                pixels = pixels[y-256:y+256,x-256:x+256].copy()
            frames.append(pixels)
        if len(frames) not in (1,2) or any(im.shape!=frames[0].shape for im in frames):
            raise ValueError("Expected one frame or two same-sized frames at each sampled height")
        times = [row.get("metadata",{}).get("received_monotonic_s") for row,_ in members]
        yield direction,target,float(np.median([row["z_um"] for row,_ in members])),frames,dict(
            first_frame_monotonic_s=times[0],pair_interval_s=times[1]-times[0] if len(times)==2 and None not in times else None,
            move_s=members[0][0].get("move_settle_s"),capture_s=members[0][0].get("acquire_readback_s"))


def mean_rgb(frames):
    return frames[0] if len(frames)==1 else cv2.addWeighted(frames[0],.5,frames[1],.5,0)


def fit_rows(rows):
    grouped = defaultdict(list)
    keys = ("run","objective","site","direction","metric","input")
    for row in rows:
        grouped[tuple(row[k] for k in keys)].append(row)
    result = []
    for label,items in grouped.items():
        values = [r for r in items if r["score"] is not None]
        fit = estimate_focus([r["z_um"] for r in values],[r["score"] for r in values],
                             sample_groups=[r["target_um"] for r in values],require_five=True)
        support = fit.get("fit",{})
        manual = items[0].get("manual_z_um")
        peak = fit["z_um"] if fit["accepted"] else None
        result.append(dict(zip(keys,label),samples=len(values),accepted=fit["accepted"],flags="|".join(fit["flags"]),
                           peak_um=peak,sampled_z_um=fit["sampled_z_um"],manual_z_um=manual,
                           fitted_minus_manual_um=peak-manual if None not in (peak,manual) else None,
                           rmse= support.get("rmse"),coefficients=support.get("coefficients"),
                           fit_origin_um=support.get("origin_um"),fit_z_um=support.get("z_um"),
                           residuals=support.get("residuals"),vertex_um=support.get("vertex_um")))
    return result


def cross_metrics(path,root,backend,doc=None):
    doc = load_json(path) if doc is None else doc
    if doc["status"] not in ("complete","accepted","rejected"):
        raise ValueError("Incomplete stack")
    run = path.parent.relative_to(root).as_posix()
    is_a0 = path.parent == history_path(root, "2026-11-27/objective-points/50/A0_stack")
    point = path.parent.with_name(path.parent.name.removesuffix("_stack"))/"observation.json"
    manual = load_json(point)["z_um"] if point.is_file() and "objective" in run else None
    rows, timing = [], []
    for direction,target,z,frames,metadata in acquisitions(path,doc):
        label = dict(run=run,objective=doc.get("objective",50),site=doc.get("feature_id",path.parent.parent.name),
                     direction=direction,target_um=target,z_um=z,manual_z_um=manual,
                     input="paired_rgb" if len(frames)==2 else "single_frame",**metadata)
        merged = mean_rgb(frames)
        image = gray(merged)
        for sigma in (*SIGMAS,3.,4.) if is_a0 else SIGMAS:
            pair = dict(label,metric=f"LoG {sigma:g}")
            start = perf_counter()
            opencv = score(image,sigma,"opencv_cached")
            cpu_ms = (perf_counter()-start)*1000
            start = perf_counter()
            value = score(image,sigma,backend)
            timing.append(dict(pair,opencv_cached_ms=cpu_ms,backend=backend,backend_ms=(perf_counter()-start)*1000,
                               abs_error=abs(value-opencv),rel_error=abs(value-opencv)/max(abs(opencv),1e-12)))
            rows.append(dict(pair,score=value))
            for i,frame in enumerate(frames):
                rows.append(dict(pair,input=f"frame_{i+1}",score=score(gray(frame),sigma,backend)))
            if is_a0:
                indiv = [score(gray(f),sigma,"opencv") for f in frames]
                rows.append(dict(pair,input="historical_mean_of_frame_scores",score=float(np.mean(indiv))))
                rows.append(dict(pair,input="float_rgb_average",score=score(np.mean([gray(f) for f in frames],axis=0),sigma)))
                rows.append(dict(pair,input="uint8_grayscale",score=score(cv2.cvtColor(merged,cv2.COLOR_RGB2GRAY),sigma)))
                response,_ = reference_response(image,sigma)
                rows.append(dict(pair,input="reflected_full_scale_normalized",score=float(np.mean(response**2)*sigma**4)))
                h,w = image.shape
                rows.append(dict(pair,input="center_256",score=score(image[h//2-128:h//2+128,w//2-128:w//2+128],sigma)))
        rows.append(dict(label,metric="Tenengrad",score=tenengrad(merged)))
    return rows,timing


def orient(rgb,side):
    if side in ("top","bottom"):
        rgb = rgb.transpose(1,0,2)
    return rgb[:,::-1] if side in ("right","bottom") else rgb


def edge_geometry(seed):
    """Use the stable RGB transition to establish a fixed normal in each stack."""
    h,w = seed.shape[:2]
    y_blocks = np.array_split(np.arange(h),12)
    profile = np.array([np.median(seed[b],axis=0) for b in y_blocks])
    derivative = np.linalg.norm(gaussian_filter1d(profile,3.,axis=1,order=1),axis=2)
    center = int(np.argmax(np.median(derivative,axis=0)[16:-16]))+16
    start,end = max(16,center-22),min(w-16,center+23)
    picks = derivative[:,start:end].argmax(axis=1)+start
    y = np.array([b.mean() for b in y_blocks])
    slope,offset = np.polyfit(y,picks,1)
    for _ in range(3):
        error = abs(picks-(slope*y+offset))
        keep = error <= max(3,2.5*np.median(error))
        if keep.sum()<6:
            raise ValueError("Edge line is unstable")
        slope,offset = np.polyfit(y[keep],picks[keep],1)
    rows,cols = np.ogrid[:h,:w]
    normal = (cols-(slope*rows+offset))/np.hypot(1,slope)
    x = np.arange(-31,32,dtype=np.float32)
    y = np.arange(24,h-24,dtype=np.float32)[:,None]
    map_x = slope*y+offset+x/np.hypot(1,slope)
    map_y = y-x*slope/np.hypot(1,slope)
    if not (map_x.min()>=0 and map_x.max()<=w-1):
        raise ValueError("Edge lacks paired pixels on both sides")
    return normal,x,map_x.astype(np.float32),map_y.astype(np.float32),float(slope)


def gradient_peak(x,derivative):
    local = np.flatnonzero(abs(x)<=7)
    peak = local[np.argmax(abs(derivative[local]))]
    sign = np.sign(derivative[peak])
    aligned = sign*derivative
    amplitude = float(aligned[peak])
    left = np.flatnonzero(aligned[:peak]<=amplitude/2)
    right = np.flatnonzero(aligned[peak+1:]<=amplitude/2)+peak+1
    width = None
    if amplitude>0 and len(left) and len(right):
        a,b = left[-1],right[0]
        lower = np.interp(amplitude/2,aligned[a:a+2],x[a:a+2])
        upper = np.interp(amplitude/2,aligned[b-1:b+1][::-1],x[b-1:b+1][::-1])
        width = float(upper-lower)
    opposite = float(max(0.,-aligned.min())/amplitude) if amplitude else None
    return amplitude,width,float(x[peak]),opposite


def edge_metrics(path,root,manual):
    doc = load_json(path)
    site = path.parent.name
    frames = [(direction,target,z,orient(mean_rgb(images),site.split("_")[0]))
              for direction,target,z,images,_ in acquisitions(path,doc)]
    seed = min(frames,key=lambda r:abs(r[2]-doc["initial_z_um"]))[3]
    normal,x,mx,my,slope = edge_geometry(seed)
    side_masks = {"chip":(normal>=8)&(normal<=48),"background":(normal<=-8)&(normal>=-48)}
    rows,profiles = [],[]
    hist = manual[site]
    for direction,target,z,rgb in frames:
        base = dict(run=path.parent.relative_to(root).as_posix(),objective=doc["objective"],site=site,
                    direction=direction,target_um=target,z_um=z,input="paired_rgb",manual_z_um=hist["z_um"])
        luma = gray(rgb)
        for sigma in SIGMAS:
            response,radius = reference_response(luma,sigma)
            interior = np.s_[radius:-radius,radius:-radius]
            energy = response[interior]**2
            rows.append(dict(base,metric=f"LoG {sigma:g} whole",score=float(energy.mean())))
            for side,mask in side_masks.items():
                selected = energy[mask[interior]]
                rows.append(dict(base,metric=f"LoG {sigma:g} {side}",score=float(selected.mean()) if selected.size else None))
        rows.append(dict(base,metric="Tenengrad whole",score=tenengrad(rgb)))
        profile = np.median(cv2.remap(rgb.astype(np.float32),mx,my,cv2.INTER_LINEAR),axis=0)
        for band,values in zip(("R","G","B","gray"),(*profile.T,profile@[.299,.587,.114])):
            derivative = gaussian_filter1d(values,1.,order=1)
            amplitude,width,center,opposite = gradient_peak(x,derivative)
            profiles.append(dict(base,band=band,intensity_dn=values.tolist(),gradient_dn_px=derivative.tolist(),
                                 amplitude_dn_px=amplitude,half_max_width_px=width,peak_x_px=center,opposite_lobe_ratio=opposite,
                                 edge_slope=slope))
            rows.extend([dict(base,metric=f"{band} gradient amplitude",score=amplitude),
                         dict(base,metric=f"{band} inverse gradient width",score=1/width if width and width>0 else None)])
    return rows,profiles


def read_csv(path):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def direction_runs(root):
    path = history_path(root, "2026-11-27/z-direction-check")
    for protocol in (path,path/"long-wait"):
        if not (protocol/"run.json").is_file():
            continue
        data = load_json(protocol/"run.json")
        for sweep in data["sweeps"]:
            direction = "forward" if sweep["direction"]==1 else "reverse"
            points = [dict(direction=direction,target_um=r["target"],z_um=r["readback"],path=f["path"],metadata=f["metadata"])
                      for r in sweep["entries"] for f in r["images"]]
            yield protocol/sweep["id"]/"stack.json",dict(status="complete",objective=50,feature_id="center",
                                                           frames=points,dwell_s=sweep["dwell_s"])


def surfaces(fits,manual,references):
    groups = defaultdict(dict)
    for row in sorted(fits,key=lambda r:"stacks-retry" in r["run"]):
        if row["accepted"]:
            groups[row["direction"],row["metric"]].setdefault(row["site"],row["peak_um"])
    groups["manual","Manual focus"] = {site:r["z_um"] for site,r in manual.items()}
    result,residuals = [],[]
    for (direction,metric),selection in groups.items():
        samples = [dict(manual[site],z_um=z) for site,z in selection.items()]
        coverage = dict.fromkeys(("top","bottom","left","right"),0)
        for row in samples:
            coverage[row["side"]]+=1
        summary = dict(direction=direction,metric=metric,edges=len(samples),**coverage)
        if min(coverage.values())>0:
            heldout = [dict(row) for row in references]
            plane = edge_plane(samples,heldout)
            errors = np.array([r["residual_um"] for r in heldout])
            result.append(dict(summary,plane=plane,heldouts=len(heldout),mae_um=float(np.mean(abs(errors))),
                               measured_minus_prediction_bias_um=float(np.mean(errors)),within_0_4=int(np.sum(abs(errors)<=.4))))
            residuals.extend(dict(direction=direction,metric=metric,**r) for r in heldout)
        else:
            result.append(summary)
    return result,residuals


def cross_plot(out,rows,fits):
    plt = pyplot()
    fig,axes = plt.subplots(2,2,figsize=(10,7),layout="constrained")
    for ax,direction,method in zip(axes.flat,("forward","reverse")*2,("historical_mean_of_frame_scores",)*2+("paired_rgb",)*2):
        for sigma in (*SIGMAS,3.,4.):
            metric = f"LoG {sigma:g}"
            points = sorted((r for r in rows if r["direction"]==direction and r["metric"]==metric and r["input"]==method),key=lambda r:r["z_um"])
            z,y = zip(*[(r["z_um"],r["score"]) for r in points])
            line, = ax.plot(z,np.array(y)/max(y),".-",label=f"σ={sigma:g}")
            fit = next(r for r in fits if r["direction"]==direction and r["metric"]==metric and r["input"]==method)
            if fit["accepted"]:
                ax.axvline(fit["peak_um"],color=line.get_color(),alpha=.45)
        ax.set(title=f"{direction.capitalize()} · {method.replace('_',' ')}",xlabel="Measured Z (µm)",ylabel="Normalized LoG")
    axes[0,0].legend(fontsize=8)
    fig.savefig(out/"A0-scale-sweeps.pdf")
    plt.close(fig)


def objective_plots(out,rows,fits):
    by_run = defaultdict(list)
    for row in rows:
        if row["input"]=="paired_rgb" and "/objective-points/" in row["run"]:
            by_run[row["run"]].append(row)
    peaks = {(r["run"],r["direction"],r["metric"]):r["peak_um"] for r in fits if r["input"]=="paired_rgb"}
    plt = pyplot()
    with PdfPages(out/"objective-sweeps.pdf") as pdf:
        for run,data in by_run.items():
            fig,axes = plt.subplots(1,2,figsize=(10,4),layout="constrained")
            for ax,direction in zip(axes,("forward","reverse")):
                for metric in (*(f"LoG {s:g}" for s in SIGMAS),"Tenengrad"):
                    points = sorted((r for r in data if r["direction"]==direction and r["metric"]==metric),key=lambda r:r["z_um"])
                    if not points:
                        continue
                    z,y = zip(*[(r["z_um"],r["score"]) for r in points])
                    line, = ax.plot(z,np.array(y)/max(y),".-",label=metric)
                    if (peak:=peaks.get((run,direction,metric))) is not None:
                        ax.axvline(peak,color=line.get_color(),alpha=.4)
                ax.set(title=direction.capitalize(),xlabel="Measured Z (µm)",ylabel="Normalized score")
                ax.legend(fontsize=8)
            fig.suptitle(run)
            pdf.savefig(fig)
            plt.close(fig)


def plane_plot(out,residuals):
    plt = pyplot()
    methods = ("Manual focus","LoG 0.75 whole","LoG 1 whole","LoG 1 chip","LoG 1 background",
               "Tenengrad whole","B gradient amplitude","B inverse gradient width")
    fig,axes = plt.subplots(2,4,figsize=(13,7),layout="constrained")
    for ax,method in zip(axes.flat,methods):
        rows = [r for r in residuals if r["metric"]==method and r["direction"] in ("manual","forward")]
        if rows:
            xy = np.array([r["xy_mm"] for r in rows])
            heat = ax.scatter(*xy.T,c=[r["residual_um"] for r in rows],cmap="coolwarm",vmin=-1,vmax=1)
        else:
            ax.text(.5,.5,"Insufficient four-side coverage",ha="center",transform=ax.transAxes)
        ax.set(title=method,xlabel="X (mm)",ylabel="Y (mm)",aspect="equal")
    if residuals:
        fig.colorbar(heat,ax=axes,label="Measured cross minus predicted edge-plane Z (µm)",extend="both")
    fig.savefig(out/"edge-plane-heldout-residuals.pdf")
    plt.close(fig)


def edge_plots(out,rows,fits,profiles):
    plt = pyplot()
    x = np.arange(-31,32)
    groups = defaultdict(list)
    for row in profiles:
        groups[row["run"],row["direction"]].append(row)
    with PdfPages(out/"edge-profiles-and-focus.pdf") as pdf:
        for (run,direction),data in groups.items():
            fig,axes = plt.subplots(3,4,figsize=(13,8),layout="constrained")
            for i,band in enumerate(("R","G","B","gray")):
                items = sorted((r for r in data if r["band"]==band),key=lambda r:r["z_um"])
                z = [r["z_um"] for r in items]
                for j,key in enumerate(("intensity_dn","gradient_dn_px")):
                    im = axes[j,i].pcolormesh(x,z,[r[key] for r in items],shading="auto",cmap="viridis" if j==0 else "coolwarm")
                    fig.colorbar(im,ax=axes[j,i],label="DN" if j==0 else "DN/px")
                    axes[j,i].set(title=band if j==0 else "First derivative",xlabel="Normal distance (px)",ylabel="Z (µm)")
            for ax,metrics in zip(axes[2],(("LoG 1 whole","LoG 1 chip","LoG 1 background"),("LoG 0.75 whole","LoG 2 whole","Tenengrad whole"),
                               tuple(f"{b} gradient amplitude" for b in ("R","G","B","gray")),
                               tuple(f"{b} inverse gradient width" for b in ("R","G","B","gray")))):
                for metric in metrics:
                    curve = sorted((r for r in rows if r["run"]==run and r["direction"]==direction and r["metric"]==metric and r["score"] is not None),key=lambda r:r["z_um"])
                    if not curve:
                        continue
                    z,y = zip(*[(r["z_um"],r["score"]) for r in curve])
                    line, = ax.plot(z,np.array(y)/max(y) if max(y)>0 else y,".-",label=metric)
                    fit = next(r for r in fits if r["run"]==run and r["direction"]==direction and r["metric"]==metric)
                    if fit["accepted"]:
                        ax.axvline(fit["peak_um"],color=line.get_color(),alpha=.5)
                ax.set(xlabel="Measured Z (µm)",ylabel="Normalized score")
                ax.legend(fontsize=6)
            fig.suptitle(f"{run} · {direction}")
            pdf.savefig(fig)
            plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path,help="Folder containing the dated lab sessions")
    parser.add_argument("output",type=Path)
    args = parser.parse_args(argv)
    root = args.archive.resolve()
    out = args.output
    out.mkdir(parents=True,exist_ok=False)
    paths = sorted(root.glob("2026-11-*/**/stack.json"))
    nb = numba_kernel()
    backend = "numba" if nb else "opencv_cached"
    if nb:
        nb[0].set_num_threads(min(nb[0].get_num_threads(),3))
        score(np.zeros((512,512),np.float32),1.,backend)
    manual = {r["site"]:dict(site=r["site"],side=r["side"],xy_mm=[float(r["x_mm"]),float(r["y_mm"])],z_um=float(r["z_um"]))
              for r in read_csv(ANALYSIS/"edge_fit_inputs.csv") if r["model"]=="Manual · 12 edges"}
    refs = [dict(site=r["site"],xy_mm=[float(r["x_mm"]),float(r["y_mm"])],z_um=float(r["raw_cross_z_um"]))
            for r in read_csv(ANALYSIS/"cross_predictions.csv") if r["model"]=="Manual · 12 edges"]
    crosses,edges,profiles,timing,skipped = [],[],[],[],[]
    for path in paths:
        relative = path.relative_to(root).as_posix()
        if any(s in relative for s in ("sio2-reference","quick_objective_stacks/quick_objective_50_baseline")):
            skipped.append(dict(run=relative,reason="Blank substrate or duplicate 25 November baseline"))
            continue
        try:
            if "/chip-edge-focus/stacks" in relative:
                rows,data = edge_metrics(path,root,manual)
                edges.extend(rows); profiles.extend(data)
            else:
                rows,bench = cross_metrics(path,root,backend)
                crosses.extend(rows); timing.extend(bench)
        except (ValueError,KeyError,OSError,cv2.error) as exc:
            skipped.append(dict(run=relative,reason=str(exc)))
    repeat_conditions = {}
    for path,doc in direction_runs(root):
        try:
            rows,bench = cross_metrics(path,root,backend,doc)
            repeat_conditions[path.parent.relative_to(root).as_posix()] = doc["dwell_s"]
            crosses.extend(rows); timing.extend(bench)
        except (ValueError,KeyError,OSError,cv2.error) as exc:
            skipped.append(dict(run=path.relative_to(root).as_posix(),reason=str(exc)))
    crossfits,edgefits = fit_rows(crosses),fit_rows(edges)
    surface,reference_errors = surfaces(edgefits,manual,refs)
    lookup = {(r["run"],r["direction"],r["metric"],r["input"]):r for r in crossfits}
    pair_deltas = []
    for (run,direction,metric,mode),row in lookup.items():
        if direction!="forward":
            continue
        reverse = lookup.get((run,"reverse",metric,mode),{}).get("peak_um")
        if None not in (row["peak_um"],reverse):
            pair_deltas.append(dict(run=run,objective=row["objective"],metric=metric,input=mode,
                                    forward_um=row["peak_um"],reverse_um=reverse,forward_minus_reverse_um=row["peak_um"]-reverse))
    repeats = defaultdict(list)
    for row in crossfits:
        run = row["run"]
        if not row["accepted"] or row["input"]!="paired_rgb":
            continue
        if run in repeat_conditions:
            group = ("50× same pose / dwell "+str(repeat_conditions[run])+" s",row["direction"],row["metric"])
        elif run.endswith(("/A0_stack","/A1_stack")):
            group = (run.rsplit("/",1)[0]+" A0/A1",row["direction"],row["metric"])
        else:
            continue
        repeats[group].append(row["peak_um"])
    repeat_rows = [dict(group=g,direction=d,metric=m,n=len(vals),peaks_um=vals,range_um=float(np.ptp(vals)))
                   for (g,d,m),vals in sorted(repeats.items()) if len(vals)>1]
    for name,rows in (("cross-scores",crosses),("cross-fits",crossfits),("direction-differences",pair_deltas),
                      ("scoring-times",timing),("repeatability",repeat_rows),("edge-scores",edges),("edge-fits",edgefits),("edge-profiles",profiles),
                      ("edge-plane-validation",surface),("edge-cross-residuals",reference_errors)):
        table(out/(name+".csv"),rows)
    write_json(out/"inventory.json",dict(cross_stacks=len({r["run"] for r in crosses}),edge_stacks=len({r["run"] for r in edges}),
                                         independent_crosses=len(refs),backend=backend,skipped=skipped))
    a0 = history_path(root, "2026-11-27/objective-points/50/A0_stack").relative_to(root).as_posix()
    if any(r["run"]==a0 for r in crosses):
        cross_plot(out,[r for r in crosses if r["run"]==a0],[r for r in crossfits if r["run"]==a0])
        objective_plots(out,crosses,crossfits)
    if profiles:
        edge_plots(out,edges,edgefits,profiles)
        plane_plot(out,reference_errors)
    print(out.resolve())


if __name__ == "__main__":
    main()
