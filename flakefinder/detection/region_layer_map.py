"""Background-relative layer classification and useful connected regions.

Training labels come from reference.tif. Background estimation and region detection
use no mask locations. Run this script for reference, or --target another_RGB.tif.
Pixel classifications, useful regions, and individual region IDs are separate
outputs. The default spatial limits are exploratory settings for this sample.
"""

import argparse
import csv
import json
from pathlib import Path

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
from scipy.ndimage import find_objects, gaussian_filter
from skimage.segmentation import watershed, find_boundaries

# Support direct execution from editors as well as python -m.
if __package__ in (None, ""):
    import sys
    from pathlib import Path as _Path
    sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
    __package__ = "flakefinder.detection"

from .dataset import IMAGE_PATH, LAYER_STYLES, RESULTS_DIR, SAMPLE, load_image
from .seeded_layer_map import label_rgb, overlay


OUTPUT_DIR = RESULTS_DIR / "regions"
SOURCE_UM_PER_PIXEL = SAMPLE["reference_um_per_pixel"]
BLOCK_ROWS = 192


def polynomial_terms(x, y):
    x, y = np.broadcast_arrays(x, y)
    return np.stack((np.ones_like(x), x, y, x*x, x*y, y*y), axis=-1)


def estimate_background(image, tile_size=96):
    """Robust quadratic RGB surface through dominant, quiet substrate tiles.

Assumes the bare substrate occupies most of the field and illumination varies
smoothly. Medians resist sparse debris; iterative clipping rejects flake tiles.
The fit can extrapolate beneath flakes, but cannot measure hidden substrate.
"""
    height, width = image.shape[:2]
    tile_size = min(tile_size, max(16, min(height, width)//8))
    centers, medians, textures = [], [], []
    for top in range(0, height, tile_size):
        for left in range(0, width, tile_size):
            patch = image[top:top+tile_size, left:left+tile_size]
            samples = patch[::3, ::3].reshape(-1, 3).astype(np.float32)
            median = np.median(samples, axis=0)
            texture = np.median(np.linalg.norm(samples - median, axis=1))
            centers.append((2*(left + patch.shape[1]/2)/width - 1,
                            2*(top + patch.shape[0]/2)/height - 1))
            medians.append(median)
            textures.append(texture)
    centers = np.asarray(centers)
    medians = np.asarray(medians)
    design = polynomial_terms(centers[:, 0], centers[:, 1])
    quiet = np.asarray(textures) <= np.percentile(textures, 80)
    weights = quiet.astype(float)
    for _ in range(12):
        root = np.sqrt(weights)
        coefficients = np.linalg.lstsq(design*root[:, None],
                                        medians*root[:, None], rcond=None)[0]
        residual = medians - design @ coefficients
        sigma = np.maximum(1.4826*np.median(np.abs(residual[quiet]), axis=0), 0.8)
        distance = np.linalg.norm(residual / sigma, axis=1)
        weights = quiet * np.maximum(0, 1 - (distance / 4.5)**2)**2
        if np.count_nonzero(weights) < 30:
            raise ValueError("Too few substrate patches to fit a background")
    background = np.empty(image.shape, np.float32)
    xs = np.linspace(-1, 1, width, dtype=np.float32)[None, :]
    for top in range(0, height, BLOCK_ROWS):
        ys = np.linspace(-1, 1, height, dtype=np.float32)[top:top+BLOCK_ROWS, None]
        background[top:top+BLOCK_ROWS] = polynomial_terms(xs, ys) @ coefficients
    np.clip(background, 1, 255, out=background)
    return background, {"tile_size_px": tile_size,
                        "tiles_used": int(np.count_nonzero(weights > .1)),
                        "tiles_total": len(weights),
                        "tile_residual_sigma_rgb": sigma.tolist()}


def contrast_features(image, background):
    """Recorded RGB contrast C=(I-B)/B; not calibrated spectral reflectance."""
    return (image.astype(np.float32) - background) / background


def substrate_pixels(image, background):
    """Conservative bare-substrate samples, not every nonflake pixel."""
    filtered = cv2.bilateralFilter(image, 5, 8, 2)
    contrast = contrast_features(filtered, background)
    close = np.max(np.abs(contrast), axis=2) < 0.045
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    local = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 2)
    texture = cv2.boxFilter(np.abs(gray - local), -1, (7, 7))
    quiet = texture < 1.8
    confident = close & quiet
    return cv2.erode(confident.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0


def gaussian_model(points):
    rng = np.random.default_rng(4)
    if len(points) > 100_000:
        points = points[rng.choice(len(points), 100_000, replace=False)]
    center = np.median(points, axis=0)
    delta = points - center
    covariance = np.cov(delta, rowvar=False) + np.eye(3)*1e-5
    inverse = np.linalg.inv(covariance)
    distance = np.einsum("ni,ij,nj->n", delta, inverse, delta)
    return center, inverse, float(np.percentile(distance, 99))


def train_models(image, background, masks, *, boundary_margin_px=2.):
    filtered = cv2.bilateralFilter(image, 5, 8, 2)
    contrast = contrast_features(filtered, background)
    models = []
    for name, mask in masks.items():
        distance = cv2.distanceTransform(np.pad(mask.astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
        core = (distance > boundary_margin_px) & np.all((image > 0) & (image < 255), axis=2)
        if np.count_nonzero(core) < 100:
            raise ValueError(f"Too few training pixels for {name}")
        models.append(gaussian_model(contrast[core]))
    return models


def model_scores(points, models):
    scores = []
    for center, inverse, cutoff in models:
        delta = points - center
        scores.append(np.einsum("ni,ij,nj->n", delta, inverse, delta) / cutoff)
    return np.stack(scores, axis=1)


def classify(image, background, models):
    """Denoise without crossing strong edges, then classify local contrast."""
    filtered = cv2.bilateralFilter(image, 5, 8, 2)
    height, width = image.shape[:2]
    labels = np.zeros((height, width), np.uint8)
    for top in range(0, height, BLOCK_ROWS):
        points = contrast_features(filtered[top:top+BLOCK_ROWS],
                                   background[top:top+BLOCK_ROWS]).reshape(-1, 3)
        scores = model_scores(points, models)
        best = np.argmin(scores, axis=1)
        two = np.partition(scores, 1, axis=1)[:, :2]
        accepted = (two[:, 0] <= 1) & ((two[:, 1] - two[:, 0]) >= .10)
        labels[top:top+BLOCK_ROWS] = np.where(accepted, best+1, 0).reshape(
            min(BLOCK_ROWS, height-top), width)
    return labels


def boundary_evidence(image, background, substrate, sigma=1.2):
    """Spatial RGB-contrast derivatives; strong transitions are not layer labels.

    Thresholds use quiet substrate samples, never annotation locations. The
    absolute floor avoids turning negligible gradients into edges in quiet data.
    This flags transitions and clipping, not every optically mixed pixel.
    """
    if not np.isfinite(sigma) or sigma <= 0:
        raise ValueError("Edge sigma must be finite and positive")
    squared = np.zeros(image.shape[:2], np.float32)
    for channel in range(3):
        contrast = (image[..., channel].astype(np.float32) - background[..., channel]) / background[..., channel]
        for order in ((1, 0), (0, 1)):
            derivative = gaussian_filter(contrast, sigma=sigma, order=order)
            squared += derivative * derivative
    strength = np.sqrt(squared)
    samples = strength[substrate][::4]
    if len(samples) < 100:
        # A different field may not contain enough confident bare substrate.
        # Use a documented fixed threshold rather than annotation-derived noise.
        median, spread = 0., 0.
    else:
        median = float(np.median(samples))
        spread = float(1.4826*np.median(np.abs(samples - median)))
    threshold = max(.01, median + 6*spread)
    strong = strength > threshold
    transition = cv2.dilate(strong.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    clipped = np.any(image == 255, axis=2)
    uncertain = transition | clipped
    return strength, uncertain, {
        "sigma_px": sigma, "gradient_threshold": threshold,
        "substrate_gradient_median": median, "substrate_gradient_robust_sigma": spread,
        "substrate_gradient_samples": len(samples), "noise_multiplier": 6,
        "gradient_floor": .01, "transition_padding_px": 1,
        "transition_pixels": int(transition.sum()), "clipped_pixels": int(clipped.sum()),
        "uncertain_pixels": int(uncertain.sum())}


def fill_small_holes(binary, max_area, competing):
    """Fill enclosed dropouts only; never fill another predicted layer."""
    _, components, stats, _ = cv2.connectedComponentsWithStats(
        (~binary).astype(np.uint8), connectivity=8)
    border = np.unique(np.concatenate((components[0], components[-1],
                                       components[:, 0], components[:, -1])))
    keep = stats[:, cv2.CC_STAT_AREA] <= max_area
    keep[0] = False
    keep[border] = False
    keep[np.unique(components[competing])] = False
    return binary | keep[components]


def extract_regions(labels, min_area, min_width, max_hole_area, forbidden=None,
                    *, layer_names=LAYER_STYLES):
    """Find broad cores, split narrow necks, and recover their outer contours.

Eroded cores supply markers; these are automatic markers, not training masks.
Watershed preserves separate region IDs when cores share a thin connection.
Opening removes narrow tendrils and bridges from the usable region support.
    Optional forbidden pixels cannot supply markers or be restored by filling.
    Layer names correspond to sequential positive labels in the input map.
"""
    if forbidden is None:
        forbidden = np.zeros(labels.shape, bool)
    else:
        forbidden = np.asarray(forbidden, dtype=bool)
    if forbidden.shape != labels.shape:
        raise ValueError("Boundary uncertainty must match the label map")
    layer_map = np.zeros_like(labels)
    instances = np.zeros(labels.shape, np.int32)
    rows = []
    radius = max(1, int(np.ceil(min_width/2)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
    for code, name in enumerate(layer_names, 1):
        binary = (labels == code) & ~forbidden
        binary = fill_small_holes(binary, max_hole_area,
                                  ((labels != 0) & (labels != code)) | forbidden)
        core = cv2.erode(binary.astype(np.uint8), kernel)
        _, markers, stats, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
        keep = stats[:, cv2.CC_STAT_AREA] >= max(25, int(min_area*.10))
        keep[0] = False
        markers[~keep[markers]] = 0
        if not np.any(markers):
            continue
        support = cv2.dilate((markers > 0).astype(np.uint8), kernel) > 0
        support &= binary
        distance = cv2.distanceTransform(support.astype(np.uint8), cv2.DIST_L2, 5)
        split = watershed(-distance, markers, mask=support, watershed_line=True)
        bounds = find_objects(split)
        for marker in np.flatnonzero(keep):
            box = bounds[marker-1]
            if box is None:
                continue
            region = split[box] == marker
            area = int(np.count_nonzero(region))
            if area < min_area:
                continue
            ys, xs = np.where(region)
            ys = ys + box[0].start
            xs = xs + box[1].start
            # Cropped boundary objects cannot be established as enclosed regions.
            if (xs.min() == 0 or ys.min() == 0 or
                    xs.max() == labels.shape[1]-1 or ys.max() == labels.shape[0]-1):
                continue
            region_id = len(rows)+1
            instances[box][region] = region_id
            layer_map[box][region] = code
            rows.append({"region_id": region_id, "layer": code, "name": name,
                         "area_px": area, "width_px": int(xs.max()-xs.min()+1),
                         "height_px": int(ys.max()-ys.min()+1),
                         "center_x_px": float(xs.mean()),
                         "center_y_px": float(ys.mean()),
                         "max_interior_diameter_px": float(2*distance[box][region].max())})
    return layer_map, instances, rows


QUALITY_FIELDS = ["interior_pixels", "edge_fraction", "clipped_fraction",
                  "perimeter_um", "solidity", "interior_uniformity",
                  *[f"interior_{stat}_contrast_{channel}"
                    for stat in ("mean", "median", "robust_sigma") for channel in "rgb"]]


def measure_regions(image, background, instances, rows, uncertain, calibration,
                    interior_margin=3, models=None, matched_profile=False):
    """Describe shapes and robust interior colors without changing their labels.

    Uniformity is the norm of per-channel robust sigmas, not a probability of
    being WSe2. Boundaries, clipped pixels, and missing interiors are explicit.
    """
    bounds = find_objects(instances)
    clean = ~uncertain
    if np.any(uncertain):
        edge_distance = cv2.distanceTransform(clean.astype(np.uint8), cv2.DIST_L2, 5)
        clean = edge_distance > interior_margin
    filtered = cv2.bilateralFilter(image, 5, 8, 2) if models is not None else None
    for row in rows:
        box = bounds[row["region_id"]-1]
        binary = instances[box] == row["region_id"]
        padded = np.pad(binary.astype(np.uint8), 1)
        distance = cv2.distanceTransform(padded, cv2.DIST_L2, 5)[1:-1, 1:-1]
        clipped = np.any((image[box] == 255) | (image[box] == 0), axis=2)
        core = binary & (distance > interior_margin) & clean[box] & ~clipped
        contours, _ = cv2.findContours(padded, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        perimeter = sum(cv2.arcLength(contour, True) for contour in contours)
        exterior, _ = cv2.findContours(padded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        hull = cv2.convexHull(np.concatenate(exterior))
        hull_area = cv2.contourArea(hull)
        polygon_area = abs(sum(cv2.contourArea(contour, oriented=True) for contour in contours))
        row.update({"area_um2": row["area_px"]*calibration**2,
                    "interior_pixels": int(core.sum()),
                    "edge_fraction": float(np.mean(uncertain[box][binary])),
                    "clipped_fraction": float(np.mean(clipped[binary])),
                    "perimeter_um": float(perimeter*calibration),
                    "solidity": float(polygon_area/hull_area) if hull_area else None})
        for field in QUALITY_FIELDS[5:]:
            row[field] = None
        if models is not None:
            row["interior_classification"] = "insufficient_interior"
            row["interior_supported_layer"] = None
        if not np.any(core):
            continue
        if models is not None and core.sum() >= 25:
            filtered_points = contrast_features(filtered[box], background[box])[core]
            estimates = model_scores(np.median(filtered_points, axis=0, keepdims=True), models)[0]
            best, runner_up = np.argsort(estimates)[:2]
            if estimates[best] <= 1 and estimates[runner_up] - estimates[best] >= .10:
                row["interior_supported_layer"] = int(best+1)
                if best+1 == row["layer"]:
                    row["interior_classification"] = "profile_supported" if matched_profile else "candidate_only"
                else:
                    row["interior_classification"] = "interior_disagrees"
            else:
                row["interior_classification"] = "ambiguous_interior"
        points = contrast_features(image[box], background[box])[core]
        center = np.median(points, axis=0)
        spread = 1.4826*np.median(np.abs(points-center), axis=0)
        row["interior_uniformity"] = float(np.linalg.norm(spread))
        for stat, values in (("mean", points.mean(axis=0, dtype=np.float64)), ("median", center),
                             ("robust_sigma", spread)):
            for channel, value in zip("rgb", values):
                row[f"interior_{stat}_contrast_{channel}"] = float(value)


def save_edge_diagnostic(image, strength, uncertain, raw_regions, edge_regions, out):
    stride = max(1, int(np.ceil(max(image.shape[:2])/1500)))
    view = (slice(None, None, stride), slice(None, None, stride))
    small = image[view]
    marked = small.copy()
    marked[uncertain[view]] = (255, 220, 0)
    fig, axes = plt.subplots(2, 2, figsize=(17, 11), layout="constrained")
    axes[0, 0].imshow(overlay(small, raw_regions[view]))
    axes[0, 0].set_title("Existing useful-region map")
    artist = axes[0, 1].imshow(strength[view], cmap="magma", vmin=0,
                              vmax=max(.01, float(np.percentile(strength, 99.5))))
    axes[0, 1].set_title("Gaussian derivatives of RGB contrast")
    fig.colorbar(artist, ax=axes[0, 1], shrink=.6, label="Contrast change per pixel")
    axes[1, 0].imshow(marked)
    axes[1, 0].set_title("Yellow: strong transitions or clipping; uncertain layer identity")
    axes[1, 1].imshow(overlay(small, edge_regions[view]))
    axes[1, 1].set_title("Experimental regions supported away from transitions")
    for ax in axes.ravel():
        ax.axis("off")
    fig.savefig(out / "edge_comparison.png", dpi=140)
    plt.close(fig)


def save_diagnostics(image, background, substrate, pixel_labels, regions,
                     instances, out):
    stride = max(1, int(np.ceil(max(image.shape[:2])/1500)))
    view = (slice(None, None, stride), slice(None, None, stride))
    small = image[view]
    outlined = overlay(small, regions[view])
    boundaries = find_boundaries(instances[view], mode="inner")
    outlined[boundaries] = 255
    fig, grid = plt.subplots(2, 2, figsize=(17, 11), layout="constrained")
    for ax, panel, title in zip(grid.ravel(), (
            small, overlay(small, pixel_labels[view]),
            substrate[view], outlined), (
            "Original image", "Pixels: denoised RGB contrast to local substrate",
            "Confident substrate samples (white)", "Useful regions; white outlines separate region IDs")):
        ax.imshow(panel, cmap="gray" if panel.ndim == 2 else None)
        ax.set_title(title)
        ax.axis("off")
    for region_id in np.unique(instances[view]):
        if region_id == 0:
            continue
        yy, xx = np.where(instances[view] == region_id)
        grid[1, 1].text(float(np.median(xx)), float(np.median(yy)), str(region_id),
                        fontsize=6, color="white", ha="center", va="center",
                        bbox={"facecolor": "black", "alpha": .5, "pad": 1})
    fig.savefig(out / "region_comparison.png", dpi=140)
    plt.close(fig)
    residual = image[view].astype(np.float32)-background[view]
    fig, axes = plt.subplots(1, 3, figsize=(18, 6), layout="constrained")
    axes[0].imshow(np.uint8(np.clip(background[view], 0, 255)))
    axes[0].set_title("Estimated bare-substrate RGB field")
    axes[1].imshow(substrate[view], cmap="gray")
    axes[1].set_title("Conservative substrate samples (white)")
    artist = axes[2].imshow(np.linalg.norm(residual, axis=2), vmin=0, vmax=40,
                           cmap="magma")
    axes[2].set_title("RGB distance from local substrate")
    fig.colorbar(artist, ax=axes[2], shrink=.6, label="Recorded RGB difference")
    for ax in axes:
        ax.axis("off")
    fig.savefig(out / "background_diagnostic.png", dpi=140)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--um-per-pixel", type=float)
    parser.add_argument("--min-area-um2", type=float, default=2.0)
    parser.add_argument("--min-width-um", type=float, default=.30)
    parser.add_argument("--max-hole-um2", type=float, default=.05)
    parser.add_argument("--edge-sigma-px", type=float, default=1.2,
                        help="Gaussian derivative scale for experimental boundary-aware regions")
    parser.add_argument("--details", action="store_true", help="Also export the estimated background TIFF")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--optical-profile", type=Path,
                        help="Labeled brightfield reference and measured boundary margin for the target optics")
    parser.add_argument("--target-optics", type=Path,
                        help="Capture metadata with objective and optics from the target")
    args = parser.parse_args()
    styles = {name: style["path"] for name, style in LAYER_STYLES.items()}
    source_path = IMAGE_PATH
    source_calibration = SOURCE_UM_PER_PIXEL
    margin_um = 5 * SOURCE_UM_PER_PIXEL
    matched_profile = False
    if args.optical_profile:
        config = json.loads(args.optical_profile.read_bytes())
        if not args.target or not args.target_optics:
            parser.error("A profile requires a target and its recorded optical metadata")
        target = json.loads(args.target_optics.read_bytes())
        try:
            from flakefinder.calibration.objective_review import profile, verify_profile

            reference = json.loads((args.optical_profile.parent / config["reference_observation"]).read_bytes())
            expected = reference["optics"]
            actual = target["optics"]
            if (reference["objective"] != target["objective"] or
                    expected["observation_mode"] != 1 or
                    any(expected[key] != actual[key] for key in
                        ("observation_mode", "aperture_mm", "cassette_position"))):
                parser.error("Target objective, brightfield mode, aperture and cassette must match the reference")
            if not np.isfinite(expected["aperture_mm"]) or expected["aperture_mm"] <= 0:
                raise ValueError("Invalid reference aperture")
            verify_profile(target["metadata"], profile(reference), optics=actual)
            source_calibration = float(config["reference_um_per_pixel"])
            margin_um = float(config["boundary_margin_um"])
            if not all(np.isfinite(v) and v > 0 for v in (source_calibration, margin_um)):
                raise ValueError("Invalid reference calibration or boundary margin")
            source_path = args.optical_profile.parent / config["reference"]
            styles = {name: args.optical_profile.parent / config["masks"][name] for name in styles}
        except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
            parser.error(f"Invalid optical profile: {exc}")
        matched_profile = True
    elif args.target_optics:
        parser.error("--target-optics requires --optical-profile")
    source = load_image(source_path)
    masks = {name: load_image(path, mask=True) for name, path in styles.items()}
    for name, mask in masks.items():
        if mask.shape != source.shape[:2]:
            raise ValueError(f"Mask dimensions do not match image: {name}")
    ambiguous = np.sum(np.stack(list(masks.values())), axis=0) > 1
    masks = {name: mask & ~ambiguous for name, mask in masks.items()}
    background, fit_info = estimate_background(source)
    models = train_models(source, background, masks, boundary_margin_px=margin_um/source_calibration)
    image = source
    out = args.output or OUTPUT_DIR
    calibration = args.um_per_pixel
    if args.target is not None:
        if calibration is None:
            parser.error("Provide --um-per-pixel for the target image")
        image = load_image(args.target)
        background, fit_info = estimate_background(image)
        if args.output is None:
            out /= args.target.stem
    elif calibration is None:
        calibration = source_calibration
    if (not all(np.isfinite(v) for v in (calibration, args.min_area_um2,
                args.min_width_um, args.max_hole_um2, args.edge_sigma_px))
            or calibration <= 0 or args.min_area_um2 <= 0 or args.min_width_um <= 0
            or args.max_hole_um2 < 0 or args.edge_sigma_px <= 0):
        parser.error("Calibration, area, and width must be positive; hole area must be nonnegative")
    min_area = max(1, int(round(args.min_area_um2/calibration**2)))
    min_width = max(1, int(round(args.min_width_um/calibration)))
    max_hole = max(0, int(round(args.max_hole_um2/calibration**2)))
    substrate = substrate_pixels(image, background)
    pixel_labels = classify(image, background, models)
    regions, instances, rows = extract_regions(pixel_labels, min_area, min_width,
                                               max_hole)
    strength, uncertain, edge_info = boundary_evidence(image, background, substrate,
                                                       args.edge_sigma_px)
    edge_regions, edge_instances, edge_rows = extract_regions(
        pixel_labels, min_area, min_width, max_hole, forbidden=uncertain)
    interior_margin = max(margin_um/calibration, 2*args.edge_sigma_px)
    for region_ids, measurements in ((instances, rows), (edge_instances, edge_rows)):
        measure_regions(image, background, region_ids, measurements, uncertain,
                        calibration, interior_margin=interior_margin, models=models,
                        matched_profile=matched_profile)
    out.mkdir(parents=True, exist_ok=True)
    data_out = out / "data"
    data_out.mkdir(exist_ok=True)
    for stem, labels in (("contrast_pixel_labels", pixel_labels),
                         ("region_layer_labels", regions)):
        Image.fromarray(labels).save(data_out / f"{stem}.tif")
        Image.fromarray(label_rgb(labels)).save(out / f"{stem}_rgb.png")
    Image.fromarray(instances).save(data_out / "region_instances.tif")
    Image.fromarray((substrate*255).astype(np.uint8)).save(data_out / "substrate_samples.png")
    Image.fromarray((uncertain*255).astype(np.uint8)).save(data_out / "boundary_uncertainty.png")
    Image.fromarray(edge_regions).save(data_out / "edge_region_labels.tif", compression="tiff_deflate")
    Image.fromarray(edge_instances).save(data_out / "edge_region_instances.tif", compression="tiff_deflate")
    if args.details:
        Image.fromarray(np.uint8(background)).save(data_out / "estimated_background.tif")
        Image.fromarray(strength).save(data_out / "edge_strength.tif", compression="tiff_deflate")
    fieldnames = ["region_id", "layer", "name", "area_px", "width_px", "height_px",
                  "center_x_px", "center_y_px", "max_interior_diameter_px", "area_um2",
                  *QUALITY_FIELDS, "interior_classification", "interior_supported_layer"]
    for filename, measurements in (("regions.csv", rows), ("edge_regions.csv", edge_rows)):
        with (out / filename).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(measurements)
    metadata = {"training_image": str(source_path),
                "optical_profile": str(args.optical_profile) if matched_profile else None,
                "target_optics": target if matched_profile else None,
                "layer_assignments_are_candidates": not matched_profile,
                "reference_boundary_margin_um": margin_um,
                "target_image": str(args.target or IMAGE_PATH),
                "um_per_pixel": calibration,
                "min_region_area_um2": args.min_area_um2,
                "min_region_width_um": args.min_width_um,
                "max_filled_hole_um2": args.max_hole_um2,
                "min_area_px": min_area, "min_width_px": min_width,
                "max_hole_px": max_hole, "background_fit": fit_info,
                "uses_mask_locations_at_inference": False,
                "regions": len(rows), "edge_regions": len(edge_rows),
                "boundary_evidence": edge_info,
                "edge_regions_are_experimental": True,
                "interior_margin_px": interior_margin,
                "interior_margin_um": interior_margin*calibration}
    (data_out / "settings.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    save_diagnostics(image, background, substrate, pixel_labels, regions, instances, out)
    save_edge_diagnostic(image, strength, uncertain, regions, edge_regions, out)
    print(json.dumps(metadata, indent=2))
    if args.target is None:
        for code, (name, mask) in enumerate(masks.items(), 1):
            print(name, "labeled pixels", int(mask.sum()),
                  "correct contrast pixels", int(np.count_nonzero(pixel_labels[mask] == code)),
                  "retained in regions", int(np.count_nonzero(regions[mask] == code)),
                  "retained in edge regions", int(np.count_nonzero(edge_regions[mask] == code)),
                  "substrate sample contamination", int(np.count_nonzero(substrate & mask)))
    print("Outputs:", out)


if __name__ == "__main__":
    main()
