"""Compare mask-free color prediction with seed-connected expansion.

Run ``python -m flakefinder.seeded_layer_map`` for diagnostics on reference.tif, or pass
``--target another_rgb_image.tif`` to predict a new image without its masks.
The color models are always learned from reference.tif and its five masks. Zero
means unknown. Predictions are exploratory, not validated measurements.
"""

import argparse
from pathlib import Path

import cv2
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
from matplotlib.patches import Patch

# Support direct execution from editors as well as python -m.
if __package__ in (None, ""):
    import sys
    from pathlib import Path as _Path
    sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
    __package__ = "flakefinder.detection"

from .dataset import IMAGE_PATH, LAYER_STYLES, RESULTS_DIR, load_image


OUTPUT_DIR = RESULTS_DIR / "baseline"
CORE_EROSION = 5
MAX_TRAINING_PIXELS = 100_000
DISTANCE_PERCENTILE = 99
MIN_SECOND_CHOICE_GAP = 0.15
BLOCK_ROWS = 256


def color_features(rgb):
    """Face-on chromaticity coordinates plus the lost brightness dimension."""
    rgb = rgb.astype(np.float32)
    total = rgb.sum(axis=-1)
    safe_total = np.maximum(total, 1)
    return np.stack((
        (rgb[..., 1] + 0.5 * rgb[..., 2]) / safe_total,
        (np.sqrt(3) / 2) * rgb[..., 2] / safe_total,
        total / 255,
    ), axis=-1)


def fit_models(image, masks):
    rng = np.random.default_rng(4)
    models = []
    kernel = np.ones((CORE_EROSION, CORE_EROSION), np.uint8)
    for name, mask in masks.items():
        core = cv2.erode(mask.astype(np.uint8), kernel) > 0
        if np.count_nonzero(core) < 100:
            raise ValueError(f"{name} has too few interior seed pixels")
        points = color_features(image[core])
        if len(points) > MAX_TRAINING_PIXELS:
            points = points[rng.choice(len(points), MAX_TRAINING_PIXELS,
                                       replace=False)]
        center = np.median(points, axis=0)
        delta = points - center
        covariance = np.cov(delta, rowvar=False) + np.eye(3) * 1e-5
        inverse = np.linalg.inv(covariance)
        squared_distance = np.einsum("ni,ij,nj->n", delta, inverse, delta)
        cutoff = np.percentile(squared_distance, DISTANCE_PERCENTILE)
        models.append((center, inverse, cutoff))
    return models


def classify_image(image, models):
    """Choose a layer only for pixels that fit one seed cloud unambiguously."""
    height, width = image.shape[:2]
    proposed = np.zeros((height, width), np.uint8)
    for top in range(0, height, BLOCK_ROWS):
        bottom = min(top + BLOCK_ROWS, height)
        points = color_features(image[top:bottom]).reshape(-1, 3)
        scores = []
        for center, inverse, cutoff in models:
            delta = points - center
            squared_distance = np.einsum("ni,ij,nj->n", delta, inverse, delta)
            scores.append(squared_distance / cutoff)
        scores = np.stack(scores, axis=1)
        closest = np.argmin(scores, axis=1)
        two_best = np.partition(scores, 1, axis=1)[:, :2]
        accepted = ((two_best[:, 0] <= 1) &
                    (two_best[:, 1] - two_best[:, 0] >= MIN_SECOND_CHOICE_GAP))
        proposed[top:bottom] = np.where(accepted, closest + 1, 0).reshape(
            bottom - top, width).astype(np.uint8)
    return proposed


def keep_seed_connected(proposed, seeds, count):
    """Remove color matches elsewhere, notably isolated tape residue."""
    result = np.zeros_like(seeds)
    for code in range(1, count + 1):
        candidate = (proposed == code) | (seeds == code)
        _, components = cv2.connectedComponents(candidate.astype(np.uint8), 8)
        anchored = np.unique(components[seeds == code])
        anchored = anchored[anchored != 0]
        result[np.isin(components, anchored) & candidate] = code
    # Hand labels remain authoritative even when the color model disagrees.
    result[seeds > 0] = seeds[seeds > 0]
    return result


def label_rgb(labels):
    """Make class IDs visible; numerical IDs 0-5 look black in grayscale."""
    rgb = np.zeros((*labels.shape, 3), dtype=np.uint8)
    for code, style in enumerate(LAYER_STYLES.values(), 1):
        rgb[labels == code] = style["rgb"]
    return rgb


def overlay(base, labels, opacity=0.55):
    panel = base.astype(np.float32).copy()
    for code, style in enumerate(LAYER_STYLES.values(), 1):
        selected = labels == code
        panel[selected] = ((1 - opacity) * panel[selected] +
                           opacity * np.asarray(style["rgb"]))
    return panel.astype(np.uint8)


def preview(image, seeds, proposed, result, output):
    stride = max(1, int(np.ceil(max(image.shape[:2]) / 1800)))
    base = image[::stride, ::stride]
    seed_small = seeds[::stride, ::stride]
    proposed_small = proposed[::stride, ::stride]
    result_small = result[::stride, ::stride]
    added_only = np.where(seed_small == 0, result_small, 0).astype(np.uint8)
    panels = (
        overlay(base, seed_small),
        overlay(base, proposed_small),
        overlay(base, added_only, opacity=0.85),
        overlay(base, result_small),
    )
    titles = (
        "Manual masks (training labels)",
        "Color only: mask location ignored",
        "New pixels only: connected to a seed",
        "Manual masks + connected new pixels",
    )
    fig, grid = plt.subplots(2, 2, figsize=(18, 12), layout="constrained")
    for ax, panel, title in zip(grid.ravel(), panels, titles):
        ax.imshow(panel)
        ax.set_title(title)
        ax.axis("off")
    handles = [Patch(facecolor=np.asarray(style["rgb"]) / 255,
                     label=f"{code}L {name}")
               for code, (name, style) in enumerate(LAYER_STYLES.items(), 1)]
    fig.legend(handles=handles, loc="lower center", ncol=len(handles))
    fig.suptitle("Uncolored pixels remain unknown; all predictions use the same color model")
    fig.savefig(output, dpi=140)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path,
                        help="RGB image to predict without using masks in that image")
    args = parser.parse_args()
    image = load_image(IMAGE_PATH)
    raw_masks = {name: load_image(style["path"], mask=True)
                 for name, style in LAYER_STYLES.items()}
    overlap = np.sum(np.stack(list(raw_masks.values())), axis=0) > 1
    masks = {name: mask & ~overlap for name, mask in raw_masks.items()}
    seeds = np.zeros(image.shape[:2], dtype=np.uint8)
    for code, mask in enumerate(masks.values(), 1):
        if mask.shape != seeds.shape:
            raise ValueError("Image and masks must have identical dimensions")
        seeds[mask] = code
    models = fit_models(image, masks)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    data_out = OUTPUT_DIR / "data"
    data_out.mkdir(exist_ok=True)
    if args.target is not None:
        target = load_image(args.target)
        proposed = classify_image(target, models)
        stem = args.target.stem
        Image.fromarray(proposed).save(data_out / f"{stem}_color_only_labels.tif")
        Image.fromarray(label_rgb(proposed)).save(
            OUTPUT_DIR / f"{stem}_color_only_labels_rgb.png")
        Image.fromarray(overlay(target, proposed)).save(
            OUTPUT_DIR / f"{stem}_color_only_overlay.png")
        print(f"Predicted {args.target} from reference.tif masks; "
              "target masks were not used. Label 0 = unknown.")
        return

    proposed = classify_image(image, models)
    result = keep_seed_connected(proposed, seeds, len(masks))
    Image.fromarray(result).save(data_out / "seeded_layer_labels.tif")
    Image.fromarray(proposed).save(data_out / "color_only_labels.tif")
    Image.fromarray(label_rgb(proposed)).save(OUTPUT_DIR / "color_only_labels_rgb.png")
    preview(image, seeds, proposed, result,
            OUTPUT_DIR / "baseline_comparison.png")
    print("TIFF values are numeric class IDs 0-5; use RGB PNGs for viewing.")
    print("Label 0 = unknown; mask overlaps are unknown.")
    for code, name in enumerate(masks, 1):
        original = int(np.count_nonzero(seeds == code))
        added = int(np.count_nonzero((result == code) & (seeds == 0)))
        correct = int(np.count_nonzero((proposed == code) & (seeds == code)))
        wrong = int(np.count_nonzero((proposed != 0) & (proposed != code) &
                                     (seeds == code)))
        print(f"{code}L {name}: {original:,} seed pixels; color-only on seeds "
              f"{correct:,} correct, {wrong:,} other layer, "
              f"{original - correct - wrong:,} unknown; "
              f"{added:,} connected additions")
    print(f"Visual comparison: {OUTPUT_DIR / 'baseline_comparison.png'}")


if __name__ == "__main__":
    main()
