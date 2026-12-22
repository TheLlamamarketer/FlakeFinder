"""Factor the December 17 detector regression on archived Linear brightfield."""

import argparse
from itertools import product
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.flake_candidates import fit_substrate, valid_pixels
from flakefinder.analysis.layer_profiles import classify_views, fit_models, masks_from_archive, align_view
from flakefinder.analysis.report import pyplot
from flakefinder.detection.region_layer_map import contrast_features, extract_regions, model_scores
from flakefinder.imaging.images import write_json
from flakefinder.optics.prepare import write_rows
from tools.lab.dec17_review import blocks, burst, conditions, gain_image, mean_frames, metadata_check, normalize
from tools.lab.dec21_broadband_50x import load


ROOT = Path("results/2026-12-16")
BASELINE = ROOT/"profiles.json"
REFIT = Path("results/2026-12-17/fit/profiles.json")
METHODS = ("legacy plane", "global shape", "local oxide")
CANDIDATES = (("legacy plane", False, False), ("global shape", True, True),
              ("local oxide", False, True), ("local oxide", True, True))


def local_background(image, valid, level):
    """Interpolate robust substrate anchors using only color and image coordinates."""
    medians = list(blocks(image, valid))
    centers = np.array([x for x, _ in medians])
    samples = np.array([rgb for _, rgb in medians])
    relative = samples/level
    keep = (np.max(abs(relative-1), axis=1) < .055)
    if keep.sum() < 12:
        raise ValueError("Insufficient near-oxide blocks for local interpolation")
    # A finite interpolation length leaves unsupported neighborhoods at the global level.
    h, w = valid.shape
    x, y = np.meshgrid(np.linspace(-1, 1, 90), np.linspace(-1, 1, 64))
    distance2 = (x[..., None]-centers[keep, 0])**2 + (y[..., None]-centers[keep, 1])**2
    weights = np.exp(-distance2/(2*.15**2))
    correction = (weights @ (samples[keep]-level))/(weights.sum(axis=2, keepdims=True)+1.)
    return level + cv2.resize(correction.astype(np.float32), (w, h))


def transform(rgb, method, sensor_gain, legacy, modern, exposure):
    """Change one photometric factor at a time; model selection happens separately."""
    corrected = rgb if sensor_gain is None else rgb*sensor_gain
    valid = valid_pixels(rgb, None, None, None).astype(bool)
    if method == "legacy plane":
        image = np.rint(corrected).clip(0, 255).astype(np.uint8)
        anchor = np.asarray(legacy["anchor_rgb_dn"])*exposure/legacy["exposure_us"]
        oxide, evidence = fit_substrate(image, valid, anchor)
        if oxide is None:
            raise ValueError(f"No legacy substrate plane: {evidence}")
        return contrast_features(cv2.bilateralFilter(image, 5, 8, 2), oxide), valid, np.median(oxide[::8, ::8], axis=(0, 1))
    _, colors, good, level, _ = normalize(corrected, modern | {"sensor_model": None})
    if method == "global shape":
        return colors, good & valid, level
    surface = local_background(corrected, valid, level)
    return contrast_features(cv2.bilateralFilter(corrected, 5, 8, 2), surface), valid, level


def train_models(history, old, updated, gain):
    layers = history / "2026-12-16/Layers and aperture/layers"
    training = layers/"annotated-intermediate-20261216-134817"
    attempts = {r["attempt"]: r for r in load(ROOT/"session-field-registration.json") if r["accepted"]}
    truth, evidence = masks_from_archive(history/"2026-12-15", (2048, 2880))
    x, y, w, h = evidence["boxes"]["0L"]
    truth[y:y+h, x:x+w] = 0
    truth[~np.isin(truth, (0, 1, 2, 5))] = 255
    data = {}
    for iris in (2.4, 8.5):
        baseline = old[str(iris)]
        modern = updated.get(str(iris), baseline)
        matching = [r for r in conditions(training) if r[1]["optics"]["aperture_mm"] == iris and r[0] in attempts]
        if matching:
            attempt, context, meta, files = matching[0]
            mapped = cv2.warpAffine(truth, np.asarray(attempts[attempt]["evidence"]["matrix_reference_to_target"]),
                                    (2880, 2048), flags=cv2.INTER_NEAREST, borderValue=255)
        else:
            from flakefinder.analysis.layer_profiles import ref_data
            _, reference = ref_data(history/"2026-12-15")
            _, files = reference[iris][:2]
            mapped = truth
            meta = {"exposure_us": baseline["exposure_us"]}
        rgb = mean_frames(files)
        core = np.logical_or.reduce([distance_transform_edt(mapped == k) > 3 for k in (0, 1, 2, 5)])
        yy, xx = np.ogrid[:2048, :2880]
        train = core & ((yy//24+xx//24)%2 == 0)
        for method, use_gain in product(METHODS, (False, True)):
            if iris != 2.4 and use_gain:
                continue
            try:
                colors, valid, _ = transform(rgb, method, gain if use_gain else None, baseline, modern, meta["exposure_us"])
            except ValueError:
                continue
            data[iris, method, use_gain] = fit_models(colors, mapped, train & valid)
    return data


def regions(colors, valid, models, pitch, mode):
    """Discover connected regions, including a region-first classifier."""
    if mode == "production regions":
        classified, _ = classify_views([(colors, valid, models)])
        _, components, proposals = extract_regions(classified, max(25,int(5/pitch**2)), 3, 0,
                                                  forbidden=classified==255)
        accepted = [dict(id=r["region_id"], label=r["layer"], x=r["center_x_px"], y=r["center_y_px"],
                         area_um2=r["area_px"]*pitch**2, extent_um=max(r["width_px"],r["height_px"])*pitch)
                    for r in proposals if max(r["width_px"],r["height_px"])*pitch>5]
        return components, accepted
    if mode == "pixel class":
        classified, _ = classify_views([(colors, valid, models)])
        seed = np.isin(classified, [1, 2, 5])
    else:
        # A fixed fraction of the training 1L red response supplies the discovery threshold.
        center = models[1][0] if 1 in models else models["1"][0]
        seed = valid & (colors[..., 0] < .5*center[0])
    seed = cv2.morphologyEx(seed.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    _, components, properties, centers = cv2.connectedComponentsWithStats(seed, 8)
    classes = sorted(int(k) for k in models)
    class_models = [models[k] if k in models else models[str(k)] for k in classes]
    formatted = [(np.asarray(m[0]), np.asarray(m[1]), m[2]) for m in class_models]
    valid_candidates = []
    for k in np.flatnonzero(properties[:, cv2.CC_STAT_AREA]*pitch**2 >= 5):
        if k == 0:
            continue
        x, y, w, h, count = map(int, properties[k])
        if max(w, h)*pitch <= 5 or count > colors.shape[0]*colors.shape[1]*.08 or count/(w*h) < .18:
            continue
        if x == 0 or y == 0 or x+w == colors.shape[1] or y+h == colors.shape[0]:
            continue
        pixels = components[y:y+h, x:x+w] == k
        patch = colors[y:y+h, x:x+w][pixels]
        median = np.median(patch, axis=0)
        distances = model_scores(median[None], formatted)[0]
        best = int(distances.argmin())
        if mode == "region class" and (classes[best] == 0 or distances[best] > 1):
            continue
        valid_candidates.append(dict(id=int(k), label=classes[best], x=float(centers[k][0]), y=float(centers[k][1]),
                                     area_um2=count*pitch**2, extent_um=max(w, h)*pitch, bbox=(x,y,w,h),
                                     median_rgb_contrast=median.tolist()))
    return components, valid_candidates


def run(history, out):
    old = load(BASELINE)["profiles"]
    updated = load(REFIT)["profiles"]
    gain = gain_image((2048, 2880), updated["2.4"]["sensor_model"])
    trained = train_models(history, old, updated, gain)
    folder = history/"2026-12-16/Layers and aperture/layers/verified-mono-20261216-124602"
    truth = np.load(history/"2026-12-16/Reviews/reviews/offline-20261216-131122/independent-mask.npy", allow_pickle=False)
    matrix = np.asarray(load(ROOT/"objective-matrices.json")["objectives"]["20"]["pixel_to_stage_um"])
    pitch = np.sqrt(abs(np.linalg.det(matrix)))
    ablation, instances, candidates_by_view, rejected, shifts = [], [], {}, [], {}
    first = None

    def evaluate(rgb, meta, iris, field, labels, *, negative=False):
        baseline = old[str(iris)]
        modern = updated.get(str(iris), baseline)
        full = labels is None
        if full:
            crop = np.s_[:, :]
        else:
            ys, xs = np.where(labels != 255)
            crop = np.s_[ys.min():ys.max()+1, xs.min():xs.max()+1]
        for method, applied in product(METHODS, (False, True)):
            if applied and iris != 2.4:
                continue
            if full and (method, applied) not in [(m, g) for m, g, _ in CANDIDATES]:
                continue
            try:
                colors, good, level = transform(rgb, method, gain if applied else None, baseline, modern, meta["exposure_us"])
            except ValueError as exc:
                rejected.append(dict(field=field, aperture_mm=iris, method=method, gain=applied, reason=str(exc)))
                continue
            for refit in (False, True):
                configuration = (method, applied, refit)
                if full and configuration not in CANDIDATES:
                    continue
                models = trained.get((iris, method, applied)) if refit else baseline["models"]
                if models is None or not ({0, 1} <= set(map(int, models))):
                    rejected.append(dict(field=field, aperture_mm=iris, method=method, gain=applied,
                                         reason="Insufficient training support for oxide and 1L"))
                    continue
                name = f"{method} | {'gain' if applied else 'native'} | {'refit' if refit else 'frozen'}"
                if labels is not None:
                    classified, _ = classify_views([(colors[crop], good[crop], models)])
                    for layer in (0, 1):
                        mask = labels[crop] == layer
                        denom = int(mask.sum())
                        ablation.append(dict(field=field, aperture_mm=iris, method=method, gain=applied, refit=refit,
                                             layer=layer, pixels=denom, correct=int(np.count_nonzero((classified==layer)&mask)),
                                             recall=float(np.mean(classified[mask]==layer)), assigned_2L=float(np.mean(classified[mask]==2)),
                                             measured_median_rgb=np.median(colors[crop][mask], axis=0).tolist(),
                                             spatial_rgb_covariance=np.cov(colors[crop][mask], rowvar=False).tolist(),
                                             model_center=models[layer if layer in models else str(layer)][0],
                                             substrate_rgb_dn=level.tolist()))
                if configuration not in CANDIDATES:
                    continue
                modes = ("production regions", "region class")
                for segmentation in modes:
                    components, found = regions(colors, good, models, pitch, segmentation)
                    size = np.bincount(components[labels==1], minlength=components.max()+1) if labels is not None else None
                    overlap = max((size[r["id"]] for r in found), default=0) if size is not None else None
                    class_overlap = max((size[r["id"]] for r in found if r["label"]==1), default=0) if size is not None else None
                    if size is not None:
                        for item in found:
                            item["verified_1L_overlap_fraction"] = float(size[item["id"]]/np.count_nonzero(labels==1))
                    area = float(good.sum()*pitch*pitch/1e6)
                    instances.append(dict(field=field, aperture_mm=iris, name=name, segmentation=segmentation,
                                          candidates=len(found), valid_area_mm2=area, known_1L_overlap_fraction=(
                                              overlap/np.count_nonzero(labels==1) if labels is not None else None),
                                          known_1L_class_overlap_fraction=(
                                              class_overlap/np.count_nonzero(labels==1) if labels is not None else None),
                                          false_proposals_per_mm2=len(found)/area if negative else None,
                                          truth_scope="operator bare field" if negative else "known positive interior only"))
                    candidates_by_view[field, name, segmentation] = found

    for attempt, context, meta, frames in conditions(folder):
        iris = context["optics"]["aperture_mm"]
        baseline = old[str(iris)]
        metadata_check(context, meta, baseline | {"optics": baseline["source_setting"]})
        rgb = mean_frames(frames)
        if first is None:
            first = rgb
            current = truth
            shifts[attempt] = np.zeros(2)
        else:
            _, shift, _ = align_view(first, rgb, (rgb, valid_pixels(rgb, None, None, None), {}))
            shifts[attempt] = np.asarray(shift)
            current = cv2.warpAffine(truth, np.float32([[1, 0, shift[0]], [0, 1, shift[1]]]), truth.shape[::-1],
                                     flags=cv2.INTER_NEAREST, borderValue=255)
        evaluate(rgb, meta, iris, attempt, current)
    base = history/"2026-12-16/Calibration"
    # Alternating frames are a temporal check at the gain-map site, not a held-out blank substrate site.
    for code in ("130720", "130755"):
        path, = base.glob(f"high-snr_20261216_{code}*")
        ctx, meta, files = burst(path)
        iris = ctx["optics"]["aperture_mm"]
        evaluate(mean_frames(files[1::2]), meta, iris, path.name, None, negative=True)
    write_rows(out/"detector-ablation.csv", ablation)
    write_rows(out/"region-proposals.csv", instances)
    write_rows(out/"detector-rejections.csv", rejected)
    write_json(out/"region-locations.json", [{"field": k[0], "model": k[1], "segmentation": k[2], "regions": v}
                                              for k,v in candidates_by_view.items()])
    revisits = []
    wide, = [name for name in shifts if "8.5" in name]
    search = candidates_by_view.get((wide, "legacy plane | native | frozen", "region class"), [])
    for (field, method, segment), proposed in candidates_by_view.items():
        if "2.4" not in field or field not in shifts or segment != "region class":
            continue
        for candidate in search:
            location = np.array([candidate["x"],candidate["y"]])-shifts[wide]
            ranked = sorted((float(np.linalg.norm(np.array([p["x"],p["y"]])-shifts[field]-location)*pitch),k)
                            for k,p in enumerate(proposed))
            matched = bool(ranked and ranked[0][0] <= 10.)
            target = proposed[ranked[0][1]] if matched else None
            revisits.append(dict(wide=wide,revisit=field,revisit_model=method,wide_candidate=candidate["id"],
                                 wide_extent_um=candidate["extent_um"], associated=matched,
                                 association_distance_um=ranked[0][0] if matched else None,
                                 wide_verified_1L_overlap=candidate["verified_1L_overlap_fraction"],
                                 revisit_verified_1L_overlap=target["verified_1L_overlap_fraction"] if target else None,
                                 wide_layer=candidate["label"],revisit_layer=target["label"] if target else None))
    write_rows(out/"wide-to-narrow-revisit.csv", revisits)
    plot(out, ablation, instances)


def plot(out, rows, regions_data):
    plt = pyplot()
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), layout="constrained")
    visit = [r for r in rows if r["field"].startswith("01-aperture-2.4")]
    states = {(r["method"], r["gain"], r["refit"]) for r in visit}
    states = sorted(states, key=lambda s: (METHODS.index(s[0]), s[1], s[2]))
    recall = {(r["method"], r["gain"], r["refit"], r["layer"]): 100*r["recall"] for r in visit}
    y = np.arange(len(states))
    for layer, label, offset in ((0, "Oxide", -.16), (1, "Verified 1L", .16)):
        axes[0].barh(y+offset, [recall[(*s, layer)] for s in states], height=.29, label=label)
    labels = [f"{method} · {'gain' if gain else 'native'} · {'refit' if refit else 'frozen'}"
              for method, gain, refit in states]
    axes[0].set(xlabel="Interior recall (%)", title="First 2.4 mm visit · inspected field",
                yticks=y, yticklabels=labels, xlim=(0, 105))
    axes[0].invert_yaxis()
    axes[0].legend(frameon=False, loc="upper center", bbox_to_anchor=(.5, -.11), ncol=2)
    negatives = [r for r in regions_data if r["false_proposals_per_mm2"] is not None and r["aperture_mm"] == 2.4]
    names = list(dict.fromkeys(r["name"] for r in negatives))
    for segmentation, marker, offset in (("production regions", "o", -.13), ("region class", "x", .13)):
        choices = {r["name"]: r["false_proposals_per_mm2"] for r in negatives if r["segmentation"] == segmentation}
        axes[1].scatter([choices[name] for name in names], np.arange(len(names))+offset,
                        marker=marker, label=segmentation)
    axes[1].set(xlabel="False proposals per valid mm²", title="2.4 mm · operator-cleared field",
                yticks=range(len(names)), yticklabels=[name.replace(" | ", " · ") for name in names])
    axes[1].set_xscale("symlog", linthresh=2)
    axes[1].set(xlim=(-.2, 750), xticks=[0, 1, 10, 100, 500], xticklabels=["0", "1", "10", "100", "500"])
    axes[1].invert_yaxis()
    axes[1].legend(frameon=False, loc="upper center", bbox_to_anchor=(.5, -.11), ncol=2)
    fig.savefig(out/"detector-ablation.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    run(args.history, args.output)
