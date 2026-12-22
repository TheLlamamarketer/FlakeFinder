"""Publish the December 21 audit without fitting any new optical model."""

import argparse
import ast
import base64
import json
from pathlib import Path
import zlib

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.imaging.images import write_json
from flakefinder.optics.fresnel import wse2_on_oxide
from flakefinder.optics.prepare import write_rows
from tools.lab.dec21_aperture_models import NAMES, TRAIN, annotated_edges, common_geometry, inputs, measure, profiles
from tools.lab.dec21_aperture_recheck import broadband_transfer
from tools.lab.dec21_color_physics import read_csv
from tools.lab.dec21_diffraction_replay import X, diffraction_basis, diffraction_curve
from tools.lab.dec21_fringe_audit import broadband_geometry, gold_profiles, terrace_profiles
from tools.lab.dec21_image_prediction import geometry, regions, spatial_folds
from tools.lab.dec21_model_iterations import FAMILIES, PARAMETERS, PlanarModel
from tools.lab.dec21_narrowband_audit import audit_narrowband, finite


def published_predictions(root):
    stored = json.loads((root / "dec21-aperture-ladder/aperture-model-validation.json").read_bytes())
    rows = []
    for i, case in enumerate(stored["cases"]):
        for model, result in case["predicted_rgb_contrast_pct"].items():
            for layer in (1, 2):
                for c, channel in enumerate("RGB"):
                    observed = case["measured_rgb_contrast_pct"][layer-1][c]
                    predicted = result[layer-1][c]
                    split = "clipped/unscored" if observed is None else (
                        "fixed forward comparator" if model == "Nominal 90 nm" else
                        "fit" if TRAIN[i] else "retrospective holdout")
                    rows.append(dict(task="interior relative RGB", model=model, aperture=case["iris"],
                                     layer=layer, channel=channel, split=split, measured=observed,
                                     predicted=predicted, predicted_minus_measured=predicted-observed if
                                     observed is not None else None, units="percentage points"))
    narrow_rows = read_csv(root / "dec21-physics-final/narrowband.csv")
    bands = np.array([int(r["wavelength_nm"]) for r in narrow_rows])
    iris = np.array([float(case["iris"].split()[0]) for case in stored["cases"]])
    spectral = PlanarModel(bands, iris, read_csv(root / "dec21-spectrum/spectra.csv"))
    for name, params in (("Nominal 90 nm", {}), ("Layer-specific dielectric", stored["dielectric_parameters"])):
        values, _ = spectral.predict(params)
        for row, prediction in zip(narrow_rows, values, strict=True):
            measured = float(row["measured_1l_pct"])
            rows.append(dict(task="monolayer narrowband contrast", model=name, aperture="2.4 mm", layer=1,
                             channel=row["channel"], wavelength_nm=row["wavelength_nm"],
                             split="used in historical dielectric fit" if params else "fixed forward comparator",
                             measured=measured, predicted=float(prediction),
                             predicted_minus_measured=float(prediction-measured), units="percentage points"))
    return rows, stored, bands.tolist()


def falsification(fits):
    waves = np.arange(.400, .701, .002)
    cones = np.linspace(0, .60, 13)
    rows = []
    for row in fits:
        if (row["wavelength_nm"] is None or not row["preferred_channel"] or row["region"] not in ("A", "B", "1L")
                or row["zero_origin_contrast_pct"] is None):
            continue
        wave = row["wavelength_nm"]/1000
        band = wave+np.linspace(-.01, .01, 11)
        for layer in ((1,) if row["region"] == "1L" else (1, 2)):
            # A nonnegative spectral and angular mixture lies between the extrema of
            # the pointwise film/oxide ratios. No throughput estimate is used in this bound.
            point = [100*(abs(wse2_on_oxide(w, layer, transverse_na=na, polarization=pol)/
                              wse2_on_oxide(w, 0, transverse_na=na, polarization=pol))**2-1)
                     for w in band for na in cones for pol in ("s", "p")]
            normal = 100*(abs(wse2_on_oxide(wave, layer)/wse2_on_oxide(wave, 0))**2-1)
            measured = row["zero_origin_contrast_pct"]
            local = row["archived_local_oxide_contrast_pct"]
            ref_rate = row["oxide_rate_dn_per_ms"]
            time = row["display_exposure_ms"]
            # If only the material/oxide offset mismatch explains the residual,
            # this is the additional material pedestal at the display exposure.
            offset = (measured-normal)*ref_rate*time/100 if time is not None else None
            rows.append(dict(day=row["day"], run=row["run"], attempt=row["attempt"], region=row["region"],
                             layer_hypothesis=layer, channel=row["channel"], wavelength_nm=row["wavelength_nm"],
                             measured_far_pct=measured, measured_local_pct=local, nominal_normal_pct=normal,
                             nominal_passband_cone_min_pct=min(point), nominal_passband_cone_max_pct=max(point),
                             signed_residual_pp=normal-measured, required_differential_offset_dn=offset,
                             observed_free_intercept_material_dn=row["free_intercept_material_dn"],
                             observed_free_intercept_oxide_dn=row["free_intercept_oxide_dn"],
                             offset_2dn_sensitivity_pp=(row["display_minus_2dn_contrast_pct"]-row["display_raw_contrast_pct"]
                                                      if None not in (row["display_minus_2dn_contrast_pct"],
                                                                      row["display_raw_contrast_pct"]) else None)))
    envelope = []
    for layer in (1, 2):
        point = [100*(abs(wse2_on_oxide(w, layer, transverse_na=na, polarization=pol)/
                          wse2_on_oxide(w, 0, transverse_na=na, polarization=pol))**2-1)
                 for w in waves for na in cones for pol in ("s", "p")]
        envelope.append(dict(layer=layer, minimum_pp=min(point), maximum_pp=max(point)))
    return rows, envelope


def noise_rows(cache):
    rows = []
    lookup = {}
    for row in read_csv(Path("results/2026-12-16/terrace-contrasts.csv")):
        if row["region"] not in ("right oxide", "0L", "1L eroded mask", "2L eroded mask"):
            continue
        key = (row["source"], row["iris_mm"], row["exposure_ms"], row["wb_rgb"])
        lookup.setdefault(key, {})[row["region"]] = row
    for (source, iris, exposure, wb), group in lookup.items():
        if "right oxide" not in group:
            continue
        reference = np.array(json.loads(group["right oxide"]["rgb_dn"]))
        for a, b in (("right oxide", "1L eroded mask"), ("1L eroded mask", "2L eroded mask")):
            if a not in group or b not in group:
                continue
            lower, upper = group[a], group[b]
            contrast = np.subtract(json.loads(upper["contrast_rgb_pct"]), json.loads(lower["contrast_rgb_pct"]))
            covariance = (np.array(json.loads(lower["spatial_covariance_pp2"])) +
                          np.array(json.loads(upper["spatial_covariance_pp2"])))/2
            sky = np.sqrt(np.diag(np.array(json.loads(group["right oxide"]["spatial_covariance_pp2"]))))
            if not lower["paired_noise_pct"] or not upper["paired_noise_pct"]:
                continue
            pixel_noise = [np.array(json.loads(r["paired_noise_pct"]))*json.loads(r["rgb_dn"])/reference for r in (lower, upper)]
            clip = np.maximum(json.loads(lower["clipped_rgb_fraction"]), json.loads(upper["clipped_rgb_fraction"]))
            for c, channel in enumerate("RGB"):
                spatial = np.sqrt(covariance[c, c])
                temporal = np.hypot(pixel_noise[0][c], pixel_noise[1][c])/np.sqrt(2)
                rows.append(dict(objective=20, site=source, iris_mm=iris, exposure_ms=exposure,
                                 wb_rgb=wb, lower=a, upper=b, channel=channel, signed_gap=contrast[c],
                                 pooled_temporal_noise=temporal, pooled_spatial_noise=spatial,
                                 bare_oxide_spatial_noise=sky[c], units="pp relative to reference oxide",
                                 temporal_cnr=abs(contrast[c])/temporal if temporal>0 and clip[c]==0 else None,
                                 spatial_cnr=abs(contrast[c])/spatial if spatial>0 and clip[c]==0 else None,
                                 clipping_fraction=clip[c], evidence="annotated provisional terrace"))
    lookup = {}
    for row in read_csv(cache / "dec11-review/dec11-wse2-interior.csv"):
        lookup.setdefault((row["site"], row["step"], row["aperture_mm"], row["exposure_us"]), {})[int(row["layer"])] = row
    for (site, step, iris, exposure), group in lookup.items():
        if set(group) != {0, 1, 2}:
            continue
        for a, b in ((0, 1), (1, 2)):
            first, second = group[a], group[b]
            array = lambda value: np.asarray(ast.literal_eval(value.replace("nan", "None")), dtype=float)
            delta = array(second["rgb_mean_dn"])-array(first["rgb_mean_dn"])
            for c, channel in enumerate("RGB"):
                if not np.isfinite(delta[c]):  # archived clipped channel
                    continue
                ds = [np.diag(array(r["spatial_patch_covariance_dn2"]))[c] for r in (first, second)]
                dt = [np.diag(array(r["rgb_temporal_covariance_dn2"]))[c] for r in (first, second)]
                oxide = np.sqrt(np.diag(array(group[0]["spatial_patch_covariance_dn2"]))[c])
                temporal, spatial = np.sqrt(np.mean(dt)), np.sqrt(np.mean(ds))
                rows.append(dict(objective=50, site=f"{site}/{step}", iris_mm=iris, exposure_ms=float(exposure)/1000,
                                 wb_rgb="[234, 100, 73]", lower=a, upper=b, channel=channel, signed_gap=delta[c],
                                 pooled_temporal_noise=temporal, pooled_spatial_noise=spatial,
                                 bare_oxide_spatial_noise=oxide, units="DN", temporal_cnr=abs(delta[c])/temporal if temporal>0 else None,
                                 spatial_cnr=abs(delta[c])/spatial if spatial>0 else None,
                                 clipping_fraction=max(ast.literal_eval(r["clip_255"])[c] for r in (first, second)),
                                 evidence="three visually assigned patches per class; spatial variance of patch means"))
    cross_objective = read_csv(Path("results/calibration/2026-12-02_offline_analysis/contrast-by-objective/matched-rgb-contrast.csv"))
    groups = {}
    for row in cross_objective:
        groups.setdefault((row["dataset"], row["channel"]), {})[row["region"]] = row
    for (dataset, channel), group in groups.items():
        if not {"A", "B"} <= set(group):
            continue
        a, b = [group[k] for k in ("A", "B")]
        gap = float(b["contrast_pct"])-float(a["contrast_pct"])
        temporal = np.hypot(float(a["single_pixel_temporal_sd_pp"] or "nan"),
                            float(b["single_pixel_temporal_sd_pp"] or "nan"))/np.sqrt(2)
        repeat = np.hypot(float(a["roi_frame_sd_pp"] or "nan"), float(b["roi_frame_sd_pp"] or "nan"))/np.sqrt(2)
        rows.append(dict(objective=int(dataset.split("x")[0]), site=dataset, lower="A", upper="B", channel=channel,
                         signed_gap=gap, pooled_temporal_noise=finite(temporal), roi_frame_repeat_noise=finite(repeat),
                         temporal_cnr=abs(gap)/temporal if temporal>0 else None,
                         units="pp relative to reference oxide",
                         evidence="historical matched regions; provisional labels; spatial noise unavailable"))
    return rows


def packed_mask(mask):
    flat = np.packbits(mask.ravel())
    return dict(shape=list(mask.shape), base64_zlib_packbits_msb=base64.b64encode(zlib.compress(flat.tobytes())).decode())


def masks_for_replay(history, cache, source_figure, records, previous):
    labels = common_geometry(history, source_figure, records)
    oxide, _, _ = measure(records, labels)
    edges, pairs = annotated_edges(cache / "dec11-review")
    values = np.array([profiles(r["average"], edges, r["registration"], r["clipped"]) for r in records])
    held = np.isin([edge.name for edge in edges], ["P3", "P6", "B3", "B6", "R3"])
    valid = (abs(X) <= 17)[None, None, :, None] & np.isfinite(values)
    training = valid & TRAIN[:, None, None, None] & ~held[None, :, None, None]
    validation = valid & (~TRAIN[:, None, None, None] | held[None, :, None, None])
    folds = spatial_folds(labels.shape)

    acceptable = labels <= 2
    edge = cv2.dilate(labels, np.ones((3, 3), np.uint8)) != cv2.erode(labels, np.ones((3, 3), np.uint8))
    edge = (distance_transform_edt(~edge) <= 12) & (distance_transform_edt(acceptable) > 18)
    interior = np.logical_or.reduce(regions(labels)[1:3])
    masks = []
    for i, record in enumerate(records):
        samples = ~record["invalid"] & np.isfinite(oxide[i])
        masks.append(dict(visit=NAMES[i], selected_frames=[f["path"] for f in record["selected"]],
                          oxide_fit=packed_mask(regions(labels)[0][..., None] & (folds == 0)[..., None] & samples),
                          edge_evaluation=packed_mask(samples & (folds != 0)[..., None] & edge[..., None]),
                          interior_evaluation=packed_mask(samples & (folds != 0)[..., None] & interior[..., None])))
    from flakefinder.optics.research_physical import FIT_FILE

    optical = json.loads(FIT_FILE.read_bytes())
    heights = np.array([row["selected_z"]-row["focus"] for row in records])
    iris = np.array([row["iris"] for row in records])
    normals = np.array([edge.normal_xy for edge in edges])
    basis = diffraction_basis(previous["pupil"], heights, iris, normals, optical["matrix"])
    plateau = 1+values[:, :, X >= 19].mean(axis=-2)/100
    phase = np.asarray(previous["phase_rad"])
    shift = previous["contour_offset_px"]
    phase_only = 100*(diffraction_curve(basis, plateau, phase, pairs, shift=shift)-
                      diffraction_curve(basis, plateau, np.zeros_like(phase), pairs, shift=shift))
    baseline = 100*(plateau-1)[:, :, None, :]
    x = X[None, None, :, None]

    def residual(p):
        prediction = baseline*ndtr((x-p[1])/p[0]) + p[2]*phase_only
        return (prediction-values)[training]

    low, high = [.5, -6., 0.], [12., 6., 1.5]
    fitted = least_squares(residual, [2., 0., .8], bounds=(low, high), loss="soft_l1").x
    return dict(order=list(NAMES), profile_x_px=X.tolist(), profile_edges=[edge.name for edge in edges],
                profile_pairs=pairs.tolist(), channel_order="RGB", profile_fit=packed_mask(training),
                profile_validation=packed_mask(validation), conditional_1l_2l=packed_mask(np.all(pairs == [1, 2], axis=1)),
                repeat_masks=masks, broadband_color_fit_visits=TRAIN.tolist(),
                recovered_historical_gaussian_phase_fit=dict(
                    order=["gaussian_width_px", "contour_origin_px", "phase_contribution_scale"],
                    values=fitted.tolist(), lower=low, upper=high))


def existing_controls(cache):
    rows = []
    for row in read_csv(cache / "dec21-spectrum/oxide-controls.csv"):
        rows.append(dict(role="oxide spatial/repeat control", source=row["control"], channel=row["channel"],
                         measured=row["native_spread_pp"], corrected_observed=row["same_site_corrected_spread_pp"],
                         transferred_flat_observed=row["transferred_1s_spread_pp"],
                         units="P95-P5 percentage points", recorded_clip_pct=row["max_clip_pct"],
                         qualification="Measured blank flat; same-site correction"))
    for row in read_csv(cache / "dec21-spectrum/fixed-stack-baseline.csv"):
        if "gold" not in str(row).lower():
            continue
        rows.append(dict(role="gold spectral fixed-stack comparator", source=row["run"],
                         wavelength_nm=row["nominal_nm"], channel=row.get("channel"),
                         measured=row.get("measured_pct"), predicted=row.get("predicted_pct"),
                         predicted_minus_measured=-float(row["measured_minus_predicted_pp"]),
                         units="contrast percent", qualification="Different specimen and stack; no response calibration"))
    for row in read_csv(cache / "dec21-terraces/440nm-7s-registration.csv"):
        rows.append(dict(role="Dec 17 WSe2 standalone 7 s 440 nm", source=row["frame"], region=row["region"],
                         channel=row["channel"], wavelength_nm=440, measured=row["contrast_pct"],
                         units="contrast percent", recorded_clip_pct=row["clip_pct"], phase_response=row["phase_response"],
                         dx_px=row["dx_px"], dy_px=row["dy_px"], qualification="historical ROI transfer; excluded from fits"))
    return rows


def compact_fringe_rows(long_rows):
    results = {}
    for row in long_rows:
        common = {key: value for key, value in row.items()
                  if key not in ("metric", "measured", "predicted", "signed_residual", "diagnostic_normal_shift_px")}
        key = tuple(str(value) for value in common.values())
        result = results.setdefault(key, common)
        for field in ("measured", "predicted", "signed_residual"):
            if row[field] is not None:
                result[f"{field}_{row['metric']}"] = finite(row[field])
        if row.get("diagnostic_normal_shift_px") is not None:
            result["diagnostic_normal_shift_px"] = row["diagnostic_normal_shift_px"]
    return list(results.values())


def transfer_report(history, figure, validation_masks):
    measured, predicted, valid, model, rms_values = broadband_transfer(history, inputs(history), figure)
    folds = spatial_folds(measured.shape[:2])
    yy, xx = np.indices(folds.shape)
    tiles = (yy//128)*100+xx//128
    rows = []
    for tile in np.unique(tiles):
        area = tiles == tile
        fold = int(folds[area][0])
        for c, channel in enumerate("RGB"):
            keep = area & valid[..., c]
            if not keep.any():
                continue
            observed = measured[..., c][keep]
            forecast = predicted[..., c][keep]
            actual_mean = float(observed.mean(dtype=np.float64))
            predicted_mean = float(forecast.mean(dtype=np.float64))
            rows.append(dict(task="registered photograph transfer", model=model, aperture="2.4 mm", channel=channel,
                             tile_y=int(tile//100), tile_x=int(tile%100), pixels=int(keep.sum()),
                             split={0: "calibration tile", 1: "model-selection tile"}.get(fold, "validation tile"),
                             measured=actual_mean, predicted=predicted_mean,
                             predicted_minus_measured=predicted_mean-actual_mean,
                             tile_rms_dn=float(np.sqrt(np.mean((forecast-observed)**2))), units="DN"))
    dec17_labels, _ = geometry(history, measured)
    validation_masks["photograph_transfer"] = dict(
        oxide_fit=packed_mask(regions(dec17_labels)[0] & (folds == 0) & valid.all(axis=2)),
        color_calibration=packed_mask((folds == 0) & valid.all(axis=2)),
        model_selection=packed_mask(valid & (folds == 1)[..., None]),
        evaluation=packed_mask(valid & (folds >= 2)[..., None]), transfer_RMS_DN=rms_values,
        scope="Pixel-level spatial holdout; target and reference images show the same physical terrace")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cached-narrowband", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    local = read_csv(args.cache / "dec21-terraces/exposure-and-region-contrast.csv")
    titles = ("narrowband-attempts", "narrowband-exposures", "narrowband-fits")
    if args.cached_narrowband:
        rows = [read_csv(args.cached_narrowband / f"{title}.csv") for title in titles]
        fits = []
        for r in rows[-1]:
            item = dict(r)
            for name in ("wavelength_nm", "zero_origin_contrast_pct", "archived_local_oxide_contrast_pct",
                         "oxide_rate_dn_per_ms", "display_exposure_ms", "free_intercept_material_dn",
                         "free_intercept_oxide_dn", "display_minus_2dn_contrast_pct", "display_raw_contrast_pct"):
                item[name] = float(r[name]) if r[name] else None
            item["preferred_channel"] = r["preferred_channel"] == "True"
            fits.append(item)
    else:
        rows = audit_narrowband(args.history, local)
        fits = rows[-1]
    for title, table in zip(titles, rows, strict=True):
        write_rows(args.output / f"{title}.csv", table)
    optical, previous, wavelength_fit = published_predictions(args.cache)
    check, envelope = falsification(fits)
    write_rows(args.output / "spectral-sensitivity.csv", check)
    write_rows(args.output / "controls.csv", existing_controls(args.cache))
    write_rows(args.output / "layer-separability.csv", noise_rows(args.cache))
    print("Exposure, color, camera and layer tables written", flush=True)
    gold, gold_rejected = gold_profiles(args.history, args.cache)
    figure = args.output.parent / "broadband-average-50x.png"
    terrace, terrace_rejected = terrace_profiles(args.history, args.cache, fits, figure)
    broadband, records = broadband_geometry(args.history, args.cache)
    write_rows(args.output / "fringe-metrics.csv", compact_fringe_rows(gold+terrace+broadband))
    print("Fringe rows", len(gold), len(terrace), len(broadband), flush=True)
    masks = masks_for_replay(args.history, args.cache, figure, records, previous)
    optical.extend(transfer_report(args.history, figure, masks))
    write_rows(args.output / "published-predictions.csv", optical)
    parameters = {name: dict(start=PARAMETERS[name][0], lower=PARAMETERS[name][1], upper=PARAMETERS[name][2])
                  for name in FAMILIES["Layer-specific dielectric"]}
    source = PlanarModel(np.asarray(wavelength_fit), np.array([2.4]), read_csv(args.cache / "dec21-spectrum/spectra.csv"))
    matrix = source.throughput.T * source.reflectance({})[0, :, 0]
    signature = {}
    for label in ("540nm", "560nm", "580nm"):
        samples = [r for r in rows[1] if r["nominal_label"] == label and "154859" in r["run"] and
                   r["region"].startswith("substrate") and str(r["return_holdout"]) == "False"]
        counts = np.array([np.mean([float(r["mean_dn"]) for r in samples if r["channel"] == c]) for c in "RGB"])
        signature[label] = (counts/counts[1]).tolist()
    write_json(args.output / "fit-and-validation.json", dict(
        prior_replay=previous, dielectric_parameter_bounds=parameters, dielectric_fit_wavelengths_nm=wavelength_fit,
        historical_phase_bounds_rad=[-1.5, 1.5], historical_contour_bounds_px=[-7, 7],
        broadband_diffraction_replay_masks=masks, rejected_gold_visits=gold_rejected,
        rejected_terrace_visits=terrace_rejected, nominal_400_to_700nm_envelope=envelope,
        monolayer_oxide_RGB_over_G_signature=signature,
        nominal_envelope_grid=dict(wavelength_nm=[400, 700, 2], transverse_na=[0, .60, .05], polarizations=["s", "p"]),
        spectral_response_identifiability=dict(
            historical_oxide_DN_per_ms_matrix_RGB_by_band=matrix.tolist(), rank=int(np.linalg.matrix_rank(matrix)),
            band_weight_dimensions=len(wavelength_fit), null_space_dimensions=len(wavelength_fit)-int(np.linalg.matrix_rank(matrix)),
            interpretation="Only a product of lamp, filter, instrument, camera and oxide is observed. "
            "Three broadband oxide channels cannot uniquely determine eight passband weights."),
        protected_fields=["verified-mono-20261216-124602", "WSe2 monolayer 50x 2.4 mm - 154859"],
        legacy_model_audit="December 17 monolayer was used in historical optical spectral fitting. No new fits or detector "
        "thresholds use either field. The independent December 16 monolayer remains a detector holdout.",
        scope="No new dielectric fit. Nominal RGB wavelength shortcuts are replayed as historical diagnostics only."))


if __name__ == "__main__":
    main()
