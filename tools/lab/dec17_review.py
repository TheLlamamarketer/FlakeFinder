"""Offline December 17 oxide transfer, holdout and mosaic review."""
import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.layer_profiles import (
    LAYER_COLORS, UNKNOWN, align_view, classify_views, features, fit_models,
    layer_regions, mark_duplicates, masks_from_archive, ref_data,
)
from flakefinder.analysis.flake_candidates import valid_pixels
from flakefinder.analysis.report import pyplot
from flakefinder.detection.region_layer_map import contrast_features
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.optical_research import read


def mean_frames(files):
    total = np.zeros((2048, 2880, 3), np.float32)
    if not files:
        raise ValueError("No retained native frames")
    for path in files:
        frame = read_image(path)
        if frame.shape != total.shape or frame.dtype != np.uint8:
            raise ValueError(f"Expected full-sensor RGB24 in {path}")
        total += frame
    return total / len(files)


def signature(meta):
    return {**{k: meta[k] for k in ("gain", "mode", "color", "width", "height")},
            "processing": meta["recorded_camera_profile"]["processing"],
            "wb": meta["recorded_camera_profile"]["white_balance_rgb"]}


def conditions(site):
    manifest = read(site/"manifest.json")
    for step in manifest["steps"].values():
        if step["status"] == "complete":
            result = read(site/step["attempt"]/"result.json")
            folder = site/result["product_path"]
            frames = read(folder/"frames.json")["frames"]
            yield step["attempt"], result["context"], frames[0]["metadata"], [folder/f["path"] for f in frames]


def burst(folder):
    run = read(folder/"burst.json")
    rows = [json.loads(line) for line in (folder/"frames.jsonl").read_text(encoding="utf-8").splitlines()]
    saved = [r for r in rows if r.get("path") and (folder/r["path"]).is_file()]
    if not saved or run.get("roi_xywh") is not None:
        raise ValueError(f"Full-sensor burst required: {folder}")
    meta = saved[0]["metadata"]
    if any(signature(r["metadata"]) != signature(meta) or r["metadata"]["exposure_us"] != meta["exposure_us"]
           for r in saved):
        raise ValueError(f"Mixed camera settings in {folder}")
    return run["context"], meta, [folder/r["path"] for r in saved]


def polynomial(x, y):
    return np.stack(np.broadcast_arrays(np.ones_like(x), x, y, x*x, x*y, y*y), axis=-1)


def blocks(image, valid):
    # One robust sample per 120 x 128 px block, using native sensor coordinates.
    h, w = valid.shape
    for y in range(0, h, 128):
        for x in range(0, w, 120):
            keep = valid[y:y+128:4, x:x+120:4]
            if keep.mean() >= .75:
                yy, xx = np.where(keep)
                center = (2*(x+4*np.median(xx))/(w-1)-1, 2*(y+4*np.median(yy))/(h-1)-1)
                yield center, np.median(image[y:y+128:4, x:x+120:4][keep], axis=0)


def fit_gain(image):
    centers, medians = map(np.asarray, zip(*blocks(image, valid_pixels(image, None, None, None).astype(bool))))
    basis = polynomial(*centers.T)
    good = np.ones(len(centers), bool)
    for _ in range(4):
        if good.sum() < 24 or np.linalg.matrix_rank(basis[good]) < 6:
            raise ValueError("Insufficient bare-oxide support across the sensor")
        model = np.linalg.lstsq(basis[good], medians[good], rcond=None)[0]
        residual = np.max(np.abs(medians/(basis @ model)-1), axis=1)
        good = residual < max(.025, 3*np.median(residual[good]))
    return model


def gain_image(shape, model):
    h, w = shape[:2]
    x, y = np.meshgrid(np.linspace(-1, 1, w, dtype=np.float32), np.linspace(-1, 1, h, dtype=np.float32))
    surface = polynomial(x, y) @ np.asarray(model, np.float32)
    if np.min(surface) <= 0:
        raise ValueError("Nonpositive fitted oxide surface")
    return np.asarray(model[0], np.float32)/surface


def normalize(rgb, profile):
    valid = valid_pixels(rgb, None, None, None).astype(bool)
    model = profile.get("sensor_model")
    corrected = rgb.copy() if model is None else rgb * gain_image(rgb.shape, model)
    medians = np.array([median for _, median in blocks(corrected, valid)]).reshape(-1, 3)
    anchor = np.asarray(profile["anchor_rgb_dn"])
    # Gate on RGB shape only. The exposure-scaled DN anchor biased the original fit.
    relative = medians/anchor
    similar = relative / relative.mean(axis=1, keepdims=True)
    samples = medians[np.max(np.abs(similar-1), axis=1) < .10]
    if len(samples) < 12:
        raise ValueError("Insufficient oxide-colored blocks for a transferable background")
    level = np.median(samples, axis=0)
    colors = contrast_features(cv2.bilateralFilter(corrected, 5, 8, 2), level)
    return corrected, colors, valid, level, len(samples)


def metadata_check(context, meta, profile):
    optics = context["optics"]
    if (context["objective"] != 20 or signature(meta) != profile["camera_signature"]
            or any(optics.get(k) != profile["optics"].get(k)
                   for k in ("aperture_mm", "observation_mode", "cassette_position"))):
        raise ValueError("Delivered 20× optical/camera profile differs from training")


def overlay(rgb, labels):
    from matplotlib.colors import to_rgb

    panel = np.clip(rgb/255, 0, 1)
    panel[labels == UNKNOWN] *= .55
    for layer in (1, 2, 5):
        keep = labels == layer
        panel[keep] = .45*panel[keep]+.55*np.asarray(to_rgb(LAYER_COLORS[layer]))
    return panel


def panel(ax, image, title, pitch, bar=50):
    if image.dtype.kind == "f" and image.max() > 1:
        image = np.clip(image/255, 0, 1)
    ax.imshow(image)
    ax.set_title(title, fontsize=11, loc="left")
    ax.set_axis_off()
    h, w = image.shape[:2]
    x, y = w*.06, h*.91
    ax.plot([x, x+bar/pitch], [y, y], color="white", lw=3, solid_capstyle="butt")
    ax.text(x, y-h*.035, f"{bar} µm", color="white", fontsize=9,
            bbox=dict(facecolor="#20252c", edgecolor="none", pad=2))


def confusion(labels, truth, mode):
    return [dict(mode=mode, truth=layer, predicted="unknown" if predicted == UNKNOWN else predicted,
                 pixels=int(np.count_nonzero((truth == layer) & (labels == predicted))))
            for layer in (0, 1, 2, 5) if np.any(truth == layer) for predicted in (0, 1, 2, 5, UNKNOWN)]


def save_confusion(out, name, rows):
    write_rows(out/f"{name}.csv", rows)
    matrix = {}
    for row in rows:
        entry = matrix.setdefault((row["mode"], row["truth"]), dict(mode=row["mode"], truth=row["truth"]))
        entry[f"predicted_{row['predicted']}"] = row["pixels"]
    write_rows(out/f"{name}-matrix.csv", list(matrix.values()))


def save_native(out, name, corrected, labels):
    tifffile.imwrite(out/f"{name}-corrected.tif", corrected, photometric="rgb", compression="deflate",
                     description="Float RGB DN in native sensor coordinates. Original files retained separately.")
    tifffile.imwrite(out/f"{name}-labels.tif", labels, photometric="minisblack", compression="deflate")


def fit(args):
    ctx, bare_meta, files = burst(args.bare)
    if ctx["optics"]["aperture_mm"] != 2.4 or ctx["objective"] != 20 or len(files) < 4:
        raise ValueError("Expected the archived full-frame 20× 2.4 mm bare-oxide burst")
    master = mean_frames(files[::2])
    model = fit_gain(master)
    replay = mean_frames(files[1::2])
    valid = valid_pixels(replay, None, None, None).astype(bool)
    gain = gain_image(replay.shape, model)
    spreads = []
    for image in (replay, replay*gain):
        _, medians = map(np.asarray, zip(*blocks(image, valid)))
        spreads.append((100*np.diff(np.percentile(medians, [5, 95], axis=0), axis=0)[0] /
                        np.median(medians, axis=0)).tolist())
    del master, gain
    _, old = ref_data(args.previous)
    truth, evidence = masks_from_archive(args.previous, (2048, 2880))
    x, y, w, h = evidence["boxes"]["0L"]
    truth[y:y+h, x:x+w] = 0
    truth[~np.isin(truth, [0, 1, 2, 5])] = UNKNOWN
    registrations = {r["attempt"]: r for r in read(args.registration) if r["accepted"] and r["site"] == args.training.name}
    profiles, rows, audit = {}, [], []
    yy, xx = np.ogrid[:2048, :2880]
    train = (yy//24+xx//24)%2 == 0
    for attempt, context, meta, paths in conditions(args.training):
        iris = context["optics"]["aperture_mm"]
        if iris not in (2.4, 2.8, 3.2) or str(iris) in profiles or attempt not in registrations:
            continue
        matrix = registrations[attempt]["evidence"]["matrix_reference_to_target"]
        mapped = cv2.warpAffine(truth, np.asarray(matrix), (2880, 2048), flags=cv2.INTER_NEAREST,
                                borderValue=UNKNOWN)
        core = np.logical_or.reduce([distance_transform_edt(mapped == k) > 3 for k in (0, 1, 2, 5)])
        rgb = mean_frames(paths)
        # The designated annotated oxide gives the training color shape.
        use_map = iris == 2.4
        anchor = np.median(rgb[core & (mapped == 0)], axis=0)
        profile = dict(camera_signature=signature(meta), optics=context["optics"], anchor_rgb_dn=anchor.tolist(),
                       sensor_model=model.tolist() if use_map else None, source_attempt=attempt,
                       exposure_us=meta["exposure_us"])
        if use_map:
            metadata_check(ctx, bare_meta, profile)
        _, colors, good, level, count = normalize(rgb, profile)
        models = fit_models(colors, mapped, core & good & train)
        if set(models) != {0, 1, 2, 5}:
            raise ValueError(f"Incomplete verified training interiors at {iris} mm")
        profile["models"] = models
        profiles[str(iris)] = profile
        labels, _ = classify_views([(colors, good, models)])
        rows.extend(confusion(labels, np.where(core & ~train, mapped, UNKNOWN), f"{iris:g} mm"))
        audit.append(dict(iris_mm=iris, fitted_rgb_dn=level.tolist(), blocks=count, source=attempt))
    if set(profiles) != {"2.4", "2.8", "3.2"}:
        raise ValueError("Expected accepted December 16 training registrations at all three apertures")
    args.out.mkdir(parents=True, exist_ok=False)
    write_json(args.out/"profiles.json", dict(profiles=profiles, oxide_fit=str(args.bare), training=str(args.training)))
    old_profile = read(args.baseline)["profiles"]["2.4"]
    old_anchor = np.asarray(old_profile["anchor_rgb_dn"])*bare_meta["exposure_us"]/old_profile["exposure_us"]
    old_colors, old_valid, old_fit = features(np.rint(replay).astype(np.uint8), old_anchor)
    old_labels, _ = classify_views([(old_colors, old_valid, old_profile["models"])])
    write_json(args.out/"oxide-fit.json", dict(
        split="Alternating frames, one field. Temporal replay only.",
        native_block_p95_p05_pct=spreads[0], corrected_block_p95_p05_pct=spreads[1],
        old_same_field_oxide_fraction=float(np.mean(old_labels == 0)), old_background=old_fit,
        training=audit))
    save_confusion(args.out, "training-confusion", rows)
    fig, axes = pyplot().subplots(1, 2, figsize=(9, 3.8), layout="constrained")
    ref = read_image(old[2.4][1][0])
    _, ys, xs = np.where(np.stack([truth == k for k in (1, 2, 5)]))
    crop = np.s_[max(min(ys)-95, 0):max(ys)+96, max(min(xs)-95, 0):max(xs)+96]
    panel(axes[0], ref[crop], "20× annotated field", .238, 25)
    panel(axes[1], overlay(ref, truth)[crop], "Verified interiors · 1L / 2L / 5L", .238, 25)
    fig.savefig(args.out/"annotated-reference.png", dpi=210)
    pyplot().close(fig)


def score(context, meta, files, profiles, *, legacy=False):
    iris = float(context["optics"]["aperture_mm"])
    profile = profiles.get(str(iris))
    if profile is None:
        raise ValueError(f"No reviewed profile for {iris:g} mm")
    if legacy:
        if profile.get("flatfield_sha256") is not None:
            raise ValueError("Use the existing layer_profiles command for a calibrated legacy profile")
        metadata_check(context, meta, {**profile, "optics": profile["source_setting"]})
    else:
        metadata_check(context, meta, profile)
    rgb = mean_frames(files)
    if legacy:
        anchor = np.asarray(profile["anchor_rgb_dn"])*meta["exposure_us"]/profile["exposure_us"]
        colors, valid, fit_record = features(np.rint(rgb).astype(np.uint8), anchor)
        corrected, level, n = rgb, np.asarray(fit_record["coefficients"][0]), fit_record["blocks"]
    else:
        corrected, colors, valid, level, n = normalize(rgb, profile)
    labels, margin = classify_views([(colors, valid, profile["models"])])
    return rgb, corrected, labels, margin, valid, level, n


def oxide_row(labels, valid, matrix, name, margin):
    area = abs(np.linalg.det(matrix))*labels.size/1e6
    found = layer_regions(labels, margin, matrix, np.zeros(2), name)
    return dict(field=name, area_mm2=area, valid_fraction=float(valid.mean()),
                oxide_fraction=float(np.mean(labels == 0)), unknown_fraction=float(np.mean(labels == UNKNOWN)),
                flake_pixel_fraction=float(np.isin(labels, [1, 2, 5]).mean()), candidates=len(found),
                false_candidates_per_mm2=len(found)/area)


def review(args):
    profiles = read(args.profiles)["profiles"]
    matrix = np.asarray(read(args.calibration)["objectives"]["20"]["pixel_to_stage_um"])
    pitch = np.linalg.norm(matrix[:, 0])
    args.out.mkdir(parents=True, exist_ok=False)
    if args.kind == "oxide":
        rows = []
        for folder in args.inputs:
            ctx, meta, files = burst(folder)
            rgb, corrected, labels, margin, valid, level, n = score(ctx, meta, files, profiles, legacy=args.legacy)
            name = folder.name
            save_native(args.out, name, corrected, labels)
            rows.append(dict(**oxide_row(labels, valid, matrix, name, margin),
                             iris_mm=ctx["optics"]["aperture_mm"], exposure_us=meta["exposure_us"],
                             level_rgb_dn=level.tolist(), oxide_blocks=n))
        write_rows(args.out/"oxide-density.csv", rows)
        return
    truth = np.load(args.mask, allow_pickle=False)
    if truth.shape != (2048, 2880) or not np.isin(truth, [0, 1, UNKNOWN]).all() or not (truth == 1).any():
        raise ValueError("Expected a native independently annotated 0L/1L/255 mask")
    first = None
    rows, checks = [], []
    captures = (conditions(args.inputs[0]) if (args.inputs[0]/"manifest.json").is_file()
                else ((folder.name, *burst(folder)) for folder in args.inputs))
    for attempt, ctx, meta, files in captures:
        iris = float(ctx["optics"]["aperture_mm"])
        if str(iris) not in profiles:
            continue
        rgb, corrected, labels, _, valid, level, n = score(ctx, meta, files, profiles, legacy=args.legacy)
        save_native(args.out, attempt, corrected, labels)
        if first is None:
            first = rgb
            aligned = labels
        else:
            # Registration may move evaluation labels, never their original source images.
            try:
                _, shift, response = align_view(first, rgb, (rgb, valid, {}))
            except ValueError as exc:
                checks.append(dict(attempt=attempt, status="registration rejected", reason=str(exc)))
                continue
            transform = np.float32([[1, 0, -shift[0]], [0, 1, -shift[1]]])
            aligned = cv2.warpAffine(labels, transform, (2880, 2048), flags=cv2.INTER_NEAREST,
                                     borderValue=UNKNOWN)
        rows.extend(confusion(aligned, truth, attempt))
        checks.append(dict(attempt=attempt, iris_mm=iris, exposure_us=meta["exposure_us"], status="scored",
                           level_rgb_dn=level.tolist(), oxide_blocks=n))
        ys, xs = np.where(truth != UNKNOWN)
        crop = np.s_[max(min(ys)-90, 0):max(ys)+91, max(min(xs)-90, 0):max(xs)+91]
        fig, axes = pyplot().subplots(1, 3, figsize=(10, 3.4), layout="constrained")
        for ax, image, caption in zip(axes, (first, overlay(first, truth), overlay(first, aligned)),
                                      ("Native holdout", "Independent labels", f"{iris:g} mm prediction"), strict=True):
            panel(ax, image[crop], caption, pitch, 20)
        fig.savefig(args.out/f"{attempt}-holdout.png", dpi=210)
        pyplot().close(fig)
    save_confusion(args.out, "confusion", rows)
    write_json(args.out/"review.json", checks)
    if not rows:
        raise ValueError("No compatible holdout conditions could be scored")


def mosaic(args):
    profiles = read(args.profiles)["profiles"]
    matrix = np.asarray(read(args.calibration)["objectives"]["20"]["pixel_to_stage_um"])
    if len(args.inputs) == 1 and args.inputs[0].name == "run.json":
        path = args.inputs[0]
        run = read(path)
        matrix = np.asarray(run["plan"]["pixel_to_stage_um"])
        context = dict(optics=run["settings"]["optics"], objective=run["configuration"]["objective"])
        tiles = [(tile["index"], tile["actual"], context, tile["settings"][0],
                  [path.parent/p for p in tile["images"]]) for tile in run["tiles"]]
    elif len(args.inputs) == 1 and (args.inputs[0]/"manifest.json").is_file():
        _, context, meta, files = next(conditions(args.inputs[0]))
        tiles = [(0, context, context, meta, files)]
    else:
        tiles = []
        for index, folder in enumerate(args.inputs):
            context, meta, files = burst(folder)
            tiles.append((index, context.get("measured_pose") or context, context, meta, files))
    if not tiles or len({(t[1]["stage_rotation_deg"], t[1]["stage_rotation_unit_code"]) for t in tiles}) != 1:
        raise ValueError("Use finished tiles at one recorded rotation")
    if len({(t[2]["optics"]["aperture_mm"], t[3]["exposure_us"]) for t in tiles}) != 1:
        raise ValueError("Use one aperture and exposure for the entire route")
    args.out.mkdir(parents=True, exist_ok=False)
    xy = np.asarray([t[1]["stage_mm"] for t in tiles])
    center = np.asarray(args.center) if args.center else xy.mean(axis=0)
    pitch = np.sqrt(abs(np.linalg.det(matrix)))
    side = round(args.size_um/pitch)
    dst = (side, side)
    origin = (side-1)/2
    photo = np.zeros((side, side, 3), np.float32)
    distance = np.full((side, side), np.inf, np.float32)
    mapped = np.full((side, side), UNKNOWN, np.uint8)
    disagreement = np.zeros((side, side), bool)
    positions = np.indices((side, side), dtype=np.float32)
    axes = np.diag([1, -1])/pitch
    margins = np.zeros(mapped.shape, np.float32)
    for index, pose, context, meta, files in tiles:
        rgb, corrected, labels, margin, _, _, _ = score(context, meta, files, profiles, legacy=args.legacy)
        save_native(args.out, f"tile-{index:04d}", corrected, labels)
        tile_xy = np.asarray(pose["stage_mm"])
        target = axes @ (1000*(tile_xy-center))+origin
        affine = np.column_stack((axes @ matrix, target-axes @ matrix @ [(rgb.shape[1]-1)/2, (rgb.shape[0]-1)/2]))
        in_bounds = cv2.warpAffine(np.ones(labels.shape, np.uint8), affine, dst, flags=cv2.INTER_NEAREST) > 0
        current = cv2.warpAffine(labels, affine, dst, flags=cv2.INTER_NEAREST, borderValue=UNKNOWN)
        dist = (positions[1]-target[0])**2+(positions[0]-target[1])**2
        disagreement |= in_bounds & (mapped != UNKNOWN) & (current != UNKNOWN) & (mapped != current)
        take = in_bounds & (dist < distance)
        photo[take] = cv2.warpAffine(corrected, affine, dst)[take]
        mapped[take] = current[take]
        margins[take] = cv2.warpAffine(margin, affine, dst, flags=cv2.INTER_NEAREST)[take]
        distance[take] = dist[take]
    mapped[disagreement] = UNKNOWN
    # Extract candidates in the requested footprint after resolving overlap ownership.
    # Component IDs are therefore unique within this map.
    stage_map = np.diag([pitch, -pitch])
    records = layer_regions(mapped, margins, stage_map, center, "mosaic")
    mark_duplicates(records)
    with (args.out/"candidates.csv").open("w", newline="", encoding="utf-8") as file:
        if records:
            writer = csv.DictWriter(file, fieldnames=list(dict.fromkeys(k for r in records for k in r)))
            writer.writeheader()
            writer.writerows(records)
        else:
            csv.writer(file).writerow(["candidate_id", "layer", "stage_mm", "area_um2", "score_margin"])
    save_native(args.out, "mosaic", photo, mapped)
    fig, axes_plot = pyplot().subplots(1, 2, figsize=(9, 4.5), layout="constrained")
    caption = "Native brightfield" if args.legacy else "Corrected brightfield"
    panel(axes_plot[0], np.clip(photo/255, 0, 1), caption, pitch, 100)
    panel(axes_plot[1], overlay(photo, mapped), "Optical candidates · darkened = unknown", pitch, 100)
    fig.savefig(args.out/"mosaic-layer-map.png", dpi=210)
    pyplot().close(fig)
    write_json(args.out/"mosaic.json", dict(center_mm=center.tolist(), um_per_pixel=pitch,
               coverage=float(np.isfinite(distance).mean()), disagreement=float(disagreement.mean()),
               tiles=len(tiles), legacy=args.legacy,
               alignment="Measured stage centers and calibrated transform", candidates=records))


def pick(args):
    from flakefinder.workflows.monday_campaign import view_pick

    _, _, frames = burst(args.folder)
    points = view_pick(read_image(frames[0]), 4, "Select opposite corners of oxide, then verified 1L")
    truth = np.full((2048, 2880), UNKNOWN, np.uint8)
    for layer in (0, 1):
        x, y = np.min(points[2*layer:2*layer+2], axis=0).astype(int)
        r, b = np.max(points[2*layer:2*layer+2], axis=0).astype(int)
        box = truth[y:b, x:r]
        if not (0 <= x < r <= 2880 and 0 <= y < b <= 2048) or np.any(box != UNKNOWN):
            raise ValueError("Choose distinct, nonempty native interior boxes")
        box[:] = layer
    with args.out.open("xb") as file:
        np.save(file, truth, allow_pickle=False)


def dark(args):
    ctx, meta, files = burst(args.folder)
    camera = signature(meta)
    if (len(files) < 2 or ctx["objective"] != 50 or ctx["optics"]["aperture_mm"] != 2.4
            or camera["gain"] != 200 or camera["wb"] != [246, 100, 195]
            or camera["processing"]["scene"] != 80 or meta["exposure_us"] < args.cap_ms*1000):
        raise ValueError("Check requires two full 50× Linear frames with the intended camera profile and exposure cap")
    means = []
    for file in files:
        rgb = read_image(file)
        for x, y, w, h in args.roi:
            if not (0 <= x < x+w <= 2880 and 0 <= y < y+h <= 2048):
                raise ValueError("Dark ROI outside the sensor")
            means.append(rgb[y:y+h, x:x+w].mean(axis=(0, 1)))
    peak = float(np.max(means))
    print(json.dumps(dict(max_roi_mean_dn=peak, reference_limit_dn=.05, pass_zero=peak <= .05,
                          camera_signature=camera, exposure_us=meta["exposure_us"], source=str(args.folder))))
    if peak > .05:
        raise SystemExit(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    train = commands.add_parser("fit")
    for name in ("bare", "previous", "training", "registration", "baseline", "out"):
        train.add_argument(name, type=Path)
    picker = commands.add_parser("pick")
    picker.add_argument("folder", type=Path)
    picker.add_argument("out", type=Path)
    checker = commands.add_parser("dark")
    checker.add_argument("folder", type=Path)
    checker.add_argument("--cap-ms", type=float, default=5000)
    checker.add_argument("--roi", nargs=4, type=int, action="append", required=True)
    for name in ("review", "mosaic"):
        sub = commands.add_parser(name)
        sub.add_argument("profiles", type=Path)
        sub.add_argument("calibration", type=Path)
        sub.add_argument("out", type=Path)
        sub.add_argument("inputs", type=Path, nargs="+")
        sub.add_argument("--legacy", action="store_true", help="Use the frozen December 15 scoring workflow")
        if name == "review":
            sub.add_argument("--kind", choices=("oxide", "holdout"), required=True)
            sub.add_argument("--mask", type=Path)
        else:
            sub.add_argument("--center", type=float, nargs=2)
            sub.add_argument("--size-um", type=float, default=450)
    args = parser.parse_args()
    if args.command == "review" and args.kind == "holdout" and args.mask is None:
        parser.error("Holdout review needs --mask")
    {"fit": fit, "review": review, "mosaic": mosaic, "pick": pick, "dark": dark}[args.command](args)


if __name__ == "__main__":
    main()
