"""Review WSe2 white balance on native data and build separate display products."""
from itertools import combinations
import json

import numpy as np

from flakefinder.analysis.stationary_response import measurements
from flakefinder.hardware.camera import processing_codes, white_balance_codes
from flakefinder.imaging.display_contrast import contrast_profile, crop_box, render_display
from flakefinder.imaging.flatfield import FlatFields, apply_gain
from flakefinder.imaging.images import read_image, write_json, write_png, preview_pixels
from flakefinder.optics.prepare import write_rows


def optional_map(config, key, base, shape):
    if key not in config:
        return None
    data = np.load(base/config[key],allow_pickle=False)
    if data.shape != shape:
        raise ValueError(f"{key} must have native image dimensions")
    return data


def prepare_displays(config, base, output):
    path = base/config["image"]
    if path.suffix==".npz":
        with np.load(path,allow_pickle=False) as moments:
            image = moments["unconditional_mean_dn"]
            packed = moments.get("ceiling_mask_packed")
            clipped = np.unpackbits(packed,count=image.size).reshape(image.shape).astype(bool) if packed is not None else image>=255
    else:
        image = read_image(path)
        if image.dtype!=np.uint8:
            raise ValueError("This display recipe expects RGB24 or an unconditional RGB24 burst mean")
        clipped = image>=255
    if image.ndim!=3 or image.shape[-1]!=3:
        raise ValueError("A native RGB image or mean is required")
    shape = image.shape[:2]
    labels = optional_map(config,"labels",base,shape)
    exclude = optional_map(config,"exclude_mask",base,shape)
    exclude = np.zeros(shape,bool) if exclude is None else exclude.astype(bool)
    for box in config.get("exclude_rois",[]):
        crop_box(exclude,box)[:] = True
    include = optional_map(config,"include_mask",base,shape)
    flat = optional_map(config,"flatfield_gain",base,shape)
    flat_source = config.get("flatfield_gain")
    origin = (0,0)
    if flat is not None and (not np.isfinite(flat).all() or (flat<=0).any()):
        raise ValueError("Flat-field gain must be finite and positive")
    if flat is None and path.suffix==".npz" and (path.parent/"burst.json").is_file():
        burst = json.loads((path.parent/"burst.json").read_bytes())
        ctx = burst.get("context", {})
        journal = path.parent/"frames.jsonl"
        if ctx.get("illumination")=="broadband" and ctx.get("optics") and ctx.get("objective") and journal.is_file():
            with journal.open(encoding="utf-8") as stream:
                frame = next((row for line in stream if (row := json.loads(line))["status"]=="saved"),None)
            if frame is not None:
                field = FlatFields().match(frame["metadata"],ctx["objective"],ctx["optics"])
                if field is not None:
                    flat, flat_source = field.gain, field.digest
                    origin = tuple((burst.get("roi_xywh") or [0,0])[:2])
    corrected = image if flat is None else apply_gain(image,flat,origin=origin)
    output.mkdir(parents=True,exist_ok=True)
    records = {}
    write_png(output/"native-rgb-preview.png",preview_pixels(np.rint(image).astype(np.uint8)))
    np.savez_compressed(output/"range-and-clipping-masks.npz",excluded_from_stretch=exclude,native_clipped=clipped)
    purposes = config.get("purposes",["discovery","classification"] if labels is not None else ["discovery"])
    for purpose in purposes:
        settings = config.get(purpose,{})
        profile = contrast_profile(corrected,config["substrate_roi"],include=include,exclude=exclude,
                                   labels=labels,purpose=purpose,native_clipped=clipped,**settings)
        profile.update(source=str(path),live_compatible=flat is None,flatfield_gain_source=flat_source,
                       substrate_roi=config["substrate_roi"],source_frame_wh=list(shape[::-1]))
        preview = render_display(corrected,profile)
        write_png(output/f"{purpose}-display.png",preview)
        write_json(output/f"{purpose}-preset.json",profile)
        records[purpose] = profile
    if labels is not None:
        rows = []
        valid = ~exclude & ~clipped.any(axis=2)
        if include is not None:
            valid &= include.astype(bool)
        for purpose,profile in records.items():
            bare = np.asarray(profile["substrate_rgb_dn"])
            preview = render_display(corrected,profile)
            for layer in sorted(set(np.unique(labels[valid]))-{254,255}):
                inside = valid & (labels==layer)
                rows.append(dict(purpose=purpose,layer=int(layer),pixels=int(inside.sum()),
                                 camera_contrast_rgb_pct=(100*(corrected[inside].mean(0)/bare-1)).tolist(),
                                 flatfield_applied=flat is not None,
                                 display_mean_rgb_dn=preview[inside].mean(0).tolist(),
                                 display_clipped_rgb_fraction=((preview[inside]==0)|(preview[inside]==255)).mean(0).tolist()))
        write_rows(output/"display-vs-native.csv",rows)
    return records


def burst_measurements(directory, boxes):
    import json
    from flakefinder.workflows.stationary_burst import recorded_pixels
    result = json.loads((directory/"burst.json").read_bytes())
    if result["status"]!="complete":
        raise ValueError(f"Only complete bursts can be compared: {directory}")
    with (directory/"frames.jsonl").open(encoding="utf-8") as stream:
        metadata = next((row["metadata"] for line in stream for row in [json.loads(line)] if row["status"]=="saved"),None)
    if metadata is None:
        raise ValueError(f"No retained frames in {directory}")
    patches = [[] for _ in boxes]
    for image,_ in recorded_pixels(directory):
        for series,box in zip(patches,boxes,strict=True):
            series.append(crop_box(image,box).copy())
    codes = tuple(metadata.get(k) for k in ("exposure_us","gain","mode","color","width","height","roi_left","roi_top"))
    yield (codes,list(white_balance_codes(metadata)),processing_codes(metadata)),[np.stack(p) for p in patches]


def compare_wb(config,base,output):
    """Report camera DN and noise before any display adjustment."""
    regions = config["layer_rois"]
    if "0L" not in regions or len(regions)<2:
        raise ValueError("Provide independently identified 0L and at least one thin-layer ROI")
    names = list(regions)
    boxes = list(regions.values())
    runs, pairs = [], []
    sources = [("sweep",base/config["sweep"])] if config.get("sweep") else []
    sources.extend((label,base/path) for label,path in config.get("bursts",{}).items())
    if not sources:
        raise ValueError("Provide a WB sweep or completed high-SNR burst directory")
    common = None
    for label,path in sources:
        series = measurements(path,boxes) if path.is_file() else burst_measurements(path,boxes)
        for setting,((codes,wb,processing),patches) in enumerate(series):
            signature = codes,processing
            if common is not None and common!=signature:
                raise ValueError("Compare WB profiles at matched exposure, gain, geometry and processing")
            common = signature
            traces = {}
            rows = {}
            for name,patch in zip(names,patches,strict=True):
                values = patch.astype(np.float32)
                saturated = values==255
                # A common valid set across the series avoids changing the measured area over time.
                valid = ~saturated.any(axis=0)
                den = valid.sum(axis=(0,1))
                sums = (values*valid).sum(axis=(1,2))
                traces[name] = np.divide(sums,den,out=np.full_like(sums,np.nan),where=den>0)
                differences = np.diff(values,axis=0)
                noise = [float(np.median(np.std(differences[...,c][:,valid[...,c]],axis=1))/np.sqrt(2))
                         if len(differences) and den[c]>1 else None for c in range(3)]
                rows[name] = dict(clipped_rgb_fraction=saturated.mean((0,1,2)).tolist(),
                                  mean_rgb_dn=finite(traces[name].mean(0)),p99_rgb_dn=np.percentile(values,99,axis=(0,1,2)).tolist(),
                                  temporal_pair_noise_dn=noise,frames=len(values))
            bare = traces["0L"]
            for name,row in rows.items():
                with np.errstate(divide="ignore",invalid="ignore"):
                    row["contrast_rgb_pct"] = finite((100*(traces[name]/bare-1)).mean(0))
            baseline = runs[0]["regions"]["0L"]["mean_rgb_dn"] if runs else None
            if baseline is not None:
                rows["0L"]["response_vs_first_profile_pct"] = [
                    100*(v/b-1) if b and v is not None else None for v,b in zip(rows["0L"]["mean_rgb_dn"],baseline)]
            runs.append(dict(source=label,setting=setting,wb_rgb=wb,exposure_ms=codes[0]/1000,gain=codes[1],regions=rows))
            for a,b in combinations(names,2):
                delta = traces[a]-traces[b]
                if not np.isfinite(delta).all() or max(rows[a]["clipped_rgb_fraction"]+rows[b]["clipped_rgb_fraction"])>.002:
                    pairs.append(dict(source=label,setting=setting,a=a,b=b,status="clipped_or_missing_roi_signal"))
                    continue
                mean = delta.mean(0)
                sd = delta.std(0,ddof=1) if len(delta)>1 else np.full(3,np.nan)
                covariance = np.cov(delta,rowvar=False) if len(delta)>3 else None
                with np.errstate(divide="ignore",invalid="ignore"):
                    cnr = finite(np.abs(mean)/sd)
                pairs.append(dict(source=label,setting=setting,a=a,b=b,status="measured",difference_rgb_dn=finite(mean),
                                  paired_temporal_cnr=cnr,
                                  covariance_rgb_dn2=covariance.tolist() if covariance is not None else None,
                                  mahalanobis=float(np.sqrt(max(0.,mean@np.linalg.solve(covariance,mean))))
                                  if covariance is not None and np.linalg.matrix_rank(covariance)==3 else None))
    write_json(output/"wb-response.json",dict(runs=runs,pairs=pairs,roi_boxes=regions))
    write_rows(output/"wb-roi-response.csv",[dict(source=r["source"],setting=r["setting"],wb_rgb=r["wb_rgb"],roi=k,**row)
              for r in runs for k,row in r["regions"].items()])
    write_rows(output/"wb-pair-separation.csv",pairs)
    if runs:
        from flakefinder.analysis.report import pyplot
        fig,axes = pyplot().subplots(1,2,figsize=(10,4),layout="constrained")
        for c,ch in enumerate("RGB"):
            axes[0].plot([r["regions"]["0L"].get("response_vs_first_profile_pct",[0,0,0])[c] for r in runs],
                         "o-",color=ch.lower(),label=ch)
            axes[1].plot([r["regions"][names[1] if names[0]=="0L" else names[0]]["contrast_rgb_pct"][c]
                          for r in runs],"o-",color=ch.lower())
        ticks = ["/".join(map(str,r["wb_rgb"])) for r in runs]
        for ax in axes:
            ax.set_xticks(range(len(ticks)),ticks,rotation=35,ha="right")
            ax.set_xlabel("Delivered WB codes (R/G/B)")
        axes[0].set_ylabel("Substrate change from baseline (%)")
        axes[1].set_ylabel("Thin-layer contrast vs substrate (%)")
        axes[0].legend()
        fig.savefig(output/"wb-response.png",dpi=135)
        pyplot().close(fig)


def finite(vector):
    return [float(v) if np.isfinite(v) else None for v in vector]
