"""Rebuild Friday's 50× edge planes and test them on independent cross images."""

import argparse
from collections import Counter
from itertools import combinations, product
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
import json
import sys

import numpy as np
from PIL import Image
from scipy.interpolate import PchipInterpolator
from scipy.spatial import ConvexHull, Delaunay
import tifffile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze import (cv2, design, edges, estimate_focus, fit_model, load_rgb, metrics,
                     read_csv, read_json, serialize, stats, write_csv)
from map_view import cross_lattice, map_data
from flakefinder.calibration.objective_review import width_at_ratio

MANUAL = "Manual · 12 edges"
STRICT = "Original gate · 6 edges"
REPLAY = "Upward LoG σ=1 · 12 edges"
MAIN_MODELS = (MANUAL, STRICT, REPLAY)
LATER_RUNS = ("cross-footprint-check", "cross-surface-fill")
GROUPS = ("Earlier interior", "Outer crosses", "Gap crosses")


def saved_plane(record):
    a, b, z0 = record["coefficients"]
    origin = np.array(record["origin_xy_mm"])
    return lambda xy: design(np.asarray(xy), origin, False) @ [z0, a, b]


def input_rows(root):
    (map_rows, _, _, groups, _, _, _, _, outline, _) = map_data(root)
    targets = []
    for row, group in zip(map_rows, groups, strict=True):
        targets.append({
            "site": row["site"], "group": GROUPS[group], "x_mm": float(row["x_mm"]),
            "y_mm": float(row["y_mm"]), "raw_cross_z_um": float(row["focus_z_raw_um"]),
            "map_reference_offset_um": float(row["datum_offset_um"]),
        })
    return targets, outline


def edge_inputs(root, out):
    folder = root / "chip-edge-focus"
    manual = read_json(folder / "manual-outline-and-plane.json")
    by_snapshot = {row["file"]: row for row in manual["edge_sites"]}
    strict = read_json(folder / "edge_plane.json")
    strict_sites = {p["site"]: p for p in strict["edges"]}
    rows = []
    for path in sorted((folder / "observations").glob("*/observation.json")):
        data = read_json(path)
        site = path.parent.name
        source = PureWindowsPath(data["source_snapshot"])
        filename = source.name
        picked = by_snapshot[filename]
        x, y = picked["edge_xy_mm"]
        np.testing.assert_equal(picked["pose_xyz"], [*data["stage_mm"], data["z_um"]])
        with Image.open(folder / source.parent.name / filename) as image:
            pose = json.loads(image.info["Description"])["viewer_snapshot"]["stage_at_snapshot_request"]
        np.testing.assert_equal([*pose["xy_native"], pose["z_um"]], picked["pose_xyz"])
        rows.append({"site": site, "side": site.split("_")[0], "snapshot": filename,
                     "x_mm": x, "y_mm": y, "stage_x_mm": data["stage_mm"][0],
                     "stage_y_mm": data["stage_mm"][1], "z_um": data["z_um"],
                     "mounting_id": data["mounting_id"], "utc": data["utc"],
                     "original_gate_accepted": site in strict_sites})
    if len(rows) != 12 or len({row["mounting_id"] for row in rows}) != 1:
        raise ValueError("Expected 12 unique edge observations on one mounting")

    # Replay the original pixel pairs, with the earlier bracket taking precedence.
    with TemporaryDirectory(dir=out) as scratch:
        edges(root, Path(scratch))
        fits = read_csv(Path(scratch) / "physical_edge_fits.csv")
    for row in fits:
        stack = read_json(folder / row["series"] / row["site"] / "stack.json")
        forward = stack["focus"]["log_energy"]["forward"]
        reverse = stack["focus"]["log_energy"]["reverse"]
        width = width_at_ratio(forward)["width_um"]
        qualified = forward["accepted"] and reverse["accepted"]
        gap = abs(forward["z_um"] - reverse["z_um"]) if qualified else None
        reasons = []
        if not qualified:
            reasons.append("unqualified peak")
        if width is None:
            reasons.append("unbracketed 90% width")
        if gap is not None and gap > .20:
            reasons.append("direction gap exceeds 0.20 um")
        row.update(original_90pct_width_um=width, original_gate_issues="|".join(reasons))
        if (not reasons) != (row["original_strict_selected"] == "True"):
            raise ValueError(f"Strict gate replay differs for {row['site']} in {row['series']}")
        for direction, curve in (("forward", forward), ("reverse", reverse)):
            z_positions = np.asarray(curve["z_positions_um"])
            scores = np.asarray(curve["scores"])
            center = np.argmin(abs(z_positions - float(row["manual_z_um"])))
            row[f"{direction}_nearest_manual_sample_z_um"] = z_positions[center]
            row[f"{direction}_best_sample_z_um"] = z_positions[np.argmax(scores)]
            row[f"{direction}_best_to_manual_sample_log_ratio"] = max(scores) / scores[center]
            if curve["accepted"]:
                np.testing.assert_allclose(float(row[f"{direction}_gray LoG 2_z_um"]), curve["z_um"],
                                           atol=1e-7, rtol=0)
        if not reasons:
            archived_z = strict_sites[row["site"]]["z_um"]
            rgb_replay_z = np.mean([float(row[f"{d}_gray LoG 2_z_um"]) for d in ("forward", "reverse")])
            np.testing.assert_allclose(rgb_replay_z, archived_z, atol=1e-7, rtol=0)
            row["original_gate_stack_minus_manual_z_um"] = rgb_replay_z - float(row["manual_z_um"])
        else:
            row["original_gate_stack_minus_manual_z_um"] = None

    def fitted(metric, average=False):
        picked = {}
        for row in fits:
            up = row[f"forward_{metric}_z_um"]
            down = row[f"reverse_{metric}_z_um"]
            if up and (down or not average):
                z = (float(up) + float(down)) / 2 if average else float(up)
                picked.setdefault(row["site"], (z, row))
        return [{"site": site, "side": row["side"], "x_mm": float(row["x_mm"]),
                 "y_mm": float(row["y_mm"]), "z_um": z, "series": row["series"]}
                for site, (z, row) in picked.items()]

    automatic = [{"site": s["site"], "side": s["side"], "x_mm": s["xy_mm"][0],
                  "y_mm": s["xy_mm"][1], "z_um": s["z_um"],
                  "series": PureWindowsPath(s["stack"]).parent.name} for s in strict["edges"]]
    manual_six = [row for row in rows if row["original_gate_accepted"]]
    upward2 = fitted("gray LoG 2")
    selections = {
        MANUAL: rows, STRICT: automatic, REPLAY: fitted("gray LoG 1"),
        "Manual · same 6 edges": manual_six,
        "Upward LoG σ=2 · 12 edges": upward2,
        "Upward LoG σ=2 · same 6 edges": [s for s in upward2 if s["site"] in strict_sites],
        "Bidirectional LoG σ=2 · 12 edges": fitted("gray LoG 2", average=True),
        "Upward Tenengrad · 12 edges": fitted("gray Tenengrad"),
        "Manual quadratic · 12 edges": rows,
    }
    archived = {
        MANUAL: {"origin_xy_mm": manual["manual_plane_origin_mm"],
                 "coefficients": manual["manual_plane_coefficients"]},
        STRICT: strict["plane"],
    }
    return selections, archived, strict, fits


def xy_of(rows):
    return np.array([[p["x_mm"], p["y_mm"]] for p in rows])


def residual_stats(error, names):
    return {**stats(error), "worst_site": names[np.argmax(abs(error))],
            "worst_signed_um": error[np.argmax(abs(error))]}


def model_comparison(targets, selections, archived, outline):
    xy = xy_of(targets)
    z = np.array([s["raw_cross_z_um"] for s in targets])
    delta = np.array([s["map_reference_offset_um"] for s in targets])
    names = np.array([s["site"] for s in targets])
    groups = np.array([s["group"] for s in targets])
    masks = {"All 33": np.ones(len(xy), dtype=bool), **{g: groups == g for g in GROUPS}}
    models, summary, predictions, edge_rows = {}, {}, [], []
    for name, points in selections.items():
        edge_xy, edge_z = xy_of(points), np.array([p["z_um"] for p in points])
        coeff, predict = fit_model(edge_xy, edge_z, "quadratic" in name)
        models[name] = predict
        reference_plane = archived.get(name)
        if reference_plane:
            np.testing.assert_allclose(predict(xy), saved_plane(reference_plane)(xy), atol=1e-9, rtol=0)
        expected = predict(xy)
        error = z - expected
        inside = Delaunay(edge_xy).find_simplex(xy) >= 0
        summary[name] = {
            "edge_site_counts": dict(Counter(p["side"] for p in points)),
            "edge_training_residuals": stats(edge_z - predict(edge_xy)),
            "edge_hull_mm2": ConvexHull(edge_xy).volume,
            "crosses_inside_edge_hull": np.count_nonzero(inside),
            "center_xy_mm": edge_xy.mean(axis=0), "coefficients_z_x_y_order": coeff,
            "height_at_outline_center_um": predict(outline.mean(axis=0)[None, :])[0],
            "height_at_outline_corners_um": predict(outline),
            "raw": {key: residual_stats(error[m], names[m]) for key, m in masks.items()},
            "cross_reference_aligned_sensitivity": residual_stats(error + delta, names),
        }
        for target, pz, residual, in_hull in zip(targets, expected, error, inside, strict=True):
            predictions.append({"model": name, **target, "prediction_um": pz,
                                "measured_minus_predicted_um": residual,
                                "aligned_cross_minus_predicted_um": residual + target["map_reference_offset_um"],
                                "inside_edge_fit_hull": bool(in_hull)})
        for site, prediction in zip(points, predict(edge_xy), strict=True):
            edge_rows.append({"model": name, "site": site["site"], "side": site["side"],
                              "x_mm": site["x_mm"], "y_mm": site["y_mm"], "z_um": site["z_um"],
                              "source": site.get("snapshot", site.get("series")),
                              "measured_minus_fitted_um": site["z_um"] - prediction})
    return models, summary, predictions, edge_rows


def omission_check(targets, points, baseline, outline):
    xy = xy_of(targets)
    z = np.array([s["raw_cross_z_um"] for s in targets])
    names = np.array([s["site"] for s in targets])
    results = {}
    for field in ("side", "site"):
        results[field] = {}
        for held in sorted({p[field] for p in points}):
            kept = [p for p in points if p[field] != held]
            edge_xy = xy_of(kept)
            _, predict = fit_model(edge_xy, np.array([p["z_um"] for p in kept]))
            results[field][held] = {
                **residual_stats(z - predict(xy), names),
                "max_outline_corner_shift_um": max(abs(predict(outline) - baseline(outline))),
                "crosses_inside_reduced_edge_hull": np.count_nonzero(Delaunay(edge_xy).find_simplex(xy) >= 0),
            }
    return results


def balanced_subsets(targets, points, outline, baseline):
    """Score every balanced subset on the same held-out crosses."""
    xy = xy_of(targets)
    z = np.array([p["raw_cross_z_um"] for p in targets])
    by_side = [[p for p in points if p["side"] == side] for side in sorted({p["side"] for p in points})]
    rows = []
    for count in (1, 2):
        for sets in product(*(combinations(side, count) for side in by_side)):
            selected = [p for side in sets for p in side]
            edge_xy = xy_of(selected)
            _, predict = fit_model(edge_xy, np.array([p["z_um"] for p in selected]))
            error = z - predict(xy)
            rows.append({"sites_per_side": count, "edge_sites": " ".join(p["site"] for p in selected),
                         "cross_median_abs_um": np.median(abs(error)), "cross_max_abs_um": max(abs(error)),
                         "all_33_within_0_4": bool(max(abs(error)) <= .4),
                         "crosses_inside_edge_hull": np.count_nonzero(Delaunay(edge_xy).find_simplex(xy) >= 0),
                         "max_corner_shift_from_12_edge_plane_um": max(abs(predict(outline)-baseline(outline)))})
    return rows


def capture_pair(site_dir, stem):
    images = []
    for n in (1, 2):
        png = site_dir / f"{stem}_{n}.png"
        if png.is_file():
            frame = load_rgb(png)
        else:
            frame = tifffile.memmap(site_dir / f"{stem}_{n}.tif", mode="r")
        if frame.shape != (2048, 2880, 3) or frame.dtype != np.uint8:
            raise ValueError(f"Unexpected Nikon frame format in {site_dir}")
        images.append(frame[768:1280, 1184:1696])
    return cv2.addWeighted(images[0], .5, images[1], .5, 0)


def optical_check(root, models):
    rows, curves = [], {}
    for run in LATER_RUNS:
        folder = root / run
        route = read_json(folder / "run.json")
        for site in route["sites"]:
            if site["id"] not in route["order"]:
                continue
            name = site["id"]
            site_dir = folder / name
            pred_z = site["centered_pose"]["z_um"]
            images = [capture_pair(site_dir, key) for key in ("predicted_centered", "focused")]
            optical_scores = [metrics(img, False)[0]["gray LoG 2"] for img in images]
            np.testing.assert_allclose(optical_scores, [site[k]["log"] for k in ("predicted_score", "focused_score")],
                                       atol=2e-6, rtol=0)
            score_ratio = optical_scores[0] / optical_scores[1]
            np.testing.assert_allclose(score_ratio, site["first_to_focused_ratio"], atol=2e-6, rtol=0)
            stack_data = read_json(site_dir / f"up_{site['local_attempts'][-1]['half']}" / "stack.json")
            stack_dir = site_dir / f"up_{site['local_attempts'][-1]['half']}"
            stack = stack_data["rows"]
            sampled_z = np.array([s["z_um"] for s in stack])
            scored = []
            for sample in stack:
                first, second = [load_rgb(stack_dir / PureWindowsPath(f).name) for f in sample["images"]]
                scored.append(metrics(cv2.addWeighted(first, .5, second, .5, 0), False)[0])
            sampled_log = np.array([r["gray LoG 2"] for r in scored])
            np.testing.assert_allclose(sampled_log, [s["log"] for s in stack], atol=2e-6, rtol=0)
            fit = estimate_focus(sampled_z, sampled_log, sample_groups=[s["target_um"] for s in stack])
            np.testing.assert_allclose(fit["z_um"], site["focus_z_um"], atol=2e-6, rtol=0)
            fine_fit = estimate_focus(sampled_z, [r["gray LoG 1"] for r in scored],
                                     sample_groups=[s["target_um"] for s in stack])
            relative = sampled_log / max(sampled_log)
            interpolate = PchipInterpolator(sampled_z, relative, extrapolate=False)
            nominal_xy = np.array([site["nominal_xy_mm"]])
            measured_xy = np.array([site["measured_xy_mm"]])
            nominal_manual_plan = models[MANUAL](nominal_xy)[0]
            if abs(site["nominal_pose"]["z_um"] - nominal_manual_plan) > .0251:
                raise ValueError(f"Recorded first image differs from quantized edge plane at {name}")
            row = {"site": name, "run": run, "utc": site["utc"],
                   "first_nominal_z_um": site["nominal_pose"]["z_um"], "scored_edge_z_um": pred_z,
                   "local_peak_um": fit["z_um"], "local_focused_capture_z_um": site["image_z_um"],
                   "scored_minus_local_peak_um": pred_z - fit["z_um"],
                   "predicted_image_log_sigma2": optical_scores[0], "focused_image_log_sigma2": optical_scores[1],
                   "actual_edge_to_refocused_log_ratio": score_ratio,
                   "local_log_sigma1_peak_um": fine_fit["z_um"] if fine_fit["accepted"] else None}
            for model in MAIN_MODELS:
                predicted = models[model](measured_xy)[0]
                row[f"{model} / Z from plane (um)"] = predicted
                row[f"{model} / estimated fraction of stack maximum"] = float(interpolate(predicted))
            rows.append(row)
            curves[name] = (sampled_z, relative, images, row)
    return rows, curves


def repeats(root, predictions, models):
    run = read_json(root / "cross-map-repeat/run.json")
    primary = {(p["model"], p["site"]): p for p in predictions}
    rows = []
    for site in run["sites"]:
        if site["id"] not in run["order"]:
            continue
        xy = np.array([site["measured_xy_mm"]])
        for label in MAIN_MODELS:
            original = primary[label, site["id"]]
            expected = models[label](xy)[0]
            rows.append({"site": site["id"], "model": label,
                         "first_residual_um": original["measured_minus_predicted_um"],
                         "repeat_residual_um": site["focus_z_um"] - expected,
                         "raw_focus_change_um": site["focus_z_um"] - original["raw_cross_z_um"]})
    return rows


def supplementary_checks(root, targets, models, mounting_id):
    """Other same-mount 50× checks before the planned edge-plane trials."""
    first = next(root.glob("sample_surface_*155903*/sparse_review*/comparison.json"))
    first_sites = read_json(first)
    first_run = read_json(first.parents[1] / "run.json")
    revisit = read_json(root / "revisit-7x7/run.json")
    reference = read_json(root / "sio2-reference-7x7_stack/stack.json")
    mounts = [first_run["plan"]["mounting_id"], revisit["plan"]["start"]["mounting_id"], reference["mounting_id"]]
    if any(mount != mounting_id for mount in mounts):
        raise ValueError("Supplementary checks must use the same chip mounting")
    inputs = [("First sparse pass", r["id"], r["xy_mm"], r["z_um"])
              for r in first_sites["training"] + first_sites["holdouts"]]
    inputs += [("Earlier 20×-to-50× revisit", r["id"], np.array(r["cross_xy_um"])/1000, r["height_um"])
               for r in revisit["sites"] if r["status"] == "verified"]
    inputs.append(("Cross beside blank ROI", "sio2-reference-7x7_stack", reference["stage_mm"],
                   reference["focus"]["log_energy"]["forward"]["z_um"]))
    target_xy = xy_of(targets)
    rows = []
    for source, name, xy, z in inputs:
        distances = np.linalg.norm(target_xy - xy, axis=1) * 1000
        nearest = np.argmin(distances)
        row = {"source": source, "site": name, "x_mm": xy[0], "y_mm": xy[1], "measured_z_um": z,
               "nearest_main_cross": targets[nearest]["site"], "distance_to_nearest_main_cross_um": distances[nearest]}
        for label in MAIN_MODELS:
            row[f"{label} / measured minus predicted (um)"] = z - models[label](np.array([xy]))[0]
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("friday", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    root, out = args.friday, args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    targets, outline = input_rows(root)
    selections, archived, strict, fits = edge_inputs(root, out)
    models, summary, predictions, used = model_comparison(targets, selections, archived, outline)
    recorded_interior = {s["site"]: s["residual_um"] for s in strict["interior"]}
    for row in predictions:
        if row["model"] == STRICT and row["group"] == GROUPS[0]:
            np.testing.assert_allclose(row["measured_minus_predicted_um"], recorded_interior[row["site"]],
                                       atol=1e-9, rtol=0)
    print("Replayed 18 edge stacks and reconstructed the archived planes", flush=True)
    optical, curves = optical_check(root, models)
    repeat = repeats(root, predictions, models)
    other_checks = supplementary_checks(root, targets, models, selections[MANUAL][0]["mounting_id"])
    subsets = [{"model": name, **row} for name in (MANUAL, REPLAY)
               for row in balanced_subsets(targets, selections[name], outline, models[name])]
    pilot_run = read_json(root / "chip-edge-focus/survey-5x/run.json")
    overview = {
        "physical_chip_mm2": ConvexHull(outline).volume,
        "cross_hull_mm2": ConvexHull(xy_of(targets)).volume,
        "raw_cross_height_span_um": np.ptp([row["raw_cross_z_um"] for row in targets]),
        "models": summary,
        "omission_sensitivity": {name: omission_check(targets, selections[name], models[name], outline)
                                 for name in (MANUAL, REPLAY)},
        "comparison_on_same_sigma1_cross_metric": residual_stats(
            np.array([r["local_log_sigma1_peak_um"] - r[f"{REPLAY} / Z from plane (um)"]
                      for r in optical if r["local_log_sigma1_peak_um"] is not None]),
            [r["site"] for r in optical if r["local_log_sigma1_peak_um"] is not None]),
        "5x_pilots_measured_minus_predicted_um": {r["site"]: r["fit"]["z_um"] - r["predicted_z_um"]
                                                 for r in pilot_run["pilots"]},
        "5x_tiles": len(pilot_run["tiles"]),
    }
    for filename, rows in [("cross_predictions.csv", predictions), ("edge_fit_inputs.csv", used),
                           ("edge_stack_replay.csv", fits), ("optical_checks.csv", optical),
                           ("repeat_checks.csv", repeat), ("balanced_edge_subsets.csv", subsets),
                           ("supplementary_checks.csv", other_checks)]:
        write_csv(out / filename, rows)
    (out / "summary.json").write_text(json.dumps(overview, default=serialize, ensure_ascii=False,
                                                allow_nan=False, indent=2) + "\n",
                                      encoding="utf-8")
    print("Replayed 20 predicted-Z optical comparisons and their independent stacks", flush=True)
    from figures import coverage_figure, interactive_figure, optical_figure
    cross_xy = xy_of(targets)
    cross_geometry = cross_lattice(root, {row["site"]: point for row, point in zip(targets, cross_xy, strict=True)})
    edge_sites = selections[REPLAY]
    edge_xy = xy_of(edge_sites)
    coverage_figure(out, targets, cross_xy, outline, cross_geometry[0], edge_sites, edge_xy,
                    models[REPLAY], summary[REPLAY]["raw"]["All 33"])
    optical_figure(out, curves, MAIN_MODELS)
    interactive_figure(out, targets, cross_xy, outline, cross_geometry, edge_sites, edge_xy, models[REPLAY])


if __name__ == "__main__":
    main()
