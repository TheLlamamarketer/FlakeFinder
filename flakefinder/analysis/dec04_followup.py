"""Offline comparisons for the selectable 4 December acquisitions."""

import argparse
import csv
import hashlib
from pathlib import Path
import shutil

import cv2
import numpy as np

from flakefinder.analysis.flake_candidates import SAMPLE_STEP, csv_write, detect
from flakefinder.analysis.stationary_response import measurements
from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.calibration.objective_review import profile, verify_profile
from flakefinder.workflows.color_test import crop
from flakefinder.workflows.filter_reflectance import locate


def mean_rgb(paths):
    total = None
    for path in paths:
        image = read_image(path)
        if total is None:
            total = image.astype(np.float32)
        else:
            total += image
    return total / len(paths)


def integration(short, long, boxes, count, output):
    runs = [read_recipe(path) for path in (short, long)]
    if any(run["status"] != "complete" for run in runs) or any(
            runs[0][key] != runs[1][key] for key in (
                "objective_operator_selected", "illumination_operator_recorded", "rotation_unit_code")) or not np.allclose(
                    *[run["xyzr_operator_recorded"] for run in runs], rtol=0, atol=[.001, .001, .05, .02]):
        raise ValueError("Compare completed bursts from the same verified field and optical configuration")
    (a, short_rgb), (b, long_rgb) = [next(measurements(path, boxes)) for path in (short, long)]
    if a[0][1:] != b[0][1:] or a[1:] != b[1:] or count*a[0][0] != b[0][0]:
        raise ValueError("The bursts must match in profile and total delivered integration")
    rows = []
    for name, patches, frames in (("short_average", short_rgb, count), ("long_single", long_rgb, 1)):
        trimmed = min(len(patches[0])//frames, len(short_rgb[0])//count, len(long_rgb[0]))
        if trimmed < 2:
            raise ValueError("Keep at least two independent averages per exposure")
        averages = [part[:trimmed*frames].reshape(trimmed, frames, *part.shape[1:]).mean(axis=1)
                    for part in patches]
        if any(np.any(part == 255) for part in patches):
            raise ValueError("Clipping in a measurement ROI invalidates the matched integration comparison")
        flake, oxide = [part.mean(axis=(1, 2)) for part in averages]
        changes = averages[1][1::2] - averages[1][:trimmed-trimmed%2:2]
        noise = np.sqrt(np.mean(changes.var(axis=(1, 2)), axis=0)/2)
        for i, channel in enumerate("RGB"):
            rows.append(dict(mode=name, channel=channel, frames_per_image=frames, repeats=trimmed,
                             exposure_us=(a if frames == count else b)[0][0],
                             contrast_pct=float(100*(flake[:, i]/oxide[:, i]-1).mean())
                             if np.min(oxide[:, i]) > 0 else None,
                             temporal_noise_dn=float(noise[i]),
                             contrast_to_noise=float(abs((flake[:, i]-oxide[:, i]).mean())/noise[i])
                             if noise[i] else None))
    csv_write(output, rows)


def white_balance(reviews, output):
    """Use identical exposure levels for evidence on the reference WSe2 flake."""
    groups = []
    for folder in reviews:
        summary = read_recipe(folder/"linear-fits.json")
        light, dark = [read_recipe(Path(summary[key])) for key in ("light", "dark")]
        if light["xyzr_operator_recorded"] != dark["xyzr_operator_recorded"]:
            raise ValueError("Light and dark do not use the same recorded pose")
        with (folder/"roi-response.csv").open(newline="", encoding="utf-8") as source:
            series = {(row["channel"], row["roi"], float(row["exposure_ms"])): row
                      for row in csv.DictReader(source) if row["frames_per_average"] == "1"
                      and float(row["clipping_fraction"]) < .001 and float(row["floor_fraction"]) < .01}
        groups.append((folder, light, series))
    ref = groups[0][1]
    wbs = [g[1]["initial_white_balance_rgb"] for g in groups]
    if len(wbs) != 3 or wbs[0][1:] != wbs[1][1:] or wbs[0][:2] != wbs[2][:2] or wbs[0] in wbs[1:]:
        raise ValueError("Pass baseline, red-only and blue-only ladder reviews in order")
    for _, run, _ in groups:
        if (run["illumination_operator_recorded"] != ref["illumination_operator_recorded"]
                or run["initial_scene_code"] != ref["initial_scene_code"]
                or run["initial_camera"]["gain"] != ref["initial_camera"]["gain"]
                or not np.allclose(run["xyzr_operator_recorded"], ref["xyzr_operator_recorded"],
                                   atol=[.001,.001,.05,.02], rtol=0)):
            raise ValueError("Keep the same illumination, reference feature, gain and scene across the WB ladders")
    rows = []
    for channel in "RGB":
        common = set.intersection(*[{t for ch, roi, t in series if ch == channel and roi == name}
                                    for _, _, series in groups for name in ("A", "B", "C", "oxide")])
        if len(common) < 3:
            rows.append(dict(channel=channel, status="insufficient common unclipped exposures"))
            continue
        t = np.array(sorted(common))
        for label, wb, (_, _, series) in zip(("baseline", "red-only", "blue-only"), wbs, groups, strict=True):
            lines = {}
            for name in ("A", "B", "C", "oxide"):
                y = np.array([float(series[channel, name, ms]["corrected_mean_dn"]) for ms in t])
                slope, intercept = np.polyfit(t, y, 1)
                lines[name] = (y, slope, float(np.sqrt(np.mean((y - slope*t - intercept)**2))))
            _, slope_oxide, _ = lines["oxide"]
            for name, (y, slope, residual) in lines.items():
                if name == "oxide":
                    continue
                for other in ("oxide", "B") if name != "B" else ("oxide",):
                    sigma = [series[channel, roi, t[-1]]["paired_temporal_noise_dn"] for roi in (name, other)]
                    separation_noise = np.linalg.norm([float(v) for v in sigma]) if all(sigma) else 0
                    rows.append(dict(channel=channel, status="measured", label=label, wb_rgb="/".join(map(str, wb)),
                                     roi=name, compared_with=other, max_common_ms=float(t[-1]), levels=len(t),
                                     substrate_rate_dn_per_ms=float(slope_oxide),
                                     slope_contrast_pct=float(100*(slope/lines[other][1]-1))
                                     if lines[other][1] > 0 else None, residual_dn=residual,
                                     temporal_cnr=float(abs(y[-1]-lines[other][0][-1])/separation_noise)
                                     if separation_noise else None))
    csv_write(output, rows)


def checked_gain(path, metadata, objective, illumination):
    config = read_recipe(path)
    gain_path = path.parent / config["gain_file"]
    if (config["objective"] != objective or config["camera"]["illumination"] != illumination
            or hashlib.sha256(gain_path.read_bytes()).hexdigest() != config["sha256"]):
        raise ValueError("Gain profile checksum, objective or illumination differs")
    verify_profile(metadata, config["camera"])
    gain = np.load(gain_path, allow_pickle=False)
    if list(gain.shape[::-1]) != config["frame_wh"] or not np.isfinite(gain).all() or gain.min() <= 0:
        raise ValueError("Invalid native flat-field gain")
    return gain


def qualify(fit_path, check_path, review_path, output):
    fit, check, report = [read_recipe(path) for path in (fit_path, check_path, review_path)]
    camera = fit["imaging_profile"]
    if (any(run["status"] != "complete" for run in (fit, check)) or check["imaging_profile"] != camera
            or fit["objective"] != check["objective"] or report["objective"] != fit["objective"]
            or report["data"] != fit["provenance"] or report["validation"]["provenance"] != check["provenance"]):
        raise ValueError("Flat-field review and complete independent validation must use matching profiles")
    before = report["independent_uncorrected"]
    after = report["models"]["full"]["freeform"]["independent"]
    corner = lambda entry: entry["brightness_by_sensor_zone"]["corner"]
    if (not corner(before)["pairs"] or not corner(after)["pairs"]
            or after["median_brightness_pct"] >= before["median_brightness_pct"]
            or corner(after)["median_pct"] >= corner(before)["median_pct"]):
        raise ValueError("Independent median and corner overlap errors must both improve")
    optical_key = {key:fit[key] for key in ("optics","band","filter_placement","exposure_range_us") if key in fit}
    if any(fit.get(key)!=check.get(key) for key in ("optics","band","filter_placement","exposure_range_us")):
        raise ValueError("Independent flat-field check must match the recorded optical and exposure scope")
    source = review_path.parent / "full-gain.npy"
    gain = np.load(source, allow_pickle=False)
    if list(gain.shape[::-1]) != fit["frame_wh"] or not np.isfinite(gain).all() or gain.min() <= 0:
        raise ValueError("Invalid fitted gain map")
    output.mkdir(parents=True, exist_ok=False)
    path = output / "shared-gain.npy"
    shutil.copyfile(source, path)
    write_json(output/"profile.json", dict(objective=fit["objective"], frame_wh=fit["frame_wh"], camera=camera,
               gain_file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
               source=str(fit_path), independent_validation=str(check_path), uncorrected=before, corrected=after,
               policy="One shared RGB gain, independently qualified for overlap brightness only", **optical_key))


def detector_observation(image, gain, model, stage, boxes):
    matrix = np.asarray(model["matrix_um_per_px"])
    found, _, _, contrast = detect(image, gain, None, matrix, stage, np.asarray(model["substrate_anchor_dn"]),
                                  np.asarray(model["centers_pct"]), np.asarray(model["inverse_covariance"]),
                                  "dec04", "dec04")
    x, y, w, h = boxes[-1]
    crop(image, boxes[-1])
    cut = np.zeros((h, w), bool)
    components = []
    for row in found:
        x0, y0 = row["x0"], row["y0"]
        left, top = max(x, x0), max(y, y0)
        right, bottom = min(x+w, x0+row["width"]), min(y+h, y0+row["height"])
        if row["method"] != "pixel_covariance" or right <= left or bottom <= top:
            continue
        components.append({key: row[key] for key in ("area_um2", "distance2", "status", "label")})
        if row["status"] == "candidate":
            bitmap = row["bitmap"].repeat(SAMPLE_STEP, axis=0).repeat(SAMPLE_STEP, axis=1)
            cut[top-y:bottom-y, left-x:right-x] |= bitmap[top-y0:bottom-y0, left-x0:right-x0]
    signal, oxide = [np.median(crop(image, box)*crop(gain, box)[..., None], axis=(0, 1)) for box in boxes[:2]]
    if np.any(oxide <= 0):
        raise ValueError("Oxide reference has no positive signal")
    return cut, dict(contrast_pct=(100*(signal/oxide-1)).tolist(), components=components,
                     detector_substrate_fit=contrast is not None,
                     clipped=[(crop(image, box) >= 255).mean(axis=(0, 1)).tolist() for box in boxes],
                     detected_roi_area_um2=float(cut.sum()*abs(np.linalg.det(matrix))))


def placement_or_scenes(paths, profiles, model_path, boxes, output):
    model = read_recipe(model_path)
    matrix = np.asarray(model["matrix_um_per_px"])
    inputs = []
    for path, flat in zip(paths, profiles, strict=True):
        record = read_recipe(path)
        if record["status"] != "complete":
            raise ValueError(f"Incomplete run: {path}")
        if "sites" in record:
            if not np.allclose(matrix, record["pixel_to_stage_um"], atol=1e-4, rtol=.01):
                raise ValueError("Frozen and current pixel-to-stage calibrations disagree")
            settings = record["imaging_profile"]
            for site in record["sites"]:
                inputs.append((path, flat, record["objective"], settings["illumination"], site["id"], False,
                               np.array(site["stage_mm"]), site["frames"], site["images"]))
        else:
            rows = record["settings"][0]["frames"]
            inputs.append((path, flat, record["objective_operator_selected"], record["illumination_operator_recorded"],
                           path.parent.name, True, np.array(record["xyzr_operator_recorded"][:2]),
                           [row["metadata"] for row in rows], [row["image"] for row in rows]))
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for path, flat, mag, light, name, stationary, stage, metadata, files in inputs:
        if mag != model["objective"]:
            raise ValueError("Use the detector trained for this objective")
        gain = checked_gain(flat, metadata[0], mag, light)
        settings = profile(dict(metadata=metadata[0], illumination=light))
        for frame in metadata:
            verify_profile(frame, settings)
        image = mean_rgb([path.parent / file for file in files])
        if not rows:
            ref, ref_stage, baseline_settings = image, stage, settings
        offset = np.rint(np.linalg.solve(matrix, (ref_stage-stage)*1000)).astype(int)
        x, y, w, h = boxes[-1]
        rejected = None
        if rows:
            try:
                margin = 96
                x0, y0 = max(0, x-margin, x-margin-offset[0]), max(0, y-margin, y-margin-offset[1])
                x1 = min(ref.shape[1], x+w+margin, ref.shape[1]-offset[0])
                y1 = min(ref.shape[0], y+h+margin, ref.shape[0]-offset[1])
                target = [x-x0, y-y0, w, h]
                expected = image[y0+offset[1]:y1+offset[1], x0+offset[0]:x1+offset[0]]
                _, registration = locate(ref[y0:y1, x0:x1], expected, [target], 1)
                offset += np.rint(registration["shift_xy_px"]).astype(int)
            except (ValueError, cv2.error) as exc:
                rejected = str(exc)
        native_boxes = [[x+int(offset[0]), y+int(offset[1]), w, h] for x, y, w, h in boxes]
        summary = dict(source=str(path), site=name, native_boxes=native_boxes, registration_rejection=rejected,
                       profile=settings, camera_transfer_diagnostic=settings != baseline_settings)
        if rejected is None:
            mask, evidence = detector_observation(image, gain, model, stage, native_boxes)
            if not rows:
                baseline = mask
            union = np.count_nonzero(mask | baseline)
            summary.update(evidence, mask_iou_to_first=np.count_nonzero(mask & baseline)/union if union else None)
            cv2.imwrite(str(output/f"mask-{len(rows):02d}.png"), mask.astype(np.uint8)*255)
            if stationary:
                first = read_image(path.parent / files[0])
                _, summary["first_frame"] = detector_observation(first, gain, model, stage, native_boxes)
        rows.append(summary)
    write_json(output/"detector-comparison.json", rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    paired = sub.add_parser("integration")
    for key in ("short", "long", "output"):
        paired.add_argument(key, type=Path)
    paired.add_argument("--average", type=int, default=4, choices=range(2, 17))
    flat = sub.add_parser("qualify-flatfield")
    for key in ("fit", "validation", "report", "output"):
        flat.add_argument(key, type=Path)
    comparison = sub.add_parser("detector")
    comparison.add_argument("model", type=Path)
    comparison.add_argument("output", type=Path)
    comparison.add_argument("--run", type=Path, action="append", required=True)
    comparison.add_argument("--profile", type=Path, action="append", required=True)
    comparison.add_argument("--search", type=int, nargs=4, help="Padded candidate outline box for comparing masks")
    wb = sub.add_parser("white-balance")
    wb.add_argument("output", type=Path)
    wb.add_argument("reviews", type=Path, nargs=3)
    for command in (paired, comparison):
        for key in ("candidate", "oxide"):
            command.add_argument("--"+key, type=int, nargs=4, required=True)
    args = parser.parse_args()
    if args.command == "qualify-flatfield":
        qualify(args.fit, args.validation, args.report, args.output)
    elif args.command == "integration":
        integration(args.short, args.long, [args.candidate, args.oxide], args.average, args.output)
    elif args.command == "white-balance":
        white_balance(args.reviews, args.output)
    else:
        placement_or_scenes(args.run, args.profile, args.model,
                            [args.candidate, args.oxide, args.search or args.candidate], args.output)


if __name__ == "__main__":
    main()
