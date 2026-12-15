"""Replay the December 15 WSe2 measurements from a copied winter-2026 root."""
import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows


def load(path):
    return json.loads(path.read_bytes())


def patch(image, box, origin=(0, 0)):
    x, y, w, h = box
    x, y = x-origin[0], y-origin[1]
    result = image[y:y+h, x:x+w]
    if min(x,y)<0 or result.shape!=(h,w,3):
        raise ValueError(f"{box} is outside the saved RGB image at origin {origin}")
    return result


def samples(folder, records, boxes, *, key="path", origin=(0,0)):
    values = {label:[] for label in boxes}
    for record in records:
        image = read_image(folder/record[key])
        for label, box in boxes.items():
            values[label].append(patch(image,box,origin))
    return {label:np.stack(frames).astype(np.float32) for label,frames in values.items()}


def contrast(patches):
    traces = {label:frames.mean((1,2)) for label,frames in patches.items()}
    return {label:100*(signal/traces["0L"]-1) for label,signal in traces.items() if label!="0L"}


def save(fig,out,name):
    fig.savefig(out/name,dpi=130)
    pyplot().close(fig)


def aperture(root,out,boxes):
    rows = []
    for path in sorted((root/"layers").glob("*/manifest.json")):
        m = load(path)
        for step,record in m["steps"].items():
            if record["status"]!="complete":
                continue
            attempt = path.parent/record["attempt"]
            result = load(attempt/"result.json")
            folder = path.parent/result["product_path"]
            patches = samples(folder,load(folder/"frames.json")["frames"],boxes)
            ratios = contrast(patches)
            rows.append(dict(site=path.parent.name,step=step,iris_mm=result["context"]["optics"]["aperture_mm"],
                focus_um=result["reference_focus_um"],exposure_ms=result["exposure_us"]/1000,
                max_roi_clip=float(max(np.max((a==255).mean((0,1,2))) for a in patches.values())),
                substrate_rgb_dn=patches["0L"].mean((0,1,2)).tolist(),
                mono_rgb_pct=ratios["1L"].mean(0).tolist(),bi_rgb_pct=ratios["2L"].mean(0).tolist(),
                gap_rgb_pp=(ratios["2L"]-ratios["1L"]).mean(0).tolist(),
                mono_sd_pp=ratios["1L"].std(0,ddof=1).tolist(),bi_sd_pp=ratios["2L"].std(0,ddof=1).tolist()))
    chosen = [r for r in rows if r["site"].endswith("-crop")]
    fig,ax = pyplot().subplots(2,2,figsize=(10,7),layout="constrained")
    ticks = [f'{r["iris_mm"]:g}' for r in chosen[:-1]]+["1.2 return"]
    for k,color in enumerate("rgb"):
        for layer,style in (("mono","o-"),("bi","s--")):
            ax[0,0].errorbar(ticks,[r[f"{layer}_rgb_pct"][k] for r in chosen],
                            yerr=[r[f"{layer}_sd_pp"][k] for r in chosen],fmt=style,color=color,
                            label=f"{color.upper()} {1 if layer=='mono' else 2}L")
        ax[0,1].plot(ticks,[r["gap_rgb_pp"][k] for r in chosen],"o-",color=color,label=color.upper())
    ax[0,0].legend(ncol=2,fontsize=8)
    ax[0,0].set_ylabel("Contrast vs oxide (%)")
    ax[0,1].set_ylabel("2L minus 1L (percentage points)")
    ax[1,0].plot(ticks,[r["exposure_ms"] for r in chosen],"o-")
    ax[1,0].set_ylabel("Delivered exposure (ms)")
    ax[1,1].plot(ticks,[r["focus_um"]-chosen[0]["focus_um"] for r in chosen],"o-")
    ax[1,1].set_ylabel("Focus shift from first 1.2 mm (µm)")
    for axis in ax.flat: axis.set_xlabel("Iris (mm)")
    fig.suptitle("20× annotated WSe₂ | same field, protected ROIs, 5 frames per condition")
    save(fig,out,"aperture.png")
    return rows


def burst_data(root,out,boxes):
    rows, curves = [], []
    rg = {}
    for path in sorted(root.rglob("burst.json")):
        d=load(path)
        records=[r for r in map(json.loads,(path.parent/"frames.jsonl").read_text(encoding="utf-8").splitlines()) if r["status"]=="saved"]
        if not records:
            continue
        iris=d["context"].get("optics",{}).get("aperture_mm")
        branch=path.parent.relative_to(root).as_posix()
        origin=(d.get("roi_xywh") or [0,0])[:2]
        row=dict(source=branch,iris_mm=iris,exposure_ms=records[0]["metadata"]["exposure_us"]/1000,
                 saved=len(records),fps=d["accepted_fps"],backlog_wait_s=d["backlog_wait_s"],capture_s=d["capture_s"],
                 cap_fps=d["rate_cap_fps"],missing_ids=d["missing_camera_ids"],encoded_mb=d["bytes"]/1e6)
        rows.append(row)
        if "layers" not in path.relative_to(root).parts or len(records)<30:
            continue
        patches = samples(path.parent,records,boxes,origin=origin)
        ratios=contrast(patches)
        if "-crop/" in branch:
            bare = patches["0L"].mean((0,1,2))
            rg[iris] = {label:(100*(a.mean(0)/bare-1)).reshape(-1,3) for label,a in patches.items()}
        row.update(mono_rgb_pct=ratios["1L"].mean(0).tolist(),bi_rgb_pct=ratios["2L"].mean(0).tolist(),
                   protected_clip=float(max(np.max((a==255).mean((0,1,2))) for a in patches.values())))
        times=np.asarray([r["elapsed_s"] for r in records])
        row["oxide_drift_dn_per_min"]=np.polyfit(times/60,patches["0L"].mean((1,2)),1)[0].tolist()
        a=patches["0L"]
        baseline=None
        for n in (1,2,4,8,16):
            k=len(a)//(2*n)
            if not k: continue
            avg=a[:2*k*n].reshape(2*k,n,*a.shape[1:]).mean(1)
            noise=np.median((avg[1::2]-avg[::2]).std((1,2)),axis=0)/np.sqrt(2)
            if baseline is None: baseline=noise
            curves.append(dict(source=branch,iris_mm=iris,exposure_ms=row["exposure_ms"],n=n,pairs=k,
                noise_rgb_dn=noise.tolist(),ideal_rgb_dn=(baseline/np.sqrt(n)).tolist(),
                effective_rgb_n=[float((b/v)**2) if v>0 else None for b,v in zip(baseline,noise)]))
    fig,axs=pyplot().subplots(1,2,figsize=(11,4.2),layout="constrained")
    for source in sorted({c["source"] for c in curves}):
        c=[r for r in curves if r["source"]==source]
        if "-crop/" not in source and "-short-" not in source: continue
        label=f'{c[0]["iris_mm"]:g} mm, {c[0]["exposure_ms"]:g} ms'
        line,=axs[0].loglog([r["n"] for r in c],[r["noise_rgb_dn"][1] for r in c],"o-",label=label)
        axs[0].loglog([r["n"] for r in c],[r["ideal_rgb_dn"][1] for r in c],"--",color=line.get_color(),alpha=.5)
    axs[0].legend(fontsize=8); axs[0].set(xlabel="Frames averaged",ylabel="0L green pair-difference noise (DN)")
    first=next(r for r in rows if r["cap_fps"]==0)
    cropped=[r for r in rows if "layers/" in r["source"]]
    series=[first,*cropped]
    labels=["Full frame\nuncapped",*[f'{r["iris_mm"]:g} mm\n{r["exposure_ms"]:g} ms' for r in cropped]]
    axs[1].bar(labels,[r["fps"] for r in series],color=["#ac532d"]+["#507c94"]*len(cropped))
    axs[1].set_ylabel("Saved frames / acquisition second")
    axs[1].tick_params(axis="x",labelsize=8)
    save(fig,out,"burst-noise-throughput.png")
    fig,axes = pyplot().subplots(1,2,sharex=True,sharey=True,figsize=(9,4),layout="constrained")
    for ax,(iris,groups) in zip(axes,sorted(rg.items()),strict=True):
        for label,values in groups.items():
            ax.scatter(*values[:,:2].T,s=10,alpha=.4,label=label)
            ax.scatter(*values[:,:2].mean(0),s=55,marker="x",c="black")
        ax.axhline(0,color="gray",linewidth=.7)
        ax.axvline(0,color="gray",linewidth=.7)
        ax.set(title=f"{iris:g} mm",xlabel="Red contrast (%)")
    axes[0].set_ylabel("Green contrast (%)")
    axes[1].legend()
    fig.suptitle("20× WSe₂ high-SNR means | pixels inside the three recorded ROIs")
    save(fig,out,"red-green-high-snr.png")
    return rows,curves


def wb_exposure(root,out,boxes):
    review=next((root/"reviews").glob("annotated-chain-*"))
    figures,ax=pyplot().subplots(2,2,figsize=(11,7),layout="constrained")
    wb, exposure = [], []
    for source in sorted((root/"reviews").glob("*/white-balance_*/results.json")):
        j=load(source)
        base=None
        for i,s in enumerate(j["settings"]):
            patches=samples(source.parent,s["frames"],boxes,key="image")
            means=patches["0L"].mean((0,1,2))
            if base is None: base=means
            wb.append(dict(run=source.parent.name,setting=i,wb=s["white_balance_rgb"],
                           substrate_dn=means.tolist(),relative_rgb_pct=(100*(means/base-1)).tolist(),
                           mono_rgb_pct=contrast(patches)["1L"].mean(0).tolist(),bi_rgb_pct=contrast(patches)["2L"].mean(0).tolist(),
                           pair_noise_rgb_dn=(np.diff(patches["0L"],axis=0).std((1,2)).mean(0)/np.sqrt(2)).tolist(),
                           max_clipped_rgb=np.max([(a==255).mean((0,1,2)) for a in patches.values()],axis=0).tolist()))
    chosen=[w for w in wb if "_185334_" in w["run"]]
    for c,color in enumerate("rgb"):
        ax[0,0].plot(range(len(chosen)),[r["relative_rgb_pct"][c] for r in chosen],"o-",color=color)
        ax[0,1].plot(range(len(chosen)),[100*r["max_clipped_rgb"][c] for r in chosen],"o-",color=color)
    for axis in ax[0]:
        axis.set_xticks(range(len(chosen)),[f'{r["wb"][0]}/{r["wb"][2]}' for r in chosen],rotation=35)
        axis.set_xlabel("Delivered red/blue WB codes")
    ax[0,0].set_ylabel("Substrate response relative to first (%)")
    ax[0,1].set_ylabel("Worst of 0L/1L/2L clipping (%)")
    source=next(review.glob("exposure_*/results.json"))
    for s in load(source)["settings"]:
        p=samples(source.parent,s["frames"],boxes,key="image")
        exposure.append(dict(ms=s["exposure_us"]/1000,oxide_rgb_dn=p["0L"].mean((0,1,2)).tolist(),
            max_clipped_rgb=np.max([(x==255).mean((0,1,2)) for x in p.values()],axis=0).tolist()))
    for c,color in enumerate("rgb"):
        ax[1,0].plot([r["ms"] for r in exposure],[r["oxide_rgb_dn"][c] for r in exposure],"o-",color=color)
        ax[1,1].plot([r["ms"] for r in exposure],[100*r["max_clipped_rgb"][c] for r in exposure],"o-",color=color)
    ax[1,0].set_ylabel("Oxide mean (DN)"); ax[1,1].set_ylabel("Worst of 0L/1L/2L clipping (%)")
    for axis in ax[1]: axis.set_xlabel("Exposure (ms), fixed WB and 1.2 mm iris")
    figures.suptitle("Native camera response | three small annotated interior ROIs")
    save(figures,out,"wb-and-exposure.png")
    return wb,exposure


def focus_time(root,out,boxes):
    inventory=[]
    fig,ax=pyplot().subplots(1,2,figsize=(11,4.4),layout="constrained")
    for path in sorted(root.glob("*/*/*/*/stack.json")):
        j=load(path)
        rel=path.relative_to(root)
        elapsed=j.get("elapsed_s",0)
        f=j.get("focus",{}).get(j.get("selected_focus_curve"),{})
        inventory.append(dict(path=rel.as_posix(),finish_local=datetime.fromtimestamp(path.stat().st_mtime).isoformat(),
                              elapsed_s=elapsed,frames=len(j["frames"]),status=j["status"],
                              fwd_accepted=f.get("forward",{}).get("accepted"),rev_accepted=f.get("reverse",{}).get("accepted"),
                              direction_difference_um=f.get("direction_difference_um"),error=j.get("error")))
        if path.parent.name=="reference" and ("defocus-wide" in rel.parts[1] or "iris-full" in rel.parts[1] and "01-aperture" in rel.parts[2]):
            description="8.5 mm reference" if "defocus-wide" in rel.parts[1] else "1.2 mm crop" if "-crop" in rel.parts[1] else "1.2 mm full frame"
            for direction,style in (("forward","-"),("reverse","--")):
                frames=[r for r in j["frames"] if r["direction"]==direction and r.get("repeat")==0]
                scores=np.asarray([r["log_energy"] for r in frames])
                ax[0].plot([r["z_um"] for r in frames],scores/max(scores),style,label=f"{description}, {direction}")
    src=next((root/"diffraction").glob("annotated-defocus-20x-20261215/*/diffraction/stack.json"))
    s=load(src)
    frames=[dict(r,path=r.get("full_frame_path") or r["path"]) for r in s["frames"]]
    patches=samples(src.parent,frames,boxes,origin=(0,0) if s["frames"][0].get("full_frame_path") else s["roi_xywh"][:2])
    ratios=contrast(patches)
    x=np.array([r["z_um"] for r in s["frames"]])-s["reference_focus_um"]
    defocus=[]
    for z in np.unique(x):
        defocus.append(dict(z_um=float(z),mono_rgb_pct=ratios["1L"][x==z].mean(0).tolist(),
                            bi_rgb_pct=ratios["2L"][x==z].mean(0).tolist()))
    for c,color in enumerate("rgb"):
        for layer,style in (("mono","o-"),("bi","s--")):
            ax[1].plot([r["z_um"] for r in defocus],[r[f"{layer}_rgb_pct"][c] for r in defocus],style,color=color)
    ax[0].legend(fontsize=7); ax[0].set(xlabel="Measured Z (µm)",ylabel="Normalized LoG focus score")
    ax[1].axvline(0,color="gray"); ax[1].set(xlabel="Z relative to independent focus (µm)",ylabel="Contrast to oxide (%)",title="1.2 mm defocus, solid 1L, dashed 2L")
    save(fig,out,"focus-and-defocus.png")
    fig,ax=pyplot().subplots(figsize=(10,4.3),layout="constrained")
    records=sorted([r for r in inventory if r["elapsed_s"]],key=lambda r:r["finish_local"])
    labels=[datetime.fromisoformat(r["finish_local"]).strftime("%H:%M:%S") for r in records]
    ax.bar(labels,[r["elapsed_s"] for r in records],color=["#bd5f44" if r["fwd_accepted"] is False else "#507c94" for r in records])
    ax.tick_params(axis="x",rotation=45)
    ax.set(xlabel="File modification time (local), preserved by transfer",ylabel="Measured stack runtime (s)",title="Time spent in each recorded focus or science stack")
    save(fig,out,"stack-time.png")
    return inventory,defocus


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    root,out=args.archive,args.output
    out.mkdir(parents=True,exist_ok=True)
    boxes=load(next((root/"reviews").glob("annotated-chain-*/verified-boxes.json")))["boxes"]
    aperture_rows=aperture(root,out,boxes)
    bursts,noise=burst_data(root,out,boxes)
    wb,exposure=wb_exposure(root,out,boxes)
    stacks,defocus=focus_time(root,out,boxes)
    groups=dict(aperture=aperture_rows,bursts=bursts,noise=noise,white_balance=wb,
                exposure=exposure,stacks=stacks,defocus=defocus)
    for name,rows in groups.items():
        write_rows(out/f"{name}.csv",rows)
    write_json(out/"measurements.json",dict(boxes=boxes,**groups))


if __name__=="__main__":
    main()
