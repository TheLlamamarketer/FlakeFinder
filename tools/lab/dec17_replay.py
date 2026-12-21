"""Replay the December 17 spectra and stationary oxide references offline."""

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image
from flakefinder.optics.fresnel import gold_cross_pair, integrated_reflectance, wse2_on_oxide
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.filter_reflectance import finite
from flakefinder.workflows.optical_research import read
from tools.lab.dec16_narrowband import load_group


def relative_signal(signal, reference):
    with np.errstate(divide="ignore", invalid="ignore"):
        return 100 * (signal / np.where(reference > 0, reference, np.nan) - 1)


def spectra(root):
    rows, timing = [], []
    for path in sorted(root.glob("*/run.json")):
        run = read(path)
        if not isinstance(run.get("bands"), list):
            continue
        names = list(run.get("rois") or {})
        for band in run["bands"]:
            folder = path.parent / band["attempt"]
            common = dict(run=path.parent.name, band=band["label"], attempt=band["attempt"],
                          status=band["status"], filter_marking=band.get("filter_marking_operator_recorded"))
            times = dict(filter_prompt_s=band["filter_prompt_s"],
                         **{f"{key}_s": v for key, v in band.get("timing_s", {}).items()})
            timing.append(dict(**common, **times))
            if band["status"] != "complete":
                continue
            groups = [load_group(folder, journal) for journal in sorted(folder.glob("*/capture.json"))]
            lights = sorted((g for g in groups if g["name"] != "light-wb0-return"), key=lambda g: g["t"])
            repeat, = (g for g in groups if g["name"] == "light-wb0-return")
            longest = lights[-1]
            exposure = np.array([g["t"] for g in lights])
            values = np.array([g["means"].mean(0) for g in lights])
            slopes = np.tensordot(exposure, values, axes=1) / (exposure @ exposure)
            oxide = slopes[-2:].mean(0)
            contrast = relative_signal(slopes[:-2], oxide)
            longest_mean = values[-1]
            returned = repeat["means"].mean(0)
            longest_contrast = relative_signal(longest_mean[:-2], longest_mean[-2:].mean(0))
            return_change = relative_signal(returned[:-2], returned[-2:].mean(0)) - longest_contrast
            for c, channel in enumerate(band["channels"]):
                if channel["channel"] != "RGB"[c]:
                    raise ValueError(f"Unexpected channel order in {folder}")
                for i, name in enumerate(names[:-2]):
                    recorded = channel[f"{name}_pct"]
                    expected = np.nan if recorded is None else recorded
                    if not np.isclose(contrast[i, c], expected, atol=1e-8, rtol=0, equal_nan=True):
                        raise ValueError(f"Replayed contrast differs in {folder}, {name}")
                    single = relative_signal(slopes[i, c], slopes[-2:, c])
                    rows.append(dict(**common, specimen=run["specimen"], region=name,
                                     channel=channel["channel"], quality=channel["quality"],
                                     nominal_fwhm_nm=run["nominal_filter_fwhm_nm"],
                                     oxide_nm=run["oxide_nm"],
                                     levels=len(lights), max_ms=longest["t"],
                                     substrate_rate_dn_per_ms=oxide[c],
                                     oxide_mismatch_pct=channel["substrate_mismatch_pct"],
                                     return_drift_pct=channel["return_drift_pct"],
                                     exposure_fit_residual_dn=channel["max_fit_residual_dn"],
                                     contrast_pct=finite(contrast[i, c]),
                                     oxide_left_contrast_pct=finite(single[0]), oxide_right_contrast_pct=finite(single[1]),
                                     longest_contrast_pct=finite(longest_contrast[i, c]),
                                     return_change_pp=finite(return_change[i, c]),
                                     longest_fullframe_clip_pct=100 * longest["frame_clip"][c],
                                     longest_max_roi_clip_pct=100 * longest["roi_clip"][:, c].max()))
            timing[-1].update(frames=sum(g["frames"] for g in groups),
                              saved_integration_s=sum(g["frames"] * g["t"] for g in groups) / 1000)
    return rows, timing


def oxide_controls(root):
    rows = []
    reference_500 = None
    for folder in sorted(root.glob("oxide-*")):
        journals = sorted(folder.glob("frame_*.json"))
        if not journals:
            continue
        meta = [read(path) for path in journals]
        images = [read_image(path.with_suffix(".tif")) for path in journals]
        exposure, = {m["exposure_us"] for m in meta}
        if any(im.shape != (2048, 2880, 3) or im.dtype != np.uint8 for im in images):
            raise ValueError(f"Expected full sensor RGB24 in {folder}")
        # 64-pixel blocks tile the full sensor. Fit on frame 1 and score the later frames.
        blocks = np.array([im.reshape(32, 64, 45, 64, 3).mean((1, 3)) for im in images])
        center = np.median(blocks, axis=(1, 2), keepdims=True)
        normalized = 1 + relative_signal(blocks, center) / 100
        if folder.name.startswith("oxide-500nm-1000ms-"):
            reference_500 = normalized[0]
        transfer_500 = folder.name.startswith("oxide-500nm-5000ms-") and reference_500 is not None
        for c, channel in enumerate("RGB"):
            native = normalized[1:, ..., c]
            with np.errstate(divide="ignore", invalid="ignore"):
                corrected = native / normalized[0, ..., c]
            native_spread = np.ptp(np.percentile(native, [5, 95], axis=(1, 2)), axis=0)
            valid = np.isfinite(corrected).all() and all((im[..., c] == 255).mean() < .001 for im in images)
            transferred = None
            if valid and transfer_500 and np.all(reference_500[..., c] > 0):
                result = native / reference_500[..., c]
                transferred = 100 * np.ptp(np.percentile(result, [5, 95], axis=(1, 2)), axis=0).mean()
            rows.append(dict(control=folder.name, channel=channel, exposure_ms=exposure / 1000,
                             frames=len(images), median_block_dn=float(np.median(blocks[..., c])),
                             max_clip_pct=100 * max((im[..., c] == 255).mean() for im in images),
                             native_spread_pp=finite(100 * native_spread.mean()),
                             transferred_1s_spread_pp=transferred,
                             same_site_corrected_spread_pp=(
                                 100 * np.ptp(np.percentile(corrected, [5, 95], axis=(1, 2)), axis=0).mean()
                                 if valid else None)))
    return rows


def gold_spatial(root, spectra_root=None):
    references = [(path, read(path)) for path in (spectra_root or root).glob("*/run.json")]
    reference, reference_run = min(
        ((path, run) for path, run in references if run.get("specimen") == "original-gold-cross" and run.get("bands")),
        key=lambda item: item[1]["created_utc"],
    )
    boxes = reference_run["rois"]

    def features(image):
        quarter = cv2.resize(image[..., 1], None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA).astype(np.float32)
        return abs(cv2.GaussianBlur(quarter, (0, 0), 1.) - cv2.GaussianBlur(quarter, (0, 0), 5.))

    template = features(read_image(reference.with_name("reference.tif")))
    window = cv2.createHanningWindow(template.shape[::-1], cv2.CV_32F)
    rows = []
    for path in sorted(root.glob("stationary-refs*/gold-cross-spatial*/**/burst.json")):
        burst = read(path)
        if burst["status"] != "complete":
            continue
        frames = [json.loads(line) for line in path.with_name("frames.jsonl").read_text().splitlines()]
        images = [read_image(path.parent / frame["path"]) for frame in frames]
        shift, score = cv2.phaseCorrelate(template, features(images[0]), window)
        dx, dy = np.rint(4 * np.array(shift)).astype(int)
        for name, (x, y, w, h) in boxes.items():
            x, y = x + dx, y + dy
            row = dict(site=path.parent.parent.name, burst=path.parent.name, region=name,
                       dx_px=dx, dy_px=dy, phase_response=score, x=x, y=y)
            if score >= .14 and 0 <= x <= 2880 - w and 0 <= y <= 2048 - h:
                patches = np.stack([image[y:y+h, x:x+w] for image in images])
                row.update(mean_green_dn=patches[..., 1].mean(), max_green_clip_pct=100 * (patches[..., 1] == 255).mean((1, 2)).max())
            rows.append(row)
    return rows


def strongest_channels(rows, name):
    strongest = {}
    for row in rows:
        band = row["band"]
        if row["region"] == name and band.endswith("nm"):
            prior = strongest.get(band)
            if prior is None or row["substrate_rate_dn_per_ms"] > prior["substrate_rate_dn_per_ms"]:
                strongest[band] = row
    return sorted(strongest.values(), key=lambda row: int(row["band"][:-2]))


def fixed_stack_baseline(rows):
    comparisons = []
    for name in ("1L", "candidate"):
        for row in strongest_channels(rows, name):
            center = int(row["band"][:-2])
            half_width = row["nominal_fwhm_nm"] / 2
            grid = np.linspace(center - half_width, center + half_width, 81) / 1000
            weights = np.ones(grid.size)
            weights[[0, -1]] = .5
            oxide_um = row["oxide_nm"] / 1000
            if name == "1L":
                def pair(wave, na, pol):
                    return tuple(wse2_on_oxide(wave, layer, oxide_um=oxide_um,
                                               transverse_na=na, polarization=pol) for layer in (0, 1))
            else:
                def pair(wave, na, pol):
                    return gold_cross_pair(wave, .150, oxide_um, transverse_na=na, polarization=pol)
            substrate, film = integrated_reflectance(pair, grid, weights, [[0, 0, 1]], [.5, .5])
            predicted = 100 * (film / substrate - 1)
            comparisons.append(dict(run=row["run"], region=name, nominal_nm=center, channel=row["channel"],
                                    quality=row["quality"], measured_pct=row["contrast_pct"],
                                    predicted_pct=predicted, measured_minus_predicted_pp=row["contrast_pct"] - predicted))
    return comparisons


def prior_terraces(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        strongest = {}
        for row in csv.DictReader(file):
            # The December 16 native replay recovered 620 nm despite an unfinished journal.
            if not all(row[key] for key in ("physical_nm", "A_pct", "B_pct", "substrate_rate_dn_per_ms")):
                continue
            wavelength = int(row["physical_nm"])
            prior = strongest.get(wavelength)
            if prior is None or float(row["substrate_rate_dn_per_ms"]) > float(prior["substrate_rate_dn_per_ms"]):
                strongest[wavelength] = row
    return sorted(strongest.items())


def archived_gold_440():
    source = (Path(__file__).resolve().parents[2] / "results/calibration/2026-12-03_optical_model/scene"
              / "hypothetical-gold-stack.csv")
    with source.open(newline="", encoding="utf-8-sig") as file:
        ratios = {float(row["camera_dn_ratio"]) for row in csv.DictReader(file) if row["wavelength_nm"] == "440"}
    ratio, = ratios
    return 100 * (ratio - 1)


def plot_spectra(rows, output, prior=()):
    plt = pyplot()
    fig, axes = plt.subplots(3, 1, figsize=(9, 8), sharex=True, layout="constrained")
    wavelengths = range(440, 621, 20)
    for axis, regions, title in zip(axes, [("1L",), ("A", "B"), ("candidate",)],
                                    ["WSe₂ · separate monolayer", "WSe₂ · provisional terraces", "Gold cross"]):
        for name, color in zip(regions, ("C0", "C1")):
            ordered = strongest_channels(rows, name)
            x = [int(row["band"][:-2]) for row in ordered]
            y = [row["contrast_pct"] for row in ordered]
            axis.scatter(x, y, edgecolor=color,
                         facecolors=[color if row["quality"] == "passes" else "none" for row in ordered],
                         label=f"{name if name != 'candidate' else 'Gold'} · Dec 17", zorder=3)
            if name in ("A", "B"):
                for wavelength, row in prior:
                    axis.scatter(wavelength, float(row[f"{name}_pct"]), marker="D", s=48,
                                 edgecolor=color, linewidth=1.5,
                                 facecolor=color if row["quality"] == "passes" else "none", zorder=4)
        if regions == ("candidate",):
            axis.scatter(440, archived_gold_440(), marker="^", color="0.35", s=55, zorder=4,
                         label="Nov 30 · 440 nm")
        axis.set_title(title, loc="left")
        axis.axhline(0, color="0.7", linewidth=.8)
        axis.grid(axis="y", alpha=.2)
        handles, labels = axis.get_legend_handles_labels()
        if regions == ("A", "B") and prior:
            from matplotlib.lines import Line2D
            handles.append(Line2D([], [], marker="D", linestyle="none", color="0.35", markerfacecolor="none"))
            labels.append("Dec 16 · physical wavelength")
        axis.legend(handles, labels, frameon=False)
    axes[-1].set(xticks=wavelengths, xlabel="Filter wavelength label (nm)")
    fig.supylabel("Oxide-relative camera contrast (%)")
    fig.suptitle("Measured spectra · strongest oxide channel\nOpen markers flag channel quality review")
    fig.savefig(output, dpi=155)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dec16-spectrum", type=Path, help="Prior session CSV for the A/B terrace comparison")
    args = parser.parse_args()
    spectra_root = args.campaign / "Spectra"
    calibration_root = args.campaign / "Calibration"
    spectra_root = spectra_root if spectra_root.is_dir() else args.campaign
    rows, timing = spectra(spectra_root)
    calibration = calibration_root if calibration_root.is_dir() else args.campaign
    oxide = oxide_controls(calibration)
    if not rows or not oxide:
        parser.error("Expected both spectral runs and native oxide controls in the copied campaign folder")
    args.output.mkdir(parents=True, exist_ok=False)
    write_rows(args.output / "spectra.csv", rows)
    write_rows(args.output / "timing.csv", timing)
    write_rows(args.output / "oxide-controls.csv", oxide)
    write_rows(args.output / "gold-spatial.csv", gold_spatial(calibration, spectra_root))
    write_rows(args.output / "fixed-stack-baseline.csv", fixed_stack_baseline(rows))
    prior = prior_terraces(args.dec16_spectrum) if args.dec16_spectrum else ()
    plot_spectra(rows, args.output / "spectra.png", prior)


if __name__ == "__main__":
    main()
