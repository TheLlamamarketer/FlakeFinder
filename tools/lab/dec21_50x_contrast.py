"""Transfer archived layer annotations to the pooled 50× broadband field."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.layer_profiles import averaged, masks_from_archive, ref_data
from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.history import history_path
from flakefinder.imaging.images import read_image, write_json
from tools.lab.dec21_color_physics import read_csv


def register(history, image):
    previous = history / "2026-12-15"
    _, visits = ref_data(previous)
    reference = averaged(visits[1.2][1])
    truth, evidence = masks_from_archive(previous, reference.shape[:2])
    x, y, w, h = evidence["boxes"]["0L"]
    truth[y:y+h, x:x+w] = 0
    view = np.rint(image).astype(np.uint8)
    proof = register_views(view, reference, np.full(view.shape[:2], 255, np.uint8), {}, exclude_bottom=0)
    if (proof is None or proof["inliers"] < 20 or proof["inlier_rmse_target_px"] > 1.5
            or not .36 <= proof["pixel_scale_relative_to_reference"] <= .44):
        raise ValueError(f"Unverified 50× transfer: {proof}")
    matrix = cv2.invertAffineTransform(np.asarray(proof["matrix_reference_to_target"]))
    labels = cv2.warpAffine(truth, matrix, view.shape[1::-1], flags=cv2.INTER_NEAREST, borderValue=255)
    return labels, proof


def shading(history, crop):
    path = history_path(history, "2026-12-17/local/research/winter-2026/oxide-stationary-20261217-173727")
    oxide = np.mean([read_image(p) for p in sorted(path.glob("frame_*.tif"))], axis=0, dtype=np.float32)
    x0, y0, x1, y1 = crop
    smooth = cv2.GaussianBlur(oxide, (0, 0), 24)[y0:y1, x0:x1]
    return np.median(smooth, axis=(0, 1)) / smooth


def contrasts(image, masks):
    oxide, mono, bi = [image[m].mean(0) for m in masks]
    return 100 * (image / oxide - 1), 100 * (np.stack([mono, bi]) / oxide - 1)


def plot(path, corrected, masks, observed, native, model):
    fig = pyplot().figure(figsize=(13, 7.4), layout="constrained")
    grid = fig.add_gridspec(2, 4)
    axes = [[fig.add_subplot(grid[y, x]) for x in range(3)] for y in range(2)]
    measured = np.full(corrected.shape, np.nan, np.float32)
    simulated = measured.copy()
    for i, mask in enumerate(masks):
        measured[mask] = corrected[mask]
        simulated[mask] = model[i-1] if i else 0
    yy, xx = np.where(np.logical_or.reduce(masks))
    area = np.s_[max(0, yy.min()-35):yy.max()+36, max(0, xx.min()-35):xx.max()+36]
    for row, name, data in zip(axes, ("Measured", "90 nm SiO₂ model"), (measured, simulated), strict=True):
        for i, axis in enumerate(row):
            view = axis.imshow(data[area][..., i], cmap="RdBu_r", vmin=-70, vmax=70, interpolation="nearest")
            for layer in (1, 2):
                mask = masks[layer][area]
                span = distance_transform_edt(mask)
                y, x = np.unravel_index(span.argmax(), span.shape)
                axis.text(x, y, f"{layer}L", color="#222222", fontsize=9, ha="center",
                          bbox=dict(facecolor="white", alpha=.85, edgecolor="none", pad=2))
                axis.contour(mask, levels=[.5], colors="#555555", linewidths=.35)
            axis.set(xticks=[], yticks=[], title=f"{name} · {'RGB'[i]}", facecolor="#ebebeb")
    fig.colorbar(view, ax=[*axes[0], *axes[1]], label="Contrast relative to oxide (%)", shrink=.85)
    summary = fig.add_subplot(grid[:, 3])
    for layer, color in ((1, "C0"), (2, "C1")):
        x = np.arange(3) + .17*(layer-1.5)
        summary.scatter(x, observed[layer-1], color=color, label=f"{layer}L · oxide map")
        summary.scatter(x, native[layer-1], edgecolor=color, facecolor="none", s=65,
                        label=f"{layer}L · native")
        summary.scatter(x, model[layer-1], color=color, marker="x", label=f"{layer}L · model")
    summary.set(xticks=range(3), xticklabels=list("RGB"), title="Interior means (%)")
    summary.axhline(0, color="0.7", linewidth=.7)
    summary.grid(axis="y", alpha=.2)
    summary.legend(frameon=False, loc="center right", fontsize=8)
    fig.suptitle("WSe₂ broadband contrast at 50× · 2.4 mm iris\n"
                 "December 17 terrace average · registered 1L and 2L interiors")
    fig.savefig(path, dpi=175)
    pyplot().close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    out = args.results
    image = read_image(out / "broadband-average-50x.png").astype(np.float32)/257
    manifest = json.loads((out / "broadband-average-50x.json").read_bytes())
    labels, proof = register(args.history, image)
    # Keep the comparison clear of edges and spillover from adjacent thicker material.
    margins = [distance_transform_edt(labels == layer) for layer in (0, 1, 2)]
    away_from_thick = distance_transform_edt(~np.isin(labels, (3, 4, 5))) > 25
    masks = [margins[0] > 13, *( (margin > 13) & away_from_thick for margin in margins[1:])]
    if min(np.count_nonzero(m) for m in masks) < 100:
        raise ValueError("Too few registered interior pixels")
    gain = shading(args.history, manifest["crop_xyxy"])
    _, native = contrasts(image, masks)
    field, corrected = contrasts(image*gain, masks)
    model = np.array([[float(r["predicted_proxy_pct"]) for r in read_csv(out / "broadband.csv")
                       if r["source"].startswith("01-aperture") and int(r["layer"]) == layer] for layer in (1, 2)])
    plot(out / "signed-contrast-map-50x.png", field, masks, corrected, native, model)
    write_json(out / "contrast-analysis-50x.json", dict(
        registration=proof, pixels=[int(m.sum()) for m in masks], interior_margin_px=13, thicker_layer_clearance_px=25,
        native_rgb_pct=native.tolist(), corrected_rgb_pct=corrected.tolist(), model_rgb_pct=model.tolist()))
    print("Native", native.round(2), "oxide-map corrected", corrected.round(2), "model", model.round(2), sep="\n")


if __name__ == "__main__":
    main()
