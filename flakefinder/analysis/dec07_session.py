"""Replay the 7 December optical experiments and export review figures."""
import argparse
import csv
from dataclasses import replace
import io
import json
from pathlib import Path
from zipfile import ZipFile

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.interpolate import PchipInterpolator

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.directional import DirectionalModel, angular_holdout
from flakefinder.optics.edge_profiles import cross_edges, sample
from flakefinder.history import history_path
from flakefinder.workspace import evidence, roots


X = np.arange(-25.,26.)
Z_OFFSETS = (-.4, -.2, 0., .2, .4)
PLOT_OFFSETS = (-.4, 0., .4)


def read(path):
    return json.loads(path.read_bytes())


def save(fig,out,name):
    for suffix in ("png","svg"):
        fig.savefig(out/f"{name}.{suffix}",dpi=170)
    pyplot().close(fig)


def focused_stack(folder):
    recovery = folder/"adaptive-followup/stack.json"
    initial = folder/"stack.json"
    for path in (recovery, initial):
        if path.is_file():
            stack = read(path)
            fits = stack["focus"]["log_energy"]
            if stack["status"]=="complete" and all(fits[key]["accepted"] for key in ("forward","reverse")):
                return path.parent, stack
    raise ValueError(f"No two-direction bracket at {folder}")


def profiles(folder, *, angle=0., center=None):
    """Use one edge geometry per stack and sample every retained frame in native pixels."""
    folder, stack = focused_stack(folder)
    x,y,w,h = stack["roi_xywh"]
    start = ((w-1)/2,(h-1)/2) if center is None else tuple(np.asarray(center)-[x,y])
    forward = [item for item in stack["frames"] if item["direction"]=="forward" and not item["repeat"]]
    fit = stack["focus"]["log_energy"]["forward"]["z_um"]
    anchor = min(forward,key=lambda item:abs(item["z_um"]-fit))
    image = read_image(folder/anchor["path"])
    transform = cv2.getRotationMatrix2D(start,angle,1)
    straight = cv2.warpAffine(image,transform,(w,h))
    inverse = cv2.invertAffineTransform(transform)
    edges = [replace(edge,center_xy=tuple(inverse[:,:2]@edge.center_xy+inverse[:,2]),
                     tangent_xy=tuple(inverse[:,:2]@edge.tangent_xy),
                     normal_xy=tuple(inverse[:,:2]@edge.normal_xy))
             for edge in cross_edges(straight,channel=0)]
    if len(edges)<4:
        raise ValueError(f"Too few measurable edge segments at {folder}")
    normals = np.asarray([edge.normal_xy for edge in edges])
    angles = np.arctan2(normals[:,1],normals[:,0])
    rows = []
    for direction in ("forward","reverse"):
        frames = sorted((item for item in stack["frames"] if item["direction"]==direction and not item["repeat"]),
                        key=lambda item:item["z_um"])
        heights = np.array([item["z_um"] for item in frames])-stack["focus"]["log_energy"][direction]["z_um"]
        if heights[0]>min(Z_OFFSETS) or heights[-1]<max(Z_OFFSETS):
            continue
        profiles_at_z = []
        for item in frames:
            pixels = read_image(folder/item["path"])
            profiles_at_z.append([sample(pixels,edge,X)[0] for edge in edges])
        sampled = PchipInterpolator(heights,profiles_at_z,axis=0)(Z_OFFSETS)
        green_step = np.median(sampled[:,:,:9,1],axis=2) - np.median(sampled[:,:,-9:,1],axis=2)
        valid = np.all((abs(green_step)>=3) & (np.median(sampled[:,:,-9:,1],axis=2)>0), axis=0)
        for z, data in zip(Z_OFFSETS,sampled,strict=True):
            inside, outside = np.median(data[:,:9],axis=1), np.median(data[:,-9:],axis=1)
            step = inside-outside
            shapes = (data[valid,:,1]-outside[valid,1,None])/step[valid,1,None]
            rgb_contrast = np.divide(step[valid],outside[valid],out=np.full_like(step[valid],np.nan),
                                     where=outside[valid]>0)
            rows.extend(dict(z=z,angle=float(a),profile=profile,rgb=rgb,step_dn=float(m))
                        for a,profile,rgb,m in zip(angles[valid],shapes,rgb_contrast,step[valid,1],strict=True))
    return rows


def angular(root,out):
    base = history_path(root.parent, Path(root.name) / "rotary-cross-live")
    progress = read(base/"progress.json")
    rows, skipped = [], {}
    for visit in progress["samples"]:
        label = visit["label"]
        if visit["status"]!="focused" or label.endswith("return"):
            continue
        angle = visit["orientation_mod90_deg"]
        angle = (angle+45)%90-45
        try:
            measured = profiles(base/label,angle=angle,center=visit["center_px"])
        except (ValueError,OSError) as exc:
            skipped[label] = str(exc)
            continue
        if not measured:
            skipped[label] = "Neither direction covers the common relative Z range"
            continue
        orientation = int(round(visit["orientation_mod90_deg"]/10)*10) % 90
        rows.extend(dict(row,group=orientation,visit=label) for row in measured)
    if not rows:
        raise ValueError(f"No angular profiles: {skipped}")
    profiles_by_z = [[row for row in rows if row["z"] == z] for z in Z_OFFSETS]
    alpha = [row["angle"] for row in profiles_by_z[0]]
    groups = [row["group"] for row in profiles_by_z[0]]
    values = np.asarray([[row["profile"] for row in group] for group in profiles_by_z])
    stats = {str(z): dict(models=angular_holdout(alpha, profile, groups), profiles=len(alpha))
             for z, profile in zip(Z_OFFSETS, values, strict=True)}
    # The additional quadrature must improve orientation holdouts consistently
    # before adding it. Otherwise retain the simpler directional basis.
    checks = [row["models"] for row in stats.values()]
    basis = "quadrature" if all(c["quadrature"]["rms"] < c["cardinal"]["rms"] for c in checks) else "cardinal"
    if all(c["pooled"]["rms"] <= c[basis]["rms"] for c in checks):
        basis = "pooled"
    model = DirectionalModel.from_angles(X, Z_OFFSETS, values[..., None], alpha, basis=basis)
    fig, axes = pyplot().subplots(1, 3, figsize=(11, 4.6), layout="constrained", sharey=True)
    theta = np.linspace(-np.pi, np.pi, 181)
    for z, ax in zip(PLOT_OFFSETS, axes, strict=True):
        im = ax.imshow(model.predict(z, theta)[..., 0], extent=[X[0], X[-1], -180, 180],
                       origin="lower", aspect="auto", cmap="viridis", vmin=-.12, vmax=1.15)
        ax.set(title=f"Relative Z {z:+.1f} µm", xlabel="Distance along camera normal (px)")
    axes[0].set_ylabel("Camera-normal angle (degrees)")
    fig.colorbar(im, ax=axes, label="Plateau-normalized green signal")
    save(fig, out, "angular-diffraction")
    cross_checks = {}
    grid = np.linspace(Z_OFFSETS[0], Z_OFFSETS[-1], 81)
    for label in ("B", "C"):
        location = history_path(root.parent, Path(root.name) / "focus/signed-defocus/neighbor-tests" / label / "reference")
        try:
            other = profiles(location)
            if not other:
                raise ValueError("No focus bracket spanning the common relative Z range")
        except (ValueError, OSError) as exc:
            cross_checks[label] = dict(status="unavailable", reason=str(exc))
            continue
        tests = []
        for z in (-.2, 0., .2):
            selected = [row for row in other if row["z"] == z]
            truth = np.asarray([row["profile"] for row in selected])
            angles = [row["angle"] for row in selected]
            curves = model.predict(grid, angles)[..., 0]
            loss = np.sqrt(np.mean((curves - truth)**2, axis=(1, 2)))
            closest = float(grid[np.argmin(loss)])
            at_known_z = model.predict(z, angles)[..., 0]
            tests.append(dict(independent_relative_z_um=z, closest_model_z_um=closest,
                              error_um=closest-z, rms_at_independent_z=float(np.sqrt(np.mean((truth-at_known_z)**2))),
                              solution_on_boundary=closest in (grid[0], grid[-1]),
                              median_green_step_dn=float(np.median([r["step_dn"] for r in selected]))))
        training = profiles_by_z[Z_OFFSETS.index(0.)]
        cross_checks[label] = dict(through_focus_comparison=tests, edge_profiles=len(selected),
                                   median_training_green_step_dn=float(np.median([r["step_dn"] for r in training])))
    np.savez_compressed(out/"angular-model.npz", distance_px=X, relative_z_um=Z_OFFSETS, basis=basis,
                        coefficients=model.curve(Z_OFFSETS))
    return dict(relative_z=stats, selected_basis=basis, included_visits=sorted({row["visit"] for row in rows}),
                excluded_visits=skipped, heldout_crosses=cross_checks,
                scope="One rotary cross trained. Entire orientation groups and separate crosses held out. Z origin from independent focus fits." )


def aperture(root,out):
    base = history_path(root.parent, Path(root.name) / "optics/aperture-focus-curves")
    with (base/"summary.csv").open(newline="",encoding="utf-8-sig") as stream:
        table = list(csv.DictReader(stream))
    fig,axes = pyplot().subplots(1,3,figsize=(11,3.8),layout="constrained")
    results = []
    for row in table:
        name = row["stack"].replace(chr(92),"/").split("aperture-focus-curves/",1)[1]
        folder = (base/name).parent
        opening, exposure = float(row["aperture_mm"]), float(row["exposure_ms"])
        width = float(row["width_90_um"])
        item = dict(aperture_mm=opening,exposure_ms=exposure,width_um=width,stack=name)
        try:
            selected = [p for p in profiles(folder) if p["z"]==0.]
            if selected:
                contrasts = np.asarray([p["rgb"] for p in selected])
                overshoot = np.array([max(0.,max(p["profile"])-1.) for p in selected])
                item.update(rgb_step_pct=[float(100*np.median(channel[np.isfinite(channel)]))
                                          if np.isfinite(channel).any() else None for channel in contrasts.T],
                            median_green_overshoot=float(np.median(overshoot)),edges=len(selected))
        except (ValueError,OSError) as exc:
            item["profile_error"]=str(exc)
        results.append(item)
    for exposure in sorted({item["exposure_ms"] for item in results}):
        rows = sorted((item for item in results if item["exposure_ms"]==exposure),key=lambda p:p["aperture_mm"])
        axes[0].plot([p["aperture_mm"] for p in rows],[p["width_um"] for p in rows],"o-",label=f"{exposure:g} ms")
        measured = [p for p in rows if "rgb_step_pct" in p]
        for c,color in enumerate(("red","green","blue")):
            axes[1].plot([p["aperture_mm"] for p in measured],[p["rgb_step_pct"][c] for p in measured],
                         "o-" if exposure==40 else "o--",color=color,label=f"{color}, {exposure:g} ms")
        axes[2].plot([p["aperture_mm"] for p in measured],[p["median_green_overshoot"] for p in measured],"o-")
    axes[0].set_ylabel("LoG peak width at 90% (µm)")
    axes[1].set_ylabel("Cross/oxide step (%)")
    axes[2].set_ylabel("Normalized green overshoot")
    for ax in axes:
        ax.set_xlabel("Epi aperture (mm)")
    axes[0].legend()
    axes[1].legend(fontsize=7)
    save(fig,out,"aperture-comparison")
    return results


def flake_boundary(root,out):
    base = history_path(root.parent, Path(root.name) / "flake-0002-183320")
    images = [read_image(base/"100x-BF/aperture-2.0mm.tif"),read_image(base/"100x-DF/darkfield.tif")]
    # Gradient magnitude is a boundary cue. Retain all patch shifts as a registration check.
    window = (slice(400,1200),slice(1750,2550))
    patches = []
    gradients = []
    for image in images:
        green = cv2.GaussianBlur(image[window][...,1].astype(np.float32),(0,0),1.)
        gradients.append(cv2.magnitude(cv2.Sobel(green,-1,1,0),cv2.Sobel(green,-1,0,1)))
    win = cv2.createHanningWindow((320,320),cv2.CV_32F)
    for y,x in ((0,0),(0,480),(240,240),(480,0),(480,480)):
        shift,score=cv2.phaseCorrelate(gradients[0][y:y+320,x:x+320].copy(),
                                       gradients[1][y:y+320,x:x+320].copy(),win)
        if np.isfinite([*shift,score]).all():
            patches.append(dict(shift_px=list(shift),response=float(score)))
    supported = [row["shift_px"] for row in patches if row["response"]>=.25 and np.linalg.norm(row["shift_px"])<=30]
    registered = len(supported)>=3 and np.ptp(supported,axis=0).max()<=3
    fig,axes=pyplot().subplots(1,2,figsize=(8,4),layout="constrained")
    for ax,image,title in zip(axes,images,("Brightfield","Darkfield"),strict=True):
        crop=image[window]
        gain=max(1,np.percentile(crop,99.5))
        ax.imshow(np.clip(crop/gain,0,1))
        ax.set_title(title+" (separate display scale)")
        ax.axis("off")
    save(fig,out,"brightfield-darkfield-boundaries")
    return dict(status="matched_candidate" if registered else "insufficient_registration_evidence",patches=patches,
                scope="Boundary cue only. The saved illuminations differ in gain, aperture and refocus.")


def layer_colors(out):
    from flakefinder.detection.dataset import IMAGE_PATH,LAYER_STYLES,load_image
    from flakefinder.detection.region_layer_map import SOURCE_UM_PER_PIXEL, contrast_features, estimate_background
    image=load_image(IMAGE_PATH)
    background,_=estimate_background(image)
    contrast=contrast_features(image,background)
    fig,axes=pyplot().subplots(1,3,figsize=(10,4.2),layout="constrained")
    categories = {}
    codes = range(1, len(LAYER_STYLES) + 1)
    for code, (name, style) in zip(codes, LAYER_STYLES.items(), strict=True):
        mask = load_image(style["path"], mask=True)
        distance = distance_transform_edt(mask)
        layers = {"interior": 100*contrast[mask & (distance > 5)],
                  "boundary": 100*contrast[mask & (distance <= 5)]}
        categories[name] = {band: dict(pixels=len(values),
                                       quartiles_pct=np.percentile(values, [25, 50, 75], axis=0).tolist() if len(values) else None)
                            for band, values in layers.items()}
        for c, ax in enumerate(axes):
            for side, (band, values) in zip((-.16, .16), layers.items(), strict=True):
                if len(values):
                    color = "#287aaf" if band == "interior" else "#b64d28"
                    ax.boxplot(values[::max(1, len(values)//4000), c], positions=[code+side],
                               widths=.28, showfliers=False, manage_ticks=False,
                               boxprops=dict(color=color), medianprops=dict(color=color))
    for c, ax in enumerate(axes):
        ax.set(title="RGB"[c], xlabel="Annotated layer", xticks=list(codes),
               xticklabels=[f"{code}L" for code in codes])
    axes[0].set_ylabel("Camera contrast (%)")
    fig.suptitle("Annotated reference: interior left and near boundary right")
    save(fig, out, "layer-color-distributions")
    return dict(boundary_margin_px=5, boundary_margin_um=5*SOURCE_UM_PER_PIXEL,
                quantile_order=[25, 50, 75], channel_order="RGB", labels=categories)


def candidate_maps(out):
    fig,axes=pyplot().subplots(1,2,figsize=(9,4),layout="constrained")
    counts = {}
    for ax,mag in zip(axes,(20,50),strict=True):
        base=f"results/calibration/2026-12-02_offline_analysis/detection-{mag}x"
        path=evidence(base+"/candidates.csv.zip")
        with ZipFile(path) as archive:
            members=[name for name in archive.namelist() if name.endswith(".csv")]
            assert len(members)==1
            with archive.open(members[0]) as stream:
                selected=[row for row in csv.DictReader(io.TextIOWrapper(stream,encoding="utf-8-sig"))
                          if row["method"]=="pixel_covariance" and row["status"]=="candidate" and not row.get("duplicate_of")]
        with evidence(base+"/field-audit.csv").open(newline="",encoding="utf-8-sig") as stream:
            fields = np.array([json.loads(row["position_mm"]) for row in csv.DictReader(stream)])
        counts[str(mag)] = {"fields": len(fields)}
        ax.scatter(*fields.T,s=4,color="0.8",label="Recorded fields")
        for label,color in (("1L-like","#2176a7"),("2L-like","#bb5d32")):
            rows=[r for r in selected if r["label"]==label]
            counts[str(mag)][label] = len(rows)
            ax.scatter([float(r["x_mm"]) for r in rows],[float(r["y_mm"]) for r in rows],s=13,label=f"{label} ({len(rows)})",color=color)
        ax.set(aspect="equal",title=f"{mag}× archived survey",xlabel="Stage X (mm)")
        ax.legend(fontsize=7)
    axes[0].set_ylabel("Stage Y (mm)")
    save(fig,out,"whole-chip-candidates")
    return counts


def fourth_side(root):
    from flakefinder.calibration.chip_edges import assess_edge

    base = history_path(root.parent, Path(root.name) / "chip-initialization")
    outline = read(base/"sparse-overview.json")
    approval = read(base/"approved-pilot.json")
    center = np.mean([row["stage_xy_mm"] for row in outline["corners"]], axis=0)
    recovery = base/"fourth-side-intensity"
    result = {}
    for trial in read(recovery/"progress.json")["attempts"]:
        label = trial["id"]
        group, _, reserve = label.partition("-reserve-")
        site = next(row for row in outline["candidates"] if row["id"] == group)
        tangent = np.asarray(site["tangent_xy"])
        outward = np.array([-tangent[1], tangent[0]])
        if outward @ (np.array(site["reserve_xy_mm"][int(reserve)-1])-center) < 0:
            outward *= -1
        pixels = read_image(recovery/"edge"/label/"navigation-5x.tif")
        result[label] = assess_edge(pixels, approval["nav_pixel_for_50_center"], outline["pixel_to_stage_um"],
                                    tangent, outward, half_span=520, half_tangent=280)
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--root",type=Path)
    args=parser.parse_args(argv)
    root=args.root or roots()["history"]/"2026-12-07"
    args.output.mkdir(parents=True,exist_ok=False)
    report=dict(angular=angular(root,args.output),aperture=aperture(root,args.output),
                darkfield_boundary=flake_boundary(root,args.output))
    report["layer_colors"] = layer_colors(args.output)
    report["candidate_maps"] = candidate_maps(args.output)
    report["fourth_side"] = fourth_side(root)
    write_json(args.output/"analysis.json",report)


if __name__=="__main__":
    main()
