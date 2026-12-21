"""Test finite-pupil imaging on held-out terrace edge traces and the 50× RGB image."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from scipy.fft import next_fast_len
from scipy.ndimage import distance_transform_edt, gaussian_filter1d
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.history import history_path
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.diffraction import Pupil, disk_source, monochrome, reflection_map
from flakefinder.optics.edge_profiles import Edge, sample
from flakefinder.optics.fresnel import wse2_on_oxide
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.research_physical import FIT_FILE, WAVES, fit_settings, optical_terms
from tools.lab.dec21_color_physics import read_csv
from tools.lab.dec21_image_prediction import background, broadband, geometry, load, regions, rms, spatial_folds


X = np.arange(-24., 25.)
HOLD_EDGES = {"B2", "B3", "B6", "P3", "P6", "R3"}


def traces(history, review):
    root = history_path(history, "2026-12-11/research/2026-12-11/diffraction/multilayer-boundary")
    manual = review / "diffraction/multilayer-boundary/manual-edges.json"
    sides = {r["segment"]: r for r in read_csv(review / "dec11-wse2-layer-sides.csv")}
    strokes = [s for s in load(manual)["strokes"] if set(s["pair"].split("-")) <= {"0L", "1L", "2L"}]
    pairs = np.array([sorted(int(sides[s["id"]][f"{side}_normal_layer"][0]) for side in ("positive", "negative"))
                      for s in strokes])
    normals = np.array([s["normal"] if int(sides[s["id"]]["positive_normal_layer"][0]) == pair[1]
                        else -np.asarray(s["normal"]) for s, pair in zip(strokes, pairs, strict=True)])
    frames = []
    for path in sorted(root.glob("*/result.json")):
        record = load(path)
        folder = root / record["product_path"]
        log = load(folder / "stack.json")
        focus = record["reference_focus_um"]
        selected = [min(log["frames"], key=lambda f: abs(f["z_um"]-focus-z))
                    for z in (-1.15, -.75, -.4, 0, .4, .75, 1.15)]
        frames.append((record["context"]["optics"]["aperture_mm"], focus, folder, selected))
    _, _, anchor_folder, anchor_frames = next(row for row in frames if row[0] == 8.5)

    def texture(im):
        red = im[..., 0].astype(np.float32)
        return cv2.GaussianBlur(red, (0, 0), 1.) - cv2.GaussianBlur(red, (0, 0), 6.)

    anchor = texture(read_image(anchor_folder / anchor_frames[3]["path"]))
    window = cv2.createHanningWindow(anchor.shape[::-1], cv2.CV_32F)
    observed, heights, apertures, registration = [], [], [], []
    for aperture, focus, folder, selected in frames:
        at_focus = read_image(folder / selected[3]["path"])
        offset, quality = cv2.phaseCorrelate(anchor.copy(), texture(at_focus), window)
        if quality < .2 or np.linalg.norm(offset) > 5:
            raise ValueError(f"Unverified aperture registration at {aperture} mm: {offset}, {quality}")
        local_anchor = texture(at_focus)
        for frame in selected:
            image = read_image(folder/frame["path"])
            motion, response = cv2.phaseCorrelate(local_anchor.copy(), texture(image), window)
            if response < .25 or np.linalg.norm(motion) > 2.:
                # The frame journal recorded a fixed XY. A weak photometric correlation at
                # defocus is insufficient evidence to override the focus-frame registration.
                motion = (0., 0.)
            curves = []
            for stroke, normal in zip(strokes, normals, strict=True):
                edge = Edge(stroke["id"], tuple(np.asarray(stroke["center"])+offset+np.asarray(motion)),
                            tuple(stroke["tangent"]), tuple(normal), min(20., stroke["half_length"]*.65))
                signal, _, affected = sample(image, edge, X, point_clipping=True)
                curves.append(np.where(affected, np.nan, signal))
            observed.append(curves)
            heights.append(frame["z_um"]-focus)
            apertures.append(aperture)
            registration.append([aperture, frame["z_um"], *offset, quality, *motion, response])
    signal = np.asarray(observed)
    tails = np.mean(signal[:, :, np.abs(X) >= 19].reshape(len(signal), len(strokes), 2, 6, 3), axis=3)
    valid = np.isfinite(signal).all(axis=2) & (tails.min(axis=2) > 8)
    baseline = np.where(valid, tails[:, :, 0], np.nan)
    ratio = tails[:, :, 1]/baseline
    names = [s["short"] for s in strokes]
    return signal, baseline, ratio, np.array(heights), np.array(apertures), names, pairs, normals, registration


def diffraction_basis(settings, heights, irises, normals, matrix, waves=WAVES, band_offsets=(0.,)):
    first = np.empty((len(heights), len(normals), len(X), len(waves)), complex)
    second = np.empty(first.shape)
    for iris in np.unique(irises):
        for c, wave in enumerate(waves):
            mask = irises == iris
            # The repository FFT step fills x<0. Both coordinates and normals
            # are flipped so our measured higher-layer side remains x>0.
            samples = [optical_terms(settings, wave+offset, iris, heights[mask], -X, matrix, -normals,
                                     radial=2, azimuth=8) for offset in band_offsets]
            a, b = (np.mean(terms, axis=0) for terms in zip(*samples, strict=True))
            first[mask, ..., c], second[mask, ..., c] = a, b
    return first, second


def diffraction_curve(basis, ratio, phases, pairs, blur=0., shift=0.):
    delta = (np.sqrt(ratio)*np.exp(1j*(phases[pairs[:, 1]]-phases[pairs[:, 0]]))-1)[:, :, None, :]
    a, b = basis
    predicted = 1+2*np.real(a*delta)+b*abs(delta)**2
    if blur:
        predicted = gaussian_filter1d(predicted, blur, axis=2, mode="nearest")
    if shift:
        x = np.clip(X-shift, X[0], X[-1])-X[0]
        lo = np.floor(x).astype(int)
        fraction = (x-lo)[None, None, :, None]
        predicted = predicted[:, :, lo, :]*(1-fraction)+predicted[:, :, np.minimum(lo+1, len(X)-1), :]*fraction
    return predicted


def fit_profiles(signal, baseline, ratio, heights, irises, names, pairs, normals, optics):
    observed = signal/baseline[:, :, None, :]
    near = abs(X) <= 14
    available = np.isfinite(observed) & near[None, None, :, None]
    edges = np.isin(names, list(HOLD_EDGES))
    hold_z = (irises == 2.4) & (abs(heights) > .95)
    train_cases = (irises < 8) & ~hold_z
    train = available & train_cases[:, None, None, None] & ~edges[None, :, None, None]
    held = {
        "Unseen edges": available & train_cases[:, None, None, None] & edges[None, :, None, None],
        "Unseen 2.4 mm defocus": available & hold_z[:, None, None, None],
        "Unseen 8.5 mm aperture": available & (irises == 8.5)[:, None, None, None],
    }

    def empirical(p, scatter):
        sigma, defocus_scale, translation = p[:3]
        width = np.hypot(sigma, defocus_scale*heights)[:, None, None, None]
        grid = (X[None, None, :, None] - translation)/width
        curve = 1+(ratio[:, :, None, :]-1)*ndtr(grid)
        if scatter:
            curve += (p[3] + p[4]*grid)*np.exp(-.5*grid**2)
        return curve

    models = {}
    for name, scatter in (("Gaussian blur", False), ("Gaussian + edge term", True)):
        start = [2., 2., 0., *([.04, 0.] if scatter else [])]
        bounds = ([.4, 0., -5., *([-.3, -.3] if scatter else [])],
                  [9., 9., 5., *([.3, .3] if scatter else [])])
        fit = least_squares(lambda p: ((empirical(p, scatter)-observed)*baseline[:, :, None, :])[train],
                            start, bounds=bounds)
        models[name] = empirical(fit.x, scatter)

    phases = np.angle([[wse2_on_oxide(w, layer)/wse2_on_oxide(w, 0) for w in WAVES] for layer in range(3)])
    settings = optics["parameters"].copy()
    matrix = optics["matrix"]
    basis = diffraction_basis(settings, heights, irises, normals, matrix)
    models["Abbe + Fresnel phase"] = diffraction_curve(basis, ratio, phases, pairs)
    models["Abbe + amplitude only"] = diffraction_curve(basis, ratio, np.zeros_like(phases), pairs)
    candidates = []
    for offset in (-.35, 0., .35, .7):
        for fill in (.30, settings["fill_2mm"], .63):
            candidate = settings | {"focus_um": offset, "fill_2mm": fill}
            a = diffraction_basis(candidate, heights, irises, normals, matrix)

            def prediction(p):
                return diffraction_curve(a, ratio, np.r_[np.zeros((1, 3)), p.reshape(2, 3)], pairs)

            fits = [least_squares(lambda p: ((prediction(p)-observed)*baseline[:, :, None, :])[train],
                                  np.full(6, phase), bounds=(-1.5, 1.5)) for phase in (-.2, .2)]
            fit = min(fits, key=lambda fit: fit.cost)
            candidates.append((fit.cost, candidate, fit.x, prediction(fit.x), a))
    _, fitted, phase_vector, models["Abbe + fitted phase"], fitted_basis = min(candidates, key=lambda row: row[0])
    symmetric = {key: 0. for key in ("source_x", "source_y", "coma_x", "coma_y", "astig_0", "astig_45")}
    variants = [
        ("Symmetric circular pupil", symmetric, 0., (0.,), False),
        ("Centered source", {"source_x": 0., "source_y": 0.}, 0., (0.,), False),
        ("Lower effective NA", {"na": .52}, 0., (0.,), False),
        ("Intermediate effective NA", {"na": .60}, 0., (0.,), False),
        ("Narrow illumination cone", {"fill_2mm": .32}, 0., (0.,), False),
        ("Filled illumination cone", {"fill_2mm": .78}, 0., (0.,), False),
        ("Broad RGB passbands", {}, 0., (-.035, 0., .035), False),
        ("Achromatic focus", {"chromatic_um_per_um": 0.}, 0., (0.,), False),
        ("Shared contour offset", {}, 0., (0.,), True),
        ("Abbe with 1.5 px geometry blur", {}, 1.5, (0.,), True),
        ("Abbe with 3 px geometry blur", {}, 3., (0.,), True),
        ("Broad passbands with geometry blur", {}, 2., (-.035, 0., .035), True),
    ]
    tuned_variants = {}
    for name, changes, blur, bands, use_shift in variants:
        candidate = fitted | changes
        terms = fitted_basis if not changes and bands == (0.,) else diffraction_basis(
            candidate, heights, irises, normals, matrix, band_offsets=bands)

        def replay(values):
            phase = np.r_[np.zeros((1, 3)), values[:6].reshape(2, 3)]
            return diffraction_curve(terms, ratio, phase, pairs, blur, values[-1] if use_shift else 0.)

        initial = np.r_[phase_vector, 0.] if use_shift else phase_vector
        limit = np.r_[np.full(6, 1.5), 4.] if use_shift else np.full(6, 1.5)
        tuned = least_squares(lambda p: ((replay(p)-observed)*baseline[:, :, None, :])[train],
                              initial, bounds=(-limit, limit), diff_step=.001)
        models[name] = replay(tuned.x)
        tuned_variants[name] = dict(optics=candidate, blur_px=blur, passband_offsets_um=bands,
                                    contour_shift_px=float(tuned.x[-1]) if use_shift else 0.,
                                    phases=np.r_[np.zeros((1, 3)), tuned.x[:6].reshape(2, 3)].tolist())
    # A hybrid allows the physical diffraction profile to share weight with the calibrated edge term.
    edge = models["Gaussian + edge term"]
    phase_only = models["Abbe + fitted phase"] - diffraction_curve(fitted_basis, ratio, np.zeros_like(phases), pairs)
    mixes = {}
    for name, adjustment in (("Abbe + empirical hybrid", models["Abbe + fitted phase"]-edge),
                             ("Empirical + phase correction", phase_only)):
        delta = (adjustment*baseline[:, :, None, :])[train]
        target = ((observed-edge)*baseline[:, :, None, :])[train]
        mix = float(np.clip(np.dot(delta, target)/np.dot(delta, delta), 0, 1))
        mixes[name] = mix
        models[name] = edge + mix*adjustment
    rows = []
    for scope, mask in {"Training": train, **held}.items():
        for name, predicted in models.items():
            residual = (predicted-observed)*baseline[:, :, None, :]
            rows.append(dict(scope=scope, model=name, rmse_dn=rms(residual[mask]), values=int(mask.sum())))
    return models, rows, fitted, np.r_[np.zeros((1, 3)), phase_vector.reshape(2, 3)], mixes, tuned_variants


def propagated_rgb(labels, oxide, ratios, phases, parameters, matrix, focus, *, aperture=2.4, blur=0., contour=0.,
                   bands=(0.,)):
    """Keep empirical plateau intensities and propagate a 2D complex material map."""
    cropped = np.where(labels <= 5, labels, 0)
    if contour:
        # A positive fitted profile offset shrinks the higher-layer side.
        original = cropped.copy()
        for layer in (1, 2):
            mask = original >= layer
            signed = distance_transform_edt(mask) - distance_transform_edt(~mask)
            near = original <= 2
            cropped[near & (signed > contour)] = np.maximum(cropped[near & (signed > contour)], layer)
            if contour > 0:
                cropped[(original == layer) & (signed <= contour)] = layer-1
    padding = 48
    padded_shape = tuple(next_fast_len(size+2*padding) for size in labels.shape)
    extended = np.pad(cropped, [(padding, size-source-padding)
                              for size, source in zip(padded_shape, labels.shape, strict=True)])
    area = np.s_[padding:padding+labels.shape[0], padding:padding+labels.shape[1]]
    outputs = []
    for c, center in enumerate(WAVES):
        material = np.sqrt(ratios[:, c])*np.exp(1j*phases[:, c])
        object_map = reflection_map(extended, material)
        accumulated = np.zeros(labels.shape)
        for offset in bands:
            wave = center + offset
            setup = fit_settings(parameters, wave, aperture)
            pupil = Pupil(setup["na"], coma=tuple(np.array(setup["coma_um"])/wave),
                          astigmatism=tuple(np.array(setup["astig_um"])/wave))
            source = disk_source(setup["source_na"], azimuth=8, imbalance=setup["imbalance"])
            z = focus - parameters["focus_um"] - parameters["chromatic_um_per_um"]*(wave-.540)
            propagated = monochrome(object_map, matrix, wave, z, pupil, source)
            accumulated += propagated[area]/len(bands)
        outputs.append(cv2.GaussianBlur(accumulated, (0, 0), blur) if blur else accumulated)
    return oxide*np.stack(outputs, axis=-1)


def reference_residual(history, output, labels, oxide):
    """Extract the structured edge residual from the independent December 11 visit."""
    proofs = load(output / "physics-aperture-registration.json")
    key, = [name for name in proofs if name.startswith("03-aperture-2.4")]
    root = history_path(history, "2026-12-11/research/2026-12-11/diffraction/multilayer-boundary")
    result = load(root / key / "result.json")
    folder = root / result["product_path"]
    frames = load(folder / "stack.json")["frames"]
    frame = min(frames, key=lambda row: abs(row["z_um"]-result["reference_focus_um"]))
    transform = np.asarray(proofs[key]["matrix_reference_to_target"])
    pixels = read_image(folder / frame["full_frame_path"])
    reference = cv2.warpAffine(pixels.astype(np.float32), transform, labels.shape[::-1],
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    masks = regions(labels)
    ref_oxide, _, _ = background(reference, masks[0] & (reference.max(axis=2) < 250), None,
                                 spatial_folds(labels.shape))
    relative = reference/ref_oxide
    bulk = np.ones_like(reference)
    for layer in (1, 2):
        bulk[labels == layer] = np.median(relative[masks[layer]], axis=0)
    return oxide*cv2.GaussianBlur(np.clip(relative-bulk, -.5, .5), (0, 0), .65)


def image_replay(history, output, parameters, phases, optics, tuned):
    manifest = load(output / "broadband-average-50x.json")
    observed = read_image(output / "broadband-average-50x.png").astype(np.float32)/257
    labels, _ = geometry(history, observed)
    _, models, oxide, good, thick, meta = broadband(history, output, observed, labels, manifest, [])
    predicted = models["Empirical iris"]
    empirical = models["Best"]
    old_error = empirical-observed
    prior = load(output / "model-iteration-predictions.json")
    iris = np.array(prior["models"]["Empirical linear"]["broadband_prediction_pct"][-1])
    ratios = np.r_[np.ones((1, 3)), 1 + iris/100, np.where(np.isfinite(thick), thick, 1.)]
    fitted_phase = np.r_[phases, np.zeros((3, 3))]
    matrix = optics["matrix"]
    # Keep higher-layer neighborhoods and the geometry boundary out of this comparison.
    accepted = labels <= 2
    distance = distance_transform_edt(accepted)
    interface = cv2.dilate(labels, np.ones((3, 3), np.uint8)) != cv2.erode(labels, np.ones((3, 3), np.uint8))
    edge = (distance_transform_edt(~interface) <= 10) & (distance > 18)
    fold = spatial_folds(labels.shape)
    calibration = edge[..., None] & (fold == 0)[..., None] & (observed < 250)
    evaluation = good & edge[..., None]
    image_models = {"Plateau only": predicted, "Gaussian + edge term": empirical}
    for focus in (-.35, 0., .35):
        image_models[f"Abbe z={focus:+.2f} µm"] = propagated_rgb(labels, oxide, ratios, fitted_phase,
                                                               parameters, matrix, focus)
    best_abbe = min(list(image_models)[2:], key=lambda key: rms(
        np.where(calibration, image_models[key]-observed, np.nan)))
    abbe = image_models[best_abbe]
    chosen_tuning = tuned[1]
    focus = float(best_abbe.split("=")[-1].split()[0])
    image_models[tuned[0]] = propagated_rgb(labels, oxide, ratios,
                                            np.r_[chosen_tuning["phases"], np.zeros((3, 3))],
                                            chosen_tuning["optics"], matrix, focus,
                                            blur=chosen_tuning["blur_px"], contour=chosen_tuning["contour_shift_px"],
                                            bands=chosen_tuning["passband_offsets_um"])
    # A rigid registration correction uses the same grid and reserved tiles for both image models.
    def translate(frame, dx, dy):
        return cv2.warpAffine(frame, np.float32([[1, 0, dx], [0, 1, dy]]), labels.shape[::-1],
                              flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def align(frame):
        delta = np.where(np.isfinite(frame), frame/oxide-1, 0)
        candidates = ((dx, dy) for dx in (-2., -1., 0., 1., 2.) for dy in (-2., -1., 0., 1., 2.))
        best_shift = min(candidates, key=lambda offset: rms(
            np.where(calibration, oxide*(1+translate(delta, *offset))-observed, np.nan)))
        return oxide*(1+translate(delta, *best_shift)), best_shift

    registered_empirical, empirical_shift = align(empirical)
    registered_abbe, abbe_shift = align(abbe)
    difference = registered_abbe-registered_empirical
    def coefficients(predictors, base):
        weights = []
        for c in range(3):
            use = calibration[..., c]
            design = np.stack([predictor[..., c][use] for predictor in predictors], axis=-1)
            error = (observed-base)[..., c][use]
            fit = least_squares(lambda p: design @ p-error, np.full(len(predictors), .2), bounds=(0, 1.5))
            weights.append(fit.x)
        return np.asarray(weights).T

    gains, = coefficients([difference], registered_empirical)
    gains = np.minimum(gains, 1.)
    hybrid = registered_empirical + difference*gains
    reference = reference_residual(history, output, labels, oxide)
    near_boundary = np.clip((18-distance_transform_edt(~interface))/8, 0, 1)[..., None]
    reference *= near_boundary
    bulk_delta = abbe - predicted
    reference_gain, = coefficients([reference], predicted)
    correction = predicted + reference*reference_gain
    reference_mix, diffraction_mix = coefficients([reference, bulk_delta], predicted)
    combined_reference = predicted + reference*reference_mix + bulk_delta*diffraction_mix
    image_models.update({"Registered Gaussian + edge term": registered_empirical,
                         "Registered Abbe": registered_abbe, "Registered hybrid": hybrid,
                         "December 11 edge transfer": correction,
                         "Diffraction + December 11 edge transfer": combined_reference})
    rows = []
    for name, image in image_models.items():
        residual = image - observed
        rows.append(dict(scope="December 17 edge pixels", model=name, rmse_dn=rms(residual[evaluation]),
                         values=int(evaluation.sum())))
        comparable = good & (labels <= 5)[..., None] & np.isfinite(old_error)
        # Higher-layer neighborhoods retain the established renderer.
        eligible = (distance > 18)[..., None]
        combined = np.where(eligible, residual, old_error)
        rows.append(dict(scope="December 17 field", model=name, rmse_dn=rms(combined[comparable]),
                         values=int(comparable.sum())))
    eligible = (distance > 18)[..., None]
    predictions = {"Gaussian + edge term": empirical,
                   "Registered Gaussian + edge term": np.where(eligible, registered_empirical, empirical),
                   "Registered Abbe": np.where(eligible, registered_abbe, empirical),
                   tuned[0]: np.where(eligible, image_models[tuned[0]], empirical),
                   "Registered hybrid": np.where(eligible, hybrid, empirical),
                   "December 11 edge transfer": np.where(eligible, correction, empirical),
                   "Diffraction + December 11 edge transfer": np.where(eligible, combined_reference, empirical)}
    total_error = np.sum(old_error[good & np.isfinite(old_error)]**2)
    edge_error_fraction = float(np.sum(old_error[evaluation]**2)/total_error)
    return observed, edge, predictions, rows, dict(
        best_abbe=best_abbe, empirical_shift_px=empirical_shift, abbe_shift_px=abbe_shift,
        profile_selected_image_variant=tuned[0],
        hybrid_rgb_weights=gains.tolist(), original_edge_model=meta["best_broadband"],
        reference_rgb_weights=reference_gain.tolist(), reference_hybrid_rgb_weights=reference_mix.tolist(),
        diffraction_hybrid_rgb_weights=diffraction_mix.tolist(),
        qualified_edge_fraction_of_field_squared_error=edge_error_fraction)


def plot_profiles(output, profile_data, curves, profile_rows):
    plt = pyplot()
    signal, baseline, _, height, aperture, names, _, _, _ = profile_data
    fig = plt.figure(figsize=(14, 8.3), layout="constrained")
    grid = fig.add_gridspec(3, 2, width_ratios=(1.15, 1))
    bars = fig.add_subplot(grid[:, 0])
    scopes = ("Unseen edges", "Unseen 2.4 mm defocus", "Unseen 8.5 mm aperture")
    selected = min((row for row in profile_rows if row["scope"] == "Training"
                    and row["model"] not in ("Gaussian + edge term", "Gaussian blur",
                                             "Empirical + phase correction", "Abbe + empirical hybrid")),
                   key=lambda row: row["rmse_dn"])["model"]
    model_names = tuple(dict.fromkeys(("Gaussian + edge term", "Abbe + Fresnel phase", "Abbe + fitted phase",
                                       selected, "Empirical + phase correction")))
    styles = {"Gaussian + edge term": "#3a855b", "Abbe + Fresnel phase": "#9d6570",
              "Abbe + fitted phase": "#275ea5", "Empirical + phase correction": "#e37836", selected: "#7758a5"}
    order = [row["model"] for row in profile_rows if row["scope"] == "Training"]
    row_y = np.arange(len(order))
    for offset, scope, color in zip((-.24, 0., .24), scopes, ("#2966a2", "#db8529", "#539b78"), strict=True):
        values = {row["model"]: row["rmse_dn"] for row in profile_rows if row["scope"] == scope}
        bars.barh(row_y+offset, [values[name] for name in order], height=.23, color=color, label=scope)
    bars.set(yticks=row_y, yticklabels=order, xlabel="Held-out edge-profile RMS (DN)")
    bars.tick_params(axis="y", labelsize=9)
    bars.invert_yaxis()
    bars.legend(frameon=False, loc="lower center", bbox_to_anchor=(.5, 1.), ncols=3, fontsize=8)
    for i, iris in enumerate((2., 2.4, 8.5)):
        axis = fig.add_subplot(grid[i, 1])
        frame = np.flatnonzero(aperture == iris)[np.argmin(abs(height[aperture == iris]))]
        index = names.index("P3")
        for model in model_names:
            axis.plot(X, curves[model][frame, index, :, 0]*baseline[frame, index, 0], label=model,
                      color=styles[model])
        axis.scatter(X[::2], signal[frame, index, ::2, 0], s=10, c="#222", label="Measured")
        axis.set(xlim=(-14, 14), xlabel="Distance across edge (px)" if i == 2 else None, ylabel="Red signal (DN)",
                 title=f"1L to 2L · {iris:g} mm iris")
    handles, legend = axis.get_legend_handles_labels()
    fig.legend(handles, legend, loc="outside lower center", ncols=3, frameon=False, fontsize=9)
    fig.suptitle("Diffraction model sweep")
    fig.savefig(output / "diffraction-edge-validation-50x.png", dpi=170)
    plt.close(fig)


def plot_image(output, observed, edge, predictions, image_rows, tuned_model):
    plt = pyplot()
    fig, axes = plt.subplots(1, 4, figsize=(15, 4.7), layout="constrained")
    axes[0].imshow(np.clip(observed/255, 0, 1))
    axes[0].set(title="Measured 50× RGB", xticks=[], yticks=[])
    errors = {row["model"]: row["rmse_dn"] for row in image_rows if row["scope"] == "December 17 edge pixels"}
    diffraction = min(("Registered Abbe", tuned_model), key=errors.get)
    chosen = ("Gaussian + edge term", diffraction, "December 11 edge transfer")
    for axis, name in zip(axes[1:], chosen, strict=True):
        # Residual only in the comparison band around 0L/1L/2L boundaries.
        difference = np.sqrt(np.mean((predictions[name]-observed)**2, axis=2))
        view = axis.imshow(np.where(edge, difference, np.nan), vmin=0, vmax=14, cmap="magma")
        axis.set(title=f"{name}\n{errors[name]:.2f} DN RMS", xticks=[], yticks=[])
    fig.colorbar(view, ax=axes[1:], shrink=.7, label="Edge residual (DN)")
    fig.savefig(output / "diffraction-image-comparison-50x.png", dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("dec11_review", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    optics = load(FIT_FILE)
    data = traces(args.history, args.dec11_review)
    curves, profile_rows, parameters, phases, mix, tuned = fit_profiles(*data[:-1], optics)
    chosen = min((row for row in profile_rows if row["scope"] == "Training" and row["model"] in tuned),
                 key=lambda row: row["rmse_dn"])["model"]
    observed, edge, predictions, image_rows, metadata = image_replay(
        args.history, args.output, parameters, phases, optics, (chosen, tuned[chosen]))
    plot_profiles(args.output, data, curves, profile_rows)
    plot_image(args.output, observed, edge, predictions, image_rows, chosen)
    write_rows(args.output / "diffraction-edge-scores.csv", profile_rows + image_rows)
    write_json(args.output / "diffraction-edge-fit.json", dict(
        inherited_optics=FIT_FILE.name, optics=parameters, waves_um=WAVES, phase_rad_by_layer=phases.tolist(),
        profile_abbe_fractions=mix, diffraction_variants=tuned,
        withheld_segments=sorted(HOLD_EDGES), registrations=data[-1], **metadata))
    for row in profile_rows + image_rows:
        print(row)


if __name__ == "__main__":
    main()
