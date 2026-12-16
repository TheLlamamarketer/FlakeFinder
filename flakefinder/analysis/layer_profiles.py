"""Native WSe2 aperture profiles, spatial evaluation, and original-tile classification."""
import argparse
from itertools import combinations, pairwise
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.flake_candidates import fit_substrate, valid_pixels
from flakefinder.analysis.report import pyplot
from flakefinder.detection.region_layer_map import contrast_features, gaussian_model, model_scores, extract_regions
from flakefinder.imaging.images import read_image, write_json
from flakefinder.imaging.flatfield import FlatFields, apply_gain
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.optical_research import read

UNKNOWN = 255
LAYERS = tuple(range(6))
LAYER_COLORS = ("#aaaaaa", "#3887ff", "#d65de8", "#ed6c4a", "#ffd651", "#4ed497")
ASSET = Path(__file__).parents[1]/"calibration/assets/research-wse2-reference.npz"


def averaged(paths):
    frames = [read_image(p) for p in paths]
    return np.rint(np.mean(frames,axis=0,dtype=np.float32)).astype(np.uint8)


def background(image, anchor, field=None):
    valid = valid_pixels(image,None,None,None)
    measured = image if field is None else apply_gain(image, field.gain)
    estimate, evidence = fit_substrate(measured,valid,np.asarray(anchor))
    if estimate is None:
        raise ValueError(f"Insufficient oxide-colored support for background: {evidence}")
    return estimate,valid.astype(bool),evidence


def features(image, anchor, field=None):
    bare,valid,evidence = background(image,anchor,field)
    measured = image if field is None else apply_gain(image, field.gain)
    return contrast_features(cv2.bilateralFilter(measured,5,8,2),bare),valid,evidence


def training_field(fields, metadata, context, *, required=False):
    calibration = fields.measurement(metadata,context)
    if required and calibration.field is None:
        raise ValueError(f"Matching flat field required for layer measurements: {calibration.status}")
    return calibration.field


def matching_training_field(fields, model, metadata, context, *, required=False):
    digest = model.get("flatfield_sha256")
    if digest is None:
        if required:
            raise ValueError("Fit the layer profile with a matching flat field before scoring")
        return None
    field = training_field(fields, metadata, context,required=required)
    if field is None or field.digest!=digest:
        raise ValueError("Flat-field calibration differs from the frozen layer profile")
    return field


def fit_models(colors, masks, training):
    models = {}
    for layer in LAYERS:
        selected = colors[(masks==layer)&training]
        if len(selected)<100:
            continue
        center,inverse,cutoff = gaussian_model(selected)
        models[layer] = [center.tolist(),inverse.tolist(),cutoff]
    return models


def classify_views(views):
    """Reuse the region classifier's score and rejection rule on aligned views."""
    layers = sorted(set.intersection(*(set(int(k) for k in models) for _,_,models in views)))
    if 0 not in layers or len(layers)<2:
        raise ValueError("A qualified profile needs substrate and at least one layer")
    h,w = views[0][0].shape[:2]
    result = np.full((h,w),UNKNOWN,np.uint8)
    confidence = np.zeros((h,w),np.float32)
    for y in range(0,h,128):
        sl = slice(y,min(y+128,h))
        distance = 0
        valid = np.ones(result[sl].shape,bool)
        for colors,keep,models in views:
            lookup = {int(k):v for k,v in models.items()}
            distance += model_scores(colors[sl].reshape(-1,3),
                                     [(np.asarray(lookup[k][0]),np.asarray(lookup[k][1]),lookup[k][2]) for k in layers])
            valid &= keep[sl]
        distance /= len(views)
        best = distance.argmin(axis=1)
        smallest = np.partition(distance,1,axis=1)[:,:2]
        margin = smallest[:,1]-smallest[:,0]
        accepted = valid.ravel() & (smallest[:,0]<=1.) & (margin>=.10)
        values = np.asarray(layers,dtype=np.uint8)[best]
        result[sl] = np.where(accepted,values,UNKNOWN).reshape(valid.shape)
        confidence[sl] = np.where(accepted,margin,0).reshape(valid.shape)
    return result,confidence


def ref_data(root):
    site = next((root/"layers").glob("annotated-20x-iris-full-*-crop"))
    manifest = read(site/"manifest.json")
    records = {}
    for step,entry in manifest["steps"].items():
        if entry["status"]!="complete":
            continue
        r = read(site/entry["attempt"]/"result.json")
        iris = float(r["context"]["optics"]["aperture_mm"])
        folder = site/r["product_path"]
        journal = read(folder/"frames.json")
        if iris not in records:
            records[iris] = (r,[folder/f["path"] for f in journal["frames"]],journal)
    return site,records


def masks_from_archive(root, shape):
    evidence_path = next((root/"reviews").glob("annotated-chain-*/verified-boxes.json"))
    evidence = read(evidence_path)
    transform = np.asarray(evidence["matrix"],float)
    with np.load(ASSET,allow_pickle=False) as data:
        source = data["layer_labels"].astype(np.uint8)
    source[~np.isin(source,[1,2,3,4,5])] = UNKNOWN
    mask = cv2.warpAffine(source,transform,shape[::-1],flags=cv2.INTER_NEAREST,borderValue=UNKNOWN)
    return mask, evidence


def evaluate(labels, truth, keep, label):
    rows = []
    for layer in LAYERS:
        selection = keep & (truth==layer)
        if selection.any():
            predictions = labels[selection]
            rows.append(dict(mode=label,layer=layer,pixels=int(selection.sum()),
                             correct=float(np.mean(predictions==layer)),unknown=float(np.mean(predictions==UNKNOWN)),
                             counts={int(k):int(n) for k,n in zip(*np.unique(predictions,return_counts=True))}))
    return rows


def aperture_comparisons(views, truth, test, exposures, frame_intervals):
    """Compare equal spatial support, including rejection, at each frame budget."""
    expected = truth[test]
    rows = []
    for size in (1, 2):
        for irises in combinations(sorted(views), size):
            common_counts = set.intersection(*(set(views[iris]) for iris in irises))
            for count in sorted(common_counts):
                inputs = [views[iris][count] for iris in irises]
                result, _ = classify_views(inputs)
                labels = result.ravel()
                usable = np.logical_and.reduce([view[1].ravel() for view in inputs])
                name = f"{' + '.join(f'{iris:g}' for iris in irises)} mm, {count} frame(s) per iris"
                for row in evaluate(labels, expected, np.ones_like(expected, bool), name):
                    layer = row["layer"]
                    predicted = labels == layer
                    row.update(
                        irises_mm=list(irises),
                        frames_per_iris=count,
                        total_frames=size*count,
                        exposure_floor_ms=count*sum(exposures[iris] for iris in irises)/1000,
                        estimated_sample_ms=count*sum(frame_intervals[iris] for iris in irises)
                        if all(frame_intervals[iris] is not None for iris in irises) else None,
                        precision=float(np.mean(expected[predicted] == layer)) if predicted.any() else None,
                        invalid_input_pixels=int((~usable & (expected==layer)).sum()),
                    )
                    rows.append(row)
    return rows


def replay(root,out, *, require_calibrated=False):
    site,records = ref_data(root)
    out.mkdir(parents=True,exist_ok=True)
    stats, support, separations, boundary, narrow = [],[],[],[],[]
    sample_views,profiles = {},{}
    exposures, frame_intervals = {}, {}
    fields = FlatFields()
    for iris,(r,files,journal) in records.items():
        first = read_image(files[0])
        truth,evidence = masks_from_archive(root,first.shape[:2])
        x,y,w,h=evidence["boxes"]["0L"]
        truth[y:y+h,x:x+w] = 0
        core = np.zeros_like(truth,bool)
        for layer in LAYERS:
            core |= distance_transform_edt(truth==layer)>3
        yy,xx=np.ogrid[:truth.shape[0],:truth.shape[1]]
        train = core & ((yy//40+xx//40)%2==0)
        test = core & ~train
        # The verified 0L box is small. Reserve its right half for evaluation.
        train[y:y+h,x:x+w] = core[y:y+h,x:x+w] & (xx[:,x:x+w]<x+w//2)
        test[y:y+h,x:x+w] = core[y:y+h,x:x+w] & ~train[y:y+h,x:x+w]
        if sample_views and (not np.array_equal(truth, common_truth) or not np.array_equal(test, common_test)):
            raise ValueError("Aperture comparisons require identical registered annotation support")
        common_truth, common_test = truth, test
        # Expand the mask's interior sample support without copying unknown onto 0L.
        full = averaged(files)
        field = training_field(fields,(frame.get("metadata") for frame in journal["frames"]),r["context"],
                               required=require_calibrated)
        patch = full[y:y+h,x:x+w]
        if field is not None:
            patch = apply_gain(patch,field.gain,origin=(x,y))
        anchor=np.median(patch,axis=(0,1))
        colors,valid,bg_evidence = features(full,anchor,field)
        models=fit_models(colors,truth,train&valid)
        # 0L has one small verified box. Its spatial sample cannot justify a minimum of 100 pixels per split.
        oxide=colors[(truth==0)&train&valid]
        if 0 not in models and len(oxide)>=12:
            c,inv,cut=gaussian_model(oxide)
            models[0]=[c.tolist(),inv.tolist(),cut]
        sample_views[iris] = {}
        exposures[iris] = r["exposure_us"]
        received = [entry["metadata"]["received_monotonic_s"] for entry in journal["frames"]]
        frame_intervals[iris] = 1000*float(np.median(np.diff(received))) if len(received)>1 else None
        for n in sorted({1,2,len(files)}):
            sample = averaged(files[:n])
            normalized,usable,_ = features(sample,anchor,field)
            sample_views[iris][n] = (normalized[test][None], usable[test][None], models)
        groups={}
        # Replay the same interiors on individual already registered frames.
        traces={layer:[] for layer in LAYERS}
        contrast_bg,_,_=background(full,anchor,field)
        for file in files:
            frame=read_image(file)
            usable=valid_pixels(frame,None,None,None).astype(bool)
            corrected=contrast_features(frame if field is None else apply_gain(frame,field.gain),contrast_bg)
            for layer in LAYERS:
                keep=core&(truth==layer)&usable
                traces[layer].append(corrected[keep].mean(0) if keep.any() else np.full(3,np.nan))
        for layer in LAYERS:
            pixels=100*colors[(truth==layer)&core&valid]
            merged = 100*colors[(truth==layer)&valid]
            if layer in (3,4):
                distance = distance_transform_edt(truth==layer)
                for low,high in ((0,1),(1,2),(2,3),(3,np.inf)):
                    band = 100*colors[(distance>low)&(distance<=high)&valid]
                    if len(band):
                        narrow.append(dict(iris_mm=iris,layer=layer,min_exclusive_px=low,
                                           max_inclusive_px=high,pixels=len(band),
                                           q05_q50_q95_rgb_pct=np.percentile(band,[5,50,95],axis=0).tolist()))
            support.append(dict(iris_mm=iris,layer=layer,registered_pixels=int((truth==layer).sum()),
                                usable_mask_pixels=len(merged),usable_interior_pixels=len(pixels),
                                trained=layer in models,
                                whole_mask_q05_q50_q95_rgb_pct=np.percentile(merged,[5,50,95],axis=0).tolist()
                                if len(merged) else None))
            if len(pixels)<12:
                continue
            center=pixels.mean(0)
            covariance=np.cov(pixels,rowvar=False)
            groups[layer]=(center,covariance)
            quantiles=np.percentile(pixels,[5,50,95],axis=0)
            stats.append(dict(iris_mm=iris,layer=layer,pixels=len(pixels),mean_rgb_pct=center.tolist(),
                              q05_rgb_pct=quantiles[0].tolist(),q50_rgb_pct=quantiles[1].tolist(),
                              q95_rgb_pct=quantiles[2].tolist(),spatial_covariance_pp2=covariance.tolist()))
        for a,b in pairwise(LAYERS):
            if a not in groups or b not in groups: continue
            mean=groups[b][0]-groups[a][0]
            cov=(groups[a][1]+groups[b][1])/2
            d=100*(np.asarray(traces[b])-traces[a])
            paired=np.cov(d,rowvar=False) if np.isfinite(d).all() else None
            separations.append(dict(iris_mm=iris,layer_a=a,layer_b=b,contrast_gap_pp=mean.tolist(),
                                    spatial_cnr=np.divide(abs(mean),np.sqrt(np.diag(cov)),out=np.zeros(3),where=np.diag(cov)>0).tolist(),
                                    temporal_covariance_pp2=paired.tolist() if paired is not None else None,
                                    spatial_mahalanobis=float(np.sqrt(max(0,mean@np.linalg.pinv(cov)@mean)))))
        for a,b in pairwise(LAYERS[1:]):
            distance_a=distance_transform_edt(truth!=a)
            distance_b=distance_transform_edt(truth!=b)
            for signed in range(-8,9):
                if signed==0: continue
                here=(truth==(a if signed<0 else b))&valid
                near=(distance_b if signed<0 else distance_a)
                sel=here & (abs(near-abs(signed))<.5)
                if sel.any():
                    boundary.append(dict(iris_mm=iris,layer_a=a,layer_b=b,signed_distance_px=signed,pixels=int(sel.sum()),
                                         median_rgb_pct=(100*np.median(colors[sel],axis=0)).tolist()))
        profiles[str(iris)] = dict(iris_mm=iris,objective=20,anchor_rgb_dn=anchor.tolist(),camera_signature=r["camera_signature"],
                                  exposure_us=r["exposure_us"],models=models,background_fit=bg_evidence,
                                  frame_wh=list(first.shape[:2][::-1]),source=str(files[0].parent.relative_to(root)),
                                  training_field="annotated_multilayer_only",source_setting=r["context"]["optics"],
                                  flatfield_sha256=field.digest if field else None)
    evals = aperture_comparisons(sample_views, common_truth, common_test, exposures, frame_intervals)
    write_json(out/"profiles.json",dict(training_mount=read(site/"manifest.json")["configuration"]["mounting_id"],
                                       profiles=profiles,holdout="Spatial blocks within one annotated field"))
    for name,rows in (("mask-contrast",stats),("mask-support",support),("adjacent-separation",separations),("classification-replay",evals),
                      ("boundary-profiles",boundary),("narrow-layer-distance",narrow)):
        write_rows(out/(name+".csv"),rows)
    fig,axes=pyplot().subplots(1,2,figsize=(10,4),layout="constrained")
    for iris in sorted(records):
        group=[r for r in stats if r["iris_mm"]==iris]
        axes[0].plot([r["layer"] for r in group],[r["q50_rgb_pct"][0] for r in group],"o-",label=f"{iris:g} mm")
    for name in ("1.2 mm, 5 frame(s) per iris","4 mm, 5 frame(s) per iris",
                 "8.5 mm, 5 frame(s) per iris","2.4 + 8.5 mm, 5 frame(s) per iris"):
        group=[r for r in evals if r["mode"]==name]
        axes[1].plot([r["layer"] for r in group],[100*r["correct"] for r in group],"o-",label=name)
    axes[0].set(xlabel="Annotated layer",ylabel="Median native red contrast (%)")
    axes[1].set(xlabel="Annotated layer",ylabel="Spatial holdout correct (%)")
    for ax in axes: ax.legend(fontsize=8)
    fig.savefig(out/"mask-profiles.png",dpi=130)
    pyplot().close(fig)
    fig,axes = pyplot().subplots(1,3,figsize=(10,3.8),layout="constrained")
    for channel,ax in enumerate(axes):
        for layer in (0,1,2,5):
            samples = sorted((row for row in stats if row["layer"]==layer),key=lambda r:r["iris_mm"])
            if not samples:
                continue
            iris = [row["iris_mm"] for row in samples]
            quantiles = [[row[key][channel] for row in samples]
                         for key in ("q05_rgb_pct","q50_rgb_pct","q95_rgb_pct")]
            ax.fill_between(iris,quantiles[0],quantiles[2],color=LAYER_COLORS[layer],alpha=.16)
            ax.plot(iris,quantiles[1],"o-",color=LAYER_COLORS[layer],label=f"{layer}L")
        ax.set(title="RGB"[channel],xlabel="Iris (mm)")
    axes[0].set_ylabel("Native contrast (%)")
    axes[-1].legend()
    fig.savefig(out/"aperture-rgb-distributions.png",dpi=150)
    pyplot().close(fig)
    modes = sorted({row["mode"] for row in evals if row["frames_per_iris"]==5})
    layers = sorted({row["layer"] for row in evals})
    image = np.full((len(modes), len(layers)), np.nan)
    for row in evals:
        if row["frames_per_iris"]==5 and row["mode"] in modes:
            image[modes.index(row["mode"]), layers.index(row["layer"])] = 100*row["correct"]
    fig,ax=pyplot().subplots(figsize=(7,5),layout="constrained")
    heat=ax.imshow(image,vmin=0,vmax=100,cmap="viridis")
    ax.set_xticks(range(len(layers)),[f"{i}L" for i in layers])
    ax.set_yticks(range(len(modes)),[mode.split(" mm")[0]+" mm" for mode in modes])
    for y,x in zip(*np.where(np.isfinite(image))):
        ax.text(x,y,f"{image[y,x]:.1f}",ha="center",va="center",color="black" if image[y,x]>65 else "white")
    fig.colorbar(heat,ax=ax,label="Held-out recall (%)")
    ax.set_title("20× annotated field · five frames per aperture")
    fig.savefig(out/"aperture-classification.png",dpi=150)
    pyplot().close(fig)
    fig,axes=pyplot().subplots(1,2,figsize=(9,3.8),sharey=True,layout="constrained")
    for ax,iris in zip(axes,(2.4,8.5),strict=True):
        samples=[r for r in boundary if r["iris_mm"]==iris and (r["layer_a"],r["layer_b"])==(1,2)]
        for channel,color in enumerate("rgb"):
            ax.plot([r["signed_distance_px"] for r in samples],
                    [r["median_rgb_pct"][channel] for r in samples],"o-",color=color,label=color.upper())
        ax.axvline(0,color="gray",linewidth=.7)
        ax.set(title=f"{iris:g} mm",xlabel="Signed distance to neighboring annotation (px)")
    axes[0].set_ylabel("Median camera contrast (%)")
    axes[1].legend()
    fig.savefig(out/"boundary-profile.png",dpi=130)
    pyplot().close(fig)


def profile_for(profiles, iris):
    return profiles[str(float(iris))]


def layer_regions(labels,confidence,matrix,xy,tile):
    pixel_area=abs(float(np.linalg.det(matrix)))
    pitch=np.linalg.norm(matrix,axis=0)
    _,instances,rows = extract_regions(labels,max(25,int(5/pixel_area)),3,0,
                                       forbidden=labels==UNKNOWN,layer_names=[f"{l}L" for l in LAYERS[1:]])
    center=(np.array(labels.shape[::-1])-1)/2
    kept = []
    for row in rows:
        width_um = row["width_px"]*float(pitch[0])
        height_um = row["height_px"]*float(pitch[1])
        if max(width_um,height_um)<5:
            continue
        mask=instances==row["region_id"]
        yy,xx=np.where(mask)
        corners=np.array([[xx.min(),yy.min()],[xx.max(),yy.min()],[xx.max(),yy.max()],[xx.min(),yy.max()]])
        polygon=xy+(corners-center)@matrix.T/1000
        stage=xy+matrix@(np.array([row["center_x_px"],row["center_y_px"]])-center)/1000
        row.update(tile=tile,stage_mm=stage.tolist(),box_stage_mm=polygon.tolist(),
                   area_um2=row["area_px"]*pixel_area,width_um=width_um,
                   height_um=height_um,score_margin=float(np.median(confidence[mask])))
        kept.append(row)
    return kept


def mark_duplicates(rows):
    representatives=[]
    for i,row in enumerate(rows,1):
        row["candidate_id"]=i
    for row in sorted(rows,key=lambda r:(-r["score_margin"],-r["area_um2"])):
        box=np.asarray(row["box_stage_mm"],np.float32)*1000
        area=abs(cv2.contourArea(box))
        for prior in representatives:
            if row["tile"]==prior["tile"] or row["layer"]!=prior["layer"]:
                continue
            if np.linalg.norm(np.subtract(row["stage_mm"],prior["stage_mm"]))>.10:
                continue
            other=np.asarray(prior["box_stage_mm"],np.float32)*1000
            common,_=cv2.intersectConvexConvex(box,other)
            if common>=.5*min(area,abs(cv2.contourArea(other))) and common>0:
                row["duplicate_of"]=prior["candidate_id"]
                break
        else:
            representatives.append(row)


def validate_camera(image, journal, profile):
    settings=journal["settings"]
    expected=profile["camera_signature"]
    actual={key:settings.get(key) for key in ("gain","mode","color","width","height","processing")}
    actual["wb"]=settings.get("white_balance_rgb")
    if (actual!=expected or list(image.shape[1::-1])!=profile["frame_wh"] or
            journal["configuration"]["objective"]!=profile["objective"]):
        raise ValueError(f"Optical or camera profile differs from training at iris {profile['iris_mm']:g} mm")
    # Exposure differences can still alter noise despite substrate normalization.
    training_optics=profile["source_setting"]
    if any(settings["optics"].get(k)!=training_optics.get(k) for k in ("observation_mode","cassette_position")):
        raise ValueError("Brightfield optical mode or cassette differs from training")
    return settings["exposure_us"]


def verify_monolayer(site, profile_path, mask_path, out, *, require_calibrated=False):
    """Score only the separate verified field using the frozen annotated profiles."""
    manifest = read(site/"manifest.json")
    if not manifest["site"].startswith("verified-mono-") or manifest["configuration"].get("specimen")!="wse2-chip":
        raise ValueError("Select the separate verified monolayer run named in the December 16 guide")
    profiles=read(profile_path)["profiles"]
    truth=np.load(mask_path,allow_pickle=False)
    if truth.ndim!=2 or truth.dtype!=np.uint8 or not np.isin(truth,[0,1,255]).all() or not (truth==1).any():
        raise ValueError("Supply the independently verified native uint8 0L/1L/255 mask")
    views={}
    report=[]
    fields = FlatFields()
    for step in manifest["steps"].values():
        if step["status"]!="complete":
            continue
        r=read(site/step["attempt"]/"result.json")
        optics=r["context"]["optics"]
        iris=float(optics["aperture_mm"])
        if iris in views:
            continue
        profile=profile_for(profiles,iris)
        folder=site/r["product_path"]
        j=read(folder/"frames.json")
        files=[folder/f["path"] for f in j["frames"]]
        rgb=averaged(files)
        if rgb.shape[:2]!=truth.shape or r["camera_signature"]!=profile["camera_signature"]:
            raise ValueError("Validation image shape or camera profile differs from the frozen training profile")
        if any(optics.get(k)!=profile["source_setting"].get(k) for k in ("observation_mode","cassette_position")):
            raise ValueError("Validation mode or cassette differs from training")
        anchor=np.asarray(profile["anchor_rgb_dn"])*r["exposure_us"]/profile["exposure_us"]
        field = matching_training_field(fields,profile,(frame.get("metadata") for frame in j["frames"]),r["context"],
                                        required=require_calibrated)
        colors,valid,_=features(rgb,anchor,field)
        view=(colors,valid,profile["models"])
        views[iris]=(rgb,view)
    if not views:
        raise ValueError("No compatible completed validation condition")
    out.mkdir(parents=True,exist_ok=True)
    primary = next(iter(views))
    first, first_view = views[primary]
    predicted, _ = classify_views([first_view])
    report.extend(evaluate(predicted,truth,truth!=UNKNOWN,f"{primary:g} mm"))
    save_classification_figure(first, predicted, out/f"separate-monolayer-{primary:g}mm.png", truth=truth)
    alignment = []
    for iris, (rgb, view) in list(views.items())[1:]:
        try:
            aligned, shift, response = align_view(first,rgb,view)
        except ValueError as exc:
            alignment.append(dict(iris_mm=iris,status="unavailable",reason=str(exc)))
            continue
        alignment.append(dict(iris_mm=iris,status="registered",shift_px=shift,response=response))
        predicted, _ = classify_views([aligned])
        report.extend(evaluate(predicted,truth,truth!=UNKNOWN,f"{iris:g} mm"))
        predicted, _ = classify_views([first_view,aligned])
        report.extend(evaluate(predicted,truth,truth!=UNKNOWN,f"{primary:g} + {iris:g} mm"))
        save_classification_figure(first, predicted, out/f"separate-monolayer-{primary:g}-{iris:g}mm.png", truth=truth)
    write_rows(out/"separate-monolayer.csv",report)
    write_json(out/"separate-monolayer.json",dict(site=manifest["site"],mask=str(mask_path),
               mask_reference_iris_mm=primary,alignment=alignment,results=report))


def save_classification_figure(rgb, predicted, output, *, truth=None):
    from matplotlib.colors import to_rgb

    panels = [(rgb, "Native tile")]
    for labels, caption in ((truth,"Verified annotation"), (predicted,"Optical classification")):
        if labels is None:
            continue
        overlay = rgb.astype(np.float32)/255
        overlay[labels==UNKNOWN] *= .55
        for layer,color in enumerate(LAYER_COLORS):
            if layer:
                overlay[labels==layer] = .45*overlay[labels==layer] + .55*np.asarray(to_rgb(color))
        panels.append((overlay,caption))
    fig,axes = pyplot().subplots(1,len(panels),figsize=(4*len(panels),4),layout="constrained")
    for ax,(panel,caption) in zip(axes,panels,strict=True):
        ax.imshow(panel)
        ax.set_title(caption)
        ax.set_axis_off()
    fig.savefig(output,dpi=150)
    pyplot().close(fig)


def teach(site, mask_path, output, *, require_calibrated=False):
    """Create fresh aperture profiles from a user-verified training field and native masks."""
    manifest=read(site/"manifest.json")
    if not manifest["site"].startswith(("annotated-","verified-trilayer-reference-")):
        raise ValueError("Use a designated training field. The independent monolayer is evaluation-only.")
    truth=np.load(mask_path,allow_pickle=False)
    if truth.ndim!=2 or truth.dtype!=np.uint8 or not np.isin(truth,[*LAYERS,UNKNOWN]).all():
        raise ValueError("Expected a native uint8 mask with labels 0–5 and 255 unknown")
    core=np.zeros_like(truth,bool)
    for layer in LAYERS:
        core |= distance_transform_edt(truth==layer)>3
    result={}
    fields = FlatFields()
    for step in manifest["steps"].values():
        if step["status"]!="complete":
            continue
        r=read(site/step["attempt"]/"result.json")
        ctx=r["context"]
        iris=float(ctx["optics"]["aperture_mm"])
        if ctx["objective"]!=20 or str(iris) in result:
            continue
        folder=site/r["product_path"]
        frames = read(folder/"frames.json")["frames"]
        rgb=averaged([folder/f["path"] for f in frames])
        if rgb.shape[:2]!=truth.shape:
            raise ValueError("Training labels must use the saved native image geometry")
        oxide=(truth==0)&core&np.all((rgb>7)&(rgb<254),axis=2)
        if oxide.sum()<100:
            raise ValueError("Supply the native field geometry and a verified unclipped substrate interior")
        field = training_field(fields,(frame.get("metadata") for frame in frames),ctx,required=require_calibrated)
        measured = rgb if field is None else apply_gain(rgb,field.gain)
        anchor=np.median(measured[oxide],axis=0)
        colors,valid,_=features(rgb,anchor,field)
        models=fit_models(colors,truth,core&valid)
        if 0 not in models or len(models)<2:
            raise ValueError(f"No supported substrate and layer pair at {iris:g} mm")
        result[str(iris)]=dict(iris_mm=iris,objective=20,anchor_rgb_dn=anchor.tolist(),camera_signature=r["camera_signature"],
                               exposure_us=r["exposure_us"],models=models,frame_wh=list(rgb.shape[:2][::-1]),
                               source_setting=ctx["optics"],training_field=manifest["site"],
                               flatfield_sha256=field.digest if field else None)
    if not result:
        raise ValueError("No complete 20× training conditions")
    write_json(output,dict(profiles=result,training_field=manifest["site"],mask=str(mask_path)))


def pick_interiors(site, output, layers):
    from flakefinder.workflows.monday_campaign import view_pick

    if 0 not in layers or len(set(layers)) != len(layers):
        raise ValueError("Select distinct layers including 0L")
    manifest = read(site/"manifest.json")
    step = next((entry for entry in manifest["steps"].values() if entry["status"]=="complete"), None)
    if step is None:
        raise ValueError("The site needs a completed native condition before annotation")
    result = read(site/step["attempt"]/"result.json")
    folder = site/result["product_path"]
    image = read_image(folder/read(folder/"frames.json")["frames"][0]["path"])
    points = view_pick(image, 2*len(layers), "Select opposite corners of clean interiors in order: "
                       + ", ".join(f"{layer}L" for layer in layers))
    mask = np.full(image.shape[:2],UNKNOWN,np.uint8)
    for i,layer in enumerate(layers):
        x,y = np.min(points[2*i:2*i+2],axis=0).astype(int)
        right,bottom = np.max(points[2*i:2*i+2],axis=0).astype(int)
        box = mask[y:bottom,x:right]
        if not (0<=x<right<=mask.shape[1] and 0<=y<bottom<=mask.shape[0]) or np.any(box!=UNKNOWN):
            raise ValueError("Use distinct nonoverlapping interiors")
        box[:] = layer
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("xb") as stream:
        np.save(stream,mask,allow_pickle=False)


def align_view(first,second,view):
    def texture(im):
        gray=cv2.cvtColor(im,cv2.COLOR_RGB2GRAY).astype(np.float32)
        return gray-cv2.GaussianBlur(gray,(0,0),3)
    h,w=first.shape[:2]
    shift,response=cv2.phaseCorrelate(texture(first),texture(second),cv2.createHanningWindow((w,h),cv2.CV_32F))
    if response<.2 or not np.isfinite(shift).all() or np.linalg.norm(shift)>12:
        raise ValueError(f"Matched tile shift is unsupported: {shift}, response {response:.2f}")
    transform=np.float32([[1,0,-shift[0]],[0,1,-shift[1]]])
    values,valid,models=view
    return (cv2.warpAffine(values,transform,(w,h)),
            cv2.warpAffine(valid.astype(np.uint8),transform,(w,h),flags=cv2.INTER_NEAREST)>0,models),shift,response


def save_mosaic_candidates(path, run, rows, out):
    registration = run.get("registration")
    if not registration:
        return
    from matplotlib.patches import Polygon

    rgb = read_image(path.parent/registration["image"])
    layout = registration["layout"]
    origin = np.asarray(layout["top_left_xy_um"])
    offsets = {tile["index"]: np.subtract(tile["registered_xy_mm"],tile["measured_xy_mm"])
               for tile in registration["tile_centers"]}
    fig,axes = pyplot().subplots(1,2,figsize=(10,5),layout="constrained")
    for ax, title in zip(axes,("Native mosaic","Optical candidates"),strict=True):
        ax.imshow(rgb)
        ax.set_title(title)
        ax.set_axis_off()
    for row in rows:
        if "duplicate_of" in row:
            continue
        corners = np.asarray(row["box_stage_mm"])[[0,1,3,2]] + offsets[row["tile"]]
        points = (1000*corners-origin)*[1,-1]/layout["um_per_preview_pixel"]
        axes[1].add_patch(Polygon(points,fill=False,edgecolor=LAYER_COLORS[row["layer"]],linewidth=.8))
    fig.savefig(out/"mosaic-candidates.png",dpi=160)
    pyplot().close(fig)


def save_candidate_examples(path, tiles, rows, out):
    examples = []
    for layer in (1,2,3):
        candidates = [row for row in rows if row["layer"]==layer and "duplicate_of" not in row]
        if candidates:
            examples.append(max(candidates,key=lambda row:row["area_um2"]))
    if not examples:
        return
    fig,axes = pyplot().subplots(1,len(examples),figsize=(3.3*len(examples),3.7),
                                 layout="constrained",squeeze=False)
    for ax,row in zip(axes[0],examples,strict=True):
        image = read_image(path.parent/tiles[row["tile"]]["images"][0])
        x,y = round(row["center_x_px"]),round(row["center_y_px"])
        half = max(25,int(max(row["width_px"],row["height_px"])*.8))
        ax.imshow(image[max(0,y-half):y+half+1,max(0,x-half):x+half+1])
        ax.set_title(f"{row['layer']}L candidate · tile {row['tile']}",color=LAYER_COLORS[row["layer"]])
        ax.set_axis_off()
    fig.savefig(out/"candidate-examples.png",dpi=160)
    pyplot().close(fig)


def mosaic(paths,profile_path,out, *, require_calibrated=False):
    journals=[read(p) for p in paths]
    profiles=read(profile_path)["profiles"]
    primary=journals[0]
    matrix=np.asarray(primary["plan"]["pixel_to_stage_um"])
    if any(any(j["configuration"][k]!=primary["configuration"][k] for k in ("mounting_id","objective","mode"))
           or j["plan"]["sites"]!=primary["plan"]["sites"]
           or not np.array_equal(j["plan"]["pixel_to_stage_um"],matrix) for j in journals):
        raise ValueError("Combine only matched native grids on the same mounting")
    tiles=[{t["index"]:t for t in j["tiles"]} for j in journals]
    out.mkdir(parents=True,exist_ok=True)
    records,checks=[],[]
    preview = None
    fields = FlatFields()
    for index in sorted(set.intersection(*(set(t) for t in tiles))):
        inputs=[]
        try:
            for path,j,lookup in zip(paths,journals,tiles,strict=True):
                tile=lookup[index]
                profile=profile_for(profiles,j["settings"]["optics"]["aperture_mm"])
                rgb=averaged([path.parent/s for s in tile["images"]])
                exposure=validate_camera(rgb,j,profile)
                expected=profile["anchor_rgb_dn"]
                anchor=np.asarray(expected)*exposure/profile["exposure_us"]
                field = matching_training_field(fields, profile, tile.get("settings",[]),
                    dict(objective=j["configuration"]["objective"], optics=j["settings"]["optics"],
                         illumination="broadband" if j["configuration"]["mode"]=="bf" else None),
                    required=require_calibrated)
                colors,valid,_=features(rgb,anchor,field)
                inputs.append((rgb,(colors,valid,profile["models"]),tile,exposure,profile.get("flatfield_sha256")))
            primary_rgb,first,primary_tile,exposure,_=inputs[0]
            xy=np.asarray(primary_tile["actual"]["stage_mm"])
            views=[first]
            details=dict(tile=index,exposure_us=[item[3] for item in inputs],
                         flatfield_sha256=[item[4] for item in inputs])
            if len(inputs)>1:
                if np.linalg.norm(np.subtract(xy,inputs[1][2]["actual"]["stage_mm"]))>.002:
                    raise ValueError("Matched tile centers differ by more than 2 µm")
                second,shift,confidence=align_view(primary_rgb,inputs[1][0],inputs[1][1])
                views.append(second)
                details.update(paired_shift_px=shift,alignment_response=confidence)
            labels,margin=classify_views(views)
            np.savez_compressed(out/f"tile-{index:04d}.npz",labels=labels,score_margin=margin)
            regions = layer_regions(labels,margin,matrix,xy,index)
            records.extend(regions)
            if preview is None or len(regions)>preview[0]:
                preview = len(regions), index, primary_rgb, labels
            checks.append(dict(details,status="classified",unknown_fraction=float(np.mean(labels==UNKNOWN))))
        except (OSError,ValueError,KeyError) as exc:
            checks.append(dict(tile=index,status="unavailable",reason=str(exc)))
    mark_duplicates(records)
    write_rows(out/"candidates.csv",records)
    write_json(out/"classification.json",dict(files=list(map(str,paths)),tiles=checks,candidates=records,
              confidence="Normalized model-score margin, not a probability",classes={"0":"oxide","1–5":"layers","255":"unknown"}))
    if not any(row["status"]=="classified" for row in checks):
        raise RuntimeError(f"No native tiles could be classified. See {out/'classification.json'}")
    _, index, rgb, labels = preview
    save_classification_figure(rgb, labels, out/f"classified-tile-{index:04d}.png")
    save_mosaic_candidates(paths[0],primary,records,out)
    save_candidate_examples(paths[0],tiles[0],records,out)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_subparsers(dest="command",required=True)
    review=modes.add_parser("replay",help="Train on the December 15 annotated field")
    review.add_argument("archive",type=Path)
    review.add_argument("output",type=Path)
    classify=modes.add_parser("mosaic",help="Score original tiles on one or two matched routes")
    classify.add_argument("profiles",type=Path)
    classify.add_argument("output",type=Path)
    classify.add_argument("runs",type=Path,nargs="+")
    validation=modes.add_parser("verify-monolayer",help="Evaluate a separate annotated verification site")
    validation.add_argument("profiles",type=Path)
    validation.add_argument("output",type=Path)
    validation.add_argument("site",type=Path)
    validation.add_argument("labels",type=Path)
    training=modes.add_parser("teach",help="Fit profiles for a designated, independently annotated training field")
    training.add_argument("site",type=Path)
    training.add_argument("labels",type=Path)
    training.add_argument("output",type=Path)
    picker=modes.add_parser("pick-interiors",help="Mark verified interiors on the first completed full native condition")
    picker.add_argument("site",type=Path)
    picker.add_argument("output",type=Path)
    picker.add_argument("--layers",type=int,choices=LAYERS,nargs="+",required=True)
    for mode in (review,classify,validation,training):
        mode.add_argument("--native-diagnostics",action="store_true",help="Allow explicitly uncalibrated historical replay")
    args=parser.parse_args()
    if args.command=="replay":
        replay(args.archive,args.output)
    elif args.command=="verify-monolayer":
        verify_monolayer(args.site,args.profiles,args.labels,args.output)
    elif args.command=="teach":
        teach(args.site,args.labels,args.output)
    elif args.command=="pick-interiors":
        pick_interiors(args.site,args.output,args.layers)
    else:
        if len(args.runs)>2:
            parser.error("Use one iris or two matched iris routes")
        mosaic(args.runs,args.profiles,args.output)


if __name__=="__main__":
    main()
