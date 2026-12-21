"""Replay same-height aperture averages, thin-film color, and diffraction."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.imaging.images import read_image, write_json, write_png
from flakefinder.optics.edge_profiles import Edge, sample
from flakefinder.optics.research_physical import FIT_FILE
from tools.lab.dec21_aperture_recheck import edge_texture, image_stack, inputs, peak_to_trough
from tools.lab.dec21_broadband_50x import load
from tools.lab.dec21_color_physics import read_csv
from tools.lab.dec21_diffraction_replay import X, diffraction_basis, diffraction_curve, propagated_rgb
from tools.lab.dec21_image_prediction import background, geometry, regions, rms, spatial_folds
from tools.lab.dec21_model_iterations import PlanarModel, aperture_regression, fit


NAMES = ("1.2 mm", "1.2 mm repeat", "2.0 mm", "2.4 mm", "4.0 mm", "8.5 mm")
TRAIN = np.array([True, False, True, False, False, False])


def register_crop(reference, image, window):
    offset, quality = cv2.phaseCorrelate(reference.copy(), edge_texture(image), window)
    if quality < .2 or np.linalg.norm(offset) > 6:
        raise ValueError(f"Unverified aperture registration: {offset}, correlation {quality:g}")
    return np.asarray(offset)


def average_records(records, output):
    wide = records[-1]
    source = next(frame for frame in wide["frames"] if frame["path"] == "roi_0024.tif")
    anchor = edge_texture(image_stack(wide["folder"], [source], crop=wide["crop"])[0])
    window = cv2.createHanningWindow(anchor.shape[::-1], cv2.CV_32F)
    for row, title in zip(records, NAMES, strict=True):
        key = "z_um" if row["is_stack"] else "z_before_um"
        z = min((frame[key] for frame in row["frames"]), key=lambda value: abs(value-row["focus"]))
        chosen = [f for f in row["frames"] if abs(f[key]-z) < 1e-6]
        stack = image_stack(row["folder"], chosen, crop=row["crop"])
        offsets = np.array([register_crop(anchor, image, window) for image in stack])
        center = offsets.mean(axis=0)
        # Preserve native sample values when combining repeat exposures at the same height.
        if np.max(np.linalg.norm(offsets-center, axis=1)) > .5:
            raise ValueError(f"Native repeat grid differs at {title}: {offsets}")
        native = stack.mean(axis=0)
        path = output / f"{title.replace(' ', '-')}-average.png"
        temporary = path.with_suffix(".tmp")
        write_png(temporary, np.rint(native*257).astype(np.uint16))
        temporary.replace(path)
        row.update(average=native, clipped=(stack >= 250).any(axis=0), selected_z=z,
                   repeat_offsets=offsets, registration=center, selected=chosen)


def common_geometry(history, measurement, records):
    observed = read_image(measurement).astype(np.float32)/257
    labels, _ = geometry(history, observed)
    target = np.rint(records[-1]["average"]).astype(np.uint8)
    proof = register_views(np.rint(observed).astype(np.uint8), target, np.full(labels.shape, 255, np.uint8), {},
                           exclude_bottom=0)
    if (proof is None or proof["inliers"] < 15 or proof["inlier_rmse_target_px"] > 1.5
            or not .97 <= proof["pixel_scale_relative_to_reference"] <= 1.03):
        raise ValueError(f"Unverified December 17 annotation transfer: {proof}")
    matrix = np.asarray(proof["matrix_reference_to_target"])
    matrix[:, 2] -= records[-1]["registration"]
    return cv2.warpAffine(labels, matrix, target.shape[1::-1], flags=cv2.INTER_NEAREST, borderValue=255)


def measure(records, labels):
    oxide = []
    contrasts = []
    fractions = []
    folds = spatial_folds(labels.shape)
    for row in records:
        def warp(image, interpolation):
            matrix = np.column_stack((np.eye(2), row["registration"]))
            return cv2.warpAffine(image, matrix, labels.shape[::-1],
                                  flags=interpolation | cv2.WARP_INVERSE_MAP)

        row["image"] = warp(row["average"], cv2.INTER_LINEAR)
        row["invalid"] = warp(row["clipped"].astype(np.float32), cv2.INTER_LINEAR) > 0
        edge = np.indices(labels.shape)
        border = (edge < 6).any(axis=0) | (edge >= np.array(labels.shape)[:, None, None]-6).any(axis=0)
        row["invalid"] |= border[..., None]
        masks = [mask & ~border for mask in regions(labels)]
        oxide_channels = []
        layer_contrast = []
        support = []
        for c in range(3):
            image = row["image"][..., c:c+1]
            good = ~row["invalid"][..., c]
            valid = [float(good[m].mean()) for m in masks[:3]]
            if min(valid) < .99:
                # Mask this channel for the interior fit. Keep valid edge pixels for the diagnostic.
                oxide_channels.append(np.full(labels.shape, np.nan))
                layer_contrast.append([np.nan, np.nan])
                support.append(np.nan)
                continue
            surface, _, _ = background(image, masks[0] & good & (folds == 0), None,
                                       (folds+edge[1]//64)%5)
            map_dn = surface[..., 0]
            oxide_channels.append(map_dn)
            layer_contrast.append([100*(np.mean((image[..., 0]/map_dn)[m&good])-1) for m in masks[1:3]])
            support.append(float(np.median(map_dn)/row["exposure_ms"]))
        oxide.append(np.stack(oxide_channels, axis=2))
        contrasts.append(np.array(layer_contrast).T)
        fractions.append(support)
    return np.array(oxide), np.array(contrasts), np.array(fractions)


def material_models(inputs_dir, records, measured):
    narrow_rows = read_csv(inputs_dir / "dec21-physics-final/narrowband.csv")
    wave = np.array([int(r["wavelength_nm"]) for r in narrow_rows])
    narrow = np.array([float(r["measured_1l_pct"]) for r in narrow_rows])
    irises = np.array([row["iris"] for row in records])
    stack = PlanarModel(wave, irises, read_csv(inputs_dir / "dec21-spectrum/spectra.csv"))
    stack.check()
    _, dielectric, parameters, _ = fit("Layer-specific dielectric", stack, wave, narrow, irises, measured,
                                       np.ones(len(wave), bool), TRAIN, np.random.default_rng(20261221))
    _, nominal = stack.predict({})
    empirical = aperture_regression(irises, TRAIN, measured)
    return stack, parameters, {"Nominal 90 nm": nominal, "Layer-specific dielectric": dielectric,
                               "Empirical log iris": empirical}


def annotated_edges(review):
    annotation = load(review / "diffraction/multilayer-boundary/manual-edges.json")
    orientation = {row["segment"]: row for row in read_csv(review / "dec11-wse2-layer-sides.csv")}
    edges = []
    pairs = []
    for stroke in annotation["strokes"]:
        side = orientation[stroke["id"]]
        lower, upper = sorted(int(side[f"{s}_normal_layer"][0]) for s in ("positive", "negative"))
        if upper > 2:
            continue
        direction = 1 if int(side["positive_normal_layer"][0]) == upper else -1
        edges.append(Edge(stroke["short"], tuple(stroke["center"]), tuple(stroke["tangent"]),
                          tuple(direction*np.asarray(stroke["normal"])), min(16., stroke["half_length"]*.6)))
        pairs.append((lower, upper))
    return edges, np.array(pairs)


def profiles(image, edges, offsets=(0., 0.), clipping=None):
    traces = []
    for edge in edges:
        moved = Edge(edge.name, tuple(np.asarray(edge.center_xy)+offsets), edge.tangent_xy, edge.normal_xy,
                     edge.half_length_px)
        if clipping is None:
            trace, _, bad = sample(image, moved, X, point_clipping=True)
        else:
            trace, _ = sample(image, moved, X)
            bad = sample(clipping.astype(np.float32), moved, X)[0] > 0
        traces.append(np.where(bad, np.nan, trace))
    trace = np.array(traces)
    tails = np.mean(trace[:, X <= -19], axis=1)
    return 100*(trace/np.where(tails > 5, tails, np.nan)[:, None, :]-1)


def fit_abbe(records, edges, pairs, observed):
    irises = np.array([row["iris"] for row in records])
    heights = np.array([row["selected_z"]-row["focus"] for row in records])
    optics = load(FIT_FILE)
    settings = optics["parameters"] | {"na": .52, "fill_2mm": .55, "focus_um": -1.}
    norms = np.array([edge.normal_xy for edge in edges])
    basis = diffraction_basis(settings, heights, irises, norms, optics["matrix"])
    plateau = 1+observed[:, :, X >= 19].mean(axis=-2)/100
    hold_segments = np.isin([edge.name for edge in edges], ["P3", "P6", "B3", "B6", "R3"])
    train = (TRAIN[:, None, None, None] & ~hold_segments[None, :, None, None]
             & (np.abs(X) <= 17)[None, None, :, None] & np.isfinite(observed))

    def replay(p):
        phases = np.r_[np.zeros((1, 3)), p[:6].reshape(2, 3)]
        return 100*(diffraction_curve(basis, plateau, phases, pairs, shift=p[-1])-1)

    attempts = [least_squares(lambda p: (replay(p)-observed)[train], [phase]*6+[0.],
                              bounds=([-1.5]*6+[-7.], [1.5]*6+[7.]), loss="soft_l1", f_scale=1.)
                for phase in (-.3, .3)]
    best = min(attempts, key=lambda row: row.cost)
    phases = np.r_[np.zeros((1, 3)), best.x[:6].reshape(2, 3)]
    return (settings, optics["matrix"], phases, float(best.x[-1]), replay(best.x), plateau, basis,
            hold_segments)


def spectral_phase(stack, parameters, iris):
    na = np.clip(parameters["na"] + parameters["na_slope"]*np.log(iris/2.4), 0., .5)
    fields = stack.fields(parameters, np.array([na]))[0]
    cross = (fields*fields[..., :1].conj()).mean(axis=-2)
    averaged = np.einsum("r,rbwl,w->bl", stack.ray_weight,
                         cross.reshape(len(stack.ray_weight), len(stack.bands), -1, 3), stack.band_weight)
    return np.angle(averaged.T @ stack.throughput)


def simulate(records, labels, oxides, measured, material, stack, parameters, abbe, edges, pairs, traces):
    settings, matrix, phases, shift, shape_fit, plateau, basis, hold_edges = abbe
    phase_only = shape_fit - 100*(diffraction_curve(basis, plateau, np.zeros_like(phases), pairs, shift=shift)-1)
    # The earlier empirical + phase fit preserves a broad edge and adds just the
    # phase-dependent contribution from the pupil simulation.
    x = X[None, None, :, None]
    baseline = 100*(plateau-1)[:, :, None, :]
    train_mask = (TRAIN[:, None, None, None] & ~hold_edges[None, :, None, None]
                  & (abs(X) <= 17)[None, None, :, None] & np.isfinite(traces))
    def hybrid(p):
        return baseline*ndtr((x-p[1])/p[0]) + p[2]*phase_only

    p = least_squares(lambda p: (hybrid(p)-traces)[train_mask], [2., 0., .8],
                      bounds=([.5, -6., 0.], [12., 6., 1.5]), loss="soft_l1").x
    supported = labels <= 2
    margin = distance_transform_edt(supported) > 18
    near = cv2.dilate(labels, np.ones((3, 3), np.uint8)) != cv2.erode(labels, np.ones((3, 3), np.uint8))
    distance = distance_transform_edt(~near)
    edge_pixels = (distance <= 12) & margin
    region_pixels = np.logical_or.reduce(regions(labels)[1:3])
    folds = spatial_folds(labels.shape)
    output = []
    for i, row in enumerate(records):
        pool = row["image"]
        oxide = oxides[i]
        empirical = material["Empirical log iris"][i]
        dielectric = material["Layer-specific dielectric"][i]
        nominal = material["Nominal 90 nm"][i]
        model_phase = spectral_phase(stack, parameters, row["iris"])
        z = row["selected_z"] - row["focus"]
        # Restrict comparisons to 0L/1L/2L. Unknown classes are filled with oxide
        # for the FFT and removed with a margin from scored pixels.
        mapped = np.where(supported, labels, 0)
        views = {}
        for name, contrast in material.items():
            ratio = np.r_[np.ones((1, 3)), 1+contrast[i]/100]
            views[name] = oxide*ratio[mapped]
        for name, contrast, reflection_phase in (
            ("Dielectric + Abbe", dielectric, model_phase),
            ("Calibrated RGB + Abbe", empirical, phases),
        ):
            extended = np.r_[np.ones((1, 3)), 1+contrast/100, np.ones((3, 3))]
            views[name] = propagated_rgb(mapped, oxide, extended, np.r_[reflection_phase, np.zeros((3, 3))],
                                         settings, matrix, z, aperture=row["iris"],
                                         contour=shift if name == "Calibrated RGB + Abbe" else 0.)
        rgb_ratios = np.r_[np.ones((1, 3)), 1+empirical/100, np.ones((3, 3))]
        no_phase = propagated_rgb(mapped, oxide, rgb_ratios, np.zeros((6, 3)), settings, matrix, z,
                                  aperture=row["iris"], contour=shift)
        gaussian = oxide*cv2.GaussianBlur(rgb_ratios[mapped], (0, 0), float(p[0]))
        views["Gaussian RGB"] = gaussian
        views["RGB + Abbe phase correction"] = gaussian + p[2]*(views["Calibrated RGB + Abbe"]-no_phase)
        valid = (~row["invalid"]) & np.isfinite(oxide) & (folds != 0)[..., None]
        scores = {name: {"interior_dn": rms((pred-pool)[valid & region_pixels[..., None]]),
                         "edge_dn": rms((pred-pool)[valid & edge_pixels[..., None]]),
                         "edge_pp": rms((100*(pred-pool)/oxide)[valid & edge_pixels[..., None]])}
                  for name, pred in views.items()}
        near_trace = (abs(X) <= 17)[None, :, None] & np.isfinite(traces[i])
        if TRAIN[i]:
            near_trace &= hold_edges[:, None, None]
        physical_ratio = (1+dielectric/100)
        physical_ratio = np.r_[np.ones((1, 3)), physical_ratio]
        local = physical_ratio[pairs[:, 1]]/physical_ratio[pairs[:, 0]]
        physical_profile = 100*(diffraction_curve(
            (basis[0][i:i+1], basis[1][i:i+1]), local[None], model_phase, pairs)[0]-1)
        trace_prediction = (
            ("Dielectric + Abbe", physical_profile), ("Abbe with measured plateaus", shape_fit[i]),
            ("Empirical + phase correction", hybrid(p)[i]))
        all_errors = {name: rms((forecast-traces[i])[near_trace]) for name, forecast in trace_prediction}
        near_trace &= np.all(pairs == [1, 2], axis=1)[:, None, None]
        trace_error = {name: rms((forecast-traces[i])[near_trace]) for name, forecast in trace_prediction}
        output.append(dict(views=views, edge_pixels=edge_pixels, scores=scores, trace_error=trace_error,
                           all_trace_error=all_errors,
                           nominal=nominal, dielectric=dielectric, empirical=empirical))
        print(NAMES[i], "RGB contrast", measured[i].round(2).tolist(), "| edge DN",
              {k: round(v["edge_dn"], 2) for k, v in scores.items()}, "| shape pp", trace_error, flush=True)
    return output, shape_fit, hybrid(p)


def focus_series(records, edges):
    output = {}
    p_edges = [edge for edge in edges if edge.name.startswith("P")]
    for i in (2, 3, 5):
        row = records[i]
        height_map = {}
        for frame in row["frames"]:
            z = frame["z_um"]
            image = image_stack(row["folder"], [frame], crop=row["crop"])[0]
            curve = profiles(image, p_edges, row["registration"])
            height_map.setdefault(z, []).append(curve)
        heights = np.array(sorted(height_map))
        sequence = np.stack([np.mean(height_map[z], axis=0) for z in heights])
        output[i] = (heights, sequence, height_map)
    return p_edges, output


def plot_focus(directory, records, p_edges, series):
    plt = pyplot()
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.4), layout="constrained")
    p3 = [edge.name for edge in p_edges].index("P3")
    heights, sequence, duplicates = series[3]
    axis = axes[0]
    for z in (624.4, 624.5, 624.6, 624.7):
        at = np.argmin(abs(heights-z))
        axis.plot(X, sequence[at, p3, :, 0], label=f"{heights[at]:.2f} µm")
    at = np.argmin(abs(heights-records[3]["selected_z"]))
    for i, curve in enumerate(duplicates[heights[at]]):
        axis.scatter(X[::2], curve[p3, ::2, 0], color="#222", s=9, alpha=.5,
                     label="624.50 µm repeats" if i == 0 else None)
    axis.set(title="2.4 mm · same 1L→2L boundary", xlabel="Distance toward 2L (px)", ylabel="Red contrast (%)",
             xlim=(-18, 18))
    axis.legend(frameon=False, fontsize=8)
    axis = axes[1]
    for i, (z, waves, _) in series.items():
        amp = peak_to_trough(waves)[..., 0]
        label = f"{records[i]['iris']:g} mm"
        axis.plot(z, np.nanmedian(amp, axis=1), ".-", label=label, linewidth=1)
        axis.scatter(records[i]["selected_z"], np.nanmedian(amp[np.argmin(abs(z-records[i]["selected_z"]))]),
                     marker="o", facecolors="none", edgecolors="#222", s=48, zorder=5)
    axis.set(title="Fringe excursion vs. absolute Z", xlabel="Recorded Z (µm)", ylabel="Median red excursion (pp)")
    axis.legend(frameon=False, fontsize=8)
    target_height = 624.5
    matched = {}
    for i, (z, waves, _) in series.items():
        at = np.searchsorted(z, target_height)
        if abs(z[at]-target_height) < .001:
            curve = waves[at]
        else:
            blend = (target_height-z[at-1])/(z[at]-z[at-1])
            curve = (1-blend)*waves[at-1]+blend*waves[at]
        matched[i] = float(np.nanmedian(peak_to_trough(curve)[..., 0]))
        axes[2].plot(X, curve[p3, :, 0], label=f"{records[i]['iris']:g} mm")
    axes[2].set(title="Same Z · 624.50 µm", xlabel="Distance toward 2L (px)", ylabel="Red contrast (%)", xlim=(-18, 18))
    axes[2].legend(frameon=False, fontsize=8)
    fig.savefig(directory / "aperture-edge-ringing-50x.png", dpi=180)
    plt.close(fig)
    rows = {str(z): float(np.nanmedian(peak_to_trough(sequence[np.argmin(abs(heights-z))])[..., 0]))
            for z in (624.4, 624.5, 624.6, 624.7)}
    red = peak_to_trough(sequence[np.argmin(abs(heights-records[3]["selected_z"])), p3])[0]
    print("2.4 mm focus sweep red excursion", rows, "P3 at focus", red, "matched Z", matched, flush=True)
    return rows, matched


def plot_models(directory, records, measured, predictions, traces, fitted_shape, hybrid, edges):
    plt = pyplot()
    fig, axes = plt.subplots(3, len(records), figsize=(17, 8.5), layout="constrained")
    edge_name = [edge.name for edge in edges].index("P3")
    trace_bounds = np.nanpercentile(traces[:, edge_name, :, 0], [.2, 99.8])
    comp = ("Dielectric + Abbe", "RGB + Abbe phase correction")
    for i, (row, result) in enumerate(zip(records, predictions, strict=True)):
        axes[0, i].imshow(np.clip(row["image"]/255, 0, 1))
        subtitle = " · G clipped" if row["iris"] == 4 else ""
        axes[0, i].set(title=f"{NAMES[i]}{subtitle}", xticks=[], yticks=[])
        for j, model in enumerate(comp, 1):
            image = result["views"][model]
            valid = np.isfinite(image) & ~row["invalid"]
            n = valid.sum(axis=2)
            error = np.sqrt(np.sum(np.where(valid, (image-row["image"])**2, 0), axis=2)/np.maximum(n, 1))
            view = axes[j, i].imshow(np.where(result["edge_pixels"] & (n > 0), error, np.nan),
                                     cmap="magma", vmin=0, vmax=8)
            axes[j, i].set(title=f"{result['scores'][model]['edge_dn']:.2f} DN RMS", xticks=[], yticks=[])
    for axis, title in zip(axes[:, 0], ("Measured averages", *comp), strict=True):
        axis.set_ylabel(title)
    fig.colorbar(view, ax=axes[1:].ravel().tolist(), shrink=.6, label="Edge residual (DN)")
    fig.savefig(directory / "aperture-averages-and-edge-models-50x.png", dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(2, 3, figsize=(13.5, 6.4), layout="constrained")
    for i, axis in enumerate(axes[0]):
        index = (0, 3, 5)[i]
        axis.scatter(X, traces[index, edge_name, :, 0], s=11, c="#222", label="Measured")
        axis.plot(X, fitted_shape[index, edge_name, :, 0], color="#326cb0", label="Abbe with measured plateaus")
        axis.plot(X, hybrid[index, edge_name, :, 0], color="#cf7730", label="Empirical + phase correction")
        axis.set(title=NAMES[index], xlabel="Distance toward 2L (px)", ylabel="Red contrast (%)",
                 xlim=(-17, 17), ylim=(trace_bounds[0]-2, trace_bounds[1]+2))
    axes[0, 0].legend(frameon=False, loc="upper left", fontsize=8)
    models = list(predictions[0]["scores"])
    styles = dict(zip(models, ("#92969a", "#644c9d", "#499067", "#326cb0", "#a14b75", "#777777", "#cf7730"),
                      strict=True))
    x = np.arange(len(records))
    for model, key in zip(models[:3], ("nominal", "dielectric", "empirical"), strict=True):
        residual = np.array([pred[key] for pred in predictions])-measured
        err = [rms(value) for value in residual]
        axes[1, 0].scatter(x, err, color=styles[model], s=28, label=model)
    axes[1, 0].set(title="1L/2L RGB color", ylabel="Contrast RMS (pp)")
    axes[1, 0].legend(frameon=False, fontsize=8)
    for model in ("Gaussian RGB", "Calibrated RGB + Abbe", *comp):
        axes[1, 1].scatter(x, [pred["scores"][model]["edge_pp"] for pred in predictions], s=28,
                           color=styles[model], label=model)
    axes[1, 1].set(title="Image residual near annotated edges", ylabel="RMS relative to SiO₂ (pp)")
    axes[1, 1].legend(frameon=False, fontsize=8)
    for model, color in zip(predictions[0]["trace_error"], ("#644c9d", "#326cb0", "#cf7730"), strict=True):
        axes[1, 2].scatter(x, [pred["trace_error"][model] for pred in predictions], s=28,
                           color=color, label=model)
    axes[1, 2].set(title="1L→2L profile residual", ylabel="RMS (pp)")
    axes[1, 2].legend(frameon=False, fontsize=8)
    for axis in axes[1]:
        axis.set(xticks=x, xticklabels=["1.2", "1.2 ret.", "2", "2.4", "4", "8.5"], xlabel="Iris (mm)")
    fig.savefig(directory / "aperture-model-validation-50x.png", dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("cache_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    records = inputs(args.history, include_clipped=True, full_stacks=True)
    averages = args.cache_root / "dec21-aperture-ladder"
    averages.mkdir(parents=True, exist_ok=True)
    average_records(records, averages)
    labels = common_geometry(args.history, args.output / "broadband-average-50x.png", records)
    oxide, measured, rates = measure(records, labels)
    edges, pairs = annotated_edges(args.cache_root / "dec11-review")
    traces = np.array([profiles(row["average"], edges, row["registration"], row["clipped"]) for row in records])
    p_edges, series = focus_series(records, edges)
    focus, matched = plot_focus(args.output, records, p_edges, series)
    stack, parameters, models = material_models(args.cache_root, records, measured)
    abbe = fit_abbe(records, edges, pairs, traces)
    predictions, shape, hybrid = simulate(records, labels, oxide, measured, models, stack, parameters,
                                         abbe, edges, pairs, traces)
    plot_models(args.output, records, measured, predictions, traces, shape, hybrid, edges)
    # Keep detailed inputs and scores beside the native averages outside the plot folder.
    cases = []
    for name, row, levels, oxide_rate, result in zip(NAMES, records, measured, rates, predictions, strict=True):
        cases.append(dict(iris=name, z_um=row["selected_z"], exposure_ms=row["exposure_ms"],
                          native_frames=[f["path"] for f in row["selected"]], registration_px=row["registration"].tolist(),
                          oxide_dn_per_ms=np.where(np.isfinite(oxide_rate), oxide_rate, None).tolist(),
                          measured_rgb_contrast_pct=np.where(np.isfinite(levels), levels, None).tolist(),
                          predicted_rgb_contrast_pct={k: models[k][len(cases)].tolist() for k in models},
                          image_residuals_dn=result["scores"], bilayer_profile_residuals_pp=result["trace_error"],
                          all_profile_residuals_pp=result["all_trace_error"]))
    write_json(averages / "aperture-model-validation.json", dict(
        focus_2p4_median_fringe_pp=focus, matched_height_624p5_red_fringe_pp=matched,
        dielectric_parameters=parameters, pupil=abbe[0], phase_rad=abbe[2].tolist(), contour_offset_px=abbe[3],
        cases=cases))


if __name__ == "__main__":
    main()
