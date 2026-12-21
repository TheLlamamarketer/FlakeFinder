"""Predict the registered terrace images in camera DN, including bare oxide."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.optimize import linprog, lsq_linear

from flakefinder.analysis.layer_profiles import ASSET
from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.history import history_path
from flakefinder.imaging.images import read_image, write_json, write_png
from flakefinder.optics.prepare import write_rows
from tools.lab.dec21_50x_contrast import register
from tools.lab.dec21_broadband_50x import load
from tools.lab.dec21_color_physics import read_csv


CAMERA_KEYS = ("gain", "white_balance_rgb", "processing", "sensor_mode_code", "frame_wh")


def background(image, clean, flat, folds):
    """Choose the shading surface with spatially held-out oxide samples."""
    y, x = np.indices(clean.shape, dtype=np.float32)
    y, x = y / y.max() - .5, x / x.max() - .5
    bases = [np.ones_like(x), x, y, x*x, x*y, y*y]
    designs = {"Constant": bases[:1], "Plane": bases[:3], "Quadratic": bases}
    if flat is not None:
        designs.update({"Oxide reference": bases[:1], "Oxide reference + plane": bases[:3],
                        "Oxide reference + quadratic": bases})
    sample = clean & (np.indices(clean.shape)[0] % 5 == 0) & (np.indices(clean.shape)[1] % 5 == 0)
    scores, surfaces = {}, {}
    for name, terms in designs.items():
        design = np.stack(terms, axis=-1)
        reference = flat if name.startswith("Oxide reference") else np.ones(1)
        ratios = image / reference
        error = np.empty_like(ratios[sample])
        fit_design = design[sample]
        for fold in np.unique(folds[sample]):
            test = folds[sample] == fold
            coefficients = np.linalg.lstsq(fit_design[~test], ratios[sample][~test], rcond=None)[0]
            weight = np.broadcast_to(reference, image.shape)[sample][test]
            error[test] = fit_design[test] @ coefficients * weight - image[sample][test]
        scores[name] = float(np.sqrt(np.mean(error**2)))
        coefficients = np.linalg.lstsq(fit_design, ratios[sample], rcond=None)[0]
        surfaces[name] = (design @ coefficients) * reference
    winner = min(scores, key=scores.get)
    return surfaces[winner], winner, scores


def mean_capture(folder, group, crop, transform=None):
    x0, y0, x1, y1 = crop
    images = []
    for row in group["frames"]:
        pixels = read_image(folder / row["file"])
        if transform is None:
            pixels = pixels[y0:y1, x0:x1]
        else:
            pixels = cv2.warpAffine(pixels, transform, (x1-x0, y1-y0),
                                   flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        images.append(pixels)
    stack = np.stack(images)
    return stack.mean(0).astype(np.float32), np.any(stack >= 250, axis=0)


def oxide_reference(history, crop, anchor_profile, band=None):
    prefix = "oxide-stationary" if band is None else f"oxide-{band}nm-1000ms"
    first = next((history / "2026-12-17" / "Calibration").glob(f"{prefix}-*"), None)
    if first is None:
        return None
    files = sorted(first.glob("frame_*.json"))
    if not files:
        raise ValueError(f"No oxide reference metadata in {first}")
    for path in files:
        profile = load(path)["recorded_camera_profile"]
        if any(profile[key] != anchor_profile[key] for key in CAMERA_KEYS):
            return None
    x0, y0, x1, y1 = crop
    images = [read_image(path.with_suffix(".tif"))[y0:y1, x0:x1] for path in files]
    mean = cv2.GaussianBlur(np.mean(images, axis=0, dtype=np.float32), (0, 0), 24)
    bad = np.any(np.stack(images) >= 250, axis=(0, 1, 2)) | (mean.min(axis=(0, 1)) < 4)
    mean[..., bad] = np.median(mean, axis=(0, 1))[bad]
    return mean


def geometry(history, image):
    labels, proof = register(history, image)
    # The source records zero outside the outlined flake. Recover where that source covers the crop.
    reviews = history_path(history, "2026-12-15/reviews")
    evidence = load(next(reviews.glob("annotated-chain-*/verified-boxes.json")))
    with np.load(ASSET, allow_pickle=False) as data:
        source = data["layer_labels"]
    first = np.vstack((evidence["matrix"], (0, 0, 1)))
    second = np.vstack((cv2.invertAffineTransform(np.asarray(proof["matrix_reference_to_target"])), (0, 0, 1)))
    outline = cv2.warpAffine(source, (second @ first)[:2], image.shape[1::-1],
                             flags=cv2.INTER_NEAREST, borderValue=255)
    outline[labels <= 5] = labels[labels <= 5]
    return outline, proof


def regions(labels):
    return [(distance_transform_edt(labels == layer) > margin)
            for layer, margin in enumerate((30, 13, 13, 3, 3, 5))]


def oxide_texture(image, oxide, clean):
    """Estimate repeatable, low-frequency oxide structure from an independent acquisition."""
    weight = cv2.GaussianBlur(clean.astype(np.float32), (0, 0), 16)
    deviations = np.clip(image/oxide - 1, -.12, .12)
    smooth = cv2.GaussianBlur(np.where(clean, deviations, 0).astype(np.float32), (0, 0), 16)
    return smooth/np.maximum(weight, .25)


def spatial_folds(shape):
    y, x = np.indices(shape)
    return (3*(y//128) + x//128) % 5


def response_ratios(image, oxide, masks, blocked=None):
    valid = np.ones_like(image, dtype=bool) if blocked is None else ~blocked
    return np.array([[np.median((image[..., c] / oxide[..., c])[mask & valid[..., c]])
                      if np.count_nonzero(mask & valid[..., c]) >= 30 else np.nan
                      for c in range(image.shape[-1])] for mask in masks])


def render(oxide, labels, ratios):
    relative = np.ones(oxide.shape, dtype=np.float32)
    unknown = labels == 255
    for layer, ratio in enumerate(ratios, 1):
        unknown = unknown | ((labels == layer) & (not np.isfinite(ratio).all()))
        relative[labels == layer] = np.where(np.isfinite(ratio), ratio, 1.)
    return np.where(unknown[..., None], np.nan, oxide * relative)


def edge_models(prediction, oxide, labels, measured, calibration):
    """Test effective blur and an intensity term localized to material boundaries."""
    relative = np.where(np.isfinite(prediction), prediction/oxide, 1)
    known = np.isfinite(prediction).all(axis=2)
    edge = cv2.dilate(labels, np.ones((3, 3), np.uint8)) != cv2.erode(labels, np.ones((3, 3), np.uint8))
    distance = distance_transform_edt(~edge)
    support = (distance < 12) & (distance_transform_edt(known) > 15)
    fit = calibration & support
    for sigma in (1., 2., 4.):
        smooth = cv2.GaussianBlur(relative, (0, 0), sigma).reshape(relative.shape)
        delta = np.where(support[..., None], (smooth-relative)*oxide, 0.)
        blurred = prediction + delta
        yield f"Blur {sigma:g} px", blurred
        band = np.exp(-.5*(distance/sigma)**2)
        basis = np.stack([band, cv2.GaussianBlur(band, (0, 0), 2*sigma)-band], axis=-1)
        coefficients = np.linalg.lstsq(basis[fit], ((measured-blurred)/oxide)[fit], rcond=None)[0]
        enhancement = np.where(support[..., None], (basis @ coefficients)*oxide, 0.)
        yield f"Blur + edge scatter {sigma:g} px", blurred + enhancement


def rms(a):
    return float(np.sqrt(np.nanmean(a*a)))


def scores(rows, field, model, observed, predicted, labels, masks, good):
    error = predicted - observed
    for layer, mask in [("field", labels <= 5), *enumerate(masks)]:
        valid = mask[..., None] & good & np.isfinite(error)
        for c in range(observed.shape[2]):
            use = valid[..., c]
            if use.any():
                values = error[..., c][use]
                rows.append(dict(field=field, model=model, layer=layer, channel="RGB"[c],
                                 pixels=int(use.sum()), rmse_dn=rms(values), bias_dn=float(values.mean())))


def broadband(history, output, observed, labels, manifest, rows):
    anchor = history / manifest["anchor"]
    run = anchor.parents[2]
    camera = load(anchor.parent / "capture.json")["frames"][0]["metadata"]["recorded_camera_profile"]
    crop = manifest["crop_xyxy"]
    flat = oxide_reference(history, crop, camera)
    masks = regions(labels)
    folds = spatial_folds(labels.shape)
    # Use one spatial fold to set target RGB/shading. Contrast for 1L and 2L is from December 11.
    calibration = folds == 0
    oxide, winner, background_scores = background(observed, masks[0] & calibration, flat, (folds+np.indices(labels.shape)[1]//64)%5)
    good = np.broadcast_to((~calibration)[..., None], observed.shape) & (observed < 250)
    published = load(output / "model-iteration-predictions.json")
    empirical = np.asarray(published["models"]["Empirical linear"]["broadband_prediction_pct"][-1])
    physical = np.asarray(published["models"]["Layer-specific dielectric"]["broadband_prediction_pct"][-1])
    nominal = np.asarray(published["models"]["Nominal"]["broadband_prediction_pct"][-1])
    thick_masks = [mask & calibration for mask in masks[3:]]
    for i, mask in enumerate(thick_masks):
        if mask.sum() < 30:
            boundary = np.indices(labels.shape)[0]
            interior = masks[i+3] if masks[i+3].sum() >= 60 else labels == i+3
            split = np.median(boundary[interior]) if interior.any() else 0
            thick_masks[i] = interior & (boundary <= split)
    thick = response_ratios(observed, oxide, thick_masks, observed >= 250)
    good &= ~np.logical_or.reduce(thick_masks)[..., None]
    result = {}
    for name, ratio in (("Nominal", nominal), ("Layer-specific dielectric", physical), ("Empirical iris", empirical)):
        prediction = render(oxide, labels, np.r_[1 + ratio/100, thick])
        scores(rows, "Broadband", name, observed, prediction, labels, masks, good)
        result[name] = prediction
    edge_candidates = dict(edge_models(result["Empirical iris"], oxide, labels, observed, calibration))
    for name, predicted in edge_candidates.items():
        scores(rows, "Broadband", name, observed, predicted, labels, masks, good)
    result.update(edge_candidates)
    best = min(result, key=lambda name: rms(np.where(good, result[name]-observed, np.nan)))
    result["Best"] = result[best]
    return run, result, oxide, good, thick, dict(background=winner, background_validation_rms_dn=background_scores,
                                    best_broadband=best,
                                    higher_layer_ratios=np.where(np.isfinite(thick), thick, None).tolist())


def narrowband(history, run, labels, crop, transfer, rows, selected, geometry_to_run=None):
    record = load(run / "run.json")
    anchor_folder, = run.glob("unfiltered-end-*")
    anchor = load(anchor_folder / "light-wb0-30000" / "capture.json")
    result = []
    for band in record["bands"]:
        label = band["label"]
        if label not in selected:
            continue
        wavelength = int(label[:-2])
        channel = transfer[wavelength][0]
        c = "RGB".index(channel)
        folder = run / band["attempt"]
        repeat = load(folder / "light-wb0-return" / "capture.json")
        training = load(folder / f"light-wb0-{repeat['exposure_us']}" / "capture.json")
        profile = training["frames"][0]["metadata"]["recorded_camera_profile"]
        if any(any(frame["metadata"]["recorded_camera_profile"][key] != profile[key] for key in CAMERA_KEYS)
               for group in (repeat, training) for frame in group["frames"]):
            raise ValueError(f"Acquisition profile changed at {folder}")
        crops, transforms = [], []
        for group in (training, repeat):
            shift = np.rint(np.median(np.asarray(group["rois"])[:, :2] - np.asarray(anchor["rois"])[:, :2],
                                      axis=0)).astype(int)
            crops.append((np.asarray(crop) + np.tile(shift, 2)).tolist())
            transform = None
            if geometry_to_run is not None:
                transform = geometry_to_run.copy()
                transform[:, 2] += shift
            transforms.append(transform)
        train, train_clip = mean_capture(folder, training, crops[0], transforms[0])
        measured, clip = mean_capture(folder, repeat, crops[1], transforms[1])
        flat = None if geometry_to_run is not None else oxide_reference(history, crops[0], profile, wavelength)
        masks = regions(labels)
        folds = spatial_folds(labels.shape)
        oxide, winner, validation = background(train[..., c:c+1], masks[0] & ~train_clip[..., c],
                                               None if flat is None else flat[..., c:c+1], folds)
        ratio = response_ratios(train[..., c:c+1], oxide, masks[1:], train_clip[..., c:c+1])
        measured = measured[..., c:c+1]
        good = ~clip[..., c:c+1]
        # Use reserved oxide tiles to estimate throughput on the return.
        patch = masks[0] & (folds == 0) & good[..., 0]
        scale = float(np.median((measured/oxide)[patch]))
        good &= (folds != 0)[..., None]
        transferred = ratio.copy()
        transferred[0] = 1 + transfer[wavelength][1]/100
        same = render(oxide, labels, ratio)
        external = render(oxide, labels, transferred)
        # Select the edge model on the initial acquisition, then evaluate on the independent return.
        candidates = {"Separate monolayer transfer": external, **dict(edge_models(
            external, oxide, labels, train[..., c:c+1], ~train_clip[..., c]))}
        best = min(candidates, key=lambda name: rms(np.where(
            ~train_clip[..., c:c+1], candidates[name]-train[..., c:c+1], np.nan)))
        for name, predicted in (("Same-band exposure transfer", same), *candidates.items()):
            start = len(rows)
            scores(rows, label, name, measured, predicted, labels, masks, good)
            for row in rows[start:]:
                row["channel"] = channel
        start = len(rows)
        scores(rows, label, "Oxide-anchored return", measured, candidates[best]*scale, labels, masks, good)
        for row in rows[start:]:
            row["channel"] = channel
        texture = oxide_texture(train[..., c], oxide[..., 0], masks[0] & ~train_clip[..., c])
        textured = candidates[best]*scale*(1+texture[..., None])
        start = len(rows)
        scores(rows, label, "Oxide-anchored return with texture", measured, textured, labels, masks, good)
        for row in rows[start:]:
            row["channel"] = channel
        result.append(dict(band=wavelength, channel=channel, date=run.parent.parent.name,
                           bilayer_training_contrast_pct=float(100*(ratio[1, 0]-1)),
                           measured=measured[..., 0], predicted=textured[..., 0], edge_model=best,
                           oxide_texture=texture,
                           oxide_return_gain=scale,
                           background=winner, background_validation_rms_dn=validation))
    return result


def transfer_oxide_texture(observed, oxide, labels, spectral):
    design = np.stack([record["oxide_texture"] for record in spectral], axis=-1)
    calibration = regions(labels)[0] & (spatial_folds(labels.shape) == 0) & (observed.max(axis=2) < 250)
    # Ridge regularization keeps the transfer stable across strongly correlated bands.
    sample = design[calibration]
    target = (observed/oxide-1)[calibration]
    penalty = .02*np.eye(sample.shape[-1])
    coefficients = np.linalg.solve(sample.T @ sample + penalty, sample.T @ target)
    return 1 + np.clip(design @ coefficients, -.1, .1)


def spectral_mixing(spectral, transfer, response, oxide, prior_contrast):
    """Constrain band weights by bare oxide RGB and bound the implied flake RGB."""
    rates = {(row["band"], row["channel"]): float(row["substrate_rate_dn_per_ms"])
             for row in response if row["region"] == "1L" and row["band"].endswith("nm")}
    bands = [item["band"] for item in spectral]
    substrate = np.asarray([[rates[f"{band}nm", channel] for band in bands] for channel in "RGB"])
    contrast = np.array([[transfer[band][1] for band in bands],
                         [item["bilayer_training_contrast_pct"] for item in spectral]])
    # Unknown weights absorb filter transmission, quadrature and the common broadband exposure.
    # Scale each RGB equation by its observed oxide count to avoid favoring the brightest channel.
    basis = substrate / oxide[:, None]
    column_scale = np.linalg.norm(basis, axis=0)
    design = basis / column_scale
    curvature = np.diff(np.eye(len(bands)), n=2, axis=0)
    fitted = lsq_linear(np.vstack((design, .2*curvature)), np.r_[np.ones(3), np.zeros(len(bands)-2)],
                        bounds=(0, np.inf)).x
    predicted_oxide = design @ fitted
    # Calibrate the oxide-constrained band weights against the earlier aperture regression.
    # This still uses one common nonnegative set of weights for both layers and all channels.
    film = (design[None, :, :]*(contrast[:, None, :] - prior_contrast[:, :, None])).reshape(6, -1)
    calibrated = lsq_linear(np.vstack((100*design, film, .2*curvature)),
                            np.r_[np.full(3, 100.), np.zeros(6+len(bands)-2)], bounds=(0, np.inf)).x
    checks = []
    for level, spectrum in enumerate(contrast, 1):
        for channel, row in zip("RGB", design, strict=True):
            quantity = row*spectrum
            minimum = linprog(quantity, A_eq=design, b_eq=np.ones(3), bounds=(0, None), method="highs")
            maximum = linprog(-quantity, A_eq=design, b_eq=np.ones(3), bounds=(0, None), method="highs")
            checks.append(dict(layer=level, channel=channel,
                               smooth_proxy_pct=float(quantity @ fitted / (row @ fitted)),
                               dec11_calibrated_pct=float(quantity @ calibrated / (row @ calibrated)),
                               oxide_matched_min_pct=float(minimum.fun) if minimum.success else None,
                               oxide_matched_max_pct=float(-maximum.fun) if maximum.success else None))
    return dict(bands_nm=bands, rank=int(np.linalg.matrix_rank(design)),
                smooth_oxide_residual_dn=((predicted_oxide-1)*oxide).tolist(),
                dec11_calibrated_oxide_residual_dn=((design @ calibrated-1)*oxide).tolist(), cases=checks)


def plot_broadband(output, observed, prediction):
    plt = pyplot()
    residual = np.sqrt(np.mean((prediction-observed)**2, axis=2))
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5), layout="constrained")
    for axis, image, title in zip(axes[:2], (observed, prediction), ("Measured broadband", "Predicted broadband"),
                                  strict=True):
        axis.imshow(np.clip(image/255, 0, 1))
        axis.set(title=title, xticks=[], yticks=[])
    color = axes[2].imshow(residual, cmap="magma", vmin=0, vmax=8)
    axes[2].set(title="RGB RMS residual", xticks=[], yticks=[])
    fig.colorbar(color, ax=axes[2], shrink=.7, label="Camera DN")
    fig.suptitle("WSe₂ and SiO₂ at 50× · broadband · 2.4 mm iris")
    fig.savefig(output / "broadband-layer-render-50x.png", dpi=170)
    plt.close(fig)


def plot_narrowband(output, spectral):
    plt = pyplot()
    fig, axes = plt.subplots(3, len(spectral), figsize=(17, 6), layout="constrained")
    for i, record in enumerate(spectral):
        measured, predicted = record["measured"], record["predicted"]
        bounds = np.nanpercentile(measured, [1, 99])
        day = record["date"][-2:]
        axes[0, i].set_title(f"{record['band']} nm · {record['channel']}\nDec {day}")
        for j, image in enumerate((measured, predicted, predicted-measured)):
            axis = axes[j, i]
            view = axis.imshow(image, cmap="RdBu_r" if j == 2 else "gray",
                               vmin=-8 if j == 2 else bounds[0], vmax=8 if j == 2 else bounds[1])
            axis.set(xticks=[], yticks=[])
    for axis, label in zip(axes[:, 0], ("Measured return", "Predicted return", "Residual"), strict=True):
        axis.set_ylabel(label)
    fig.colorbar(view, ax=axes[-1], shrink=.6, label="Predicted − measured (DN)")
    fig.savefig(output / "narrowband-image-predictions-50x.png", dpi=170)
    plt.close(fig)


def export_broadband(output, observed, predicted):
    plot_broadband(output, observed, predicted)
    path = output / "predicted-broadband-layer-render-50x.png"
    temporary = path.with_suffix(".tmp")
    write_png(temporary, np.rint(np.clip(np.nan_to_num(predicted), 0, 255)*257).astype(np.uint16))
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("terrace_comparison", type=Path)
    parser.add_argument("spectra", type=Path)
    args = parser.parse_args()
    output = args.output
    observed = read_image(output / "broadband-average-50x.png").astype(np.float32)/257
    manifest = load(output / "broadband-average-50x.json")
    labels, proof = geometry(args.history, observed)
    rows = []
    run, models, oxide, good, thick, metadata = broadband(args.history, output, observed, labels, manifest, rows)
    transfer = {int(row["wavelength_nm"]): (row["channel"], float(row["local_pct"]))
                for row in read_csv(args.terrace_comparison) if row["region"] == "1L-seeded"}
    crop = manifest["crop_xyxy"]
    spectral = narrowband(args.history, run, labels, crop, transfer, rows,
                          {"440nm", "480nm", "520nm", "560nm", "600nm"})
    previous = history_path(args.history, "2026-12-16/research/winter-2026/filter_reflectance_50x_20261216_175452_349034_e96d0d")
    anchor, = previous.glob("unfiltered-end-*/light-wb0-30000/frame-01.tif")
    reference = np.rint(observed).astype(np.uint8)
    registration = register_views(reference, read_image(anchor), np.full(labels.shape, 255, np.uint8), {},
                                  exclude_bottom=0)
    if (registration is None or registration["inliers"] < 20 or registration["inlier_rmse_target_px"] > 1.5
            or not .97 <= registration["pixel_scale_relative_to_reference"] <= 1.03):
        raise ValueError(f"Unverified December 16 registration: {registration}")
    spectral += narrowband(args.history, previous, labels, crop, transfer, rows,
                           {"460nm", "500nm", "620nm"}, np.asarray(registration["matrix_reference_to_target"]))
    spectral.sort(key=lambda item: item["band"])
    texture = transfer_oxide_texture(observed, oxide, labels, spectral)
    textured = models["Best"] * texture
    scores(rows, "Broadband", "Empirical iris + edges + oxide texture", observed, textured, labels, regions(labels), good)
    metadata["broadband_oxide_texture_selected"] = bool(
        rms(np.where(good, textured-observed, np.nan)) < rms(np.where(good, models["Best"]-observed, np.nan)))
    if metadata["broadband_oxide_texture_selected"]:
        models["Best"] = textured
    published = load(output / "model-iteration-predictions.json")
    prior = np.asarray(published["models"]["Empirical linear"]["broadband_prediction_pct"][-1])
    radiometry = spectral_mixing(spectral, transfer, read_csv(args.spectra), np.median(oxide, axis=(0, 1)), prior)
    for metric, name in (("smooth_proxy_pct", "Eight-band spectral mixing"),
                         ("dec11_calibrated_pct", "Eight-band mixing + Dec11 calibration")):
        integrated = np.array([item[metric] for item in radiometry["cases"]]).reshape(2, 3)
        prediction = render(oxide, labels, np.r_[1 + integrated/100, thick])
        scores(rows, "Broadband", name, observed, prediction, labels, regions(labels), good)
    predicted = models["Best"]
    export_broadband(output, observed, predicted)
    plot_narrowband(output, spectral)
    write_rows(output / "image-prediction-scores.csv", rows)
    write_json(output / "image-prediction-50x.json", dict(
        geometry=proof, december_16_registration=registration, crop=crop,
        uncovered_pixels=int((labels == 255).sum()), unpredicted_pixels=int((~np.isfinite(predicted).all(axis=2)).sum()),
        oxide_median_dn=np.median(oxide, axis=(0, 1)).tolist(), **metadata,
        eight_band_broadband_proxy=radiometry,
        narrowband=[{key: value for key, value in item.items() if key not in ("measured", "predicted", "oxide_texture")}
                    for item in spectral]))
    print(metadata)


if __name__ == "__main__":
    main()
