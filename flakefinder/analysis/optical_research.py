"""Replay and package saved optical research measurements independently of model fitting."""
import argparse
from dataclasses import asdict
from hashlib import sha256
import itertools
from pathlib import Path
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image, write_json, write_png
from flakefinder.optics.edge_profiles import Edge, fringe_metrics, sample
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
    from flakefinder.detection.compare_views import register_views
    with np.load(ASSETS/"research-wse2-reference.npz", allow_pickle=False) as data:
        reference = cv2.cvtColor(data["reference_gray"], cv2.COLOR_GRAY2RGB)
        labels = data["layer_labels"]
    mask = cv2.dilate((labels > 0).astype(np.uint8), np.ones((25,25), np.uint8)) * 255
    registration = register_views(reference, pixels, mask, {}, exclude_bottom=0)
    # Template matching is only a candidate overlay, never a layer assignment.
    if not registration or registration["inliers"] < 10 or registration["inlier_reference_coverage"] < .025:
        raise ValueError("Reference flake could not be independently registered with distributed landmarks")
    matrix = np.asarray(registration["matrix_reference_to_target"])
    scale = registration["pixel_scale_relative_to_reference"]
    scale_range = {50:(.45,.78), 100:(.90,1.30)}[objective]
    if not scale_range[0] <= scale <= scale_range[1]:
        raise ValueError(f"Reference registration scale {scale:.3f} is inconsistent with {objective}x")
    mapped = cv2.warpAffine(labels, matrix, pixels.shape[1::-1], flags=cv2.INTER_NEAREST, borderValue=255)
    return mapped, registration


def color_statistics(stack, labels):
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
                       rgb_spatial_std=spatial.tolist(), fraction_ceiling=(values==255).mean((0,1)).tolist())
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


def layer_analysis(stack, context, out):
    registered, registration = register_flake(np.rint(stack.mean(0)).astype(np.uint8), context["objective"])
    rows, comparisons = color_statistics(stack, registered)
    write_rows(out/"layer-rgb.csv", rows)
    write_rows(out/"layer-separation.csv", comparisons)
    write_json(out/"registration.json", registration)
    np.savez_compressed(out/"layer-labels.npz", labels=registered)
    fig,ax = pyplot().subplots(figsize=(7,7),layout="constrained")
    ax.imshow(stack[0])
    ax.contour(registered, levels=[.5,1.5,2.5,3.5,4.5], linewidths=.6)
    ax.set(title="Registered operator layer annotations")
    fig.savefig(out/"registration.png",dpi=130)
    pyplot().close(fig)
    return {"layer_statistics":len(rows), "layer_pair_comparisons":len(comparisons)}


def diffraction(folder, result, out):
    manifest = read(folder/"stack.json")
    frames = manifest["frames"]
    focus = result["reference_focus_um"]
    anchor = read_image(recorded_image(folder,min(frames,key=lambda f:abs(f["z_um"]-focus))))
    error = None
    try:
        labels, registration = register_flake(anchor, result["context"]["objective"])
        write_json(out/"registration.json", registration)
    except ValueError as exc:
        labels, error = None, str(exc)
    edges = boundaries(anchor, labels)
    if not edges and labels is not None:
        edges = boundaries(anchor)
    if not edges:
        return {"profile_status":"No supported straight segments", "registration_issue":error}
    profiles, clips = [], []
    for frame in frames:
        native = read_image(recorded_image(folder,frame))
        p,c = zip(*(sample(native,e,DISTANCE) for e in edges))
        profiles.append(p)
        clips.append(c)
    z = np.asarray([f["z_um"] for f in frames])-focus
    profile = np.asarray(profiles,np.float32)
    np.savez_compressed(out/"rgb-profiles.npz", raw_dn=profile, clipping_fraction=np.asarray(clips,np.float32),
                        relative_z_um=z, measured_z_um=[f["z_um"] for f in frames],
                        commanded_z_um=[f["target_um"] for f in frames], distance_px=DISTANCE,
                        source_file=[f["path"] for f in frames])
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
            for height, curve in zip(heights,data,strict=True):
                metrics.append(dict(edge=e.name, channel=channel, z_um=height,
                                    **fringe_metrics(DISTANCE,curve)))
    fig.savefig(out/"diffraction-heatmap.png",dpi=130)
    pyplot().close(fig)
    write_rows(out/"fringes.csv",metrics)
    fig, ax = pyplot().subplots(figsize=(6,6),layout="constrained")
    ax.imshow(anchor)
    for edge in edges:
        xy = np.asarray(edge.center_xy)+np.array([[-1],[1]])*edge.half_length_px*np.asarray(edge.tangent_xy)
        ax.plot(*xy.T)
        ax.text(*edge.center_xy,edge.name,color="yellow")
    fig.savefig(out/"edge-overlay.png",dpi=130)
    pyplot().close(fig)
    return {"profile_status":"measured", "segments":len(edges), "registration_issue":error}


def comparison(fig_path, samples):
    if len(samples) != 2:
        return
    fig, axes = pyplot().subplots(1,2,figsize=(9,4),layout="constrained")
    for ax, (name,pixels) in zip(axes,samples,strict=True):
        ax.imshow(np.clip(pixels/max(1,np.percentile(pixels,99.5)),0,1))
        ax.set_title(f"{name} · separate display scale")
        ax.axis("off")
    fig.savefig(fig_path,dpi=130)
    pyplot().close(fig)


def replay(root, out):
    notes, layer_rows, separability, autofocus = [], [], [], []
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
            ctx = result["context"]
            stack = (folder/"stack.json").exists()
            filename = "stack.json" if stack else "frames.json"
            journal = read(folder/filename)
            write_json(target/filename,journal)
            write_json(target/"result.json",result)
            write_json(target/"reference-bracket.json",read(base/result["reference_path"]/"stack.json"))
            for k in ("observation.json","aperture/aperture.json"):
                source = base/entry["attempt"]/k
                if source.is_file():
                    write_json(target/Path(k).name,read(source))
            frames = journal["frames"]
            if stack:
                chosen = [frames[i] for i in np.linspace(0,len(frames)-1,5,dtype=int)]
            else:
                chosen = frames
            image_index = []
            for f in chosen:
                source = recorded_image(folder,f)
                name_png = source.stem+".png"
                to_png(source,target/name_png)
                image_index.append(dict(exported=name_png, original=source.relative_to(root).as_posix(),
                                        sha256=sha256(source.read_bytes()).hexdigest()))
            write_json(target/"images.json",image_index)
            row = dict(experiment=experiment, site=site, step=name, exposure_us=result["exposure_us"],
                       aperture_mm=ctx["optics"]["aperture_mm"], reference_focus_um=result["reference_focus_um"])
            try:
                if stack:
                    row.update(diffraction(folder,result,target))
                else:
                    images = np.stack([read_image(recorded_image(folder,f)) for f in frames])
                    if experiment == "layers":
                        row.update(layer_analysis(images,ctx,target))
                        for fname, destination in (("layer-rgb.csv",layer_rows),("layer-separation.csv",separability)):
                            if (target/fname).is_file():
                                import csv
                                with (target/fname).open(newline="",encoding="utf8") as stream:
                                    destination.extend(dict(site=site,step=name,aperture_mm=row["aperture_mm"],**r)
                                                       for r in csv.DictReader(stream))
                    elif experiment == "bf-df":
                        bfdf.append((name,images.mean(0)))
                    elif experiment == "transfer":
                        for trial in sorted(folder.glob("trial-*/adaptive.json")):
                            write_json(target/trial.parent.name/"adaptive.json",read(trial))
                        from flakefinder.optics.research_autofocus import evaluate_series
                        autofocus.extend(evaluate_series(images,frames,ctx,site,target))
            except Exception as exc:
                row["analysis_error"] = f"{type(exc).__name__}: {exc}"
            notes.append(row)
        if bfdf:
            comparison(out/experiment/site/"bf-df.png",bfdf)
    write_rows(out/"acquisition-summary.csv", notes)
    write_rows(out/"aperture-layer-rgb.csv", layer_rows)
    write_rows(out/"aperture-layer-separation.csv", separability)
    write_rows(out/"autofocus-residuals.csv", autofocus)
    return notes


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--campaign",default="2026-12-09")
    p.add_argument("--dry-run",action="store_true")
    args = p.parse_args(argv)
    campaign = campaign_path(args.campaign)
    if args.dry_run:
        print(f"Would replay completed manifests in {campaign}")
        return 0
    manifests = sorted(campaign.glob("*/*/manifest.json"))
    if not manifests:
        p.error(f"No experiment manifests at {campaign}")
    output = campaign/"exports"/uuid.uuid4().hex[:8]
    tree = output/"optical-research"
    tree.mkdir(parents=True)
    for path in manifests:
        dest = tree/"manifests"/path.relative_to(campaign)
        write_json(dest,read(path))
    notes = replay(campaign,tree)
    write_json(tree/"analysis.json",notes)
    ref = tree/"calibration"
    for path in sorted(ASSETS.glob("research-*")):
        if path.suffix==".json" or path.name.startswith("research-focus"):
            from shutil import copy2
            ref.mkdir(exist_ok=True)
            copy2(path,ref/path.name)
    (tree/"README.md").write_text(
        "# Optical research replay\n\n"
        "The archive contains completed measures, partial run manifests and analysis status. "
        "Source image paths are relative to the configured campaign. Native RGB crops are lossless. "
        "Profiles have axes [frame, edge, normal distance, RGB], in unnormalized DN, "
        "with x in camera pixels and Z in measured micrometers relative to the independent bracket. "
        "Layer numbers are transferred operator annotations and require checking the registration overlay. "
        "Fit failures and unavailable predictions are recorded separately from measurement status.\n",
        encoding="utf8")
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
