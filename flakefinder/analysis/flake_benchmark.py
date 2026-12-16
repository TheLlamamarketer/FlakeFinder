"""Independent, native-coordinate flake and aperture measurements."""
from itertools import combinations

import numpy as np
from scipy import ndimage
from scipy.optimize import linear_sum_assignment

from flakefinder.analysis.flake_candidates import classify
from flakefinder.imaging.images import read_image


def layer_measurements(stack, labels, inset=3, *, native=None):
    """Measure interior RGB contrast and covariance from equally weighted paired frames."""
    trace, feature, rows = {}, {}, []
    for layer in sorted(set(np.unique(labels)) - {254, 255}):
        region = ndimage.distance_transform_edt(np.pad(labels == layer, 1))[1:-1,1:-1] > inset
        if not region.any():
            continue
        rgb = stack[:, region].astype(np.float32)
        usable = ((rgb if native is None else native[:,region]) < 255).all(axis=2)
        mean = np.divide((rgb * usable[...,None]).sum(1), usable.sum(1)[:,None],
                         out=np.full((len(stack),3),np.nan),where=usable.sum(1)[:,None]>0)
        trace[int(layer)] = mean
        counts = usable.sum(0)
        per_pixel = (rgb*usable[...,None]).sum(0)[counts>0]/counts[counts>0,None]
        if len(per_pixel) >= 2:
            feature[int(layer)] = np.cov(per_pixel,rowvar=False)
        rows.append(dict(layer=int(layer), pixels=int(region.sum()), clipped_fraction=float(1-usable.mean()),
                         temporal_pixel_variance_rgb_dn2=[
                             float(v) if np.isfinite(v) else None for v in
                             np.var(rgb[:,usable.all(0)],axis=0,ddof=1).mean(0)]
                         if len(stack)>1 and usable.all(0).any() else None))
    floor = trace.get(0)
    for row in rows:
        if floor is None:
            break
        layer = row["layer"]
        a = trace[layer]
        keep = np.isfinite(a).all(1) & np.isfinite(floor).all(1) & (floor>0).all(1)
        if keep.any():
            contrast = 100*(a[keep]/floor[keep]-1)
            row["contrast_rgb_pct"] = contrast.mean(0).tolist()
            row["temporal_contrast_covariance_pp2"] = np.cov(contrast,rowvar=False).tolist() if len(contrast)>1 else None
            row["frames"] = int(keep.sum())
    pairs = []
    for a,b in combinations(feature,2):
        delta = trace[a]-trace[b]
        delta = delta[np.isfinite(delta).all(1)]
        if not len(delta):
            continue
        signal = delta.mean(0)
        spatial = (feature[a]+feature[b])/2
        temporal = np.cov(delta,rowvar=False) if len(delta)>1 else None
        variances = np.diag(spatial)
        temporal_cnr = [float(abs(d)/np.sqrt(v)) if v>0 else None
                        for d,v in zip(signal,np.diag(temporal))] if temporal is not None else None
        pairs.append(dict(layer_a=a,layer_b=b,difference_rgb_dn=signal.tolist(),
                          spatial_covariance_rgb_dn2=spatial.tolist(),
                          pooled_spatial_cnr=[float(abs(d)/np.sqrt(v)) if v>0 else None for d,v in zip(signal,variances)],
                          spatial_mahalanobis=float(np.sqrt(signal@np.linalg.solve(spatial,signal)))
                          if np.linalg.matrix_rank(spatial)==3 else None,
                          paired_temporal_covariance_rgb_dn2=temporal.tolist() if temporal is not None else None,
                          paired_temporal_cnr=temporal_cnr))
    return rows,pairs


def score_detection(truth, prediction, pixel_um, overlap=.3):
    """Labels 0 and 254 represent substrate and contamination; 255 excludes pixels."""
    if (truth.ndim != 2 or truth.shape != prediction.shape or truth.dtype!=np.uint8 or prediction.dtype!=np.uint8
            or not np.isfinite(pixel_um) or pixel_um <= 0 or not 0 < overlap <= 1):
        raise ValueError("Aligned label maps, positive pixel scale and valid IoU are required")
    valid = truth != 255
    if not valid.any():
        raise ValueError("At least one region needs an independent annotation")
    true_film = valid & (truth>0) & (truth<254)
    found_film = valid & (prediction>0) & (prediction<254)
    structure = np.ones((3,3),bool)
    known,n = ndimage.label(true_film,structure)
    found,m = ndimage.label(found_film,structure)
    areas = np.bincount(known.ravel(),minlength=n+1)
    sizes = np.bincount(found.ravel(),minlength=m+1)
    intersect = np.bincount((known*(m+1)+found).ravel(),minlength=(n+1)*(m+1)).reshape(n+1,m+1)[1:,1:]
    iou = intersect/(areas[1:,None]+sizes[None,1:]-intersect)
    a,b = linear_sum_assignment(-(iou+(iou>=overlap)*(min(n,m)+1)))
    matches = {int(i+1):int(j+1) for i,j in zip(a,b) if iou[i,j]>=overlap}
    found_boxes = ndimage.find_objects(found)
    boundary_support = ndimage.binary_erosion(valid,structure=structure,border_value=0)
    objects = []
    for k,region in enumerate(ndimage.find_objects(known),1):
        obj = known[region]==k
        pred = matches.get(k)
        error = None
        if pred:
            region = tuple(slice(min(x.start,y.start),max(x.stop,y.stop))
                           for x,y in zip(region,found_boxes[pred-1]))
            obj = known[region]==k
            candidate = found[region]==pred
            edge_a = obj & ~ndimage.binary_erosion(obj)
            edge_b = candidate & ~ndimage.binary_erosion(candidate)
            if boundary_support[region][edge_a|edge_b].all():
                error = float(pixel_um*np.r_[ndimage.distance_transform_edt(~edge_b)[edge_a],
                                            ndimage.distance_transform_edt(~edge_a)[edge_b]].mean())
        objects.append(dict(object=k,equivalent_diameter_um=float(2*np.sqrt(areas[k]/np.pi)*pixel_um),
                            detected=bool(pred),boundary_error_um=error,
                            iou=float(iou[k-1,pred-1]) if pred else None))
    confusion = {int(layer):{int(p):int(c) for p,c in zip(*np.unique(prediction[truth==layer],return_counts=True))}
                 for layer in np.unique(truth[valid])}
    tp = len(matches)
    area = valid.sum()*pixel_um**2
    sizes_report = {}
    for lo,hi in ((0,4),(4,6),(6,10),(10,np.inf)):
        subset = [o for o in objects if lo<=o["equivalent_diameter_um"]<hi]
        hits = sum(o["detected"] for o in subset)
        sizes_report[f"{lo:g}-{hi:g}"] = dict(annotated=len(subset),detected=hits,
                                            recall=hits/len(subset) if subset else None)
    return dict(true_objects=n,predicted_objects=m,matched=tp,precision=tp/m if m else None,
                recall=tp/n if n else None,false_positives_per_mm2=float((m-tp)*1e6/area),
                surveyed_area_um2=float(area),layer_accuracy=float((prediction[true_film]==truth[true_film]).mean())
                if n else None,layer_confusion_pixels=confusion,objects=objects,size_bins_um=sizes_report,
                contamination_false_positive_pixels=int((found_film & (truth==254)).sum()))


def benchmark(spec, base):
    training = set(spec["training_specimens"])
    rows = []
    seen = set()
    for case in spec["cases"]:
        if case["specimen"] in training or not case["annotation_source"] or case["id"] in seen:
            raise ValueError("Use distinct cases and documented independent validation annotations")
        seen.add(case["id"])
        image_paths = case["images"]
        truth = np.load(base/case["labels"], allow_pickle=False)
        stack = np.stack([read_image(base/path) for path in image_paths])
        if stack.ndim!=4 or stack.dtype!=np.uint8 or stack.shape[1:3]!=truth.shape or truth.dtype!=np.uint8:
            raise ValueError("Map all frames and independent labels into the same native coordinates first")
        reference_layers = {}
        if "reference" in case:
            reference = read_image(base/case["reference"])
            if reference.shape != stack.shape[1:] or reference.dtype!=stack.dtype:
                raise ValueError("High-SNR reference must use the same coordinate system and DN range")
            reference_layers = {r["layer"]:r for r in layer_measurements(reference[None],truth)[0]}
        mean = stack.mean(0)
        if "prediction" in case:
            prediction = np.load(base/case["prediction"],allow_pickle=False)
        elif "contrast_centers" in spec:
            x,y,w,h = case["substrate_roi"]
            patch = mean[y:y+h,x:x+w]
            if min(x,y)<0 or min(w,h)<1 or patch.shape[:2]!=(h,w) or (patch.mean((0,1))<=0).any():
                raise ValueError("Provide a native, illuminated substrate calibration ROI")
            color = 100*(mean/patch.mean((0,1))-1)
            prediction = classify(color,np.ones(truth.shape,bool),np.asarray(spec["contrast_centers"]),None)
            prediction[prediction==3] = 253
        else:
            prediction = None
        score = score_detection(truth,prediction,case["pixel_um"],spec.get("iou",.3)) if prediction is not None else None
        layers,pairs = layer_measurements(stack,truth)
        for layer in layers:
            prior = reference_layers.get(layer["layer"],{})
            if "contrast_rgb_pct" in prior and "contrast_rgb_pct" in layer:
                layer["contrast_delta_vs_reference_pp"] = np.subtract(layer["contrast_rgb_pct"],
                                                                      prior["contrast_rgb_pct"]).tolist()
        rows.append(dict(**{k:case[k] for k in ("id","specimen","objective","aperture_mm","exposure_ms",
                                               "defocus_um","annotation_source","coordinate_id")},
                         averaging_count=len(stack),score=score,interior=layers,separation=pairs,
                         annotation_counts={int(k):int(n) for k,n in zip(*np.unique(truth,return_counts=True))}))
    return rows


def focus_requirements(rows, spec):
    """Report contiguous tested passing offsets around zero, retaining the worst case."""
    criteria = spec.get("focus_criteria")
    if not criteria:
        return []
    groups = {}
    for case in rows:
        if case["score"] is None:
            continue
        key = (case["objective"],case["aperture_mm"],case["exposure_ms"],case["averaging_count"])
        target = groups.setdefault(key,{})
        target.setdefault(case["defocus_um"],[]).append(case["score"])
    reports = []
    for (objective,aperture,exposure,count), heights in sorted(groups.items()):
        passing = {}
        for height,scores in heights.items():
            detected = [s for s in scores if s["true_objects"]]
            boundaries = [o["boundary_error_um"] for s in detected for o in s["objects"] if o["detected"]]
            passing[height] = bool(detected and boundaries and
                all(s["recall"]>=criteria["min_recall"] and (s["precision"] or 0)>=criteria["min_precision"]
                    for s in detected) and
                all(s["false_positives_per_mm2"]<=criteria["max_false_positives_per_mm2"] for s in scores) and
                max(boundaries)<=criteria["max_boundary_error_um"])
        accepted = []
        if passing.get(0):
            accepted.append(0)
            for sign in (-1,1):
                for h in sorted((h for h in passing if sign*h>0),key=abs):
                    if not passing[h]:
                        break
                    accepted.append(h)
        reports.append(dict(objective=objective,aperture_mm=aperture,exposure_ms=exposure,averaging_count=count,
                            tested_offsets=passing,passing_sampled_interval_um=[min(accepted),max(accepted)] if accepted else None,
                            symmetric_tested_tolerance_um=min(abs(min(accepted)),max(accepted)) if accepted else None))
    return reports
