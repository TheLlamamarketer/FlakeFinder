"""Replay and package saved optical research measurements independently of model fitting."""
import argparse
import csv
from dataclasses import asdict
from hashlib import sha256
import itertools
from pathlib import Path
import re
import subprocess
from shutil import copy2
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image, write_json, write_png
from flakefinder.imaging.flatfield import FlatFields
from flakefinder.optics.edge_profiles import Edge, align, fringe_metrics, sample
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.optical_research import campaign_path, read

ASSETS = Path(__file__).resolve().parents[1] / "calibration/assets"
DISTANCE = np.arange(-15., 15.1, .5, dtype=np.float32)


def recorded_image(folder, frame):
    image = folder / frame["path"]
    return image if image.exists() else image.with_suffix(".png")


def gray(pixels):
    return cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)


def register_flake(pixels, objective):
    from flakefinder.detection.compare_views import edge_image, register_views, template_registration
    with np.load(ASSETS/"research-wse2-reference.npz", allow_pickle=False) as data:
        reference = cv2.cvtColor(data["reference_gray"], cv2.COLOR_GRAY2RGB)
        labels = data["layer_labels"]
    mask = cv2.dilate((labels > 0).astype(np.uint8), np.ones((25,25), np.uint8)) * 255
    registration = register_views(reference, pixels, mask, {}, exclude_bottom=0)
    if not registration or registration["inliers"] < 10 or registration["inlier_reference_coverage"] < .025:
        expected = {50:.57,100:1.17}.get(objective)
        if expected is None:
            raise ValueError(f"No supported reference registration at {objective}x; provide a verified native mask")
        registration = template_registration(reference,pixels,mask,expected)
        if not registration or registration["template_score"] < .40:
            raise ValueError("Reference flake could not be registered with a supported silhouette")
        matrix = np.asarray(registration["matrix_reference_to_target"])
        target_edge = edge_image(pixels)
        reference_edge = cv2.warpAffine(edge_image(reference),matrix,pixels.shape[1::-1])
        transformed = cv2.warpAffine(mask,matrix,pixels.shape[1::-1],flags=cv2.INTER_NEAREST)
        matches = []
        patch, radius = 96, 22
        for y in range(radius,pixels.shape[0]-patch-radius,patch):
            for x in range(radius,pixels.shape[1]-patch-radius,patch):
                if transformed[y:y+patch,x:x+patch].mean() < 15:
                    continue
                template = reference_edge[y:y+patch,x:x+patch]
                if template.std()<.18:
                    continue
                search = target_edge[y-radius:y+patch+radius,x-radius:x+patch+radius]
                _,score,_,(u,v) = cv2.minMaxLoc(cv2.matchTemplate(search,template,cv2.TM_CCOEFF_NORMED))
                if score>=.29 and max(abs(u-radius),abs(v-radius))<radius:
                    matches.append((x+patch/2,y+patch/2,u-radius,v-radius,score))
        if len(matches)<4:
            raise ValueError("Reference silhouette lacks four local edge matches")
        points = np.float32(matches)
        adjust,keep = cv2.estimateAffinePartial2D(np.ascontiguousarray(points[:,:2]),np.ascontiguousarray(points[:,:2]+points[:,2:4]),
                                                 ransacReprojThreshold=4.)
        if adjust is None or keep.sum()<4 or np.ptp(points[keep[:,0]!=0,:2],axis=0).min()<patch:
            raise ValueError("Reference silhouette lacks four spatially consistent edge matches")
        if abs(np.linalg.norm(adjust[:,0])-1)>.08 or abs(np.arctan2(adjust[1,0],adjust[0,0]))>.14:
            raise ValueError(f"Reference edge refinement disagrees with silhouette geometry: {adjust.tolist()}")
        matrix = adjust@np.vstack((matrix,[0,0,1]))
        registration.update(matrix_reference_to_target=matrix.tolist(),patch_matches=matches,
                            patch_inliers=keep[:,0].tolist())
    matrix = np.asarray(registration["matrix_reference_to_target"])
    scale = float(np.linalg.norm(matrix[:,0]))
    registration["pixel_scale_relative_to_reference"] = scale
    registration["rotation_degrees"] = float(np.degrees(np.arctan2(matrix[1,0],matrix[0,0])))
    scale_range = {50:(.45,.78), 100:(.90,1.30)}[objective]
    if not scale_range[0] <= scale <= scale_range[1]:
        raise ValueError(f"Reference registration scale {scale:.3f} is inconsistent with {objective}x")
    mapped = cv2.warpAffine(labels, matrix, pixels.shape[1::-1], flags=cv2.INTER_NEAREST, borderValue=255)
    return mapped, registration


def color_statistics(stack, labels, *, native=None):
    rows = []
    means = {}
    for layer in sorted(set(np.unique(labels)) - {0, 255}):
        region = labels == layer
        distance = distance_transform_edt(region)
        for low, high in ((0,3),(3,7),(7,15),(15,np.inf)):
            select = region & (distance > low) & (distance <= high)
            if np.count_nonzero(select) < 20:
                continue
            values = stack[:,select,:].astype(np.float32)
            mean = values.mean((0,1))
            temporal = values.var(axis=0, ddof=1).mean(0) if len(stack)>1 else np.full(3,np.nan)
            spatial = values.mean(0).std(0, ddof=1)
            row = dict(layer=int(layer), distance_low_px=low, distance_high_px=high if np.isfinite(high) else "",
                       pixels=int(select.sum()), rgb_mean=mean.tolist(), rgb_temporal_variance=temporal.tolist(),
                       rgb_spatial_std=spatial.tolist(),
                       fraction_ceiling=((values if native is None else native[:,select])==255).mean((0,1)).tolist())
            rows.append(row)
            if low == 15:
                means[layer] = (mean, spatial)
    comparisons = []
    for a,b in itertools.combinations(means,2):
        baseline = np.sqrt((means[a][1]**2+means[b][1]**2)/2)
        d = np.divide(abs(means[a][0]-means[b][0]),baseline,out=np.full(3,np.nan),where=baseline>0)
        comparisons.append(dict(layer_a=int(a), layer_b=int(b),
                                rgb_pooled_spatial_dprime=[float(v) if np.isfinite(v) else "" for v in d]))
    return rows, comparisons


def boundaries(pixels, labels=None):
    if labels is None:
        smooth = cv2.GaussianBlur(gray(pixels), (0,0), 1.1)
        edges = cv2.Canny(smooth, 12, 35, L2gradient=True)
    else:
        edges = np.zeros_like(labels)
        edges[1:] |= (labels[1:] != labels[:-1]) & (labels[1:] != 255) & (labels[:-1] != 255)
        edges[:,1:] |= (labels[:,1:] != labels[:,:-1]) & (labels[:,1:] != 255) & (labels[:,:-1] != 255)
        edges *= 255
    lines = cv2.HoughLinesP(edges, 1, np.pi/180, threshold=25, minLineLength=45, maxLineGap=5)
    found = []
    pairs = set()
    for a,b in sorted([] if lines is None else lines.reshape(-1,2,2), key=lambda ab:-np.linalg.norm(ab[1]-ab[0])):
        center = (a+b)/2
        if np.any(center < 55) or np.any(center > np.asarray(pixels.shape[1::-1])-56):
            continue
        d = np.linalg.norm(b-a)
        tangent = (b-a)/d
        normal = np.array([-tangent[1],tangent[0]])
        span = min(50., d*.32)
        margin = abs(tangent)*span + abs(normal)*max(abs(DISTANCE))
        if np.any(center-margin < 0) or np.any(center+margin >= np.asarray(pixels.shape[1::-1])):
            continue
        if any(np.linalg.norm(center-e.center_xy)<34 and abs(tangent@e.tangent_xy)>.9 for e in found):
            continue
        pair = None
        if labels is not None:
            trace = center + np.linspace(-span, span, 11)[:,None]*tangent
            assignments = []
            for side in (-1,1):
                xy = np.rint(trace+7*side*normal).astype(int)
                counts = np.bincount(labels[xy[:,1],xy[:,0]], minlength=256)
                index = int(np.argmax(counts))
                if counts[index] < 9 or index == 255:
                    break
                assignments.append(index)
            if len(assignments) != 2 or assignments[0] == assignments[1]:
                continue
            if assignments[0] < assignments[1]:
                normal = -normal
                assignments.reverse()
            pair = tuple(assignments)
            if pair in pairs:
                continue
            pairs.add(pair)
        name = f"{pair[0]}L-to-{pair[1]}L" if pair else f"unassigned-{len(found)+1}"
        found.append(Edge(name, tuple(center), tuple(tangent), tuple(normal), span))
        if len(found)==8:
            break
    return found


def to_png(source, destination):
    if source.suffix.lower() == ".png":
        from shutil import copyfile
        copyfile(source,destination)
    else:
        write_png(destination, read_image(source))


def native_layer_mask(path, shape):
    labels = np.load(path, allow_pickle=False)
    if labels.shape != shape or labels.dtype != np.uint8 or not np.isin(labels, [0, 1, 2, 3, 4, 5, 255]).all():
        raise ValueError(f"{path} must be a native uint8 layer mask with shape {shape}, labels 0–5, and 255 for unknown")
    return labels


def layer_analysis(stack, context, out, *, mask_path=None, native=None):
    if mask_path is None:
        rendered = stack if native is None else native
        registered, registration = register_flake(np.rint(rendered.mean(0)).astype(np.uint8), context["objective"])
        write_json(out/"registration-candidate.json", registration)
        name, title = "registration-candidate.png", "Unverified reference registration"
        result = {"layer_status": "No verified native layer mask"}
    else:
        from flakefinder.analysis.flake_benchmark import layer_measurements
        registered = native_layer_mask(mask_path, stack.shape[1:3])
        rows, comparisons = color_statistics(stack, registered,native=native)
        write_rows(out/"layer-rgb.csv", rows)
        write_rows(out/"layer-separation.csv", comparisons)
        interior, pairs = layer_measurements(stack,registered,native=native)
        write_rows(out/"interior-contrast.csv",interior)
        write_rows(out/"interior-separation.csv",pairs)
        np.savez_compressed(out/"layer-labels.npz", labels=registered)
        name, title = "registration.png", "Supplied native layer annotations"
        result = {"layer_statistics":len(rows), "layer_pair_comparisons":len(comparisons)}
    fig,ax = pyplot().subplots(figsize=(7,7),layout="constrained")
    ax.imshow(stack[0] if native is None else np.clip(stack[0]/255,0,1))
    ax.contour(np.ma.masked_equal(registered, 255), levels=[.5,1.5,2.5,3.5,4.5], linewidths=.6)
    ax.set(title=title)
    fig.savefig(out/name,dpi=130)
    pyplot().close(fig)
    return result


def bounded_shape_fit(prior, profile, valid):
    """Fit the Fresnel shape with both intensity extrema constrained to camera DN."""
    from scipy.optimize import lsq_linear

    fitted = np.full(prior.shape, np.nan, dtype=np.float32)
    for frame, edge, channel in np.ndindex(prior.shape[0], prior.shape[1], prior.shape[3]):
        curve = prior[frame, edge, :, channel]
        use = valid[frame, edge, :, channel]
        if not np.isfinite(curve).all() or use.sum() < 2:
            continue
        low, high = curve.min(), curve.max()
        if high <= low:
            continue
        t = (curve - low) / (high - low)
        design = np.column_stack((1 - t, t))
        if np.ptp(t[use]) < 1e-6:
            continue
        coefficients = lsq_linear(design[use], profile[frame, edge, use, channel], bounds=(0, 255)).x
        fitted[frame, edge, :, channel] = np.clip(design @ coefficients, 0, 255)
    return fitted


def write_physical_comparison(out, edges, profile, point_clipped, z, prior, waves, weights, method):
    """Keep the rendered camera prediction and score each supported point."""
    valid = ~point_clipped & np.isfinite(profile)
    prediction = np.clip(prior, 0, 255)
    if not np.isfinite(prediction).any():
        return "No supported material profiles"
    shape = bounded_shape_fit(prior, profile, valid)
    np.savez_compressed(out/"physical-overlays.npz", material_prior_dn=prediction,
                        bounded_shape_fit_dn=shape, measured_point_clipped=point_clipped,
                        material_prior_outside_camera_range=(prior < 0) | (prior > 255),
                        z_defocus_um=z, x_px=DISTANCE, wavelength_um=waves, rgb_spectral_weights=weights,
                        spectral_method=method)
    rows = []
    near = np.isclose(z, z[np.argmin(abs(z))])
    for window, frames in (("all", np.ones(len(z), bool)), ("nearest-focus", near)):
        for channel, color in enumerate("RGB"):
            usable = valid[frames, :, :, channel]
            observed = profile[frames, :, :, channel]
            for name, curve in (("material prior", prediction), ("bounded shape fit", shape)):
                y = curve[frames, :, :, channel]
                latent = prior[frames, :, :, channel]
                supported = np.isfinite(y) & usable
                residual = (y-observed)[supported]
                rows.append(dict(window=window, channel=color, model=name, points_total=usable.size,
                                 points_excluded_clipping=int(point_clipped[frames, :, :, channel].sum()),
                                 compared_points=residual.size,
                                 rmse_dn=float(np.sqrt(np.mean(residual**2))) if residual.size else "",
                                 mean_residual_dn=float(np.mean(residual)) if residual.size else "",
                                 prior_below_0_points=int(((latent < 0) & supported).sum()) if name == "material prior" else "",
                                 prior_above_255_points=int(((latent > 255) & supported).sum()) if name == "material prior" else ""))
    write_rows(out/"physical-residuals.csv", rows)
    i = int(np.argmin(abs(z)))
    ids = np.flatnonzero(np.isfinite(prediction).any(axis=(0, 2, 3)))
    fig, panel = pyplot().subplots(len(ids), 3, figsize=(10, 2.4*len(ids)), squeeze=False, layout="constrained")
    for row, edge in enumerate(ids):
        for c, ax in enumerate(panel[row]):
            affected = point_clipped[i, edge, :, c]
            observed = profile[i, edge, :, c]
            ax.plot(DISTANCE, observed, label="Captured")
            ax.plot(DISTANCE, prediction[i, edge, :, c], label="Fresnel prior (camera range)")
            ax.plot(DISTANCE, shape[i, edge, :, c], label="Bounded shape fit", linestyle="--")
            if affected.any():
                ax.scatter(DISTANCE[affected], observed[affected], c="#333333", s=10, marker="x",
                           label="Clipped points")
            ax.set(title=f"{edges[edge].name} {'RGB'[c]}", xlabel="Camera-normal distance (px)", ylabel="DN")
            lo, hi = ax.get_ylim()
            ax.set_ylim(max(0, lo), min(255, hi))
    # Prefer a panel with clipping for the shared legend when one is present.
    legend_cell = max(panel.flat, key=lambda ax: len(ax.get_legend_handles_labels()[1]))
    legend_cell.legend(fontsize=7)
    fig.savefig(out/"physical-overlays.png", dpi=120)
    pyplot().close(fig)
    return f"{method}. Bounded DN comparison, clipping masked by point."


def diffraction(folder, result, out, *, spectral_responses=None, mask_path=None, manual_edges=None, photometric=None):
    manifest = read(folder/"stack.json")
    frames = manifest["frames"]
    roi = manifest.get("roi_xywh")
    focus = result["reference_focus_um"]
    anchor = read_image(recorded_image(folder,min(frames,key=lambda f:abs(f["z_um"]-focus))))
    error = None
    labels = None
    is_cross = result["context"].get("target_type") == "cross"
    if manual_edges is not None:
        edges = manual_edges
    elif is_cross:
        from flakefinder.optics.edge_profiles import cross_edges
        from flakefinder.optics.research_autofocus import query_geometry
        edges = cross_edges(anchor,channel=1)
        if len(edges)<4:
            try:
                edges = query_geometry(anchor,DISTANCE,with_edges=True)
            except ValueError as exc:
                error = str(exc)
    else:
        if mask_path is not None:
            labels = native_layer_mask(mask_path, anchor.shape[:2])
        edges = boundaries(anchor, labels)
    if labels is not None:
        from flakefinder.analysis.flake_benchmark import layer_measurements
        interior, separation = [], []
        for height, group in itertools.groupby(sorted(frames,key=lambda f:f["z_um"]), key=lambda f:f["z_um"]):
            repeats = np.stack([read_image(recorded_image(folder,f)) for f in group])
            corrected = repeats if photometric is None else np.stack([photometric.saved_pixels(im,roi) for im in repeats])
            layers, pairs = layer_measurements(corrected,labels,native=repeats)
            interior.extend(dict(defocus_um=height-focus,**row) for row in layers)
            separation.extend(dict(defocus_um=height-focus,**row) for row in pairs)
        write_rows(out/"defocus-interior-contrast.csv",interior)
        write_rows(out/"defocus-interior-separation.csv",separation)
    if not edges:
        return {"profile_status":"No supported straight segments", "registration_issue":error}
    profiles, clips, point_clips, originals = [], [], [], []
    for frame in frames:
        native = read_image(recorded_image(folder,frame))
        corrected = native if photometric is None else photometric.saved_pixels(native,roi)
        p,c,pc = zip(*(sample(corrected,e,DISTANCE,point_clipping=True,native=native) for e in edges))
        if photometric is not None:
            originals.append([sample(native,e,DISTANCE)[0] for e in edges])
        profiles.append(p)
        clips.append(c)
        point_clips.append(pc)
    z = np.asarray([f["z_um"] for f in frames])-focus
    profile = np.asarray(profiles,np.float32)
    clipping = np.asarray(clips,np.float32)
    point_clipped = np.asarray(point_clips)
    from flakefinder.optics.directional import camera_normal_geometry
    calibration = ASSETS/"research-physical-dec07.json"
    scale = {}
    if calibration.is_file() and result["context"]["objective"] == 50:
        matrix = np.asarray(read(calibration)["matrix"])
        _,pitch = camera_normal_geometry(matrix,[e.normal_xy for e in edges])
        scale.update(pixel_to_stage_um=matrix,distance_normal_um=pitch[:,None]*DISTANCE)
    signals = {"raw_dn":profile} if photometric is None else dict(raw_dn=np.asarray(originals),corrected_dn=profile)
    np.savez_compressed(out/"rgb-profiles.npz", **signals, clipping_fraction=clipping, point_clipped=point_clipped,
                        relative_z_um=z, measured_z_um=[f["z_um"] for f in frames],
                        commanded_z_um=[f["target_um"] for f in frames], distance_px=DISTANCE,
                        source_file=[f["path"] for f in frames],
                        negative_plateau_dn=np.nanmedian(profile[:, :, :10, :], axis=2),
                        positive_plateau_dn=np.nanmedian(profile[:, :, -10:, :], axis=2), **scale)
    write_json(out/"edges.json", [asdict(e) for e in edges])
    heights, index = np.unique(z,return_inverse=True)
    means = np.stack([profile[index==j].mean(0) for j in range(len(heights))])
    fig, axes = pyplot().subplots(len(edges),3,figsize=(10,2.6*len(edges)),layout="constrained",
                                   sharex=True,sharey=True,squeeze=False)
    metrics = []
    for k,e in enumerate(edges):
        for c,channel in enumerate("RGB"):
            ax = axes[k,c]
            data = means[:,k,:,c]
            mesh = ax.pcolormesh(DISTANCE,heights,data,shading="nearest")
            fig.colorbar(mesh,ax=ax,label="DN")
            ax.set(title=f"{e.name} {channel}",xlabel="Normal distance (px)",ylabel="Measured defocus (um)")
            for j, height in enumerate(heights):
                group = index == j
                valid = ~point_clipped[group, k, :, c]
                points = valid.any(axis=0)
                row = dict(edge=e.name, channel=channel, z_um=height,
                           usable_points=int(points.sum()), max_clipped_fraction=float(clipping[group, k, c].max()))
                if points.all():
                    values = profile[group, k, :, c]
                    line = np.where(valid, values, 0).sum(0) / valid.sum(0)
                    row.update(fringe_metrics(DISTANCE,line))
                    _, offset = align(DISTANCE,line[:,None],0,6.)
                    row["boundary_offset_px"] = offset if np.isfinite(offset) else ""
                    if "distance_normal_um" in scale and np.isfinite(offset):
                        row["boundary_offset_um"] = float(offset*pitch[k])
                metrics.append(row)
    fig.savefig(out/"diffraction-heatmap.png",dpi=130)
    pyplot().close(fig)
    write_rows(out/"fringes.csv",metrics)
    prediction_status = "unavailable"
    try:
        if manual_edges is not None:
            raise ValueError("Material model requires verified layer-side orientation")
        if not is_cross and (labels is None or all(edge.name.startswith("unassigned-") for edge in edges)):
            raise ValueError("Material model requires verified layer boundaries")
        if result["context"]["objective"] != 50:
            raise ValueError("No matching objective-specific physical calibration")
        from flakefinder.optics.research_physical import flake_profiles, spectral_weights
        waves, weights, spectral_method = spectral_weights(result["context"]["illumination"], spectral_responses)
        # Estimate the intensity scale from reliable background points where available.
        background = profile[:, :, -9:, :]
        masked_background = np.ma.array(background, mask=point_clipped[:, :, -9:, :])
        scale = np.ma.median(masked_background, axis=2, keepdims=True).filled(np.median(background, axis=2, keepdims=True))
        model_profile = profile.copy()
        model_profile[:, :, -9:, :] = scale
        if is_cross:
            from flakefinder.optics.research_calibration import cross_profiles
            a,_ = cross_profiles(model_profile,z,DISTANCE,edges,result["context"], spectral_responses=spectral_responses)
        else:
            raise ValueError("WSe₂ diffraction prediction withheld pending material and camera validation")
        prediction_status = write_physical_comparison(out, edges, profile, point_clipped, z, a,
                                                      waves, weights, spectral_method)
    except (ImportError,FileNotFoundError,ValueError) as exc:
        prediction_status = str(exc)
    fig, ax = pyplot().subplots(figsize=(6,6),layout="constrained")
    ax.imshow(anchor)
    if manual_edges is not None:
        ax.set_title("Manually marked boundaries")
    elif not is_cross and labels is None:
        ax.set_title("Image-detected edges · layer identities unassigned")
    for edge in edges:
        xy = np.asarray(edge.center_xy)+np.array([[-1],[1]])*edge.half_length_px*np.asarray(edge.tangent_xy)
        ax.plot(*xy.T)
        ax.text(*edge.center_xy,edge.name,color="yellow")
    fig.savefig(out/"edge-overlay.png",dpi=130)
    pyplot().close(fig)
    return {"profile_status":"measured", "segments":len(edges), "registration_issue":error,
            "physical_prediction_status":prediction_status}


def aggregate_plots(out,autofocus,separation):
    if autofocus:
        fig, ax = pyplot().subplots(figsize=(7,5),layout="constrained")
        for model in sorted({r["model"] for r in autofocus}):
            rows = [r for r in autofocus if r["model"]==model and r["error_um"] is not None]
            good = [r for r in rows if r["accepted"]]
            bad = [r for r in rows if not r["accepted"]]
            dots = ax.scatter([r["reference_defocus_um"] for r in good],[r["error_um"] for r in good],label=model)
            ax.scatter([r["reference_defocus_um"] for r in bad],[r["error_um"] for r in bad],
                       color=dots.get_facecolor(),marker="x")
        ax.axhline(0,color="black",linewidth=.7)
        ax.set(xlabel="Independent defocus (?m)",ylabel="Estimated ? measured defocus (?m)")
        ax.legend(fontsize=8)
        fig.savefig(out/"autofocus-residuals.png",dpi=140)
        pyplot().close(fig)
    if separation:
        import ast
        fig, axes = pyplot().subplots(1,3,figsize=(10,4),layout="constrained",sharey=True)
        for key in sorted({(r["site"],r["layer_a"],r["layer_b"]) for r in separation}):
            selected = [r for r in separation if (r["site"],r["layer_a"],r["layer_b"])==key]
            values = np.asarray([[float(value) if value != "" else np.nan
                                  for value in ast.literal_eval(r["rgb_pooled_spatial_dprime"])]
                                 for r in selected])
            for i,ax in enumerate(axes):
                ax.plot([float(r["aperture_mm"]) for r in selected],values[:,i],"o-",
                        label=f"{key[0]} {key[1]}L/{key[2]}L")
                ax.set(title="RGB"[i],xlabel="Aperture (mm)")
        axes[0].set_ylabel("Interior separation (pooled spatial SD)")
        axes[-1].legend(fontsize=7)
        fig.savefig(out/"aperture-layer-separation.png",dpi=130)
        pyplot().close(fig)


def comparison(fig_path, samples):
    if len(samples) != 2:
        return
    from flakefinder.detection.compare_views import edge_image
    images = [edge_image(np.clip(image,0,255).astype(np.uint8)) for _,image in samples]
    patches = []
    if images[0].shape==images[1].shape and min(images[0].shape)>=240:
        size = min(192,min(images[0].shape)//3)
        window = cv2.createHanningWindow((size,size),cv2.CV_32F)
        for y in np.linspace(0,images[0].shape[0]-size,3,dtype=int):
            for x in np.linspace(0,images[0].shape[1]-size,3,dtype=int):
                first,second = [np.ascontiguousarray(im[y:y+size,x:x+size]) for im in images]
                if min(first.std(),second.std()) < .12:
                    continue
                shift,response = cv2.phaseCorrelate(first,second,window)
                if np.isfinite([*shift,response]).all():
                    patches.append(dict(origin_xy=[int(x),int(y)],shift_px=shift,response=response))
    usable = [r["shift_px"] for r in patches if r["response"]>=.25 and np.linalg.norm(r["shift_px"])<=30]
    matched = len(usable)>=3 and np.ptp(usable,axis=0).max()<=3
    write_json(fig_path.with_suffix(".json"),dict(registration="supported" if matched else "inconclusive",
               patch_shifts=patches,scale="Separate display only, not a radiometric comparison"))
    fig, axes = pyplot().subplots(1,2,figsize=(9,4),layout="constrained")
    for ax, (name,pixels) in zip(axes,samples,strict=True):
        ax.imshow(np.clip(pixels/max(1,np.percentile(pixels,99.5)),0,1))
        ax.set_title(f"{name} · separate display scale")
        ax.axis("off")
    fig.savefig(fig_path,dpi=130)
    pyplot().close(fig)


def stationary_cross(images, out, z_um, *, native=None):
    from flakefinder.optics.edge_profiles import cross_edges
    from flakefinder.optics.research_autofocus import query_geometry

    center = (images if native is None else native)[0]
    edges = cross_edges(center, channel=1)
    if len(edges) < 4:
        try:
            edges = query_geometry(center, DISTANCE, with_edges=True)
        except ValueError:
            return dict(profile_status="No qualified cross edge")
    originals = images if native is None else native
    profiles, clipping, point_clipped = zip(*(zip(*(sample(image, edge, DISTANCE, point_clipping=True,native=raw_image)
                                                  for edge in edges)) for image,raw_image in zip(images,originals,strict=True)))
    raw = np.asarray(profiles, np.float32)
    clipping = np.asarray(clipping)
    point_clipped = np.asarray(point_clipped)
    write_json(out / "edges.json", [asdict(edge) for edge in edges])
    negative, positive = np.nanmedian(raw[:, :, :10], axis=2), np.nanmedian(raw[:, :, -10:], axis=2)
    signals = {"raw_dn":raw} if native is None else dict(corrected_dn=raw,
        raw_dn=np.asarray([[sample(image,edge,DISTANCE)[0] for edge in edges] for image in originals]))
    np.savez_compressed(out / "in-focus-profiles.npz", **signals, clipping_fraction=clipping,
                        point_clipped=point_clipped,
                        measured_z_um=z_um, distance_px=DISTANCE, negative_plateau_dn=negative,
                        positive_plateau_dn=positive)
    rows = []
    for index, edge in enumerate(edges):
        for c, channel in enumerate("RGB"):
            valid = ~point_clipped[:, index, :, c]
            points = valid.any(axis=0)
            row = dict(edge=edge.name, channel=channel, usable_points=int(points.sum()),
                       max_clipped_fraction=float(clipping[:, index, c].max()))
            values = np.ma.array(raw[:, index, :, c], mask=~valid).mean(axis=0)
            for name, flank in (("negative_dn", values[:10]), ("positive_dn", values[-10:])):
                if flank.count():
                    row[name] = float(np.ma.median(flank))
            if points.all():
                row.update(fringe_metrics(DISTANCE, values.data))
            rows.append(row)
    write_rows(out / "in-focus-fringes.csv", rows)
    return dict(profile_status="measured", segments=len(edges))


def replay(root, out, *, spectral_responses=None, full_diffraction_rois=False, verified_layer_masks=None):
    notes, layer_rows, separability, autofocus = [], [], [], []
    fields = FlatFields()
    for manifest_path in sorted(root.glob("*/*/manifest.json")):
        manifest = read(manifest_path)
        experiment, site = manifest["experiment"], manifest["site"]
        bfdf = []
        for name, entry in manifest["steps"].items():
            if entry["status"] != "complete":
                continue
            base = manifest_path.parent
            result = read(base/entry["attempt"]/"result.json")
            folder = base/result["product_path"]
            target = out/experiment/site/name
            target.mkdir(parents=True)
            mask_path = None
            if verified_layer_masks is not None:
                candidate = verified_layer_masks/experiment/site/f"{name}.npy"
                if candidate.is_file():
                    mask_path = candidate
            ctx = result["context"]
            stack = (folder/"stack.json").exists()
            filename = "stack.json" if stack else "frames.json"
            journal = read(folder/filename)
            write_json(target/filename,journal)
            write_json(target/"result.json",result)
            write_json(target/"reference-bracket.json",read(base/result["reference_path"]/"stack.json"))
            for k in ("observation.json", "preflight.json", "surface-first.json", "aperture/aperture.json",
                      "exposure-group.json", "initial-autofocus/adaptive.json"):
                source = base/entry["attempt"]/k
                if source.is_file():
                    write_json(target/Path(k).name,read(source))
            frames = journal["frames"]
            if stack and not full_diffraction_rois:
                chosen = [frames[i] for i in np.linspace(0,len(frames)-1,5,dtype=int)]
            else:
                chosen = frames
            image_index, read_errors = [], []
            for f in chosen:
                source = recorded_image(folder,f)
                name_png = source.stem+".png"
                try:
                    to_png(source,target/name_png)
                    image_index.append(dict(exported=name_png, original=source.relative_to(root).as_posix(),
                                            sha256=sha256(source.read_bytes()).hexdigest()))
                except (OSError, ValueError) as exc:
                    read_errors.append(dict(original=source.relative_to(root).as_posix(), error=str(exc)))
            write_json(target/"images.json",image_index)
            row = dict(experiment=experiment, site=site, step=name, exposure_us=result["exposure_us"],
                       aperture_mm=ctx["optics"]["aperture_mm"], reference_focus_um=result["reference_focus_um"],
                       mounting_id=ctx.get("mounting_id"), surface_error_um=ctx.get("surface_error_um"))
            calibration = fields.measurement((f.get("metadata") for f in frames),ctx)
            row.update(flatfield_status=calibration.status,flatfield_sha256=calibration.evidence()["sha256"])
            row["measurement_status"] = "flatfield_corrected" if calibration.field else "native_uncalibrated"
            photometric = calibration if calibration.field is not None else None
            if (target / "adaptive.json").is_file():
                adaptive = read(target / "adaptive.json")
                row.update(autofocus_status=adaptive["status"], autofocus_residual_um=adaptive["residual_um"],
                           autofocus_images=adaptive["image_count"], autofocus_elapsed_s=adaptive["elapsed_s"])
            if read_errors:
                write_json(target/"image-errors.json", read_errors)
                row["image_read_errors"] = len(read_errors)
            try:
                if stack:
                    row.update(diffraction(folder,result,target,spectral_responses=spectral_responses,
                                           mask_path=mask_path,photometric=photometric))
                    if experiment == "bf-df-stack":
                        distance = min(abs(f["z_um"] - result["reference_focus_um"]) for f in frames)
                        selected = [read_image(recorded_image(folder, f)) for f in frames
                                    if abs(f["z_um"] - result["reference_focus_um"]) <= distance + 1e-8]
                        if photometric:
                            selected = [photometric.saved_pixels(image,journal.get("roi_xywh")) for image in selected]
                        bfdf.append((name, np.mean(selected, axis=0)))
                else:
                    originals = np.stack([read_image(recorded_image(folder,f)) for f in frames])
                    roi = journal.get("roi_xywh",ctx.get("roi_xywh"))
                    images = originals if photometric is None else np.stack(
                        [photometric.saved_pixels(image,roi) for image in originals])
                    native = originals if photometric is not None else None
                    if experiment == "layers":
                        row.update(layer_analysis(images,ctx,target,mask_path=mask_path,native=native))
                        for fname, destination in (("layer-rgb.csv",layer_rows),("layer-separation.csv",separability)):
                            if (target/fname).is_file():
                                with (target/fname).open(newline="",encoding="utf8") as stream:
                                    destination.extend(dict(site=site,step=name,aperture_mm=row["aperture_mm"],**r)
                                                       for r in csv.DictReader(stream))
                    elif experiment == "bf-df":
                        bfdf.append((name,images.mean(0)))
                    elif experiment == "aperture-cross":
                        row.update(stationary_cross(images, target, [f["z_before_um"] for f in frames],native=native))
                    elif experiment == "transfer":
                        for trial in sorted(folder.glob("trial-*/adaptive.json")):
                            trial_target = target/trial.parent.name
                            write_json(trial_target/"adaptive.json",read(trial))
                            for native in sorted(trial.parent.rglob("*")):
                                if native.suffix.lower() in (".png", ".tif", ".json"):
                                    dest = trial_target / native.relative_to(trial.parent)
                                    dest.parent.mkdir(parents=True, exist_ok=True)
                                    if native.suffix.lower() == ".tif":
                                        to_png(native, dest.with_suffix(".png"))
                                    elif not dest.exists():
                                        copy2(native, dest)
                        from flakefinder.optics.research_autofocus import evaluate_series
                        autofocus.extend(evaluate_series(originals,frames,ctx,site,target))
            except Exception as exc:
                row["analysis_error"] = f"{type(exc).__name__}: {exc}"
            notes.append(row)
        if bfdf:
            comparison(out/experiment/site/"bf-df.png",bfdf)
    write_rows(out/"acquisition-summary.csv", notes)
    write_rows(out/"aperture-layer-rgb.csv", layer_rows)
    write_rows(out/"aperture-layer-separation.csv", separability)
    write_rows(out/"autofocus-residuals.csv", autofocus)
    aggregate_plots(out,autofocus,separability)
    return notes


def campaign_figures(campaign, out):
    """Render saved physical locations and conditional plane uncertainty."""
    products = out / "spatial-review"
    positions = []
    for path in sorted((campaign / "mosaics").glob("*/run.json")):
        run = read(path)
        if run["status"] == "complete" and "registration" in run:
            positions.append(dict(site=path.parent.name, xy_mm=run["plan"]["start"]["stage_mm"],
                                  mounting_id=run["configuration"]["mounting_id"],
                                  image=(path.parent / run["registration"]["image"]).relative_to(campaign).as_posix()))
    for path in sorted((campaign / "mounts").glob("*/mount.json")):
        mount = read(path)
        if mount["status"] != "complete":
            continue
        model, scope = mount["surface"], mount["coverage"]
        rows = mount["surface_sites"]
        xy = np.array([row.get("xy_mm",row.get("xy")) for row in rows])
        low, high = xy.min(0), xy.max(0)
        x, y = np.meshgrid(np.linspace(low[0],high[0],60), np.linspace(low[1],high[1],60))
        design = np.stack((x-model["origin_xy"][0], y-model["origin_xy"][1], np.ones_like(x)), axis=-1)
        hull = np.asarray(scope)
        covered = np.all(np.stack((x,y),axis=-1) @ hull[:,:2].T + hull[:,2] <= 1e-8, axis=-1)
        predicted = design @ model["coefficients"]
        sigma = np.sqrt(np.maximum(0, np.einsum("...i,ij,...j->...", design, model["covariance"], design)))
        products.mkdir(exist_ok=True)
        name = path.parent.name
        np.savez_compressed(products / f"{name}-surface.npz", x_mm=x, y_mm=y, z_um=predicted,
                            conditional_sigma_um=sigma, covered=covered, edge_xy_mm=xy,
                            edge_z_um=[row.get("z_um",row.get("z")) for row in rows], inlier=model["inliers"])
        fig, axes = pyplot().subplots(1,2,figsize=(10,4),layout="constrained")
        for ax, samples, title in zip(axes, (predicted, sigma), ("Focus height", "Conditional uncertainty"), strict=True):
            mesh = ax.pcolormesh(x, y, np.ma.masked_where(~covered,samples), shading="auto")
            fig.colorbar(mesh, ax=ax, label="?m")
            accepted = np.asarray(model["inliers"])
            ax.scatter(*xy[accepted].T, s=12, c="white", edgecolor="black")
            ax.scatter(*xy[~accepted].T, s=22, marker="x", c="red")
            ax.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", title=title, aspect="equal")
        fig.savefig(products / f"{name}-surface.png",dpi=145)
        pyplot().close(fig)
        directory = path.parent / mount["id"] / mount.get("outline_path", "outline")
        source, layout = directory / "mosaic.png", directory / "targets.json"
        if not (source.is_file() and layout.is_file()):
            continue
        geometry = read(layout)["layout"]
        image = cv2.imdecode(np.fromfile(source, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if image is None:
            continue
        pixels = cv2.cvtColor(image, cv2.COLOR_BGRA2RGBA if image.shape[2] == 4 else cv2.COLOR_BGR2RGB)
        left, top = np.asarray(geometry["top_left_xy_um"]) / 1000
        pitch = geometry["um_per_preview_pixel"] / 1000
        related = [row for row in positions if row["mounting_id"] == mount["id"]]
        fig, ax = pyplot().subplots(figsize=(9,7),layout="constrained")
        ax.imshow(pixels, extent=(left,left+pixels.shape[1]*pitch,top-pixels.shape[0]*pitch,top))
        for row in related:
            u, v = row["xy_mm"]
            ax.plot(u,v,marker="+",color="gold")
            ax.annotate(row["site"], (u,v), xytext=(5,4), textcoords="offset points", color="gold")
        ax.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", title=f"{name} microscopy overview")
        fig.savefig(products / f"{name}-microscopy-overview.png",dpi=145)
        pyplot().close(fig)
        write_json(products / f"{name}-microscopy-overview.json", dict(geometry=geometry, positions=related,
                   original_overview=source.relative_to(campaign).as_posix()))


def export_temporal_roi(source, destination, box, index):
    import json

    x, y, w, h = box
    rows = [json.loads(line) for line in (source/"frames.jsonl").read_text(encoding="utf-8").splitlines()]
    saved = [row for row in rows if row["status"] == "saved"]
    if not saved:
        return
    sample = read_image(source/saved[0]["path"])
    if min(x,y) < 0 or min(w,h) <= 0 or x+w > sample.shape[1] or y+h > sample.shape[0]:
        raise ValueError(f"Temporal ROI {box} is outside the saved image at {source}")
    target = destination/f"temporal-roi-{index:02d}.npy"
    frames = np.lib.format.open_memmap(target,mode="w+",dtype=sample.dtype,
                                      shape=(len(saved),h,w,*sample.shape[2:]))
    try:
        for i,row in enumerate(saved):
            image = sample if i==0 else read_image(source/row["path"])
            if image.shape != sample.shape or image.dtype != sample.dtype:
                raise ValueError(f"Native burst format changed at {row['path']}")
            frames[i] = image[y:y+h,x:x+w]
        frames.flush()
    finally:
        del frames
    write_json(target.with_suffix(".json"),dict(roi_in_saved_image_xywh=box,
        saved_image_sensor_roi=read(source/"burst.json").get("roi_xywh"),
        frames=[{k:r[k] for k in ("index","path","elapsed_s")} for r in saved]))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--campaign",default="2026-12-09")
    p.add_argument("--dry-run",action="store_true")
    p.add_argument("--compact",action="store_true",help="Include first, middle and last native mosaic tiles per route")
    p.add_argument("--temporal-roi",type=int,nargs=4,action="append",metavar=("X","Y","W","H"),
                   help="Export this native ROI losslessly for every retained frame")
    p.add_argument("--burst-site",help="Limit temporal export to a named site (omit for all bursts)")
    p.add_argument("--full-diffraction-rois", "--full-rois", action="store_true",
                   help="Include every diffraction-stack ROI as an individually lossless PNG")
    p.add_argument("--spectral-response", type=Path, help="JSON with measured filter, lamp and RGB curves by band")
    p.add_argument("--verified-layer-masks", type=Path,
                   help="Directory of native label masks at EXPERIMENT/SITE/STEP.npy (255 means unknown)")
    review = p.add_mutually_exclusive_group()
    review.add_argument("--daily-review",action="store_true",help="Review journals and native frames without archiving")
    review.add_argument("--benchmark",type=Path,help="Evaluate independently labeled detection cases from JSON")
    review.add_argument("--surface-grid",type=Path,nargs="+",help="Review one or more completed interior routes")
    review.add_argument("--historical-surfaces",type=Path,help="Replay Nov 27 and Dec 2 under this history root")
    review.add_argument("--dark-plan",nargs="+",metavar="SITE",help="Print matched-dark settings from completed light bursts")
    review.add_argument("--display-contrast",type=Path,help="Fit substrate-relative display presets from a JSON recipe")
    review.add_argument("--wb-review",type=Path,help="Compare native WB sweeps and high-SNR profiles using labeled ROIs")
    p.add_argument("--source-root",type=Path,help="Use a directly specified campaign directory for daily review")
    p.add_argument("--review-output",type=Path,help="Destination for offline review products")
    p.add_argument("--expected-conditions",type=Path,help="JSON mapping experiment names to required site IDs")
    args = p.parse_args(argv)
    if any((args.daily_review,args.benchmark,args.surface_grid,args.historical_surfaces,args.dark_plan,
            args.display_contrast,args.wb_review)):
        campaign = args.source_root or campaign_path(args.campaign)
        output = args.review_output or campaign/"reviews"/uuid.uuid4().hex[:8]
        if args.dry_run:
            print(f"Would write offline review to {output}")
            return 0
        from flakefinder.analysis.campaign_quality import run_review
        run_review(args,campaign,output)
        print(output)
        return 0
    responses = None
    if args.spectral_response is not None:
        from flakefinder.optics.research_physical import spectral_weights
        responses = read(args.spectral_response)
        if not isinstance(responses,dict) or not responses or any(
                band != "broadband" and not re.fullmatch(r"[0-9]{3}-nm", band) for band in responses):
            p.error("Spectral response keys are broadband or nominal wavelengths such as 560-nm")
        try:
            for band in responses:
                spectral_weights(band,responses)
        except (ValueError, KeyError, TypeError) as exc:
            p.error(f"Invalid spectral response: {exc}")
    campaign = campaign_path(args.campaign)
    if args.dry_run:
        policy = "all lossless diffraction ROIs" if args.full_diffraction_rois else "representative diffraction ROIs"
        print(f"Would replay completed manifests in {campaign} and include {policy}")
        return 0
    manifests = sorted(campaign.glob("*/*/manifest.json"))
    has_standalone = any(campaign.glob("high-snr_*/burst.json")) or any(campaign.glob("filter_reflectance_*/run.json"))
    if not manifests and not has_standalone and not any((campaign/name).exists() for name in
            ("mounts","storage-benchmarks","mosaics","flatfield")):
        p.error(f"No campaign evidence at {campaign}")
    output = campaign/"exports"/uuid.uuid4().hex[:8]
    tree = output/"optical-research"
    tree.mkdir(parents=True)
    for path in manifests:
        dest = tree/"manifests"/path.relative_to(campaign)
        manifest = read(path)
        write_json(dest,manifest)
        for entry in manifest["steps"].values():
            for attempt in entry.get("attempts",[]):
                if entry["status"]=="complete" and entry["attempt"]==attempt:
                    continue
                for partial_name in ("preflight.json","observation.json","aperture/aperture.json",
                                     "reference/stack.json","diffraction/stack.json","samples/frames.json"):
                    partial = path.parent/attempt/partial_name
                    if partial.is_file():
                        relative = partial.relative_to(campaign)
                        write_json(tree/"partial-attempts"/relative,read(partial))
    included = []
    burst_sources = set()
    bursts = [*campaign.glob("*/*/*/high-snr/burst.json"), *campaign.glob("high-snr_*/burst.json")]
    for burst in sorted(bursts):
        source = burst.parent
        destination = tree/"bursts"/source.relative_to(campaign)
        destination.mkdir(parents=True, exist_ok=True)
        for name in ("burst.json", "frames.jsonl"):
            if (source/name).is_file():
                copy2(source/name, destination/name)
        originals = sorted(source.glob("frame-*.tif"))
        if originals:
            for path in dict.fromkeys((originals[0], originals[len(originals)//2], originals[-1])):
                copy2(path,destination/path.name)
                burst_sources.add(path.relative_to(campaign).as_posix())
        if (source/"temporal-moments.npz").is_file():
            copy2(source/"temporal-moments.npz",destination/"temporal-moments.npz")
        if args.temporal_roi and (args.burst_site is None or args.burst_site in source.relative_to(campaign).parts):
            for index,box in enumerate(args.temporal_roi,1):
                export_temporal_roi(source,destination,box,index)
    for group in ("mounts", "storage-benchmarks", "mosaics", "flatfield", "objective-transfer", "bf-df", "bf-df-stack",
                  "reviews"):
        for path in sorted((campaign/group).rglob("*")):
            if not path.is_file() or path.suffix.lower() not in (".json", ".png", ".csv", ".npz", ".md"):
                continue
            relative = path.relative_to(campaign)
            summaries = {"objective-transfer":"objective-offsets.json", "bf-df":"mode-offset.json",
                         "bf-df-stack":"mode-offset.json"}
            if group in summaries and path.name != summaries[group]:
                continue
            if group == "mounts" and any(part in ("edge", "overview") for part in relative.parts):
                continue
            dest = tree / "campaign" / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy2(path, dest)
            included.append(relative.as_posix())
            if group == "mounts" and path.name in ("mount.json", "surface.json"):
                choices = read(path).get("manual_image_sources",[])
                for sample in choices[:2] if args.compact else choices:
                    native = Path(sample["path"])
                    if native.is_file() and sha256(native.read_bytes()).hexdigest() == sample["sha256"]:
                        copy2(native,dest.with_name(f"{dest.stem}-{native.name}"))
    for root in sorted([*campaign.glob("filter_reflectance_*"), *campaign.glob("exposure_*")]):
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix not in (".json", ".csv") and path.name not in ("reference-rois.png", "roi-preview.png"):
                continue
            relative = path.relative_to(campaign)
            dest = tree/"campaign"/relative
            dest.parent.mkdir(parents=True,exist_ok=True)
            copy2(path,dest)
            included.append(relative.as_posix())
    tiles = []
    for journal in sorted((campaign / "mosaics").glob("*/run.json")):
        entries = read(journal)["tiles"]
        if args.compact and entries:
            entries = [entries[i] for i in sorted({0,len(entries)//2,len(entries)-1})]
        for tile in entries:
            for name in tile["images"]:
                source = journal.parent / name
                relative = source.relative_to(campaign)
                output_tile = (tree / "campaign" / relative).with_suffix(".png")
                row = dict(original=relative.as_posix())
                try:
                    output_tile.parent.mkdir(parents=True, exist_ok=True)
                    to_png(source, output_tile)
                    row["exported"] = output_tile.relative_to(tree).as_posix()
                except (OSError, ValueError) as exc:
                    row["error"] = str(exc)
                tiles.append(row)
    notes = replay(campaign,tree,spectral_responses=responses,full_diffraction_rois=args.full_diffraction_rois,
                   verified_layer_masks=args.verified_layer_masks)
    campaign_figures(campaign, tree)
    sources = burst_sources | {row["original"] for row in tiles if "exported" in row}
    for path in tree.glob("*/*/*/images.json"):
        sources.update(row["original"] for row in read(path))
    excluded = [path.relative_to(campaign).as_posix() for path in sorted(campaign.rglob("*.tif"))
                if path.relative_to(campaign).parts[0] != "exports"
                and path.relative_to(campaign).as_posix() not in sources]
    write_json(tree/"export-scope.json", dict(additional_campaign_files=included, mosaic_tiles=tiles,
               excluded_native_tiffs=excluded,
               note="Original TIFF containers remain local. Per-condition images.json identifies losslessly converted ROIs."))
    repo = Path(__file__).resolve().parents[2]
    try:
        version = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True,
                                          stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        version = None
    write_json(tree/"source-revision.json", dict(git_head=version))
    write_json(tree/"analysis.json",notes)
    ref = tree/"calibration"
    for path in sorted(ASSETS.glob("research-*")):
        if path.suffix==".json" or path.name.startswith(("research-focus","research-physical-")):
            ref.mkdir(exist_ok=True)
            copy2(path,ref/path.name)
    if responses is not None:
        write_json(ref/"measured-spectral-response.json",responses)
    constants = Path(__file__).resolve().parents[1]/"optics/research-optical-constants.npz"
    if constants.is_file():
        ref.mkdir(exist_ok=True)
        copy2(constants,ref/constants.name)
    (tree/"README.md").write_text(
        "# Optical research replay\n\n"
        "The archive contains completed measures, partial run manifests and analysis status. "
        "Source image paths are relative to the configured campaign. Native RGB crops are lossless. "
        "Stationary conditions include all saved measurement ROIs. Diffraction stacks include "
        + ("every lossless ROI" if args.full_diffraction_rois else "representative ROIs")
        + " and RGB profiles extracted from every saved measurement. Spectral proxies or measured weights "
        "are identified in each physical overlay. "
        "Profiles have axes [frame, edge, normal distance, RGB], in unnormalized DN, "
        "with x in camera pixels and Z in measured micrometers relative to the independent bracket. "
        "Layer identities and quantitative layer comparisons use supplied native masks. "
        "Automatic reference registration is shown separately as an unverified candidate. "
        "Fit failures and unavailable predictions are recorded separately from measurement status.\n",
        encoding="utf8")
    import hashlib
    scripts = tree/"replay-source"
    scripts.mkdir()
    for name in ("workflows/stationary_burst.py","workflows/color_test.py","workflows/optical_research.py",
                 "analysis/optical_research.py"):
        target = scripts/name
        target.parent.mkdir(exist_ok=True)
        copy2(repo/"flakefinder"/name,target)
    with (tree/"SHA256SUMS").open("w",encoding="utf-8") as checksums:
        for item in sorted(tree.rglob("*")):
            if item.is_file() and item.name != "SHA256SUMS":
                with item.open("rb") as stream:
                    digest = hashlib.file_digest(stream,"sha256").hexdigest()
                checksums.write(f"{digest}  {item.relative_to(tree).as_posix()}\n")
    archive = output/f"optical-research-{args.campaign}.zip"
    with ZipFile(archive,"x",compression=ZIP_DEFLATED,compresslevel=5) as z:
        for path in sorted(tree.rglob("*")):
            if path.is_file():
                z.write(path,path.relative_to(output))
    with ZipFile(archive) as z:
        if z.testzip() is not None:
            raise OSError("Export ZIP integrity check failed")
    print(f"{archive} ({archive.stat().st_size/1e6:.2f} MB)")
    return 0
