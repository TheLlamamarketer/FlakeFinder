"""Native WSe2 aperture profiles, spatial evaluation, and original-tile classification."""
import argparse
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.flake_candidates import fit_substrate, valid_pixels
from flakefinder.analysis.report import pyplot
from flakefinder.detection.region_layer_map import contrast_features, gaussian_model, model_scores, extract_regions
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.optical_research import read

UNKNOWN = 255
LAYERS = tuple(range(6))
ASSET = Path(__file__).parents[1]/"calibration/assets/research-wse2-reference.npz"


def averaged(paths):
    frames = [read_image(p) for p in paths]
    return np.rint(np.mean(frames,axis=0,dtype=np.float32)).astype(np.uint8)


def background(image, anchor):
    valid = valid_pixels(image,None,None,None)
    estimate, evidence = fit_substrate(image,valid,np.asarray(anchor))
    if estimate is None:
        raise ValueError(f"Insufficient oxide-colored support for background: {evidence}")
    return estimate,valid.astype(bool),evidence


def features(image, anchor):
    bare,valid,evidence = background(image,anchor)
    return contrast_features(cv2.bilateralFilter(image,5,8,2),bare),valid,evidence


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


def replay(root,out):
    site,records = ref_data(root)
    out.mkdir(parents=True,exist_ok=True)
    stats, support, separations, evals, boundary = [],[],[],[],[]
    profile_views,profiles = {},{}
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
        # Expand the mask's interior sample support without copying unknown onto 0L.
        full = averaged(files)
        anchor=np.median(full[y:y+h,x:x+w],axis=(0,1))
        colors,valid,bg_evidence = features(full,anchor)
        models=fit_models(colors,truth,train&valid)
        # 0L has one small verified box. Its spatial sample cannot justify a minimum of 100 pixels per split.
        oxide=colors[(truth==0)&train&valid]
        if 0 not in models and len(oxide)>=12:
            c,inv,cut=gaussian_model(oxide)
            models[0]=[c.tolist(),inv.tolist(),cut]
        for n in sorted({1,2,len(files)}):
            sample = averaged(files[:n])
            normalized,usable,_ = features(sample,anchor)
            predicted,_ = classify_views([(normalized,usable,models)])
            evals.extend(evaluate(predicted,truth,test,f"{iris:g} mm, {n} frame(s)"))
        profile_views[iris]=(colors,valid,models,truth,test)
        groups={}
        # Replay the same interiors on individual already registered frames.
        traces={layer:[] for layer in LAYERS}
        contrast_bg,_,_=background(full,anchor)
        for file in files:
            frame=read_image(file)
            usable=valid_pixels(frame,None,None,None).astype(bool)
            corrected=contrast_features(frame,contrast_bg)
            for layer in LAYERS:
                keep=core&(truth==layer)&usable
                traces[layer].append(corrected[keep].mean(0) if keep.any() else np.full(3,np.nan))
        for layer in LAYERS:
            pixels=100*colors[(truth==layer)&core&valid]
            merged = 100*colors[(truth==layer)&valid]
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
                                  training_field="annotated_multilayer_only",source_setting=r["context"]["optics"])
    p,q=profile_views[2.4],profile_views[8.5]
    paired=(p[3]==q[3]) & p[4] & q[4]
    predicted,_ = classify_views([p[:3],q[:3]])
    evals.extend(evaluate(predicted,p[3],paired,"2.4 + 8.5 mm, 5 frames each"))
    write_json(out/"profiles.json",dict(training_mount=read(site/"manifest.json")["configuration"]["mounting_id"],
                                       profiles=profiles,holdout="Spatial blocks within one annotated field"))
    for name,rows in (("mask-contrast",stats),("mask-support",support),("adjacent-separation",separations),("classification-replay",evals),
                      ("boundary-profiles",boundary)):
        write_rows(out/(name+".csv"),rows)
    fig,axes=pyplot().subplots(1,2,figsize=(10,4),layout="constrained")
    for iris in sorted(records):
        group=[r for r in stats if r["iris_mm"]==iris]
        axes[0].plot([r["layer"] for r in group],[r["q50_rgb_pct"][0] for r in group],"o-",label=f"{iris:g} mm")
    for name in ("2.4 mm, 1 frame(s)","2.4 mm, 5 frame(s)","8.5 mm, 5 frame(s)","2.4 + 8.5 mm, 5 frames each"):
        group=[r for r in evals if r["mode"]==name]
        axes[1].plot([r["layer"] for r in group],[100*r["correct"] for r in group],"o-",label=name)
    axes[0].set(xlabel="Annotated layer",ylabel="Median native red contrast (%)")
    axes[1].set(xlabel="Annotated layer",ylabel="Spatial holdout correct (%)")
    for ax in axes: ax.legend(fontsize=8)
    fig.savefig(out/"mask-profiles.png",dpi=130)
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
    for row in rows:
        mask=instances==row["region_id"]
        yy,xx=np.where(mask)
        corners=np.array([[xx.min(),yy.min()],[xx.max(),yy.min()],[xx.max(),yy.max()],[xx.min(),yy.max()]])
        polygon=xy+(corners-center)@matrix.T/1000
        stage=xy+matrix@(np.array([row["center_x_px"],row["center_y_px"]])-center)/1000
        row.update(tile=tile,stage_mm=stage.tolist(),box_stage_mm=polygon.tolist(),
                   area_um2=row["area_px"]*pixel_area,width_um=row["width_px"]*float(pitch[0]),
                   height_um=row["height_px"]*float(pitch[1]),score_margin=float(np.median(confidence[mask])))
    return rows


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


def verify_monolayer(site, profile_path, mask_path, out):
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
        colors,valid,_=features(rgb,anchor)
        view=(colors,valid,profile["models"])
        views[iris]=(rgb,view)
        predicted,_=classify_views([view])
        report.extend(evaluate(predicted,truth,truth!=UNKNOWN,f"{iris:g} mm"))
    if not report:
        raise ValueError("No compatible completed validation condition")
    if 2.4 in views and 8.5 in views:
        first,a=views[2.4]
        second,b=views[8.5]
        aligned,_,_=align_view(first,second,b)
        predicted,_=classify_views([a,aligned])
        report.extend(evaluate(predicted,truth,truth!=UNKNOWN,"2.4 + 8.5 mm"))
    out.mkdir(parents=True,exist_ok=True)
    write_rows(out/"separate-monolayer.csv",report)
    write_json(out/"separate-monolayer.json",dict(site=manifest["site"],mask=str(mask_path),results=report))


def teach(site, mask_path, output):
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
    for step in manifest["steps"].values():
        if step["status"]!="complete":
            continue
        r=read(site/step["attempt"]/"result.json")
        ctx=r["context"]
        iris=float(ctx["optics"]["aperture_mm"])
        if ctx["objective"]!=20 or str(iris) in result:
            continue
        folder=site/r["product_path"]
        rgb=averaged([folder/f["path"] for f in read(folder/"frames.json")["frames"]])
        if rgb.shape[:2]!=truth.shape:
            raise ValueError("Training labels must use the saved native image geometry")
        oxide=(truth==0)&core&np.all((rgb>7)&(rgb<254),axis=2)
        if oxide.sum()<100:
            raise ValueError("Supply the native field geometry and a verified unclipped substrate interior")
        anchor=np.median(rgb[oxide],axis=0)
        colors,valid,_=features(rgb,anchor)
        models=fit_models(colors,truth,core&valid)
        if 0 not in models or len(models)<2:
            raise ValueError(f"No supported substrate and layer pair at {iris:g} mm")
        result[str(iris)]=dict(iris_mm=iris,objective=20,anchor_rgb_dn=anchor.tolist(),camera_signature=r["camera_signature"],
                               exposure_us=r["exposure_us"],models=models,frame_wh=list(rgb.shape[:2][::-1]),
                               source_setting=ctx["optics"],training_field=manifest["site"])
    if not result:
        raise ValueError("No complete 20× training conditions")
    write_json(output,dict(profiles=result,training_field=manifest["site"],mask=str(mask_path)))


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


def mosaic(paths,profile_path,out):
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
                colors,valid,_=features(rgb,anchor)
                inputs.append((rgb,(colors,valid,profile["models"]),tile,exposure))
            primary_rgb,first,primary_tile,exposure=inputs[0]
            xy=np.asarray(primary_tile["actual"]["stage_mm"])
            views=[first]
            details=dict(tile=index,exposure_us=[item[3] for item in inputs])
            if len(inputs)>1:
                if np.linalg.norm(np.subtract(xy,inputs[1][2]["actual"]["stage_mm"]))>.002:
                    raise ValueError("Matched tile centers differ by more than 2 µm")
                second,shift,confidence=align_view(primary_rgb,inputs[1][0],inputs[1][1])
                views.append(second)
                details.update(paired_shift_px=shift,alignment_response=confidence)
            labels,margin=classify_views(views)
            np.savez_compressed(out/f"tile-{index:04d}.npz",labels=labels,score_margin=margin)
            records.extend(layer_regions(labels,margin,matrix,xy,index))
            checks.append(dict(details,status="classified",unknown_fraction=float(np.mean(labels==UNKNOWN))))
        except (OSError,ValueError,KeyError) as exc:
            checks.append(dict(tile=index,status="unavailable",reason=str(exc)))
    mark_duplicates(records)
    write_rows(out/"candidates.csv",records)
    write_json(out/"classification.json",dict(files=list(map(str,paths)),tiles=checks,candidates=records,
              confidence="Normalized model-score margin, not a probability",classes={"0":"oxide","1–5":"layers","255":"unknown"}))
    if not any(row["status"]=="classified" for row in checks):
        raise RuntimeError(f"No native tiles could be classified. See {out/'classification.json'}")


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
    args=parser.parse_args()
    if args.command=="replay":
        replay(args.archive,args.output)
    elif args.command=="verify-monolayer":
        verify_monolayer(args.site,args.profiles,args.labels,args.output)
    elif args.command=="teach":
        teach(args.site,args.labels,args.output)
    else:
        if len(args.runs)>2:
            parser.error("Use one iris or two matched iris routes")
        mosaic(args.runs,args.profiles,args.output)


if __name__=="__main__":
    main()
