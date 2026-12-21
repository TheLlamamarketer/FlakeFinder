"""Compare camera settings and render signed color contrast in the same 1L/2L geometry."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.layer_profiles import averaged, masks_from_archive
from flakefinder.analysis.report import pyplot
from flakefinder.history import history_path
from flakefinder.imaging.images import write_png
from flakefinder.optics.fresnel import optical_constants, tabulated_index, wse2_on_oxide
from flakefinder.optics.prepare import write_rows
from tools.lab.dec21_broadband_bursts import annotated_bursts, annotated_inputs, native_average, verified_bursts
from tools.lab.dec21_color_physics import integrated_bands, read_csv, reflectance


def aperture_records(dec16):
    pairs = {}
    for row in read_csv(dec16 / "session-aperture.csv"):
        if int(row["layer"]) in (1, 2):
            pairs.setdefault(row["attempt"], {})[int(row["layer"])] = row
    records = []
    for attempt, pair in pairs.items():
        mono, bi = pair[1], pair[2]
        for i, channel in enumerate("RGB"):
            mono_pct = json.loads(mono["contrast_rgb_pct"])[i]
            bi_pct = json.loads(bi["contrast_rgb_pct"])[i]
            exposure = float(mono["exposure_ms"])
            records.append(dict(attempt=attempt, iris_mm=float(mono["iris_mm"]), exposure_ms=exposure,
                                z_um=float(mono["focus_um"]), channel=channel,
                                oxide_dn_per_ms=json.loads(mono["oxide_rgb_dn"])[i]/exposure,
                                mono_pct=mono_pct, bilayer_pct=bi_pct, bilayer_minus_mono_pp=bi_pct-mono_pct))
    return records


def verify_normal_incidence():
    # Independent characteristic-matrix solution with the same optical constants.
    tables = optical_constants()
    errors = []
    for wave in np.arange(.40, .701, .01):
        silica = np.sqrt(1 + sum(b*wave**2/(wave**2-c**2) for b, c in
                                ((.6961663, .0684043), (.4079426, .1162414), (.8974794, 9.896161))))
        silicon = tabulated_index(wave, tables["si"])
        for layer in (0, 1, 2):
            films = [(tabulated_index(wave, tables[f"wse2_{layer}"]), .0007*layer)] if layer else []
            matrix = np.eye(2, dtype=complex)
            for index, thickness in [*films, (silica, .090)]:
                phase = 2*np.pi*index*thickness/wave
                cosine, sine = np.cos(phase), -1j*np.sin(phase)
                matrix = matrix @ [[cosine, sine/index], [sine*index, cosine]]
            admittance = (matrix[1, 0] + matrix[1, 1]*silicon)/(matrix[0, 0] + matrix[0, 1]*silicon)
            reflected = (1-admittance)/(1+admittance)
            errors.append(abs(reflected - wse2_on_oxide(wave, layer)))
    return max(errors)


def white_balance_panels(fig, grid, dec16):
    rows = [r for r in read_csv(dec16 / "terrace-contrasts.csv")
            if r["source"].endswith("185334_292080_353258") and float(r["exposure_ms"]) == 145]
    regions = {name: [r for r in rows if r["region"] == name]
               for name in ("0L", "1L eroded mask", "2L eroded mask")}
    if not all(regions.values()):
        raise ValueError(f"Missing white balance measurements: {list(regions)}")
    for i, channel in ((0, "R"), (2, "B")):
        relative = fig.add_subplot(grid[2, i//2+2])
        other = 2 if i == 0 else 0
        baseline = (246, 100, 195)
        clipped_oxide = {r["wb_rgb"] for r in regions["0L"] if json.loads(r["clipped_rgb_fraction"])[i] > .001}
        for layer, name in enumerate(regions):
            for row in regions[name]:
                wb = json.loads(row["wb_rgb"])
                if wb[other] != baseline[other]:
                    continue
                clipped = row["wb_rgb"] in clipped_oxide or json.loads(row["clipped_rgb_fraction"])[i] > .001
                marker = "x" if clipped else "o"
                color = ("0.45", "C0", "C1")[layer]
                if layer:
                    relative.scatter(wb[i], json.loads(row["contrast_rgb_pct"])[i], marker=marker, color=color, s=22)
        relative.set(title=f"{channel} white balance\n1.2 mm · 145 ms",
                     ylabel="Contrast (%)", xlabel=f"{channel} WB code · × clipped")
        relative.axhline(0, color="0.7", linewidth=.7)
        relative.grid(alpha=.2)


def contrast_map(history, dec16, broadband, path, average_path):
    reference = next(row for row in read_csv(dec16 / "session-aperture.csv") if row["attempt"].startswith("01-aperture"))
    registrations = json.loads((dec16 / "session-field-registration.json").read_bytes())
    proof, = [r["evidence"] for r in registrations if r["attempt"] == reference["attempt"] and r["accepted"]]
    samples = history_path(history, Path("2026-12-16/research/winter-2026/layers") /
                           reference["site"] / reference["attempt"] / "samples")
    journal = json.loads((samples / "frames.json").read_bytes())
    image = averaged([samples / frame["path"] for frame in journal["frames"]])
    truth, evidence = masks_from_archive(history / "2026-12-15", image.shape[:2])
    x, y, w, h = evidence["boxes"]["0L"]
    truth[y:y+h, x:x+w] = 0
    mapped = cv2.warpAffine(truth, np.asarray(proof["matrix_reference_to_target"]), image.shape[1::-1],
                            flags=cv2.INTER_NEAREST, borderValue=255)
    masks = [mapped == 0, distance_transform_edt(mapped == 1) > 3, distance_transform_edt(mapped == 2) > 3]
    oxide = image[masks[0]].mean(0)
    np.testing.assert_allclose(oxide, json.loads(reference["oxide_rgb_dn"]))
    native = 100*(image/oxide-1)
    _, identities, stats, _ = cv2.connectedComponentsWithStats((masks[2] & (native[..., 0] > 30)).astype(np.uint8))
    strip = identities == (1 + np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    print("Bright strip", np.count_nonzero(strip), native[strip].mean(0),
          "2L red including and excluding", native[masks[2], 0].mean(), native[masks[2] & ~strip, 0].mean(),
          "nearest annotated 3L and 4L in pixels",
          *(distance_transform_edt(mapped != n)[strip].min() for n in (3, 4)))
    # Suppress the lower-edge fringe and its immediate neighborhood in the main comparison.
    # The zoom uses the same averaged image and retains the original annotations.
    edge_region = distance_transform_edt(~strip) <= 16
    _, burst_path, burst_masks, crop_to_reference = next(entry for entry in annotated_inputs(history) if entry[0] == 1.2)
    frames = sorted(burst_path.parent.glob("frame-*.tif"))
    count = json.loads(burst_path.read_bytes())["saved"]
    if len(frames) != count:
        raise ValueError(f"Incomplete burst at {burst_path}")
    burst_average = native_average(frames)
    write_png(average_path, np.rint(burst_average*257).astype(np.uint16))
    burst_oxide = burst_average[burst_masks[0]].mean(0)
    crop_to_field = np.asarray(proof["matrix_reference_to_target"]) @ crop_to_reference
    burst_on_field = cv2.warpAffine(burst_average, crop_to_field, image.shape[1::-1],
                                    flags=cv2.INTER_NEAREST, borderValue=(np.nan,)*3)
    burst_contrast = 100*(burst_on_field/burst_oxide-1)
    comparison_masks = [masks[0], *(distance_transform_edt(mapped == layer) > 5 for layer in (1, 2))]
    masks = [mask & ~edge_region & np.isfinite(burst_contrast).all(2) for mask in comparison_masks]
    actual = np.full(image.shape, np.nan, dtype=np.float32)
    model = actual.copy()
    for layer, mask in enumerate(masks):
        actual[mask] = burst_contrast[mask]
        predicted = [float(row["predicted_proxy_pct"]) for row in broadband
                     if row["source"] == reference["attempt"] and int(row["layer"]) == layer]
        model[mask] = predicted if layer else 0
    ys, xs = np.where(np.logical_or.reduce(masks))
    area = np.s_[max(0, ys.min()-12):ys.max()+13, max(0, xs.min()-12):xs.max()+13]
    fig = pyplot().figure(figsize=(13, 9.5), layout="constrained")
    grid = fig.add_gridspec(3, 4, height_ratios=(1, 1, .95))
    axes = [[fig.add_subplot(grid[y, x]) for x in range(3)] for y in range(2)]
    for row, name, data in zip(axes, ("Measured · 1.2 mm", "90 nm SiO₂ model"), (actual, model), strict=True):
        for i, axis in enumerate(row):
            plot = axis.imshow(data[area][..., i], cmap="RdBu_r", vmin=-70, vmax=70, interpolation="nearest")
            for layer in (1, 2):
                mask = masks[layer][area]
                axis.contour(np.ma.masked_where(edge_region[area], mask), levels=[.5],
                             colors="#555555", linewidths=.35)
                y, x = np.unravel_index(distance_transform_edt(mask).argmax(), mask.shape)
                axis.text(x, y, f"{layer}L", color="#222222", fontsize=8, ha="center",
                          bbox=dict(facecolor="white", alpha=.85, edgecolor="none", pad=1))
            axis.set(xticks=[], yticks=[], title=f"{name} · {'RGB'[i]}")
            axis.set_facecolor("#ebebeb")
    zoom = fig.add_subplot(grid[:2, 3])
    yy, xx = np.where(strip)
    neighborhood = np.s_[yy.min()-60:yy.max()+20, xx.min()-28:xx.max()+38]
    zoom.imshow(burst_contrast[neighborhood][..., 0], cmap="RdBu_r", vmin=-70, vmax=70, interpolation="nearest")
    for mask, color, label in ((mapped == 2, "#333333", "2L annotation"),
                               (mapped == 3, "#078579", "3L annotation"),
                               (mapped == 4, "#6a43aa", "4L annotation"),
                               (strip, "#e89010", "Strip location · Dec 16")):
        if mask[neighborhood].any():
            zoom.contour(mask[neighborhood], levels=[.5], colors=[color], linewidths=1.)
            zoom.plot([], [], color=color, label=label)
    zoom.legend(frameon=True, fontsize=8, loc="upper left")
    zoom.set(xticks=[], yticks=[], title="Averaged red · lower 2L edge")
    fig.colorbar(plot, ax=[*axes[0], *axes[1], zoom], label="Contrast relative to oxide (%)", shrink=.8)
    groups = [list(annotated_bursts(history)), list(verified_bursts(history, dec16))]
    for i, (title, cases) in enumerate(zip(("Annotated 1L/2L · Dec 15", "Verified 1L · Dec 16"), groups, strict=True)):
        axis = fig.add_subplot(grid[2, i])
        for j, (name, (_, all_frames, _)) in enumerate(cases):
            aperture = name.split(" · ")[-1]
            for layer in range(1, len(all_frames)):
                positions = np.arange(3) + .11*(2*j+layer-2.5)
                axis.scatter(positions, all_frames[layer], color=f"C{layer-1}", marker=("o", "s")[j],
                             label=f"{layer}L · {aperture}", s=25)
        axis.set(xticks=range(3), xticklabels=list("RGB"), ylim=(-14, 12), title=title)
        axis.axhline(0, color="0.7", linewidth=.7)
        axis.legend(frameon=False, loc="upper left", fontsize=7)
        if not i:
            axis.set_ylabel("Measured contrast (%)")
    white_balance_panels(fig, grid, dec16)
    fig.suptitle("WSe₂ broadband contrast · 20×\n"
                 "Measured maps: December 15 · full 30-second labeled burst")
    fig.savefig(path, dpi=175)
    pyplot().close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("dec16_results", type=Path)
    parser.add_argument("physics_results", type=Path)
    args = parser.parse_args()
    dec16, out = args.dec16_results, args.physics_results
    write_rows(out / "aperture-color.csv", aperture_records(dec16))
    waves = np.arange(550, 571)
    angular = []
    for na in (0., .20, .35, .50, .65):
        r, = integrated_bands(reflectance(waves, 90, na), waves, [560])
        angular.append(dict(disk_na=na, mono_pct=100*(r[1]/r[0]-1), bilayer_pct=100*(r[2]/r[0]-1)))
    write_rows(out / "560nm-angle-only.csv", angular)
    difference = verify_normal_incidence()
    if difference > 1e-12:
        raise ValueError(f"Fresnel and characteristic-matrix solutions differ by {difference:g}")
    print(f"Maximum complex-amplitude difference at normal incidence: {difference:.3e}")
    suffix = uuid4().hex
    map_path = out / f".contrast-{suffix}.png"
    average_path = out / f".average-{suffix}.png"
    try:
        # Stage alongside the destinations so the exports inherit the results directory's permissions.
        contrast_map(args.history, dec16, read_csv(out / "broadband.csv"), map_path, average_path)
        map_path.replace(out / "signed-contrast-map.png")
        average_path.replace(out / "broadband-average.png")
    finally:
        map_path.unlink(missing_ok=True)
        average_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
