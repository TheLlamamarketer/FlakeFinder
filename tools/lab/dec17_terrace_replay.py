"""Screen broadband-seeded flake interiors and replay each narrowband exposure."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.filter_reflectance import box_stats, locate
from flakefinder.workflows.optical_research import read


def mean_frames(folder, group):
    images = [read_image(folder / row["file"]) for row in group["frames"]]
    return np.mean(images, axis=0, dtype=np.float32), np.any(np.asarray(images) == 255, axis=0)


def box_pixels(image, box):
    x, y, w, h = box
    return image[y:y+h, x:x+w]


def capture_groups(run, band):
    folder = run / band["attempt"]
    return folder, [read(p) for p in sorted(folder.glob("light-*/capture.json"))]


def smooth(image, sigma):
    return cv2.GaussianBlur(image, (0, 0), sigma)


def oxide_reference(folder):
    images = [read_image(p) for p in sorted(folder.glob("frame_*.tif"))]
    return smooth(np.mean(images, axis=0, dtype=np.float32), 24)


def regions(image, boxes, names, oxide):
    # Broadband log colors retain R/B and G/B contrast and downweight the illumination level.
    logs = np.log((smooth(image, 3) + 1) / (oxide + 1))
    features = logs - logs[..., 2, None]
    features[..., 2] = .35 * logs[..., 2]
    prototypes = [np.median(box_pixels(features, box).reshape(-1, 3), axis=0) for box in boxes]
    prototypes = [*prototypes[:-2], np.mean(prototypes[-2:], axis=0)]
    distance = np.stack([np.linalg.norm(features - prototype, axis=2) for prototype in prototypes])
    nearest = np.argmin(distance, axis=0)
    ordered = np.sort(distance, axis=0)
    reliable = (ordered[0] < .035) & (ordered[1] - ordered[0] > .009) & (image.max(2) < 250)
    output = {}
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
    for i, name in enumerate(names):
        support = cv2.erode((reliable & (nearest == i)).astype(np.uint8), kernel)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(support)
        for component in range(1, count):
            if stats[component, cv2.CC_STAT_AREA] < 1500:
                continue
            mask = labels == component
            suffix = "seeded" if box_pixels(mask, boxes[i]).sum() > 0 else f"candidate-{component}"
            output[f"{name}-{suffix}"] = mask
    return output, cv2.erode((reliable & (nearest == len(names))).astype(np.uint8), kernel).astype(bool)


def overlay(image, masks, path):
    preview = np.clip(image, 0, 255).astype(np.uint8)
    canvas = Image.fromarray(preview)
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=26)
    for name, mask in masks.items():
        color = (72, 245, 180) if name.startswith(("A-", "1L-")) else (255, 190, 65)
        contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            p = contour.reshape(-1, 2).tolist()
            draw.line([tuple(xy) for xy in [*p, p[0]]], fill=color, width=3)
        ys, xs = np.where(mask)
        draw.text((int(xs.mean()), int(ys.mean())), name, font=font, fill=color, stroke_width=2, stroke_fill="black")
    canvas.thumbnail((1440, 1024))
    canvas.save(path)


def samples(run, tag, output, broadband_oxide, historical_gain, band_gains):
    record = read(run / "run.json")
    names = list(record["rois"])[:-2]
    # A resumed December 17 run started with the filter in place. Use its broadband return.
    anchor_folder, = run.glob("unfiltered-end-*")
    anchor_band = {"attempt": anchor_folder.name}
    folder, groups = capture_groups(run, anchor_band)
    anchor = max(groups, key=lambda group: group["exposure_us"])
    image, _ = mean_frames(folder, anchor)
    masks, oxide = regions(image, anchor["rois"], names, broadband_oxide)
    overlay(image, masks, output / f"{tag}-regions.png")
    support = {}
    for name, mask in masks.items():
        distance = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)
        local = oxide & (distance > 25) & (distance < 220)
        support[name] = np.where(mask), np.where(local)

    rows = []
    for band in record["bands"]:
        label = band["label"]
        if not label.endswith("nm"):
            continue
        physical = "560nm" if tag == "Dec16-terrace" and label == "540nm" else label
        folder, groups = capture_groups(run, band)
        for group in groups:
            pixels, clipped = mean_frames(folder, group)
            dx, dy = np.rint(np.median(np.asarray(group["rois"])[:, :2] -
                                       np.asarray(anchor["rois"])[:, :2], axis=0)).astype(int)
            corrected = pixels * historical_gain[..., None]
            matched = pixels * band_gains[physical] if physical in band_gains else None
            oxides = [box_pixels(pixels, box).mean((0, 1)) for box in group["rois"][-2:]]
            legacy_ref = np.mean([box_pixels(corrected, box).mean((0, 1)) for box in group["rois"][-2:]], axis=0)
            band_ref = (np.mean([box_pixels(matched, box).mean((0, 1)) for box in group["rois"][-2:]], axis=0)
                        if matched is not None else None)
            for name, (coords, local_coords) in support.items():
                ys, xs = coords
                ys, xs = ys + dy, xs + dx
                if ys.min() < 0 or ys.max() >= pixels.shape[0] or xs.min() < 0 or xs.max() >= pixels.shape[1]:
                    continue
                oy, ox = local_coords
                oy, ox = oy + dy, ox + dx
                valid = (oy >= 0) & (oy < pixels.shape[0]) & (ox >= 0) & (ox < pixels.shape[1])
                local = pixels[oy[valid], ox[valid]]
                ref = np.mean(oxides, axis=0)
                signal = pixels[ys, xs]
                tile_ids = ys // 64 * 45 + xs // 64
                tile_means = [signal[tile_ids == key].mean(0) for key in np.unique(tile_ids)
                              if np.count_nonzero(tile_ids == key) >= 300]
                for c, channel in enumerate("RGB"):
                    if ref[c] < 4:
                        continue
                    ratio = 100 * (signal[:, c].mean() / ref[c] - 1)
                    seed_name = name.split("-")[0]
                    seed = box_pixels(pixels, group["rois"][names.index(seed_name)])
                    rows.append(dict(field=tag, band=physical, recorded_band=label, channel=channel,
                                     exposure_ms=group["exposure_us"]/1000, repeat=group["name"].endswith("-return"),
                                     region=name, n_px=len(ys), oxide_dn=ref[c],
                                     mask_pct=ratio, seed_pct=100 * (seed[..., c].mean() / ref[c] - 1),
                                     local_pct=(100 * (signal[:, c].mean() / local[:, c].mean() - 1)
                                                if len(local) > 500 and local[:, c].mean() >= 4 else None),
                                     historical_gain_pct=100 * (corrected[ys, xs, c].mean() / legacy_ref[c] - 1),
                                     nominal_band_gain_pct=(100 * (matched[ys, xs, c].mean() / band_ref[c] - 1)
                                                             if band_ref is not None and band_ref[c] >= 4 else None),
                                     tile_p10_pct=(100 * (np.percentile(tile_means, 10, axis=0)[c] / ref[c] - 1)
                                                   if tile_means else None),
                                     tile_p90_pct=(100 * (np.percentile(tile_means, 90, axis=0)[c] / ref[c] - 1)
                                                   if tile_means else None),
                                     clip_pct=100 * clipped[ys, xs, c].mean()))
    return rows


def long_440(campaign, terrace):
    repeat = terrace / "440nm-7s-repeat-clipped"
    if not repeat.is_dir():
        repeat = next(campaign.glob("440nm-7s-*"))
    images = sorted(repeat.glob("frame_*.tif"))
    reference = read_image(terrace / "reference.tif")
    boxes = read(terrace / "run.json")["rois"]
    rows = []
    for path in images:
        image = read_image(path)
        shifted, registration = locate(reference, image, list(boxes.values()), 0)
        stats = box_stats(image, shifted)
        for i, name in enumerate(boxes):
            for c, channel in enumerate("RGB"):
                oxide = stats["mean_dn"][-2:, c].mean()
                rows.append(dict(frame=path.name, region=name, channel=channel,
                                 phase_response=registration["correlation"],
                                 dx_px=registration["shift_xy_px"][0], dy_px=registration["shift_xy_px"][1],
                                 mean_dn=stats["mean_dn"][i, c], clip_pct=100 * stats["clip"][i, c],
                                 contrast_pct=100 * (stats["mean_dn"][i, c] / oxide - 1)))
    return rows


def compare_fields(rows, output):
    comparison = []
    for nm, channel in ((440, "B"), (460, "B"), (480, "B"), (500, "G"), (520, "G"),
                        (560, "G"), (600, "R"), (620, "R")):
        terrace = "Dec17-terrace" if nm in (440, 480, 520, 560, 600) else "Dec16-terrace"
        for field, region in (("Dec17-monolayer", "1L"), (terrace, "A"), (terrace, "B")):
            eligible = [r for r in rows if r["field"] == field and r["region"] == f"{region}-seeded"
                        and r["band"] == f"{nm}nm" and r["channel"] == channel and not r["repeat"]]
            row = max(eligible, key=lambda r: r["exposure_ms"])
            comparison.append(dict(row, wavelength_nm=nm))
    write_rows(output / "matched-band-comparison.csv", comparison)
    agreement = []
    for region in ("A-seeded", "B-seeded"):
        for metric in ("mask_pct", "historical_gain_pct", "local_pct"):
            mono = np.array([r[metric] for r in comparison if r["region"] == "1L-seeded"])
            terrace = np.array([r[metric] for r in comparison if r["region"] == region])
            same_day = np.array([r["field"] == "Dec17-terrace" for r in comparison if r["region"] == region])
            for scope, selection in (("all shared bands", np.ones(mono.size, bool)), ("December 17 only", same_day)):
                a, b = mono[selection], terrace[selection]
                agreement.append(dict(region=region, metric=metric, scope=scope, bands=len(a),
                                      pearson_r=np.corrcoef(a, b)[0, 1],
                                      mean_mono_minus_terrace_pp=(a-b).mean(), rms_difference_pp=np.sqrt(np.mean((a-b)**2))))
    write_rows(output / "spectral-agreement.csv", agreement)

    candidates = []
    same_day_mono = [r for r in comparison if r["region"] == "1L-seeded"
                     and r["wavelength_nm"] in (440, 480, 520, 560, 600)]
    for region in sorted({r["region"] for r in rows if r["field"] == "Dec17-terrace"}):
        differences = []
        for mono in same_day_mono:
            eligible = [r for r in rows if r["field"] == "Dec17-terrace" and r["region"] == region
                        and r["band"] == mono["band"] and r["channel"] == mono["channel"] and not r["repeat"]]
            row = max(eligible, key=lambda r: r["exposure_ms"])
            differences.append(row["local_pct"] - mono["local_pct"])
        candidates.append(dict(region=region, n_px=row["n_px"], bands=len(differences),
                               local_rms_difference_pp=np.sqrt(np.mean(np.square(differences)))))
    write_rows(output / "candidate-agreement.csv", candidates)

    plt = pyplot()
    fig, axes = plt.subplots(1, 2, sharey=True, figsize=(11, 4), layout="constrained")
    for axis, metric, title in zip(axes, ("mask_pct", "local_pct"), ("Original oxide boxes", "Nearby oxide")):
        for region, marker in (("1L", "o"), ("A", "s"), ("B", "^")):
            selected = [r for r in comparison if r["region"] == f"{region}-seeded"]
            x = [r["wavelength_nm"] for r in selected]
            y = [r[metric] for r in selected]
            axis.scatter(x, y, marker=marker, label=region, alpha=.77)
        axis.set(title=title, xlabel="Filter wavelength label (nm)", xticks=range(440, 621, 20))
        axis.axhline(0, color="0.7", linewidth=.8)
        axis.grid(axis="y", alpha=.2)
    axes[0].set_ylabel("Oxide-relative contrast (%)")
    axes[1].legend(frameon=False)
    fig.suptitle("Expanded flake interiors · shared band/channel pairs")
    fig.savefig(output / "shared-band-contrast.png", dpi=155)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from flakefinder.history import history_path

    d17_legacy = args.history / "2026-12-17/local/research/winter-2026"
    d16_legacy = args.history / "2026-12-16/research/winter-2026"
    d17 = args.history / "2026-12-17/Spectra"
    d16 = args.history / "2026-12-16/Spectra"
    controls = args.history / "2026-12-17/Calibration"
    d17 = d17 if d17.is_dir() else d17_legacy
    d16 = d16 if d16.is_dir() else d16_legacy
    controls = controls if controls.is_dir() else d17_legacy
    args.output.mkdir(parents=True, exist_ok=False)
    gain_path = history_path(args.history, "2026-12-04/flakefinder/dec04-candidate/linear50-flatfield-161040-278412/review/full-gain.npy")
    gain = np.load(gain_path, allow_pickle=False)
    oxide = oxide_reference(next(controls.glob("oxide-stationary-*")))
    band_gains = {}
    for label, exposure in (("460nm", "1000"), ("500nm", "5000"), ("560nm", "1000"), ("620nm", "1000")):
        reference = oxide_reference(next(controls.glob(f"oxide-{label}-{exposure}ms-*")))
        band_gains[label] = np.median(reference, axis=(0, 1)) / np.maximum(reference, 1)
    rows = []
    for root, time, tag in ((d17, "151031", "Dec17-terrace"), (d17, "153524", "Dec17-terrace-540"),
                            (d17, "154859", "Dec17-monolayer"), (d16, "175452", "Dec16-terrace")):
        run = next(path.parent for path in root.glob(f"*{time}*/run.json"))
        rows.extend(samples(run, tag, args.output, oxide, gain, band_gains))
    write_rows(args.output / "exposure-and-region-contrast.csv", rows)
    first_sweep = next(path.parent for path in d17.glob("*151031*/run.json"))
    write_rows(args.output / "440nm-7s-registration.csv", long_440(d17, first_sweep))
    compare_fields(rows, args.output)


if __name__ == "__main__":
    main()
