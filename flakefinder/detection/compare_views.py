"""Measure refocus repeatability and transfer across the WSe2 test views.

reference and its masks supply the training data. Registered labels evaluate the
fixed model and teach the explicitly marked per-view calibration experiment.
New candidate locations are predicted without a connection-to-mask rule.
Run python -m flakefinder.compare_views to regenerate results/wse2/views.
"""

import argparse
import csv
import json
import struct
from pathlib import Path

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

# Support direct execution from editors as well as python -m.
if __package__ in (None, ""):
    import sys
    from pathlib import Path as _Path
    sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
    __package__ = "flakefinder.detection"

from .dataset import IMAGE_PATH, LAYER_STYLES, RESULTS_DIR, VIEWS, load_image
from .region_layer_map import (estimate_background, train_models, classify,
                               extract_regions, substrate_pixels, gaussian_model,
                               contrast_features)
from .seeded_layer_map import overlay


OUT = RESULTS_DIR / "views"


def read_metadata(path):
    with Image.open(path) as source:
        result = {"name": path.name, "size": list(source.size),
                  "um_per_pixel_tag": float(source.tag_v2.get(65326, 0)) or None}
        block = source.tag_v2.get(65330, b"")
        if len(block) >= 4:
            offset = 4
            for _ in range(struct.unpack_from("<I", block, 0)[0]):
                length = struct.unpack_from("<I", block, offset)[0]
                offset += 4
                name = block[offset:offset+2*length].decode("utf-16-le")
                offset += 2*length
                size, position = struct.unpack_from("<II", block, offset)
                offset += 8
                if name == "Camera_ExposureTime1" and size == 8:
                    result["exposure_metadata"] = struct.unpack_from("<d", block, position)[0]
    return result


def feature_image(image):
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (0, 0), .8)
    return cv2.createCLAHE(clipLimit=2, tileGridSize=(12, 12)).apply(gray)


def register_views(reference, target, mask, feature_cache, *, exclude_bottom=230):
    """Similarity transform: translation, rotation and one common scale."""
    sift = cv2.SIFT_create(nfeatures=12_000, contrastThreshold=.015)
    target_mask = np.full(target.shape[:2], 255, np.uint8)
    if exclude_bottom:
        target_mask[-exclude_bottom:] = 0  # Ignore embedded annotation when present.
    target_points, target_descriptors = sift.detectAndCompute(feature_image(target), target_mask)
    matcher = cv2.FlannBasedMatcher({"algorithm": 1, "trees": 5}, {"checks": 100})
    candidates = []
    for prescale in (1., .5, .25, .2, .1, .05):
        if prescale not in feature_cache:
            small = cv2.resize(reference, None, fx=prescale, fy=prescale,
                               interpolation=cv2.INTER_AREA)
            small_mask = cv2.resize(mask, (small.shape[1], small.shape[0]),
                                    interpolation=cv2.INTER_NEAREST)
            feature_cache[prescale] = sift.detectAndCompute(feature_image(small), small_mask)
        points, descriptors = feature_cache[prescale]
        if descriptors is None or target_descriptors is None:
            continue
        matches = matcher.knnMatch(descriptors, target_descriptors, k=2)
        good = [pair[0] for pair in matches if len(pair) == 2 and
                pair[0].distance < .72*pair[1].distance]
        if len(good) < 6:
            continue
        src = np.float32([points[m.queryIdx].pt for m in good]) / prescale
        dst = np.float32([target_points[m.trainIdx].pt for m in good])
        matrix, keep = cv2.estimateAffinePartial2D(
            src, dst, method=cv2.RANSAC, ransacReprojThreshold=2,
            maxIters=10_000, confidence=.999, refineIters=25)
        if matrix is None:
            continue
        keep = keep.ravel().astype(bool)
        count = int(keep.sum())
        if count < 6:
            continue
        scale = float(np.linalg.norm(matrix[:, 0]))
        angle = float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0])))
        if not .02 < scale < 1.3 or abs(angle) > 20:
            continue
        hull = cv2.convexHull(src[keep])
        coverage = cv2.contourArea(hull) / max(1, np.count_nonzero(mask))
        predicted = cv2.transform(src[None], matrix)[0]
        error = float(np.sqrt(np.mean(np.sum((predicted[keep]-dst[keep])**2, axis=1))))
        metrics = {"matrix_reference_to_target": matrix.tolist(),
                   "pixel_scale_relative_to_reference": scale,
                   "rotation_degrees": angle, "matches": len(good),
                   "inliers": count, "inlier_rmse_target_px": error,
                   "inlier_reference_coverage": coverage,
                   "reference_prescale": prescale}
        candidates.append((count*min(1, coverage/.12), metrics))
    if not candidates:
        return None
    return max(candidates, key=lambda row: row[0])[1]


def edge_image(image):
    """Unsigned edges tolerate a material becoming brighter or darker."""
    rgb = cv2.GaussianBlur(image.astype(np.float32), (0, 0), .8)
    gx = cv2.Sobel(rgb, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(rgb, cv2.CV_32F, 0, 1, ksize=3)
    magnitude = np.sqrt(np.sum(gx*gx+gy*gy, axis=2))
    magnitude = np.maximum(magnitude-3, 0)
    return np.log1p(magnitude)


def template_registration(reference, target, mask, expected_scale):
    """Fallback for small flakes with too few stable SIFT descriptors.

Search a scale bracket using edge correlation. It estimates translation and
scale only; its overlay must be checked, and the score is not feature precision.
"""
    ys, xs = np.where(mask > 0)
    left, top = max(0, xs.min()-30), max(0, ys.min()-30)
    right = min(reference.shape[1], xs.max()+31)
    bottom = min(reference.shape[0], ys.max()+31)
    crop = reference[top:bottom, left:right]
    reduction = .5
    target_small = cv2.resize(target, None, fx=reduction, fy=reduction,
                              interpolation=cv2.INTER_AREA)
    target_edge = edge_image(target_small)
    best = None
    for scale in np.linspace(.85*expected_scale, 1.15*expected_scale, 25):
        template = cv2.resize(crop, None, fx=scale*reduction, fy=scale*reduction,
                              interpolation=cv2.INTER_AREA)
        template_edge = edge_image(template)
        scores = cv2.matchTemplate(target_edge, template_edge, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(scores)
        if best is None or score > best[0]:
            matrix = np.array([[scale, 0, location[0]/reduction-left*scale],
                               [0, scale, location[1]/reduction-top*scale]])
            best = (score, matrix)
    score, matrix = best
    return {"method": "edge_template_scale_bracket", "template_score": score,
            "expected_scale_bracket_center": expected_scale,
            "matrix_reference_to_target": matrix.tolist(),
            "pixel_scale_relative_to_reference": float(matrix[0, 0]),
            "rotation_degrees": 0}


def registration_preview(reference, target, registration, out):
    matrix = np.asarray(registration["matrix_reference_to_target"])
    corners = np.float32([[0, 0], [reference.shape[1]-1, 0],
                          [reference.shape[1]-1, reference.shape[0]-1],
                          [0, reference.shape[0]-1]])
    mapped = cv2.transform(corners[None], matrix)[0]
    canvas = target.copy()
    cv2.polylines(canvas, [np.int32(mapped)], True, (255, 255, 0), 8)
    # Resample target once into reference coordinates, for visual comparison.
    aligned = cv2.warpAffine(target, matrix, (reference.shape[1], reference.shape[0]),
                             flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    fig, axes = plt.subplots(1, 3, figsize=(18, 6), layout="constrained")
    for ax, image, title in zip(axes, (reference, canvas, aligned),
                                ("reference reference", "Target; yellow = reference field",
                                 "Target aligned to reference")):
        ax.imshow(image[::4, ::4])
        ax.set_title(title)
        ax.axis("off")
    fig.savefig(out, dpi=140)
    plt.close(fig)


def image_stats(image):
    clipped = np.any(image == 255, axis=2)
    return {"clipped_fraction_rgb": np.mean(image == 255, axis=(0, 1)).tolist(),
            "any_channel_clipped_fraction": float(clipped.mean())}


def classify_and_exclude_clipping(image, background, models):
    result = classify(image, background, models)
    result[np.any(image == 255, axis=2)] = 0
    return result


def photometric_summary(image, background, masks):
    filtered = cv2.bilateralFilter(image, 5, 8, 2)
    records = []
    for code, (name, mask) in enumerate(masks.items(), 1):
        count = int(np.count_nonzero(mask))
        row = {"layer": code, "name": name, "native_core_pixels": count}
        if count:
            points = filtered[mask].astype(np.float32)
            local_background = background[mask]
            row.update({"rgb_median": np.median(points, axis=0).tolist(),
                        "background_rgb_median": np.median(local_background, axis=0).tolist(),
                        "contrast_median": np.median((points-local_background)/local_background,
                                                     axis=0).tolist(),
                        "clipped_fraction": float(np.mean(np.any(image[mask] == 255, axis=1)))})
        records.append(row)
    return records


def plot_contrast_drift(reports, source_stats):
    fig, axes = plt.subplots(1, 3, figsize=(17, 5), layout="constrained")
    series = [("reference", source_stats)] + [(r["name"].replace("WSe2 ", "").replace(".tif", ""),
                                         r["layer_evaluation"]) for r in reports
                                        if "layer_evaluation" in r]
    for channel, ax in enumerate(axes):
        for name, rows in series:
            values = [row.get("contrast_median", [np.nan]*3)[channel] for row in rows]
            ax.plot(range(1, 6), values, "o-", label=name)
        ax.axhline(0, color="gray", linewidth=.7)
        ax.set(title=f"{'RGB'[channel]} contrast to local substrate",
               xlabel="Layer label transferred from reference", ylabel="(I - background) / background",
               xticks=range(1, 6))
    axes[0].legend()
    fig.suptitle("Same physical regions; lower-resolution views may mix layer boundaries")
    fig.savefig(OUT / "contrast_drift.png", dpi=140)
    plt.close(fig)


def calibrated_candidates(image, background, target_cores, calibration):
    """Teach this optical setting from registered reference regions.

This uses transferred training labels. It is calibration, not an independent
test on the common flake. Candidate discovery outside that field has no labels.
"""
    filtered = cv2.bilateralFilter(image, 5, 8, 2)
    background_core = substrate_pixels(image, background)
    points = contrast_features(filtered[background_core], background[background_core])
    models = [gaussian_model(points)]
    codes = [0]
    anchor_counts = {}
    for code, (name, core) in enumerate(target_cores.items(), 1):
        core = core & ~np.any(image == 255, axis=2)
        count = int(np.count_nonzero(core))
        anchor_counts[name] = count
        if count >= 100:
            points = contrast_features(filtered[core], background[core])
            models.append(gaussian_model(points))
            codes.append(code)
    labels = np.zeros(image.shape[:2], np.uint8)
    for top in range(0, image.shape[0], 192):
        points = contrast_features(filtered[top:top+192],
                                   background[top:top+192]).reshape(-1, 3)
        scores = []
        for center, inverse, cutoff in models:
            delta = points-center
            scores.append(np.einsum("ni,ij,nj->n", delta, inverse, delta)/cutoff)
        scores = np.stack(scores, axis=1)
        best = np.argmin(scores, axis=1)
        two = np.partition(scores, 1, axis=1)[:, :2]
        accepted = (two[:, 0] <= 1) & ((two[:, 1]-two[:, 0]) >= .10)
        labels[top:top+192] = np.where(accepted, np.asarray(codes)[best], 0).reshape(
            min(192, image.shape[0]-top), image.shape[1])
    labels[np.any(image == 255, axis=2)] = 0
    # A physical feature narrower than a few native pixels cannot be assessed
    # at the 100x width setting; expose the coarser limits instead.
    min_area = max(25, round(2/calibration**2))
    min_width = max(3, round(.3/calibration))
    regions, instances, rows = extract_regions(labels, min_area, min_width,
                                               round(.05/calibration**2))
    for row in rows:
        row["area_um2"] = row["area_px"]*calibration**2
    info = {"method": "per_view_calibration_from_registered_training_regions",
            "available_layer_codes": codes[1:], "anchor_pixels": anchor_counts,
            "minimum_region_area_native_px": min_area,
            "minimum_width_native_px": min_width,
            "effective_minimum_area_um2": min_area*calibration**2,
            "effective_minimum_width_um": min_width*calibration,
            "regions": len(rows),
            "note": "Candidates outside the reference field have no independent layer labels"}
    return regions, instances, rows, info


def write_report(reports):
    repeated = reports[0]
    lines = [
        "# WSe2 view comparison", "",
        "WSe2 on 90 nm SiO2/Si, photographed across an objective magnification series.",
        "Reference/refocus are 100x; survey_04/05/06",
        "are 20x/10x/5x. Only magnification was intentionally changed across this series.",
        "The reference masks train the fixed classifier. Refocus (formerly test03) repeats the same",
        "physical flake. This tests repeatability, not accuracy on a new specimen. The wider",
        "views test transfer to changed optical conditions and expose residue false positives.", "",
        "## Scale and clipping", "",
        "| View | Effective micrometers/pixel | Stored calibration | Pixels with any channel at 255 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for report in reports:
        lines.append(f"| {report['name']} | {report['effective_um_per_pixel']:.5f} | "
                     f"{report['um_per_pixel_tag']:.5f} | "
                     f"{100*report['any_channel_clipped_fraction']:.2f}% |")
    lines += ["", "Test04 is about 5 times coarser than reference; test05 is 10 times coarser,",
              "and test06 is 20 times coarser. These are wider fields, at lower effective",
              "magnification. Test04's stored calibration and 10-micrometer scale annotation",
              "appear stale: the same drawn bar corresponds to approximately 50 micrometers",
              "when anchored to reference. Original TIFFs were not modified.", "",
              "All exports record Camera_ExposureTime1 = 173. Clipped RGB values cannot be",
              "recovered by reducing brightness after acquisition. The known thin-layer flake",
              "itself is not clipped in the evaluated interiors; clipping is mostly elsewhere.", "",
              "## Refocus repeatability", "",
              f"Alignment gives a shift of about (+4.4, -5.1) pixels, with "
              f"{repeated['registration']['inlier_rmse_target_px']:.2f} pixel RMS landmark error.",
              f"Pixel classifications repeat on {100*repeated['known_flake_prediction_repeatability']:.2f}% "
              "of the original labeled flake area. The model was fitted on reference, not test03.", "",
              "| Layer | Correct on registered mask interiors | Region overlap (IoU) between frames |",
              "| --- | ---: | ---: |"]
    for row, iou in zip(repeated["layer_evaluation"], repeated["region_iou_by_layer"]):
        lines.append(f"| {row['layer']}L | {100*row['correct_fraction']:.2f}% | {100*iou:.2f}% |")
    lines += ["", "Large layer regions are stable. Thin 3L regions have much less stable",
              "boundaries/geometry, even when their small interior cores are classified correctly.",
              "The mean location shift was removed before comparison; the aligned RGB difference",
              "also contains interpolation and focus effects, so it is not a pure sensor-noise estimate.", "",
              "## Wider-view transfer", "",
              "The fixed reference color model leaves essentially all evaluated layer interiors",
              "unknown in test04-test06, despite independent background correction. The measured",
              "RGB contrast curves change substantially. Bare-substrate cross-checks have median",
              "errors below approximately 2% per channel, too small to explain the large contrast shifts.", "",
              "A scalar exposure correction is therefore not enough for this dataset. The files",
              "do not isolate optical and camera contributions when changing objectives.",
              "Other settings were not intentionally changed. Optical contrast can depend on collection angle/NA:",
              "[Fresnel contrast study](https://onlinelibrary.wiley.com/doi/full/10.1007/s12598-017-0927-4).", "",
              "Small 3L/4L strips have no sufficiently pure native-pixel interiors in some wider",
              "views. Missing measurements are not reported as classification failures or successes.", "",
              "## Automatic calibration experiment", "",
              "Registration transfers only the existing reference training labels onto the known flake.",
              "Those anchors teach a new color model for each optical setting. An automatic",
              "substrate model supplies a negative class. Region detection elsewhere uses color",
              "and geometry, with no requirement to connect to the calibration masks.", "",
              "| View | Available layer models | Candidate regions | Centers outside calibration field |",
              "| --- | --- | ---: | ---: |"]
    for report in reports:
        info = report.get("per_view_calibrated_candidates")
        if info:
            lines.append(f"| {report['name']} | {', '.join(str(c)+'L' for c in info['available_layer_codes'])} "
                         f"| {info['regions']} | {info['outside_reference_field']} |")
    lines += ["", "These counts are proposals, not verified layers. In test06, the large number of",
              "outer detections visibly includes scratches/residue. The calibration-field agreement",
              "is not an independent test because those same transferred labels fitted its colors.",
              "The additional right-side patches still need independent labels or confirmation.", "",
              "At least 3 native pixels of width and 25 pixels of area are required for candidates.",
              "Consequently the effective minimum physical size increases at lower magnification.",
              "Exact values, model availability, and anchor counts are recorded in analysis.json.", "",
              "## Files and reproduction", "",
              "- [Source views and aligned reference fields](alignment_checks.png)",
              "- [Focus pair and changed labels](refocus_repeatability.png)",
              "- [Measured contrast drift](contrast_drift.png)",
              "- [Clipping in each image](clipping.png)",
              "- [Fixed-model transfer](frozen_model_transfer.png)",
              "- [Calibrated candidates: exploratory, includes false positives](calibrated_candidates.png)",
              "- [Native-pixel layer comparisons](layer_transfer.csv)",
              "- [Full numeric measurements](analysis.json)", "",
              "Run `python -m flakefinder.compare_views` to register and analyze all views, or add",
              "`--reuse-registration` to reuse the stored transforms. Wider-view matching uses",
              "an edge-template scale search within +/-15% of 1/5, 1/10, and 1/20, followed by",
              "visual verification of the saved alignment plots. This bracket and roughly 2-pixel",
              "translation sampling limit the precision of wider-view measurements.", "",
              "Practical next experiment: use wide views for location proposals, then revisit at",
              "100x with controlled exposure for layer counting. Label residue and some right-side",
              "flakes in a separate field before measuring discovery precision. Shared-flake",
              "cross-magnification agreement alone does not establish true-positive discovery.", ""]
    (OUT / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def analyze_views(reference, masks, reports, details=False):
    details_out = OUT / "details"
    if details:
        details_out.mkdir(exist_ok=True)
    source_background, _ = estimate_background(reference)
    models = train_models(reference, source_background, masks)
    reference_predictions = classify(reference, source_background, models)
    source_calibration = read_metadata(IMAGE_PATH)["um_per_pixel_tag"]
    reference_regions, _, _ = extract_regions(
        reference_predictions, round(2/source_calibration**2),
        round(.3/source_calibration), round(.05/source_calibration**2))
    reference_substrate = substrate_pixels(reference, source_background)
    # Use interiors for color comparison, then remove one native target-pixel
    # rim to reduce edge mixing and template-alignment uncertainty.
    cores = {name: cv2.erode(mask.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
             for name, mask in masks.items()}
    source_stats = photometric_summary(reference, source_background, cores)
    foreground = np.logical_or.reduce(list(masks.values()))
    all_overlays = []
    all_clipping = []
    calibrated_overlays = []
    for report in reports:
        path = IMAGE_PATH.parent / report["name"]
        image = load_image(path)
        report.update(image_stats(image))
        background, fit = estimate_background(image)
        report["background_fit"] = fit
        predictions = classify_and_exclude_clipping(image, background, models)
        clipped = np.any(image == 255, axis=2)
        small = image[::4, ::4]
        all_overlays.append((report["name"], overlay(small, predictions[::4, ::4])))
        highlight = small.copy()
        highlight[clipped[::4, ::4]] = (255, 0, 0)
        all_clipping.append((report["name"], highlight))
        if details:
            Image.fromarray(overlay(image[::2, ::2], predictions[::2, ::2])).save(
                details_out / f"{path.stem}_frozen_model_overlay.png")
        registration = report["registration"]
        if registration is None:
            continue
        matrix = np.asarray(registration["matrix_reference_to_target"])
        calibration = source_calibration / registration["pixel_scale_relative_to_reference"]
        report["effective_um_per_pixel"] = calibration
        report["stored_to_effective_calibration_ratio"] = report["um_per_pixel_tag"] / calibration
        shape = (image.shape[1], image.shape[0])
        substrate_check = cv2.warpAffine(reference_substrate.astype(np.uint8), matrix,
                                         shape, flags=cv2.INTER_NEAREST)
        substrate_check = cv2.erode(substrate_check, np.ones((3, 3), np.uint8)) > 0
        substrate_check &= ~clipped
        residual = ((image[substrate_check].astype(np.float32)-background[substrate_check]) /
                    background[substrate_check])
        median_error = np.median(residual, axis=0)
        report["background_fit_check_on_registered_substrate"] = {
            "native_pixels": int(substrate_check.sum()),
            "median_contrast_error_rgb": median_error.tolist(),
            "robust_sigma_rgb": (1.4826*np.median(np.abs(residual-median_error), axis=0)).tolist()}
        del residual, substrate_check
        target_cores = {}
        for name, core in cores.items():
            warped = cv2.warpAffine(core.astype(np.uint8), matrix, shape,
                                    flags=cv2.INTER_NEAREST)
            if registration["pixel_scale_relative_to_reference"] < .9:
                warped = cv2.erode(warped, np.ones((3, 3), np.uint8))
            target_cores[name] = warped > 0
        rows = photometric_summary(image, background, target_cores)
        for row, core in zip(rows, target_cores.values()):
            values = predictions[core]
            if len(values):
                row["prediction_histogram_0_to_5"] = np.bincount(values, minlength=6).tolist()
                row["correct_fraction"] = float(np.mean(values == row["layer"]))
                row["unknown_fraction"] = float(np.mean(values == 0))
        report["layer_evaluation"] = rows
        if path.stem != "refocus":
            candidates, _, candidate_rows, candidate_info = calibrated_candidates(
                image, background, target_cores, calibration)
            report["per_view_calibrated_candidates"] = candidate_info
            corner = np.float32([[0, 0], [reference.shape[1]-1, 0],
                                  [reference.shape[1]-1, reference.shape[0]-1],
                                  [0, reference.shape[0]-1]])
            polygon = cv2.transform(corner[None], matrix)[0]
            for row in candidate_rows:
                row["center_outside_reference_field"] = cv2.pointPolygonTest(
                    polygon, (row["center_x_px"], row["center_y_px"]), False) < 0
            report["per_view_calibrated_candidates"]["outside_reference_field"] = sum(
                row["center_outside_reference_field"] for row in candidate_rows)
            out = overlay(image[::2, ::2], candidates[::2, ::2])
            cv2.polylines(out, [np.int32(polygon/2)], True, (255, 255, 0), 3)
            if details:
                Image.fromarray(out).save(details_out / f"{path.stem}_calibrated_candidates.png")
            calibrated_overlays.append((report["name"], out[::2, ::2]))
            with (OUT / f"{path.stem}_candidate_regions.csv").open("w", newline="", encoding="utf-8") as stream:
                if candidate_rows:
                    writer = csv.DictWriter(stream, fieldnames=list(candidate_rows[0]))
                    writer.writeheader()
                    writer.writerows(candidate_rows)
            del candidates
        if path.stem == "refocus":
            regions, _, region_rows = extract_regions(predictions, round(2/calibration**2),
                                                       round(.3/calibration),
                                                       round(.05/calibration**2))
            aligned = cv2.warpAffine(image, matrix, (reference.shape[1], reference.shape[0]),
                                     flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            aligned_predictions = cv2.warpAffine(
                predictions, matrix, (reference.shape[1], reference.shape[0]),
                flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
            aligned_regions = cv2.warpAffine(
                regions, matrix, (reference.shape[1], reference.shape[0]),
                flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
            background_samples = reference_substrate
            difference = aligned.astype(np.float32)-reference.astype(np.float32)
            differences = difference[background_samples]
            median_difference = np.median(differences, axis=0)
            report["refocus_background_difference"] = {
                "median_rgb": median_difference.tolist(),
                "robust_sigma_rgb": (1.4826*np.median(np.abs(differences-median_difference), axis=0)).tolist(),
                "note": "Aligned-frame difference, not an isolated camera-noise estimate"}
            report["known_flake_prediction_repeatability"] = float(np.mean(
                aligned_predictions[foreground] == reference_predictions[foreground]))
            report["region_count"] = len(region_rows)
            report["region_iou_by_layer"] = []
            for code in range(1, 6):
                first, second = reference_regions == code, aligned_regions == code
                report["region_iou_by_layer"].append(float(
                    np.count_nonzero(first & second)/max(1, np.count_nonzero(first | second))))
            fig, axes = plt.subplots(2, 2, figsize=(15, 10), layout="constrained")
            panels = [overlay(reference[::3, ::3], reference_regions[::3, ::3]),
                      overlay(aligned[::3, ::3], aligned_regions[::3, ::3]),
                      np.uint8(np.clip(128+10*difference[::3, ::3], 0, 255)),
                      (reference_predictions != aligned_predictions)[::3, ::3] & foreground[::3, ::3]]
            titles = ["Reference region predictions", "Refocus: independent predictions, aligned",
                      "RGB difference x10 around gray", "Changed pixel labels inside known flakes"]
            for ax, panel, title in zip(axes.ravel(), panels, titles):
                ax.imshow(panel, cmap="magma" if panel.ndim == 2 else None)
                ax.set_title(title)
                ax.axis("off")
            fig.savefig(OUT / "refocus_repeatability.png", dpi=140)
            plt.close(fig)
            del aligned, aligned_predictions, aligned_regions, background_samples
            del differences, difference, regions, panels, fig, axes
        print(report["name"], "core correct fractions",
              [round(r.get("correct_fraction", float('nan')), 3) for r in rows], flush=True)
        # Preserve numeric results if a long plotting run is interrupted.
        (OUT / ".cache").mkdir(exist_ok=True)
        (OUT / ".cache" / "analysis_partial.json").write_text(json.dumps({
            "source_layer_statistics": source_stats, "views": reports}, indent=2),
            encoding="utf-8")
    for panels, name, title in ((all_overlays, "frozen_model_transfer.png",
                                 "Frozen reference model; target background estimated independently; red may mean 5L"),
                                (all_clipping, "clipping.png",
                                 "Red pixels have at least one channel at 255; originals otherwise unchanged")):
        fig, grid = plt.subplots(2, 2, figsize=(17, 11), layout="constrained")
        for ax, (label, panel) in zip(grid.ravel(), panels):
            ax.imshow(panel)
            ax.set_title(label)
            ax.axis("off")
        fig.suptitle(title)
        fig.savefig(OUT / name, dpi=140)
        plt.close(fig)
    plot_contrast_drift(reports, source_stats)
    fig, axes = plt.subplots(1, 3, figsize=(18, 6), layout="constrained")
    for ax, (label, panel) in zip(axes, calibrated_overlays):
        ax.imshow(panel)
        ax.set_title(label)
        ax.axis("off")
    fig.suptitle("Per-view calibrated color/shape candidates; yellow = calibration field; new objects unverified")
    fig.savefig(OUT / "calibrated_candidates.png", dpi=140)
    plt.close(fig)
    (OUT / "analysis.json").write_text(json.dumps({"source_layer_statistics": source_stats,
                                                   "views": reports}, indent=2), encoding="utf-8")
    (OUT / ".cache" / "analysis_partial.json").unlink(missing_ok=True)
    write_report(reports)
    with (OUT / "layer_transfer.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["image", "layer", "native_core_pixels",
                                                    "correct_fraction", "unknown_fraction", "clipped_fraction"])
        writer.writeheader()
        for report in reports:
            for row in report.get("layer_evaluation", []):
                writer.writerow({"image": report["name"], **{key: row.get(key, "") for key in
                    ("layer", "native_core_pixels", "correct_fraction", "unknown_fraction", "clipped_fraction")}})


def save_view_overview(reference, reports, details=False):
    """Keep compact source and alignment overviews instead of many debug PNGs."""
    fig, axes = plt.subplots(len(reports), 2, figsize=(12, 3*len(reports)),
                             layout="constrained", squeeze=False)
    for row, report in zip(axes, reports):
        image = load_image(IMAGE_PATH.parent / report["name"])
        row[0].imshow(image[::8, ::8])
        row[0].set_title(report["name"])
        registration = report["registration"]
        if registration is not None:
            if details:
                details_out = OUT / "details"
                details_out.mkdir(exist_ok=True)
                registration_preview(reference, image, registration,
                                     details_out / f"{Path(report['name']).stem}_alignment.png")
            matrix = np.asarray(registration["matrix_reference_to_target"])
            aligned = cv2.warpAffine(image, matrix,
                                     (reference.shape[1], reference.shape[0]),
                                     flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            row[1].imshow(aligned[::8, ::8])
        row[1].set_title("Reference field, aligned")
        for ax in row:
            ax.axis("off")
    fig.savefig(OUT / "alignment_checks.png", dpi=120)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-registration", action="store_true")
    parser.add_argument("--details", action="store_true", help="Also save individual alignment and prediction previews")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    reference = load_image(IMAGE_PATH)
    masks = {name: load_image(style["path"], mask=True)
             for name, style in LAYER_STYLES.items()}
    if args.reuse_registration:
        reports = json.loads((OUT / "registration.json").read_text(encoding="utf-8"))
        save_view_overview(reference, reports, args.details)
        analyze_views(reference, masks, reports, args.details)
        return
    mask = np.zeros(reference.shape[:2], np.uint8)
    for layer_mask in masks.values():
        mask[layer_mask] = 255
    mask = cv2.dilate(mask, np.ones((61, 61), np.uint8))
    feature_cache = {}
    reports = []
    for view in VIEWS:
        path = view["path"]
        target = load_image(path)
        report = read_metadata(path)
        report["original_name"] = view["original_name"]
        report["clipped_fraction_rgb"] = np.mean(target == 255, axis=(0, 1)).tolist()
        registration = register_views(reference, target, mask, feature_cache)
        if registration is None:
            expected = view["expected_scale_to_reference"]
            if expected is not None:
                registration = template_registration(reference, target, mask, expected)
        report["registration"] = registration
        reports.append(report)
        print(json.dumps(report), flush=True)
    (OUT / "registration.json").write_text(json.dumps(reports, indent=2), encoding="utf-8")
    save_view_overview(reference, reports, args.details)
    analyze_views(reference, masks, reports, args.details)


if __name__ == "__main__":
    main()
