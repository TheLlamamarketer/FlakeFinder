"""Recheck the archived WSe2 aperture ladder and registered broadband transfer."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.history import history_path
from flakefinder.imaging.images import read_image
from flakefinder.optics.edge_profiles import Edge, sample
from flakefinder.optics.research_physical import FIT_FILE
from tools.lab.dec21_broadband_50x import load
from tools.lab.dec21_diffraction_replay import X, diffraction_basis, diffraction_curve
from tools.lab.dec21_image_prediction import background, geometry, regions, rms, spatial_folds


def image_stack(folder, frames, crop=None, transform=None, shape=None):
    images = []
    for frame in frames:
        image = read_image(folder / (frame.get("full_frame_path") or frame["path"])).astype(np.float32)
        if transform is not None:
            image = cv2.warpAffine(image, transform, shape[::-1],
                                   flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        if crop is not None:
            x, y, w, h = crop
            image = image[y:y+h, x:x+w]
        images.append(image)
    return np.stack(images)


def inputs(history, *, include_clipped=False, full_stacks=False):
    records = []
    for study in ("diffraction/multilayer-boundary", "layers/multilayer-aperture"):
        root = history_path(history, f"2026-12-11/research/2026-12-11/{study}")
        for path in sorted(root.glob("*/result.json")):
            result = load(path)
            iris = result["context"]["optics"]["aperture_mm"]
            if iris == 4 and not include_clipped:
                # The earlier camera audit found widespread clipping in this group.
                continue
            folder = root / result["product_path"]
            is_stack = study.startswith("diffraction/")
            journal = load(folder / ("stack.json" if is_stack else "frames.json"))
            focus = result["reference_focus_um"]
            frames = journal["frames"]
            if is_stack and not full_stacks:
                frames = sorted(frames, key=lambda row: abs(row["z_um"]-focus))[:3]
            records.append(dict(name=path.parent.name, iris=iris, folder=folder, frames=frames,
                                exposure_ms=result["exposure_us"]/1000, focus=focus, is_stack=is_stack,
                                # The annotation was drawn on the 1024 px native sensor crop.
                                crop=journal["roi_xywh"] if is_stack else [928, 512, 1024, 1024]))
    return sorted(records, key=lambda row: (row["iris"], row["name"]))


def edge_texture(image):
    red = image[..., 0]
    return cv2.GaussianBlur(red, (0, 0), 1.) - cv2.GaussianBlur(red, (0, 0), 5.)


def edge_data(records, review):
    annotation = load(review / "diffraction/multilayer-boundary/manual-edges.json")
    strokes = [stroke for stroke in annotation["strokes"] if stroke["pair"] == "1L-2L"]
    anchor_record = records[-1]
    # Match the exact native image used for the manual annotation.
    anchor = edge_texture(image_stack(anchor_record["folder"], anchor_record["frames"][:1],
                                     crop=anchor_record["crop"])[0])
    window = cv2.createHanningWindow(anchor.shape[::-1], cv2.CV_32F)
    curves = []
    for row in records:
        stack = image_stack(row["folder"], row["frames"], crop=row["crop"])
        images = []
        for image in stack:
            shift, score = cv2.phaseCorrelate(anchor.copy(), edge_texture(image), window)
            if score < .2 or np.linalg.norm(shift) > 6:
                raise ValueError(f"{row['name']} registration failed: {shift}, {score:.2f}")
            traces = []
            for stroke in strokes:
                # The archived side labels give +normal = 2L for all six purple strokes.
                edge = Edge(stroke["id"], tuple(np.asarray(stroke["center"])+shift), tuple(stroke["tangent"]),
                            tuple(stroke["normal"]), min(16., stroke["half_length"]*.6))
                signal, _, affected = sample(image, edge, X, point_clipping=True)
                traces.append(np.where(affected, np.nan, signal))
            images.append(traces)
        # A clipped profile point is rejected instead of borrowing the value from another frame.
        slopes = np.mean(images, axis=0)
        cuts = np.stack([np.mean(slopes[:, X <= -19], axis=1), np.mean(slopes[:, X >= 19], axis=1)], axis=1)
        curves.append(100*(slopes/cuts[:, :1]-1))
    return np.array(curves), strokes


def peak_to_trough(data):
    near = data[..., np.abs(X) <= 14, :]
    # Measure only excursions beyond the two material plateaus. A monotone step scores zero.
    ends = np.stack((data[..., X <= -19, :].mean(-2), data[..., X >= 19, :].mean(-2)), axis=-2)
    upper = np.maximum(0, near.max(axis=-2)-ends.max(axis=-2))
    lower = np.maximum(0, ends.min(axis=-2)-near.min(axis=-2))
    return upper + lower


def fit_ringing(data, irises, strokes):
    # Fit the 1.2 mm first visit and 2 mm. Hold the 1.2 mm return and 2.4 mm
    # out of calibration. Use 8.5 mm only as a control.
    segment_holdout = np.array([s["short"] in ("P3", "P6") for s in strokes])
    train_cases = np.isin(np.arange(len(irises)), (0, 2))
    train = (train_cases[:, None, None, None] & ~segment_holdout[None, :, None, None]
             & (np.abs(X) <= 17)[None, None, :, None] & np.isfinite(data))
    step = data[:, :, X >= 19].mean(axis=2)
    wave = np.array([620., 540., 460.])
    iris = irises[:, None, None, None]
    x = X[None, None, :, None]

    def empirical(p, mode):
        width, origin = p[:2]
        y = x-origin
        base = step[:, :, None, :]*ndtr(y/width)
        if mode == "Monotone step":
            return base
        period, envelope, decay = p[2:5]
        angle = 2*np.pi*y/(period*wave/540)
        ripple = np.sin(angle)*p[5:8] + np.cos(angle)*p[8:11]
        if mode == "Separate lobes":
            ripple = np.sin(angle)*p[5:8] + np.cos(angle)*p[8:11] + np.sin(2*angle)*p[11:14]
        return base + ripple*np.exp(-.5*(y/envelope)**2)*np.exp(-decay*(iris-1.2))

    models = {}
    for mode in ("Monotone step", "Damped fringe", "Separate lobes"):
        best = None
        for period in (8., 13., 19., 26.):
            start = [2., 0., period, 10., .5, 1., 1., 1., 0., 0., 0., 0., 0., 0.]
            lo = [.5, -8., 5., 3., 0., *([-25.]*9)]
            hi = [15., 8., 35., 30., 5., *([25.]*9)]
            count = {"Monotone step": 2, "Damped fringe": 11, "Separate lobes": 14}[mode]
            fit = least_squares(lambda p: (empirical(p, mode)-data)[train], start[:count],
                                bounds=(lo[:count], hi[:count]), loss="soft_l1", f_scale=1.)
            if best is None or fit.cost < best.cost:
                best = fit
        models[mode] = empirical(best.x, mode)

    optics = load(FIT_FILE)
    normals = np.asarray([s["normal"] for s in strokes])
    cases = np.zeros(len(irises))
    pairs = np.tile([0, 1], (len(strokes), 1))
    # One shared phase contrast for this interface, with several calibrated source/pupil hypotheses.
    for na, fill, focus in ((na, fill, focus) for na in (.52, .60, .68) for fill in (.32, .55)
                            for focus in (-1.0, -.45, 0., .45, .90)):
        settings = optics["parameters"] | {"na": na, "fill_2mm": fill, "focus_um": focus}
        basis = diffraction_basis(settings, cases, irises, normals, optics["matrix"])

        def replay(p):
            return 100*(diffraction_curve(basis, 1+step/100, np.vstack((np.zeros(3), p[:3])),
                                          pairs, shift=p[-1])-1)

        fit = least_squares(lambda p: (replay(p)-data)[train], [.3, .3, .3, 0.],
                            bounds=([-1.5, -1.5, -1.5, -7.], [1.5, 1.5, 1.5, 7.]),
                            loss="soft_l1", f_scale=1.)
        models[f"Abbe NA {na:.2f} · focus {focus:+.2f} µm · fill {fill:.2f}"] = replay(fit.x)
    models["Narrow-iris profile transfer"] = models["Monotone step"].copy()
    # Use the measured 1.2 mm first-visit fringe from each segment to predict that
    # same segment on the return. Select the aperture damping on 2 mm training strokes.
    reference = data[0]-models["Monotone step"][0]
    support = (np.abs(X) <= 17)[None, :, None] & ~segment_holdout[:, None, None]
    scale = np.clip(np.nansum(np.where(support, (data[2]-models["Monotone step"][2])*reference, np.nan))
                    / np.nansum(np.where(support, reference**2, np.nan)), .01, 1)
    models["Narrow-iris profile transfer"] += reference[None]*scale**((iris-1.2)/.8)
    return models, segment_holdout


def broadband_transfer(history, records, measurement):
    observed = read_image(measurement).astype(np.float32)/257
    labels, _ = geometry(history, observed)
    record, = [r for r in records if r["iris"] == 2.4]
    reference = read_image(record["folder"] / record["frames"][0]["full_frame_path"])
    proof = register_views(np.rint(observed).astype(np.uint8), reference, np.full(labels.shape, 255, np.uint8), {},
                           exclude_bottom=0)
    if (proof is None or proof["inliers"] < 15 or proof["inlier_rmse_target_px"] > 1.5
            or not .97 <= proof["pixel_scale_relative_to_reference"] <= 1.03):
        raise ValueError(f"Unverified broadband transfer: {proof}")
    affine = np.asarray(proof["matrix_reference_to_target"])
    references = image_stack(record["folder"], record["frames"], transform=affine, shape=labels.shape)
    reference = references.mean(axis=0)
    fixed = np.broadcast_to(np.all(references < 250, axis=0), observed.shape)
    good = fixed & (observed < 250)
    folds = spatial_folds(labels.shape)
    oxide_mask = regions(labels)[0] & (folds == 0) & good.all(axis=2)
    earlier_oxide, _, _ = background(reference, oxide_mask, None, (folds+np.indices(labels.shape)[1]//64)%5)
    later_oxide, _, _ = background(observed, oxide_mask, None, (folds+np.indices(labels.shape)[1]//64)%5)
    flat = np.median((observed/reference)[oxide_mask], axis=0)
    models = {"Oxide gain": reference*flat, "Spatial oxide gain": reference/earlier_oxide*later_oxide}
    fit = (folds == 0) & good.all(axis=2)
    sample_in = reference[fit][::4]
    sample_out = observed[fit][::4]
    coefficients = np.stack([least_squares(lambda p: p[0]*sample_in[:, c]+p[1]-sample_out[:, c],
                                           [flat[c], 0.], loss="soft_l1", f_scale=1.).x for c in range(3)])
    models["Affine RGB transfer"] = reference*coefficients[:, 0]+coefficients[:, 1]
    ratio = reference/earlier_oxide
    corrected = np.empty_like(observed)
    for c in range(3):
        x, y = ratio[..., c][fit][::4], (observed/later_oxide)[..., c][fit][::4]
        coeff = least_squares(lambda p: (1+p[0]*(x-1)+p[1]*(x-1)**2-y)*100,
                              [1., 0.], bounds=([.5, -2.], [1.5, 2.]), loss="soft_l1", f_scale=1.).x
        corrected[..., c] = later_oxide[..., c]*(1+coeff[0]*(ratio[..., c]-1)+coeff[1]*(ratio[..., c]-1)**2)
    models["Spatial oxide plus contrast calibration"] = corrected
    tuning = good & (folds == 1)[..., None]
    chosen = min(models, key=lambda name: rms((models[name]-observed)[tuning]))
    held = good & (folds >= 2)[..., None]
    return observed, np.clip(models[chosen], 0, 255), good, chosen, {
        name: rms((image-observed)[held]) for name, image in models.items()}


def plots(directory, records, data, strokes, models, withheld, broadband):
    plt = pyplot()
    irises = np.array([row["iris"] for row in records])
    index = [stroke["short"] for stroke in strokes].index("P3")
    near = (np.abs(X) <= 17)[None, None, :, None] & np.isfinite(data)
    held = near & (np.arange(len(records))[:, None, None, None] < 4)
    held &= (np.isin(np.arange(len(records)), (1, 3))[:, None, None, None] |
             withheld[None, :, None, None])
    scores = {name: rms((prediction-data)[held]) for name, prediction in models.items()}
    physical = min((name for name in models if name.startswith("Abbe")), key=scores.get)
    ripple = min(("Damped fringe", "Separate lobes"), key=scores.get)
    fig, grid = plt.subplots(2, 3, figsize=(13.1, 6.7), layout="constrained")
    titles = ["1.2 mm · first visit", "1.2 mm · return", "2.0 mm", "2.4 mm", "8.5 mm · control"]
    bounds = np.nanpercentile(data[:, index, :, 0], [.2, 99.8])
    for i, (axis, caption) in enumerate(zip(grid.flat, titles)):
        axis.scatter(X, data[i, index, :, 0], label="Measured", color="#222", s=13, zorder=5)
        if i < 4:
            axis.plot(X, models["Monotone step"][i, index, :, 0], label="Monotone step", color="#8f9499")
            for label, style, color in ((physical, "-", "#2864a6"), (ripple, "-", "#da7c33"),
                                       ("Narrow-iris profile transfer", "--", "#2e8a68")):
                if i == 0 and label == "Narrow-iris profile transfer":
                    continue
                axis.plot(X, models[label][i, index, :, 0], style, label=label, color=color)
        axis.set(xlim=(-19, 19), ylim=(bounds[0]-1.5, bounds[1]+1.5), xlabel="Distance toward 2L (px)",
                 ylabel="Red contrast (%)", title=caption)
    handles, legend = grid[0, 1].get_legend_handles_labels()
    area = grid.flat[-1]
    amplitudes = peak_to_trough(data)[..., 0]
    xs = np.arange(len(records))
    for k in range(len(strokes)):
        area.scatter(xs, amplitudes[:, k], s=10, color="#aaa")
    area.scatter(xs, np.nanmedian(amplitudes, axis=1), color="#222", marker="_", s=190, linewidths=2)
    area.set(title="All marked 1L → 2L edges", ylabel="Fringe excursion beyond plateaus (pp)",
             xticks=xs, xticklabels=["1.2", "1.2 ret.", "2.0", "2.4", "8.5"])
    fig.legend(handles, legend, loc="outside lower center", frameon=False, ncols=5, fontsize=8)
    fig.savefig(directory / "aperture-edge-ringing-50x.png", dpi=180)
    plt.close(fig)
    for i, row in enumerate(records):
        print(row["iris"], row["exposure_ms"], "P3 red excursion", amplitudes[i, index],
              "median red excursion", np.nanmedian(amplitudes[i]), "median RGB", np.nanmedian(peak_to_trough(data)[i], axis=0))
    print("Held narrow-aperture profile RMS (pp)", sorted(scores.items(), key=lambda row: row[1])[:7])

    measured, predicted, valid_broadband, chosen, comparisons = broadband
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5), layout="constrained")
    for axis, image, title in zip(axes[:2], (measured, predicted), ("Measured · Dec 17", "Registered image transfer · Dec 11")):
        axis.imshow(np.clip(image/255, 0, 1))
        axis.set(title=title, xticks=[], yticks=[])
    err = np.sqrt(np.mean((predicted-measured)**2, axis=2))
    error = axes[2].imshow(np.where(valid_broadband.all(axis=2), err, np.nan), cmap="magma", vmin=0, vmax=8)
    axes[2].set(title=f"Residual · held-out RMS {comparisons[chosen]:.2f} DN", xticks=[], yticks=[])
    fig.colorbar(error, ax=axes[2], shrink=.7, label="Camera DN")
    fig.suptitle("WSe₂ and SiO₂ at 50× · broadband · 2.4 mm iris")
    fig.savefig(directory / "broadband-image-prediction-50x.png", dpi=175)
    plt.close(fig)
    print("Broadband held-out RMS (DN)", chosen, comparisons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--measurement", type=Path)
    args = parser.parse_args()
    records = inputs(args.history)
    data, strokes = edge_data(records, args.review)
    models, withheld = fit_ringing(data, np.array([row["iris"] for row in records]), strokes)
    measurement = args.measurement or args.output / "broadband-average-50x.png"
    result = broadband_transfer(args.history, records, measurement)
    plots(args.output, records, data, strokes, models, withheld, result)


if __name__ == "__main__":
    main()
