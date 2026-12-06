"""Render three progress slides from the existing analysis and lab archive."""

import argparse
import csv
import json
from pathlib import Path

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.colors import LogNorm
from matplotlib.lines import Line2D
from matplotlib.transforms import Bbox
from PIL import Image
from scipy.ndimage import gaussian_filter

from .dataset import IMAGE_PATH, LAYER_STYLES, PROJECT_ROOT, RESULTS_DIR, SAMPLE, load_image
from .presentation_figures import GATE, LAYER_COLORS, OUT as TECHNICAL, RGB_COLORS, figure, layout_axis
from .region_layer_map import estimate_background, substrate_pixels
from .sio2_regions import (
    CONTRAST_NAMES, TEST, TRAIN, classify_regions, connected_regions, field_contrast,
    reduced_image, reduced_mask, score_shapes, sio2_calibration, truth_ids, unsupervised_pixels,
)


OUT = TECHNICAL / "three_slides"
ARCHIVE = (Path.home() / "Documents" / "Uni" / "Bachelor" /
           "FlakeFinder_2026-11-23" / "lab_results")
DENSE_RUN = "dense_z_20261123_172549_004375"
GRID_RUN = "sparse_9x9_final_20261123_164443_139816"
DENSE_RESULTS = PROJECT_ROOT / "results" / "calibration" / "2026-11-23_dense_stack"
INK = "#17243a"
MUTED = "#46546a"
CYAN = "#61d9ff"
GREEN = "#52eea7"
AMBER = "#ffbe54"


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def image_panel(fig, rect, image, title=""):
    ax = fig.add_axes(rect)
    ax.imshow(image, interpolation="hanning")
    ax.axis("off")
    if title:
        ax.set_title(title, loc="left", fontsize=12, pad=5)
    return ax


def scale_bar(ax, length, label):
    height, width = ax.images[0].get_array().shape[:2]
    end = .94 * width
    y = .91 * height
    ax.plot([end - length, end], [y, y], color="white", lw=1.65, solid_capstyle="butt",
            path_effects=[pe.withStroke(linewidth=2.8, foreground="#283040")])
    ax.text(end - length / 2, .865 * height, label, ha="center", va="bottom", color="white",
            fontsize=9, path_effects=[pe.withStroke(linewidth=1.8, foreground="#283040")])


def outline(image, mask, color, thickness=2, shadow=True):
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    if shadow:
        cv2.drawContours(image, contours, -1, (33, 39, 53), thickness + 2)
    rgb = tuple(round(255 * v) for v in matplotlib.colors.to_rgb(color))
    cv2.drawContours(image, contours, -1, rgb, thickness)


def fraction_counts(image, masks):
    """Count all nonblack pixels on a 0.1 percentage-point fraction grid."""
    size = 1000
    counts = np.zeros((1 + len(masks), size * size), np.int64)
    for start in range(0, image.shape[0], 128):
        stop = start + 128
        rgb = image[start:stop].astype(np.int32)
        total = rgb.sum(axis=2)
        valid = total > 0
        scale = np.maximum(total, 1)
        red = np.minimum(size - 1, size * rgb[..., 0] // scale)
        green = np.minimum(size - 1, size * rgb[..., 1] // scale)
        bins = red * size + green
        counts[0] += np.bincount(bins[valid], minlength=size * size)
        for index, mask in enumerate(masks, 1):
            counts[index] += np.bincount(bins[mask[start:stop] & valid], minlength=size * size)
    return counts.reshape(-1, size, size)


def fraction_plot(fig, counts):
    axis = fig.add_axes([.55, .21, .355, .58])
    view = np.s_[180:350, 240:340]
    x, y = np.arange(180, 351) / 10, np.arange(240, 341) / 10
    data = counts[0][view]
    density = axis.pcolormesh(x, y, data.T, shading="flat", cmap="Greys", rasterized=True,
                              norm=LogNorm(vmin=1, vmax=data.max()))
    colors = ("#566473", *LAYER_COLORS)
    for group, color in zip(counts[1:], colors):
        smooth = gaussian_filter(group[view].astype(float), 1.0)
        ranked = np.sort(smooth.ravel())[::-1]
        threshold = ranked[np.searchsorted(np.cumsum(ranked), .90 * ranked.sum())]
        cs = axis.contour(x[:-1] + .05, y[:-1] + .05, smooth.T, [threshold],
                          colors=[color], linewidths=1.55)
        cs.set_path_effects([pe.withStroke(linewidth=3, foreground="white", alpha=.86)])
    axis.set_title("Where all recorded colors fall", loc="left", pad=12)
    layout_axis(axis, "Red / (R + G + B) (%)", "Green / (R + G + B) (%)")
    axis.set_xlim(x[0], x[-1])
    axis.set_ylim(y[0], y[-1])
    axis.grid(False)
    bar = fig.colorbar(density, cax=fig.add_axes([.919, .21, .011, .58]))
    bar.set_label("Pixels per bin")
    handles = [Line2D([], [], color=c, lw=2, label=name) for c, name in
               zip(colors, ["Substrate", "1L", "2L", "3L", "4L", "5L"])]
    fig.legend(handles=handles, loc="center", bbox_to_anchor=(.735, .139), ncol=6, frameon=False,
               fontsize=10, handlelength=1.1, columnspacing=.8, handletextpad=.33)
    fig.text(.55, .083, f"{counts[0].sum() / 1e6:.2f} M pixels counted · outlines mark 90% density regions",
             color=MUTED, fontsize=11)
    return int(counts[0].sum()), int(data.sum())


def reference_slide():
    image = load_image(IMAGE_PATH)
    masks = np.array([load_image(style["path"], mask=True) for style in LAYER_STYLES.values()])
    union = masks.any(axis=0)
    exclusive = masks.sum(axis=0) == 1
    cores = [cv2.erode(np.uint8(mask & exclusive), np.ones((5, 5), np.uint8)) > 0
             for mask in masks]
    background, _ = estimate_background(image)
    contrast = field_contrast(image, background)
    keep = np.max(np.abs(contrast), axis=2) >= GATE
    bare = substrate_pixels(image, background) & ~union
    counts = fraction_counts(image, [bare, *cores])
    x, y, w, h = cv2.boundingRect(union.astype(np.uint8))
    crop = np.s_[y - 125:y + h + 74, x - 115:x + w + 125]
    original = image[crop]
    annotated = original.copy()
    for mask, color in zip(masks, LAYER_COLORS):
        bright = tuple(.6 * v + .4 for v in matplotlib.colors.to_rgb(color))
        outline(annotated, mask[crop], bright, thickness=9, shadow=False)
    gated = original.copy()
    gated[~keep[crop]] = np.uint8(.24 * gated[~keep[crop]])

    fig = figure("WSe₂ layer color and local substrate contrast",
                 "Earlier WSe₂ reference · 100× · 90 nm SiO₂/Si")
    for i, (title, pixels) in enumerate(zip(("Original", "1L–5L outlines", "Substrate dimmed"),
                                           (original, annotated, gated))):
        ax = image_panel(fig, [.047 + .154 * i, .489, .143, .304], pixels, title)
        if i == 0:
            scale_bar(ax, 10 / SAMPLE["reference_um_per_pixel"], "10 µm")
        elif i == 1:
            for layer, (mask, color) in enumerate(zip(cores, LAYER_COLORS), 1):
                d = cv2.distanceTransform(np.uint8(mask[crop]), cv2.DIST_L2, 5)
                row, column = np.unravel_index(d.argmax(), d.shape)
                dx, dy = [(-11, 12), (7, 14), (19, 0), (19, -9), (-14, 10)][layer - 1]
                ax.annotate(f"{layer}L", (column, row), xytext=(dx, dy), textcoords="offset points",
                            ha="center", va="center", color="white", fontsize=8, weight="bold",
                            arrowprops={"arrowstyle": "-", "color": "white", "lw": .65},
                            bbox={"boxstyle": "round,pad=.13", "fc": color, "ec": "white", "lw": .55})
    retention = np.count_nonzero(keep & np.any(cores, axis=0)) / sum(int(m.sum()) for m in cores)
    rejection = 1 - keep.mean()
    fig.text(.048, .464, f"Reference: {rejection:.1%} of field gated out  ·  "
             f"{retention:.0%} of labeled interiors kept", color=MUTED, fontsize=11)
    plot = fig.add_axes([.075, .175, .402, .229])
    data = np.array([np.percentile(100 * contrast[mask], [10, 50, 90], axis=0) for mask in cores])
    for c, (label, color) in enumerate(zip("RGB", RGB_COLORS)):
        low, med, high = data[:, :, c].T
        plot.errorbar(np.arange(1, 6) + .08 * (c - 1), med, [med - low, high - med],
                      color=color, marker="o", ms=4.4, lw=1.25, capsize=2, label=label)
    plot.axhline(0, color="#aeb8c7", lw=.9)
    plot.set_xticks(range(1, 6), ["1L", "2L", "3L", "4L", "5L"])
    plot.set_title("RGB contrast by annotated layer", loc="left", size=12)
    layout_axis(plot, "", "Contrast (%)")
    plot.legend(frameon=False, ncol=3, loc="lower right", fontsize=9)
    fig.text(.048, .091, r"$C_c = 100 \times (I_c-B_c)/B_c$", size=12, color=MUTED)
    fig.text(.048, .053, r"$I_c$ recorded intensity   ·   $B_c$ fitted local substrate",
             size=10.5, color=MUTED)
    total, shown = fraction_plot(fig, counts)
    return fig, {"field_pixels_gated_out": float(rejection),
                 "annotated_interior_retention": float(retention),
                 "fraction_pixels_counted": total, "fraction_pixels_within_visible_axes": shown}


def proposal_overlay(original, ids, color, ids_to_use=None):
    support = ids > 0 if ids_to_use is None else np.isin(ids, ids_to_use)
    rendered = original.copy()
    rgb = np.array(matplotlib.colors.to_rgb(color)) * 255
    rendered[support] = np.uint8(.82 * original[support] + .18 * rgb)
    for value in np.unique(ids[support]):
        outline(rendered, ids == value, color, thickness=2, shadow=False)
    return rendered


def sio2_panels(field, calibration):
    source = TEST / "mono" / f"{field}.jpg"
    reduced = reduced_image(source)
    contrast = field_contrast(reduced, estimate_background(reduced)[0])
    candidates, rows = connected_regions(unsupervised_pixels(contrast), CONTRAST_NAMES, contrast)
    accepted, accepted_rows = classify_regions(candidates, rows, calibration)
    annotation = reduced_mask(TRAIN / "Mask" / "mono" / f"{field}.png", reduced.shape[:2])
    x, y = {105: (312, 448), 115: (564, 531)}[field]
    w, h = 390, 260
    crop = np.s_[y:y + h, x:x + w]
    native = np.s_[y * 2:(y + h) * 2, x * 2:(x + w) * 2]
    original = load_image(source)[native]
    masks = truth_ids(annotation)
    annotation, proposed, kept, labeled = [
        np.repeat(np.repeat(values[crop], 2, axis=0), 2, axis=1)
        for values in (annotation, candidates, accepted, masks)]
    drawn = original.copy()
    outline(drawn, annotation, "#ffffff", thickness=2)
    candidate_view = proposal_overlay(original, proposed, CYAN)
    filtered = proposal_overlay(original, kept, GREEN)
    masks_out = OUT / "individual_assets" / "mask_data"
    masks_out.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.uint8(annotation) * 255).save(masks_out / f"{field}_hand_mask.png")
    Image.fromarray(proposed.astype(np.uint16)).save(masks_out / f"{field}_contrast_region_ids.png")
    Image.fromarray(kept.astype(np.uint16)).save(masks_out / f"{field}_color_region_ids.png")
    evidence = []
    if field == 115:
        _, rows = score_shapes(accepted, masks)
        evidence = [rows[i - 1] for i in (7, 9)]
        identifier = evidence[0]["best_region_id"]
        assert identifier == evidence[1]["best_region_id"]
        source_id = accepted_rows[identifier - 1]["proposal_id"]
        outline(candidate_view, proposed == source_id, CYAN, thickness=4)
        outline(filtered, kept == identifier, GREEN, thickness=4)
    return (original, drawn, candidate_view, filtered), labeled, evidence


def candidates_slide():
    model, _ = sio2_calibration()
    fig = figure("From optical contrast to monolayer candidates",
                 "Legacy SiO₂ images · same crop within each row · original RGB preserved under overlays")
    titles = ("Original", "Hand-drawn 1L outlines", "All contrast proposals", "1L color candidates")
    for index, field in enumerate((105, 115)):
        panels, annotated_ids, evidence = sio2_panels(field, model)
        row_y = .519 - .325 * index
        fig.text(.045, row_y + .224, str(field), color=INK, fontsize=15, weight="bold")
        for col, (image, title) in enumerate(zip(panels, titles)):
            ax = image_panel(fig, [.095 + col * .218, row_y, .206, .242], image,
                             title if index == 0 else "")
            if col == 0:
                scale_bar(ax, {105: 208, 115: 211}[field], "10 µm")
            if field == 115 and col == 1:
                for letter, row in zip("AB", evidence):
                    yy, xx = np.where(annotated_ids == row["annotation_id"])
                    cx, cy = np.median(xx), np.median(yy)
                    ax.annotate(letter, (cx, cy), xytext=(28, 8 if letter == "A" else -4),
                                textcoords="offset points", color=INK, fontsize=10, weight="bold",
                                arrowprops={"arrowstyle": "-", "color": AMBER, "lw": 1.2},
                                bbox={"boxstyle": "round,pad=.18", "fc": AMBER, "ec": "none"})
        if field == 105:
            caption = "Both screened terraces in this crop are retained."
        else:
            a, b = [r["best_iou"] for r in evidence]
            caption = (f"One retained region overlaps annotations A and B. "
                       f"IoU is {a:.2f} for A and {b:.2f} for B. Only A reaches the 0.50 threshold.")
        fig.text(.095, row_y - .029, caption, size=11.5, color=MUTED)
    fig.text(.095, .080, "White · hand annotation      Cyan · contrast proposal      Green · retained region",
             size=11.5, color=MUTED)
    fig.text(.095, .042, "Color-selected regions can extend beyond the drawn 1L boundaries.",
             size=10.5, color=MUTED)
    return fig, {"field_115_retained_region": evidence}


def sparse_plane(archive):
    root = archive / GRID_RUN
    rows = [r for r in read_csv(root / "products" / "sites.csv") if r["status"] == "accepted"]
    xy = np.array([[float(r[c]) for c in ("cross_x_um", "cross_y_um")] for r in rows])
    z = np.array([float(r["height_um"]) for r in rows])
    errors = np.array([float(r["error_um"]) for r in rows])
    x, y = ((xy - xy.mean(axis=0)) / 1000).T
    matrix = np.c_[x, y, np.ones_like(x)]
    coefficients = np.linalg.lstsq(matrix, z, rcond=None)[0]
    residuals = z - matrix @ coefficients
    # For ordinary least squares, leave-one-out residuals follow from leverage.
    q, _ = np.linalg.qr(matrix)
    cross_validation = residuals / (1 - (q * q).sum(axis=1))
    camera_matrix = json.loads((root / "run.json").read_text(encoding="utf-8"))["recipe"]["pixel_to_stage_um"]
    rms = float(np.sqrt(np.mean(cross_validation**2)))
    return root, (x, y, z, errors), coefficients, rms, camera_matrix


def automation_slide(archive):
    grid, (x, y, z, errors), coeff, cv_rms, camera_matrix = sparse_plane(archive)
    slope_x, slope_y, z0 = coeff
    angle = np.degrees(np.arctan(np.hypot(slope_x, slope_y) / 1000))
    fig = figure("Automating acquisition and mapping focus",
                 "Current Nikon microscope · BOLOTIN18 · DS-Fi3 direct SDK capture · 50× · 23 Nov 2026")
    fig.text(.047, .805, "Focus sweep at one calibration cross", size=15, weight="bold")
    fig.text(.515, .805, "Best-focus plane across the cross lattice", size=15, weight="bold")
    frame_meta = {float(r["z_um"]): r for r in read_csv(DENSE_RESULTS / "frames.csv")}
    selected = (621.50, 624.00, 627.00)
    colors = ("#a96117", "#137e67", "#7d4d9c")
    crop = np.s_[826:1210, 1252:1636]
    for i, (pos, color) in enumerate(zip(selected, colors), 1):
        image = load_image(archive / DENSE_RUN / frame_meta[pos]["path"])[crop]
        ax = image_panel(fig, [.049 + (i - 1) * .141, .562, .128, .212], image)
        if i == 1:
            scale_bar(ax, 10 / np.linalg.norm(np.asarray(camera_matrix)[:, 0]), "10 µm")
        ax.text(.07, .87, str(i), transform=ax.transAxes, color="white", fontsize=11,
                bbox={"boxstyle": "circle,pad=.23", "fc": color, "ec": "white", "lw": .7})
        ax.text(.5, .02, f"{pos:.2f} µm", transform=ax.transAxes, color="white", ha="center",
                fontsize=9.5, path_effects=[pe.withStroke(linewidth=2.1, foreground="#273041")])

    metric = "LoG sigma 1.5"
    dense = read_csv(DENSE_RESULTS / "scores.csv")
    zf, scores = np.array([(float(r["z_um"]), float(r["score"])) for r in dense
                           if r["metric"] == metric and r["region"] == "cross" and r["roi"] == "crop"
                           and r["band"] == "gray" and 620 <= float(r["z_um"]) <= 628]).T
    normalized = scores / scores.max()
    score_ax = fig.add_axes([.099, .208, .338, .297])
    score_ax.plot(zf, normalized, ".-", color="#42668b", lw=1.45, ms=4)
    for i, (pos, color) in enumerate(zip(selected, colors), 1):
        value = normalized[zf == pos][0]
        score_ax.scatter(pos, value, c=color, s=200, ec="white", lw=.9, zorder=3)
        score_ax.text(pos, value, str(i), color="white", ha="center", va="center", size=8.5, zorder=4)
    score_ax.set_ylim(.10, 1.10)
    score_ax.set_xticks([620, 622, 624, 626, 628])
    score_ax.set_title("Grayscale LoG · σ = 1.5 px", loc="left", size=11, pad=5)
    layout_axis(score_ax, "Recorded Z (µm)", "Relative score")
    fits = {r["band"]: float(r["quadratic5_um"]) for r in read_csv(DENSE_RESULTS / "estimates.csv")
            if r["metric"] == metric and r["region"] == "cross" and r["roi"] == "crop"
            and r["band"] in "RGB" and r["window"] == "620-628"}
    fig.text(.049, .111, f"RGB focus vs green: blue {fits['B'] - fits['G']:+.2f} µm, "
             f"red {fits['R'] - fits['G']:+.2f} µm".replace("-", "−"), color=MUTED, size=11)

    # Preserve the archive's registered tile positions, masking transparent gaps.
    with Image.open(grid / "products" / "mosaic.png") as source:
        rgba = np.asarray(source.convert("RGBA"))
    mosaic = rgba[..., :3].copy()
    mosaic[rgba[..., 3] == 0] = (237, 241, 246)
    mosaic_ax = image_panel(fig, [.515, .48, .150, .28], mosaic)
    mosaic_metadata = json.loads((grid / "products" / "summary.json").read_text(encoding="utf-8"))
    scale_bar(mosaic_ax, 400 / mosaic_metadata["mosaic"]["um_per_preview_pixel"], "0.4 mm")
    mosaic_ax.text(0, -.07, "9×9 lattice · stride 2", transform=mosaic_ax.transAxes,
                   color=MUTED, fontsize=9.5, va="top")
    mosaic_ax.text(0, -.16, "25 sites · LoG σ = 2 px", transform=mosaic_ax.transAxes,
                   color=MUTED, fontsize=9.5, va="top")
    plane = fig.add_axes([.668, .217, .297, .546], projection="3d", computed_zorder=False)
    xx, yy = np.meshgrid(np.linspace(x.min(), x.max(), 9), np.linspace(y.min(), y.max(), 9))
    plane.plot_surface(xx, yy, slope_x * xx + slope_y * yy, alpha=.28, color="#3b94a1",
                       linewidth=.27, edgecolor="#568b96", shade=False, zorder=1)
    for px, py, height, error in zip(x, y, z - z0, errors):
        plane.plot([px, px], [py, py], [height - error, height + error],
                   color="#b56328", lw=1.45, zorder=2)
    plane.scatter(x, y, z - z0, s=17, color="#143e56", depthshade=False, ec="white", lw=.35, zorder=3)
    plane.set_proj_type("ortho")
    plane.view_init(elev=24, azim=-59)
    plane.set_box_aspect((1, 1, .73))
    plane.set_xlabel("X (mm)", fontsize=10, labelpad=2)
    plane.set_ylabel("Y (mm)", fontsize=10, labelpad=2)
    plane.set_zlabel("Focus ∆Z (µm)", fontsize=10, labelpad=1)
    plane.set_xticks([-.8, 0, .8])
    plane.set_yticks([-.8, 0, .8])
    plane.set_zticks([-1.5, 0, 1.5])
    plane.tick_params(labelsize=8, pad=0)
    plane.set_facecolor("#fbfcff")
    plane.legend(handles=[
        Line2D([], [], marker="o", ls="", color="#143e56", label="Sites"),
        Line2D([], [], marker="|", ms=9, ls="", color="#b56328", label="± Z error estimate"),
        Line2D([], [], lw=5, alpha=.45, color="#3b94a1", label="Plane"),
    ], loc="upper center", bbox_to_anchor=(.49, .99), fontsize=9, ncol=3, frameon=False,
       columnspacing=.9, handletextpad=.4)
    fig.text(.515, .166, f"Tilt {angle:.4f}°  ·  slopes {slope_x:+.3f}, {slope_y:+.3f} µm/mm (X, Y)"
             .replace("-", "−"), color=INK, size=13, weight="semibold")
    fig.text(.515, .126, f"{cv_rms:.3f} µm leave-one-site-out RMS  ·  ∆Z relative to {z0:.3f} µm",
             color=MUTED, size=10.5)
    return fig, {"measured_sites": len(z), "focus_span_um": float(np.ptp(z)),
                 "x_slope_um_per_mm": float(slope_x), "y_slope_um_per_mm": float(slope_y),
                 "focus_tilt_degrees": float(angle), "leave_one_out_rms_um": cv_rms,
                 "site_z_error_range_um": [float(errors.min()), float(errors.max())],
                 "dense_frame_paths": [frame_meta[pos]["path"] for pos in selected]}


def outline_comparison():
    image = load_image(IMAGE_PATH)
    masks = [load_image(style["path"], mask=True) for style in LAYER_STYLES.values()]
    source = RESULTS_DIR / "regions"
    region_rows = read_csv(source / "regions.csv")
    with Image.open(source / "data" / "region_instances.tif") as ids:
        instances = np.asarray(ids)
    x, y, w, h = cv2.boundingRect(np.uint8(np.any(masks, axis=0) | (instances > 0)))
    crop = np.s_[max(0, y - 115):y + h + 95, max(0, x - 115):x + w + 125]
    manual, predicted = image[crop].copy(), image[crop].copy()
    bright = [tuple(.6 * v + .4 for v in matplotlib.colors.to_rgb(c)) for c in LAYER_COLORS]
    for mask, color in zip(masks, bright):
        outline(manual, mask[crop], color, thickness=7, shadow=False)
    for row in region_rows:
        region = instances[crop] == int(row["region_id"])
        outline(predicted, region, bright[int(row["layer"]) - 1], thickness=7, shadow=False)
    fig = figure("WSe₂ · hand-drawn and predicted outlines",
                 "Earlier 100× reference · same crop and layer colors in both panels")
    for index, (pixels, title) in enumerate(((manual, "Hand-drawn layer boundaries"),
                                              (predicted, "Predicted connected regions"))):
        ax = image_panel(fig, [.059 + .458 * index, .16, .425, .643], pixels, title)
        scale_bar(ax, 10 / SAMPLE["reference_um_per_pixel"], "10 µm")
    fig.legend(handles=[Line2D([], [], color=c, lw=2, label=f"{i}L")
                        for i, c in enumerate(LAYER_COLORS, 1)],
               loc="center", bbox_to_anchor=(.50, .119), ncol=5, frameon=False)
    fig.text(.5, .054, "The color model was fitted to the same reference. Region filtering can omit narrow terraces.",
             ha="center", color=MUTED, size=11)
    export_panels(fig, "WSe2_outline_comparison", [
        ("hand_drawn_outlines", (0,), False), ("predicted_outlines", (1,), False),
    ])
    fig.savefig(OUT / "WSe2_manual_vs_predicted_outlines.png", dpi=200)
    plt.close(fig)


def export_panels(fig, folder, specs):
    output = OUT / "individual_assets" / folder
    native = output / "native_crops"
    native.mkdir(parents=True, exist_ok=True)
    for label, axes, legend in specs:
        selected = [fig.axes[i] for i in axes]
        if len(selected) == 1 and selected[0].images:
            pixels = selected[0].images[0].get_array()
            Image.fromarray(np.asarray(pixels, dtype=np.uint8)).save(native / f"{label}.png")
        kept = selected + (list(fig.legends) if legend else [])
        hidden = [artist for artist in [*fig.axes, *fig.texts, *fig.legends]
                  if artist not in kept and artist.get_visible()]
        for artist in hidden:
            artist.set_visible(False)
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        bounds = Bbox.union([artist.get_tightbbox(renderer) for artist in kept])
        bounds = bounds.transformed(fig.dpi_scale_trans.inverted()).padded(.10)
        fig.savefig(output / f"{label}.png", dpi=250, bbox_inches=bounds)
        for artist in hidden:
            artist.set_visible(True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ARCHIVE, help="23 November archive lab_results directory")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(4)
    plt.rcParams.update({"font.size": 11, "axes.titlesize": 14, "axes.titleweight": "semibold",
                         "axes.facecolor": "#fbfcff", "text.color": INK, "axes.labelcolor": INK})
    color_slide, color_counts = reference_slide()
    mask_slide, mask_counts = candidates_slide()
    focus_slide, focus_counts = automation_slide(args.archive)
    figures = [(color_slide, "01_layer_color"), (mask_slide, "02_monolayer_candidates"),
               (focus_slide, "03_automation_focus_tilt")]
    export_panels(color_slide, "01_layer_color", [
        ("01_original", (0,), False), ("02_hand_outlines", (1,), False),
        ("03_substrate_dimmed", (2,), False), ("04_rgb_contrast_plot", (3,), False),
        ("05_rgb_fraction_density_plot", (4, 5), True),
    ])
    stages = ("original", "hand_outlines", "contrast_proposals", "color_candidates")
    export_panels(mask_slide, "02_monolayer_candidates", [
        (f"{field}_{stage}", (row * 4 + col,), False)
        for row, field in enumerate((105, 115)) for col, stage in enumerate(stages)
    ])
    export_panels(focus_slide, "03_automation_focus_tilt", [
        ("01_cross_Z621p50", (0,), False), ("02_cross_Z624p00", (1,), False),
        ("03_cross_Z627p00", (2,), False), ("04_focus_curve", (3,), False),
        ("05_registered_mosaic", (4,), False), ("06_focus_plane", (5,), False),
    ])
    with PdfPages(OUT / "FlakeFinder-three-slides.pdf") as pdf:
        for fig, name in figures:
            fig.savefig(OUT / f"{name}.png", dpi=200)
            pdf.savefig(fig, dpi=200)
            plt.close(fig)
    outline_comparison()
    (OUT / "measurements.json").write_text(json.dumps(
        {"wse2": color_counts, "examples": mask_counts, "automation": focus_counts},
        indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
