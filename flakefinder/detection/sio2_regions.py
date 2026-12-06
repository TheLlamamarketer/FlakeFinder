"""Compare connected SiO2 proposals with independent monolayer annotations."""

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import find_objects
from scipy.optimize import linear_sum_assignment

from .dataset import IMAGE_PATH, LAYER_STYLES, PROJECT_ROOT, load_image
from .region_layer_map import (
    classify, contrast_features, estimate_background, extract_regions,
    gaussian_model, train_models,
)


from flakefinder.workspace import evidence

DATA = evidence("2d-finder/Dataset")
TRAIN = DATA / "training" / "Training" / "SiO2"
TEST = DATA / "test" / "Test" / "SiO2"
OUT = PROJECT_ROOT / "results" / "sio2" / "regions"
MIN_AREA = 60
MIN_WIDTH = 4
MAX_HOLE = 20
CONTRAST_BANDS = (.045, .08, .16, .32, .64, np.inf)
CLUSTERS = 8
# Registered overlapping positive views and a repeat negative exposure.
FIELD_GROUPS = {"mono/6": "mono/123", "mono/7": "mono/123",
                "no mono/125": "no mono/124"}
REPEAT_OF = {"mono/7": "mono/123", "no mono/125": "no mono/124"}
CONTRAST_NAMES = tuple(f"Contrast group {i}" for i in range(1, CLUSTERS + 1))
# Use one annotated component to frame the close-up where the field has many shapes.
CLOSEUP_ANNOTATION = {"3": None, "105": 2, "115": 7, "122": None}


def reduced_image(path):
    image = load_image(path)
    height, width = image.shape[:2]
    return cv2.resize(image, (width // 2, height // 2), interpolation=cv2.INTER_AREA)


def reduced_mask(path, shape):
    mask = load_image(path, mask=True)
    if mask.shape == shape:
        return mask
    if mask.shape == tuple(2 * side for side in shape):
        return mask[::2, ::2]
    raise ValueError(f"Mask grid {mask.shape} does not match image grid {shape}: {path}")


def field_contrast(image, background):
    return contrast_features(cv2.bilateralFilter(image, 5, 8, 2), background)


def sio2_calibration():
    samples, centers = [], {}
    rng = np.random.default_rng(4)
    for path in sorted((TRAIN / "train" / "5 images dataset").glob("*.jpg")):
        image = reduced_image(path)
        background, _ = estimate_background(image)
        mask = reduced_mask(TRAIN / "Mask" / f"{path.stem}.png", image.shape[:2])
        core = cv2.erode(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        points = field_contrast(image, background)[core]
        if len(points) < 100:
            raise ValueError(f"Too few annotated interior pixels in {path}")
        centers[path.stem] = np.median(points, axis=0).tolist()
        samples.append(points[rng.choice(len(points), min(1500, len(points)), replace=False)])
    return gaussian_model(np.concatenate(samples)), centers


def model_distance(contrast, model):
    center, inverse, cutoff = model
    delta = contrast - center
    return np.einsum("...i,ij,...j->...", delta, inverse, delta) / cutoff


def unsupervised_pixels(contrast):
    """Cluster field colors after excluding the near-substrate contrast band."""
    magnitude = np.max(np.abs(contrast), axis=2)
    grid = contrast[::3, ::3]
    grid_magnitude = magnitude[::3, ::3]
    rng = np.random.default_rng(4)
    samples = []
    for lower, upper in zip(CONTRAST_BANDS, CONTRAST_BANDS[1:]):
        band = grid[(grid_magnitude >= lower) & (grid_magnitude < upper)]
        samples.append(band[rng.choice(len(band), min(2500, len(band)), replace=False)])
    samples = np.concatenate(samples)
    labels = np.zeros(magnitude.shape, np.uint8)
    if len(samples) < MIN_AREA:
        return labels
    cv2.setRNGSeed(4)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 1e-4)
    _, _, centers = cv2.kmeans(samples, CLUSTERS, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    centers = centers[np.argsort(np.linalg.norm(centers, axis=1))]
    foreground = magnitude >= CONTRAST_BANDS[0]
    points = contrast[foreground]
    # OpenCV computes nearest centers without allocating a pixel x center x RGB array.
    _, nearest = cv2.batchDistance(points, centers, cv2.CV_32F, normType=cv2.NORM_L2, K=1)
    labels[foreground] = nearest[:, 0] + 1
    return labels


def connected_regions(labels, names, contrast):
    _, instances, rows = extract_regions(
        labels, MIN_AREA, MIN_WIDTH, MAX_HOLE, layer_names=names)
    for row, box in zip(rows, find_objects(instances)):
        region = instances[box] == row["region_id"]
        median = np.median(contrast[box][region], axis=0)
        row.update({f"median_contrast_{channel}": float(value)
                    for channel, value in zip("rgb", median)})
    return instances, rows


def select_regions(instances, rows, selected):
    lookup = np.zeros(len(rows) + 1, np.int32)
    for index, row in enumerate(selected, 1):
        lookup[row["region_id"]] = index
    return lookup[instances]


def classify_regions(instances, rows, model):
    """Make one 1L decision for each connected, mask-free proposal."""
    points = np.array([[row[f"median_contrast_{c}"] for c in "rgb"] for row in rows])
    accepted = []
    if rows:
        for row, distance in zip(rows, model_distance(points, model)):
            if distance <= 1:
                accepted.append({**row, "proposal_id": row["region_id"],
                                 "mono_model_distance": float(distance)})
    selected = select_regions(instances, rows, accepted)
    for index, row in enumerate(accepted, 1):
        row.update(region_id=index, layer=1, name="Monolayer")
    return selected, accepted


def connected_ids(mask):
    """Number 8-connected components, including one-pixel pieces."""
    return cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)[1]


def truth_ids(mask):
    # Antialiasing and tiny disconnected annotation fragments are below our size range.
    instances = connected_ids(mask)
    areas = np.bincount(instances.ravel())
    keep = areas >= MIN_AREA
    keep[0] = False
    return np.where(keep, np.cumsum(keep), 0).astype(np.int32)[instances]


def score_shapes(predicted, truth):
    pred_area = np.bincount(predicted.ravel())
    true_area = np.bincount(truth.ravel())
    both = (predicted > 0) & (truth > 0)
    pairs = np.bincount(
        truth[both].astype(np.int64) * len(pred_area) + predicted[both],
        minlength=len(true_area) * len(pred_area),
    ).reshape(len(true_area), len(pred_area))[1:, 1:]
    unions = true_area[1:, None] + pred_area[None, 1:] - pairs
    iou = pairs / unions
    metrics = {"predicted_shapes": len(pred_area) - 1, "annotated_shapes": len(true_area) - 1,
               "predicted_pixels": int(pred_area[1:].sum()),
               "annotated_pixels": int(true_area[1:].sum()), "overlap_pixels": int(both.sum())}
    for threshold in (.25, .50):
        # Prefer the highest number of valid one-to-one matches, then the highest IoU.
        valid = iou >= threshold
        a, b = linear_sum_assignment(-valid.astype(float) - iou * valid / (1 + min(iou.shape)))
        metrics[f"matched_iou{int(threshold * 100)}"] = int(valid[a, b].sum())
    best = iou.max(axis=1, initial=0)
    rows = [{"annotation_id": i + 1, "area_px": int(area), "best_iou": float(best[i]),
             "best_region_id": int(iou[i].argmax() + 1) if best[i] else ""}
            for i, area in enumerate(true_area[1:])]
    return metrics, rows


def write_csv(path, rows, fields=()):
    columns = list(dict.fromkeys([*fields, *(key for row in rows for key in row)]))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def preview(image, instances, annotation=None, layers=None, width=420):
    height = round(width * image.shape[0] / image.shape[1])
    base = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    palette = [(53, 235, 249), (50, 240, 100), (65, 185, 255),
               (255, 180, 65), (255, 105, 235), (255, 95, 95),
               (222, 239, 60), (185, 130, 255), (230, 158, 115)]
    for code in sorted(set(layers.values()) if layers else {0}):
        ids = [r for r, layer in layers.items() if layer == code] if layers else None
        mask = instances > 0 if ids is None else np.isin(instances, ids)
        if not np.any(mask):
            continue
        # Downsample as fractional coverage so that thin visible outlines survive.
        small = cv2.resize(np.float32(mask), (width, height), interpolation=cv2.INTER_AREA)
        inside = small >= .35
        color = np.array(palette[code])
        base[inside] = np.uint8(.6 * base[inside] + .4 * color)
        contours, _ = cv2.findContours(np.uint8(inside), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(base, contours, -1, palette[code], 1)
    if annotation is not None:
        small = cv2.resize(np.float32(annotation), (width, height), interpolation=cv2.INTER_AREA)
        contours, _ = cv2.findContours(np.uint8(small >= .2), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(base, contours, -1, (255, 255, 255), 1)
    return Image.fromarray(base)


def mask_closeup(path, field, image, annotation, truth, predicted):
    """Compare both binary masks on the same crop at a readable scale."""
    panel_width, panel_height = 512, 352
    component = CLOSEUP_ANNOTATION[field]
    focus = truth > 0 if component is None else truth == component
    touching = np.unique(predicted[focus])
    framed = focus | np.isin(predicted, touching[touching > 0])
    x, y, width, height = cv2.boundingRect(framed.astype(np.uint8))
    padding = max(18, round(.18 * max(width, height)))
    crop_width = min(image.shape[1], max(width + 2 * padding, int(np.ceil(
        (height + 2 * padding) * panel_width / panel_height))))
    crop_height = min(image.shape[0], round(crop_width * panel_height / panel_width))
    left = int(np.clip(x + (width - crop_width) // 2, 0, image.shape[1] - crop_width))
    top = int(np.clip(y + (height - crop_height) // 2, 0, image.shape[0] - crop_height))
    crop = np.s_[top:top + crop_height, left:left + crop_width]

    # Interpolate the microscope RGB and preserve crisp binary mask boundaries.
    size = (panel_width, panel_height)
    microscope = np.asarray(Image.fromarray(image[crop]).resize(size, Image.Resampling.BICUBIC))
    hand = cv2.resize(annotation[crop].astype(np.uint8), size,
                      interpolation=cv2.INTER_NEAREST_EXACT) > 0
    found = cv2.resize((predicted[crop] > 0).astype(np.uint8), size,
                       interpolation=cv2.INTER_NEAREST_EXACT) > 0
    colors = [("Both masks", (85, 231, 183), hand & found),
              ("Annotation only", (255, 192, 89), hand & ~found),
              ("Prediction only", (199, 150, 255), found & ~hand)]
    overlay = np.uint8(.68 * microscope)
    for _, color, pixels in colors:
        overlay[pixels] = np.uint8(.8 * np.array(color) + .2 * microscope[pixels])
    mask_palette = np.array([(24, 28, 33), (244, 248, 252)], np.uint8)

    margin, gap = 24, 18
    first_y, row_step = 100, panel_height + 45
    sheet = Image.new("RGB", (2 * margin + 2 * panel_width + gap, first_y + 2 * row_step - 15),
                      (15, 19, 24))
    draw = ImageDraw.Draw(sheet)
    title = ImageFont.load_default(size=27)
    label = ImageFont.load_default(size=19)
    small = ImageFont.load_default(size=16)
    draw.text((margin, 17), f"Image {field}  |  Monolayer masks", font=title, fill=(244, 248, 252))
    for index, (name, view) in enumerate([
        ("Hand-drawn mask", mask_palette[hand.astype(np.uint8)]),
        ("Predicted mask", mask_palette[found.astype(np.uint8)]),
        ("Microscope image", microscope),
        ("Overlap on microscope image", overlay),
    ]):
        px = margin + index % 2 * (panel_width + gap)
        py = first_y + index // 2 * row_step
        draw.text((px, py - 26), name, font=label, fill=(244, 248, 252))
        sheet.paste(Image.fromarray(view), (px, py))
        if index == 1 and not found.any():
            draw.text((px + panel_width / 2, py + panel_height / 2), "No predicted monolayer",
                      anchor="mm", font=label, fill=(186, 194, 205))
    px = margin + panel_width + gap
    for name, color, _ in colors:
        draw.rounded_rectangle((px, 55, px + 13, 68), radius=2, fill=color)
        draw.text((px + 20, 52), name, font=small, fill=(221, 227, 234))
        px += 40 + round(draw.textlength(name, font=small))
    sheet.save(path)


def evaluate(out):
    reference = load_image(IMAGE_PATH)
    reference_background, _ = estimate_background(reference)
    models = train_models(reference, reference_background, {
        name: load_image(style["path"], mask=True) for name, style in LAYER_STYLES.items()
    })
    calibrated, calibration_centers = sio2_calibration()
    settings = {"analysis_linear_scale": .5, "min_area_px": MIN_AREA,
                "min_width_px": MIN_WIDTH, "max_hole_area_px": MAX_HOLE,
                "contrast_band_lower_edges": CONTRAST_BANDS[:-1], "kmeans_clusters": CLUSTERS,
                "field_groups": FIELD_GROUPS, "repeat_of": REPEAT_OF,
                "sio2_training_median_rgb": calibration_centers,
                "sio2_model_median_rgb": calibrated[0].tolist(),
                "wse2_model_median_rgb": {name: model[0].tolist()
                                          for name, model in zip(LAYER_STYLES, models)}}
    field_rows, shape_rows, region_rows = [], [], []
    closeups = out / "closeups"
    closeups.mkdir(exist_ok=True)
    for folder in ("mono", "no mono"):
        for path in sorted((TEST / folder).glob("*.jpg"), key=lambda p: int(p.stem)):
            field = f"{folder}/{path.stem}"
            print(field, flush=True)
            image = reduced_image(path)
            background, _ = estimate_background(image)
            contrast = field_contrast(image, background)
            frozen = classify(image, background, models)
            mono = np.uint8(model_distance(contrast, calibrated) <= 1)
            masks_and_names = {
                "mask_free": (unsupervised_pixels(contrast), CONTRAST_NAMES),
                "sio2_connected": (mono, ("Monolayer",)),
                "wse2_frozen": (frozen, LAYER_STYLES),
            }
            predictions = {method: connected_regions(labels, names, contrast)
                           for method, (labels, names) in masks_and_names.items()}
            predictions["sio2_region_color"] = classify_regions(
                *predictions["mask_free"], calibrated)

            # Test masks only enter after all predictions for this field exist.
            mask = (reduced_mask(TRAIN / "Mask" / "mono" / f"{path.stem}.png", image.shape[:2])
                    if folder == "mono" else np.zeros(image.shape[:2], bool))
            truth = truth_ids(mask)
            if folder == "mono" and path.stem in CLOSEUP_ANNOTATION:
                mask_closeup(closeups / f"monolayer_{int(path.stem):03d}.png",
                             path.stem, image, mask, truth, predictions["sio2_region_color"][0])
            field_info = {"field": field, "field_group": FIELD_GROUPS.get(field, field),
                          "repeat_of": REPEAT_OF.get(field, "")}
            scored = {"sio2_unfiltered": connected_ids(mono)}
            for method, (instances, regions) in predictions.items():
                region_rows.extend({**field_info, "method": method, **row} for row in regions)
                if method == "wse2_frozen":
                    scored["wse2_all_layers"] = instances
                    scored[method] = select_regions(instances, regions, [
                        row for row in regions if row["layer"] == 1])
                else:
                    scored[method] = instances
            for method, instances in scored.items():
                metrics, shapes = score_shapes(instances, truth)
                field_rows.append({**field_info, "method": method, **metrics})
                shape_rows.extend({**field_info, "method": method, **row} for row in shapes)
            if folder == "mono":
                total = int(np.count_nonzero(truth))
                settings.setdefault("wse2_raw_labels_inside_test_annotations", {})[field] = (
                    np.bincount(frozen[truth > 0], minlength=6).tolist())
                settings.setdefault("test_annotation_median_rgb", {})[field] = (
                    np.median(contrast[truth > 0], axis=0).tolist() if total else [])
    (out / "settings.json").write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    write_csv(out / "fields.csv", field_rows)
    write_csv(out / "annotation_shapes.csv", shape_rows)
    write_csv(out / "regions.csv", region_rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, help="Generate contrast shapes from this image alone")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    if args.image and args.out is None:
        parser.error("--image requires --out for its region table and preview")
    out = args.out or OUT
    out.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(4)
    if args.image:
        image = reduced_image(args.image)
        background, _ = estimate_background(image)
        contrast = field_contrast(image, background)
        instances, rows = connected_regions(unsupervised_pixels(contrast), CONTRAST_NAMES, contrast)
        write_csv(out / "regions.csv", rows, fields=("region_id", "layer", "name", "area_px"))
        layers = {row["region_id"]: row["layer"] for row in rows}
        preview(image, instances, layers=layers, width=image.shape[1]).save(out / "proposals.png")
        print(f"{len(rows)} connected shapes")
    else:
        evaluate(out)


if __name__ == "__main__":
    main()
