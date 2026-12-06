"""Reproduce the slide images from saved microscopy data and masks."""

import csv
import json

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LogNorm
from matplotlib.lines import Line2D
from matplotlib.patches import Ellipse
from scipy.ndimage import binary_fill_holes, find_objects

from .dataset import IMAGE_PATH, LAYER_STYLES, PROJECT_ROOT, RESULTS_DIR, load_image
from .region_layer_map import estimate_background, substrate_pixels
from .sio2_regions import (
    CONTRAST_NAMES, OUT as SIO2_RESULTS, REPEAT_OF, TEST, TRAIN, classify_regions, connected_ids,
    connected_regions, field_contrast, model_distance, reduced_image, reduced_mask,
    score_shapes, sio2_calibration, unsupervised_pixels, write_csv,
)


OUT = PROJECT_ROOT / "results" / "presentation" / "2026-11-25"
LAYER_COLORS = ("#087a54", "#0074b3", "#a96100", "#91429a", "#c8344d")
RGB_COLORS = ("#cc3c44", "#168350", "#2665bb")
GRAY = "#677588"
GATE = .045
SCREEN_AREA = 300
SCREEN_WIDTH = 10
SCREEN_HOLES = .12
SCREEN_SHARE = .60


def figure(title, subtitle):
    fig = plt.figure(figsize=(13.33, 7.5), facecolor="#fbfcff")
    fig.text(.055, .930, title, size=25, weight="bold", color="#17243a")
    fig.text(.056, .875, subtitle, size=14, color="#46546a")
    return fig


def save(fig, name):
    fig.savefig(OUT / name, dpi=160)
    plt.close(fig)


def image_panel(ax, image, title, **kwargs):
    ax.imshow(image, interpolation="nearest", **kwargs)
    ax.set_title(title, loc="left", pad=8)
    ax.axis("off")


def sample(values, mask, count=2000, seed=11):
    indices = np.flatnonzero(mask)
    if len(indices) > count:
        indices = np.random.default_rng(seed).choice(indices, count, replace=False)
    return values.reshape(-1, 3)[indices]


def points(ax, data, color, i, j, **kwargs):
    ax.scatter(data[:, i], data[:, j], c=color, s=7, linewidths=0, alpha=.22)
    median = np.median(data, axis=0)
    ax.scatter(median[i], median[j], marker="D", s=65, c=color, ec="white", lw=1, **kwargs)


def layout_axis(ax, xlabel, ylabel):
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.grid(alpha=.18, zorder=0)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)


def reference_figures():
    image = load_image(IMAGE_PATH)
    masks = np.array([load_image(v["path"], mask=True) for v in LAYER_STYLES.values()])
    union = masks.any(axis=0)
    unique = masks.sum(axis=0) == 1
    core = [cv2.erode((mask & unique).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            for mask in masks]
    background, fit = estimate_background(image)
    contrast = field_contrast(image, background)
    quiet = substrate_pixels(image, background) & ~union
    outside = np.max(np.abs(contrast), axis=2) >= GATE
    x, y, w, h = cv2.boundingRect(union.astype(np.uint8))
    crop = np.s_[max(0, y - 130):y + h + 75, x - 120:x + w + 125]

    fig = figure("WSe₂ reference · annotated 1L–5L terraces",
                 "90 nm SiO₂/Si · 100× reference · diamonds mark sampled color medians")
    left, right = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1.05, 1]})
    fig.subplots_adjust(left=.06, right=.95, bottom=.13, top=.81, wspace=.29)
    annotated = image[crop].copy()
    for mask, color in zip(masks, LAYER_COLORS):
        rgb = tuple(round(255 * (.57 * channel + .43))
                    for channel in matplotlib.colors.to_rgb(color))
        contours, _ = cv2.findContours(np.uint8(mask[crop]), cv2.RETR_LIST,
                                       cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(annotated, contours, -1, rgb, 7)
    image_panel(left, annotated, "Microscope image with annotation outlines")
    offsets = [(-21, 30), (15, 37), (40, -5), (42, -36), (-28, 24)]
    for number, (mask, color, offset) in enumerate(zip(masks, LAYER_COLORS, offsets), 1):
        distance = cv2.distanceTransform(np.uint8(mask[crop]), cv2.DIST_L2, 5)
        row, column = np.unravel_index(distance.argmax(), distance.shape)
        left.annotate(f"{number}L", xy=(column, row), xytext=offset, textcoords="offset points",
                      ha="center", va="center", color="white", size=11, weight="bold",
                      arrowprops={"arrowstyle": "-", "color": "white", "lw": 1.1},
                      bbox={"boxstyle": "round,pad=.19", "facecolor": color, "edgecolor": "white",
                            "linewidth": .7})
    h, w = annotated.shape[:2]
    left.plot([w - 450, w - 109], [h - 120] * 2, color="white", linewidth=3)
    left.text(w - 280, h - 142, "10 µm", color="white", ha="center", va="bottom", size=12,
              bbox={"facecolor": "#243245", "alpha": .8, "pad": 3, "edgecolor": "none"})
    for name, group, color in zip(["Substrate", "1L", "2L", "3L", "4L", "5L"],
                                  [quiet, *core], [GRAY, *LAYER_COLORS]):
        vals = sample(image, group).astype(float)
        fractions = 100 * vals / vals.sum(axis=1, keepdims=True)
        points(right, fractions, color, 0, 1, label=name)
    right.set_title("RGB fractions of the recorded intensities", loc="left")
    layout_axis(right, "Red fraction of R + G + B (%)", "Green fraction of R + G + B (%)")
    right.legend(loc="best", ncols=2, frameon=False, fontsize=11)
    save(fig, "01_wse2_reference_rgb.png")

    fig = figure("Removing the dominant substrate population",
                 "WSe₂ reference · C = 100 × (recorded RGB − local substrate RGB) / substrate RGB")
    ax = fig.subplots(2, 2)
    fig.subplots_adjust(left=.078, right=.90, bottom=.17, top=.81, hspace=.48, wspace=.34)
    image_panel(ax[0, 0], np.uint8(np.rint(background[crop])), "Estimated substrate RGB")
    image_panel(ax[0, 1], np.where(outside[crop], 100 * contrast[crop][..., 0], 0),
                "Red contrast after gating", cmap="RdBu_r", vmin=-45, vmax=45)
    bar = fig.colorbar(ax[0, 1].images[0], ax=ax[0, 1], fraction=.046, pad=.03)
    bar.set_label("Red contrast (%)")
    sampled = 100 * contrast[::3, ::3]
    gate = outside[::3, ::3]
    bins = np.linspace(-65, 65, 156)
    all_bins = np.histogram2d(sampled[..., 0].ravel(), sampled[..., 1].ravel(), bins=bins)[0]
    kept_bins = np.histogram2d(sampled[gate, 0], sampled[gate, 1], bins=bins)[0]
    for axis, counts, title in zip(ax[1], (all_bins, kept_bins),
                                   ("All field pixels", "After 4.5% per-channel substrate gate")):
        density = axis.pcolormesh(bins, bins, counts.T, cmap="cividis",
                                   norm=LogNorm(vmin=1, vmax=all_bins.max()), shading="flat")
        axis.set_xlim(-57, 45)
        axis.set_ylim(-38, 48)
        axis.set_title(title, loc="left")
        layout_axis(axis, "Red contrast (%)", "Green contrast (%)")
    cax = fig.add_axes([.918, .17, .013, .255])
    fig.colorbar(density, cax=cax, label="Sampled pixels per bin")
    fig.text(.079, .051,
             f"{1 - outside.mean():.1%} of field pixels removed · "
             f"{np.count_nonzero(outside & np.any(core, axis=0)) / sum(m.sum() for m in core):.1%}"
             " of labeled interior pixels retained", size=13, color="#46546a")
    save(fig, "02_wse2_substrate_removal.png")

    values = [100 * contrast[mask] for mask in core]
    stats = np.asarray([np.percentile(group, [10, 50, 90], axis=0) for group in values])
    fig = figure("WSe₂ layer signatures after local substrate correction",
                 "Labeled interiors on one flake · center and 10–90% pixel ranges")
    axes = fig.subplots(1, 3)
    fig.subplots_adjust(left=.065, right=.969, bottom=.20, top=.81, wspace=.39)
    for ax, channel in zip(axes[:2], (1, 2)):
        for number, (color, mask) in enumerate(zip(LAYER_COLORS, core), 1):
            points(ax, 100 * sample(contrast, mask), color, 0, channel, label=f"{number}L")
        name = "Green" if channel == 1 else "Blue"
        ax.set_title(f"Red and {name.lower()} contrast", loc="left")
        layout_axis(ax, "Red contrast (%)", f"{name} contrast (%)")
        ax.axhline(0, lw=1, color="#b4bdc7")
        ax.axvline(0, lw=1, color="#b4bdc7")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center",
               bbox_to_anchor=(.36, .05), ncols=5, frameon=False)
    right = axes[2]
    for channel, (label, color) in enumerate(zip("RGB", RGB_COLORS)):
        lo, median, hi = stats[:, :, channel].T
        right.errorbar(np.arange(1, 6) + .10 * (channel - 1), median,
                       yerr=[median - lo, hi - median], color=color, capsize=3,
                       marker="o", markersize=5, label=label)
    right.axhline(0, lw=1, color="#b4bdc7")
    right.set_xticks(range(1, 6), [f"{i}L" for i in range(1, 6)])
    right.set_title("RGB signatures by layer", loc="left")
    layout_axis(right, "Annotated layer", "Contrast (%)")
    right.legend(frameon=False, ncols=3, loc="lower right", fontsize=11)
    save(fig, "03_wse2_layer_contrast.png")
    return {
        "background_fit": fit,
        "all_field_fraction_outside_gate": float(outside.mean()),
        "labeled_core_fraction_retained": [float(outside[mask].mean()) for mask in core],
        "core_pixel_counts": [int(mask.sum()) for mask in core],
        "layer_contrast_percentiles_10_50_90_rgb": stats.tolist(),
    }


def mask_screen(mask):
    instances = connected_ids(mask)
    qualifying = np.zeros(int(instances.max()) + 1, np.int32)
    rows = []
    for index, box in enumerate(find_objects(instances), 1):
        shape = instances[box] == index
        area = int(shape.sum())
        if area < 60:
            continue
        filled_area = int(binary_fill_holes(shape).sum())
        hole_fraction = 1 - area / filled_area
        width = 2 * float(cv2.distanceTransform(np.pad(shape.astype(np.uint8), 1),
                                                cv2.DIST_L2, 5).max())
        passes = area >= SCREEN_AREA and width >= SCREEN_WIDTH and hole_fraction <= SCREEN_HOLES
        qualifying[index] = passes
        rows.append(dict(component=index, area_px=area, diameter_px=width,
                         hole_fraction=hole_fraction, qualifies=passes))
    ids = np.where(qualifying, np.cumsum(qualifying), 0)[instances]
    return ids, rows


def mask_screen_figure(fields):
    fig = figure("Screening SiO₂ annotations before prediction",
                 "Terrace criteria · at least 300 px area, 10 px interior diameter, at most 12% enclosed holes")
    grid = fig.add_gridspec(2, 3, left=.055, right=.96, top=.81, bottom=.13, hspace=.34,
                           height_ratios=[.93, 1.13], wspace=.23)
    for index, name in enumerate(("105", "122", "109")):
        row = fields[name]
        ax = fig.add_subplot(grid[0, index])
        mask, ids = row["mask"], row["ids"]
        # Frame the largest annotated component and its neighbors for a readable example.
        ids_all = connected_ids(mask)
        largest = np.bincount(ids_all[mask]).argmax()
        x, y, w, h = cv2.boundingRect(np.uint8(ids_all == largest))
        frame = np.s_[max(0, y - 25):y + h + 25, max(0, x - 32):x + w + 32]
        palette = np.uint8([(26, 33, 45), (245, 173, 87), (83, 219, 173)])
        shown = palette[np.uint8(mask[frame]) + np.uint8(ids[frame] > 0)]
        image_panel(ax, shown, f"Image {name} · {row['share']:.0%} qualifying")
    ax = fig.add_subplot(grid[1, :])
    ordered = sorted((r for r in fields.values() if not r["repeat"]), key=lambda r: r["share"])
    ax.bar([r["name"] for r in ordered], [100 * r["share"] for r in ordered],
           color=["#219b78" if r["pass"] else "#d58128" for r in ordered], width=.65)
    ax.axhline(100 * SCREEN_SHARE, color="#344259", linestyle="--", lw=1.5)
    ax.text(-.40, 100 * SCREEN_SHARE + 3, "60% field threshold", color="#344259", size=11)
    ax.set_ylim(0, 105)
    layout_axis(ax, "Image ID", "Qualifying mask area (%)")
    save(fig, "04_sio2_mask_screen.png")


def validation_figure(rows):
    fields = len({row["field"] for row in rows})
    fig = figure("Connected-shape detection on usable SiO₂ masks",
                 f"{fields} screened positive views · one-to-one mask matching at IoU ≥ 0.50")
    left, right = fig.subplots(1, 2)
    fig.subplots_adjust(left=.08, right=.95, top=.79, bottom=.21, wspace=.34)
    methods = ("mask_free", "region_color", "pixel_color")
    colors = ("#6485b1", "#168b75", "#a076bd")
    labels = ("Contrast shapes\nonly", "Whole-shape\ncolor", "Pixel color\nthen shape")
    x = np.arange(3)
    totals = [sum(r["matches"] for r in rows if r["method"] == method) for method in methods]
    proposals = [sum(r["predictions"] for r in rows if r["method"] == method) for method in methods]
    denominator = sum(r["annotations"] for r in rows if r["method"] == methods[0])
    bars = left.bar(x, totals, color=colors, width=.62)
    left.bar_label(bars, labels=[f"{n}/{denominator}" for n in totals], padding=5, size=16)
    left.set_ylim(0, 1.16 * denominator)
    layout_axis(left, "", "Matched annotated shapes")
    bars = right.bar(x, proposals, color=colors, width=.62)
    right.bar_label(bars, labels=[str(n) for n in proposals], padding=5, size=16)
    right.set_ylim(0, 1.14 * max(proposals))
    layout_axis(right, "", "All proposed shapes in those views")
    for axis in (left, right):
        axis.set_xticks(x, labels)
    with (SIO2_RESULTS / "fields.csv").open(newline="", encoding="utf-8") as source:
        controls = [r for r in csv.DictReader(source) if r["field"].startswith("no mono/")
                    and not r["repeat_of"]]
    control_counts = [sum(int(r["predicted_shapes"]) for r in controls if r["method"] == method)
                      for method in ("mask_free", "sio2_region_color", "sio2_connected")]
    total_controls = len({r["field"] for r in controls})
    fig.text(.08, .071, f"Separate no-mono controls ({total_controls} views) · "
             f"{control_counts[0]} contrast proposals · {control_counts[1]} whole-shape calls · "
             f"{control_counts[2]} pixel-first calls", size=13, color="#46546a")
    save(fig, "05_sio2_shape_results.png")


def sio2_color_figure(calibration, fields, examples):
    fig = figure("A usable annotation can still fall outside the color calibration",
                 "SiO₂ · labeled terrace pixels for images 105 and 122 · diamonds show their sampled medians")
    axes = fig.subplots(1, 3)
    fig.subplots_adjust(left=.069, right=.97, bottom=.23, top=.80, wspace=.39)
    center, inverse, cutoff = calibration
    covariance = np.linalg.inv(inverse)
    rest = np.concatenate([v["contrast"] for v in fields.values() if v.get("contrast") is not None])
    for ax, channel in zip(axes[1:], (1, 2)):
        proj = [0, channel]
        eigenvalues, vectors = np.linalg.eigh(covariance[np.ix_(proj, proj)] * cutoff)
        direction = vectors[:, 1]
        width, height = 200 * np.sqrt(eigenvalues[::-1])
        ellipse = Ellipse(100 * center[proj], width, height,
                          angle=np.degrees(np.arctan2(direction[1], direction[0])),
                          facecolor="none", edgecolor="#657488", linestyle="--", lw=1.6)
        ax.add_patch(ellipse)
        ax.scatter(rest[:, 0], rest[:, channel], marker="o", facecolors="none",
                   edgecolors="#677588", s=33, alpha=.72)
        for name, color in zip(("105", "122"), ("#168b75", "#be5a21")):
            points(ax, examples[name]["contrast"], color, 0, channel)
            best = examples[name]["proposal_medians"]
            if len(best):
                ax.scatter(best[:, 0], best[:, channel], c=color, ec="white", lw=.8,
                           marker="X", s=105, zorder=5)
            if channel == 1:
                points(axes[0], examples[name]["raw"], color, 0, 1)
        ax.autoscale_view()
        layout_axis(ax, "Red contrast (%)", f"{'Green' if channel == 1 else 'Blue'} contrast (%)")
    axes[0].set_title("Recorded RGB values", loc="left")
    axes[1].set_title("After substrate correction", loc="left")
    axes[2].set_title("Red and blue contrast", loc="left")
    layout_axis(axes[0], "Recorded red (DN)", "Recorded green (DN)")
    handles = [
        Line2D([], [], marker="D", color="#168b75", ls="", label="105 · detected"),
        Line2D([], [], marker="D", color="#be5a21", ls="", label="122 · missed"),
        Line2D([], [], marker="o", mfc="none", color="#677588", ls="",
               label="Other usable-terrace medians"),
        Line2D([], [], color="#657488", ls="--", label="Projected 3D calibration envelope"),
        Line2D([], [], marker="X", color="#46546a", ls="", label="Best-overlap shape median"),
    ]
    fig.legend(handles=handles, loc="lower center", ncols=2, frameon=False,
               bbox_to_anchor=(.50, .048))
    save(fig, "06_sio2_color_calibration.png")


def sio2_figures():
    fields, component_rows = {}, []
    # Determine every screen decision from the supplied annotations before reading test images.
    for path in sorted((TRAIN / "Mask" / "mono").glob("*.png"), key=lambda p: int(p.stem)):
        name = path.stem
        mask = reduced_mask(path, (1024, 1440))
        ids, components = mask_screen(mask)
        mask_area = int(mask.sum())
        qualifying_area = int(np.count_nonzero(ids))
        share = qualifying_area / mask_area if mask_area else 0.
        fields[name] = {"name": name, "mask": mask, "ids": ids, "share": share,
                        "mask_area": mask_area, "qualifying_area": qualifying_area,
                        "pass": share >= SCREEN_SHARE, "repeat": REPEAT_OF.get(f"mono/{name}", "")}
        component_rows.extend({"field": name, **component} for component in components)
    mask_screen_figure(fields)
    write_csv(OUT / "mask_components.csv", component_rows)
    write_csv(OUT / "mask_screen.csv", [
        dict(field=name, mask_area_px=r["mask_area"], qualifying_area_px=r["qualifying_area"],
             qualifying_share=r["share"], screen_pass=r["pass"], repeat_of=r["repeat"])
        for name, r in fields.items()])

    calibration, _ = sio2_calibration()
    results, examples, diagnostic_rows = [], {}, []
    for name, row in fields.items():
        if not row["pass"] or row["repeat"]:
            continue
        print(f"SiO2 {name}", flush=True)
        image = reduced_image(TEST / "mono" / f"{name}.jpg")
        background, _ = estimate_background(image)
        contrast = field_contrast(image, background)
        generic, proposals = connected_regions(unsupervised_pixels(contrast), CONTRAST_NAMES, contrast)
        whole, _ = classify_regions(generic, proposals, calibration)
        pixel, _ = connected_regions(np.uint8(model_distance(contrast, calibration) <= 1),
                                     ("Monolayer",), contrast)
        for method, predicted in zip(("mask_free", "region_color", "pixel_color"),
                                     (generic, whole, pixel)):
            score, per_shape = score_shapes(predicted, row["ids"])
            results.append(dict(field=name, method=method, annotations=score["annotated_shapes"],
                                matches=score["matched_iou50"], predictions=score["predicted_shapes"]))
            if method == "mask_free":
                best = per_shape
        # Compute color diagnostics only after scoring. Erosion avoids mixed edge pixels.
        kernel = np.ones((3, 3), np.uint8)
        cores = [cv2.erode(np.uint8(row["ids"] == i), kernel) > 0
                 for i in range(1, int(row["ids"].max()) + 1)]
        if name in ("105", "122"):
            core = np.any(cores, axis=0)
            medians = []
            for shape in best:
                if shape["best_iou"] < .25:
                    continue
                region = proposals[shape["best_region_id"] - 1]
                median = [region[f"median_contrast_{c}"] for c in "rgb"]
                medians.append(median)
                diagnostic_rows.append({
                    "field": name, **shape, "normalized_color_distance": float(
                        model_distance(np.array(median), calibration)),
                    **{f"contrast_{c}_pct": 100 * v for c, v in zip("rgb", median)},
                })
            examples[name] = {"contrast": 100 * sample(contrast, core), "raw": sample(image, core),
                              "proposal_medians": 100 * np.asarray(medians)}
        else:
            row["contrast"] = np.asarray([100 * np.median(contrast[core], axis=0) for core in cores])
    validation_figure(results)
    sio2_color_figure(calibration, fields, examples)
    write_csv(OUT / "screened_shape_results.csv", results)
    write_csv(OUT / "example_proposal_color.csv", diagnostic_rows)


def focus_figure():
    scores = PROJECT_ROOT / "results" / "calibration" / "2026-11-23_dense_stack" / "scores.csv"
    with scores.open(newline="", encoding="utf-8") as source:
        rows = [r for r in csv.DictReader(source) if r["region"] == "cross" and r["roi"] == "crop"
                and 620 <= float(r["z_um"]) <= 628]
    fig = figure("Focus depends on the spatial scale and color channel",
                 "50× cross · recorded Nikon DS-Fi3 stack · measured samples every 0.25 µm")
    a, b = fig.subplots(1, 2)
    fig.subplots_adjust(left=.079, right=.96, top=.79, bottom=.16, wspace=.31)
    for ax, curves in (
        (a, [("gray", f"LoG sigma {s}", c, f"LoG σ = {s} px")
             for s, c in zip(("1", "1.5", "3"), ("#2462aa", "#1a8b79", "#c26430"))]),
        (b, [(band, "LoG sigma 1.5", color, band) for band, color in zip("RGB", RGB_COLORS)]),
    ):
        for band, metric, color, tag in curves:
            z, score = np.array([(float(r["z_um"]), float(r["score"]))
                                 for r in rows if r["band"] == band and r["metric"] == metric]).T
            ax.plot(z - 624., score / score.max(), ".-", color=color, lw=1.9, label=tag)
            i = score.argmax()
            ax.scatter(z[i] - 624., 1, color=color, edgecolors="white", s=78, zorder=4)
        ax.axvline(0, color="#8a98a6", linestyle="--", lw=1.1)
        ax.set_ylim(.07, 1.075)
        layout_axis(ax, "Z relative to 624.00 µm (µm)", "Score / maximum in plotted interval")
        ax.legend(frameon=False, loc="lower center", fontsize=11)
    a.set_title("Grayscale · three LoG scales", loc="left")
    b.set_title("RGB · fixed LoG scale of 1.5 px", loc="left")
    save(fig, "07_focus_color.png")


def view_transfer_figure():
    source = json.loads((RESULTS_DIR / "views" / "analysis.json").read_text(encoding="utf-8"))
    fig = figure("WSe₂ color repeats at 100× and shifts in wider views",
                 "Same physical flake · registered reference-mask interiors · local substrate correction")
    a, b = fig.subplots(1, 2)
    fig.subplots_adjust(left=.075, right=.96, top=.79, bottom=.20, wspace=.32)
    labels = ["100×\nreference", "100×\nrefocus", "20×", "10×", "5×"]
    views = source["views"]
    for ax, layer in zip((a, b), (1, 2)):
        contrast = 100 * np.array([source["source_layer_statistics"][layer - 1]["contrast_median"]]
                                  + [view["layer_evaluation"][layer - 1]["contrast_median"]
                                     for view in views])
        for i, (name, color) in enumerate(zip("RGB", RGB_COLORS)):
            ax.plot(range(len(labels)), contrast[:, i], "o-", color=color, label=name, lw=1.9)
        ax.axhline(0, color="#bac3cd", lw=1)
        ax.axvline(1.5, color="#bac3cd", lw=1, linestyle="--")
        ax.set_ylim(-46, 18)
        ax.set_xticks(range(len(labels)), labels)
        ax.set_title(f"Annotated {layer}L interiors", loc="left")
        layout_axis(ax, "Objective magnification", "Median contrast (%)")
        ax.legend(frameon=False, ncols=3, loc="lower right")
    fig.text(.075, .052, "Frozen 100× layer model · zero correct predictions in evaluated 20×, 10× and 5× interiors",
             size=13, color="#46546a")
    save(fig, "08_wse2_objective_transfer.png")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(4)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 13,
                         "axes.titlesize": 14, "axes.titleweight": "semibold",
                         "figure.facecolor": "#fbfcff", "axes.facecolor": "#fbfcff",
                         "text.color": "#17243a", "axes.labelcolor": "#25344b",
                         "axes.edgecolor": "#738091", "axes.titlepad": 10})
    print("WSe2 reference", flush=True)
    stats = reference_figures()
    (OUT / "wse2_color_measurements.json").write_text(
        json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    sio2_figures()
    focus_figure()
    view_transfer_figure()


if __name__ == "__main__":
    main()
