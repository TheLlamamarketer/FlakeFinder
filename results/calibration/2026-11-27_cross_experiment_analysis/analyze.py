"""Offline reanalysis of the 27 November transfer. See REPORT.md."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.interpolate import LinearNDInterpolator
from scipy.optimize import least_squares
from scipy.spatial import ConvexHull, Delaunay

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from Nikon_test.calibration.focus import estimate_focus, tenengrad
from Nikon_test.calibration.focus_experiment import log_energy
from Nikon_test.calibration.friday_route import detect, patch_energy, survey_candidates
from Nikon_test.calibration.images import gray
from Nikon_test.calibration.map_recipe import objective_for


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def seconds(value):
    return datetime.fromisoformat(value).timestamp()


def stats(values):
    values = np.asarray(values)
    return {
        "n": len(values), "bias": np.mean(values), "mae": np.mean(abs(values)),
        "median_abs": np.median(abs(values)), "rmse": np.sqrt(np.mean(values**2)),
        "max_abs": max(abs(values)), "within_0_4": np.count_nonzero(abs(values) <= .4),
    }


def design(xy, origin, quadratic):
    x, y = (xy - origin).T
    columns = [np.ones(len(x)), x, y]
    if quadratic:
        columns.extend([x*x, x*y, y*y])
    return np.column_stack(columns)


def fit_model(xy, z, quadratic=False):
    origin = xy.mean(axis=0)
    a = design(xy, origin, quadratic)
    coef, _, rank, _ = np.linalg.lstsq(a, z, rcond=None)
    if rank != a.shape[1]:
        raise ValueError("Rank-deficient focus surface")
    return coef, lambda q: design(q, origin, quadratic) @ coef


def ref_series(run):
    refs = [row for row in run["sites"] if row["id"].startswith("reference_")]
    return np.array([(seconds(v["utc"]), v["focus_z_um"]) for v in refs])


def surface(root, out):
    rows = read_csv(root / "cross-surface-fill/focus_heights.csv")
    ids = np.array([r["site"] for r in rows])
    source = np.array([r["source"] for r in rows])
    xy = np.array([[float(r[k]) for k in ("x_mm", "y_mm")] for r in rows])
    z = np.array([float(r["mapped_z_um"]) for r in rows])
    zraw = np.array([float(r["focus_z_raw_um"]) for r in rows])
    run_names = ("cross-footprint-check", "cross-surface-fill", "cross-map-repeat")
    outer, fill, repeat = [read_json(root / n / "run.json") for n in run_names]
    new_ids = set(fill["order"])
    new = np.array([name in new_ids for name in ids])
    validation = []

    def test(split, train, hold, values):
        hull = Delaunay(xy[train])
        for model, predict in [
            ("plane", fit_model(xy[train], values[train])[1]),
            ("quadratic", fit_model(xy[train], values[train], True)[1]),
            ("triangles", LinearNDInterpolator(hull, values[train])),
        ]:
            for i, pred in zip(np.flatnonzero(hold), predict(xy[hold]), strict=True):
                validation.append({
                    "split": split, "model": model, "site": ids[i], "x_mm": xy[i, 0],
                    "y_mm": xy[i, 1], "observed_um": values[i], "predicted_um": pred,
                    "observed_minus_predicted_um": values[i] - pred,
                    "inside_training_hull": bool(hull.find_simplex(xy[i]) >= 0),
                })

    test("21 earlier -> 12 gap sites, aligned", ~new, new, z)
    test("21 earlier -> 12 gap sites, raw", ~new, new, zraw)
    # Contiguous third-holds ask about gaps and extrapolation in each stage axis.
    for axis, label in enumerate(("X", "Y")):
        for i, indices in enumerate(np.array_split(np.argsort(xy[:, axis]), 3), start=1):
            hold = np.isin(np.arange(len(xy)), indices)
            test(f"{label} band {i}", ~hold, hold, z)
    write_csv(out / "surface_validation.csv", validation)
    summaries = {}
    for split in dict.fromkeys(r["split"] for r in validation):
        group = [r for r in validation if r["split"] == split]
        summaries[split] = {
            model: stats([r["observed_minus_predicted_um"] for r in group
                          if r["model"] == model and np.isfinite(r["predicted_um"])])
            for model in ("plane", "quadratic", "triangles")
            if any(r["model"] == model and np.isfinite(r["predicted_um"]) for r in group)
        }
    band_rows = [r for r in validation if "band" in r["split"]]
    summaries["same in-hull band targets"] = {
        model: stats([r["observed_minus_predicted_um"] for r in band_rows
                      if r["model"] == model and r["inside_training_hull"]])
        for model in ("plane", "quadratic", "triangles")
    }
    summaries["all band targets"] = {
        model: stats([r["observed_minus_predicted_um"] for r in band_rows
                      if r["model"] == model])
        for model in ("plane", "quadratic")
    }

    coef, plane = fit_model(xy, z)
    _, curve = fit_model(xy, z, True)
    _, plane_raw = fit_model(xy, zraw)
    fill_refs, repeat_refs = ref_series(fill), ref_series(repeat)
    repeat_lookup = {v["id"]: v for v in repeat["sites"]}
    repeat_rows = []
    for row in read_csv(root / "cross-map-repeat/repeat_comparison.csv"):
        i = np.flatnonzero(ids == row["site"]).item()
        measured = repeat_lookup[row["site"]]
        time = seconds(measured["utc"])
        repeat_ref = np.interp(time, repeat_refs[:, 0], repeat_refs[:, 1])
        expected = plane(np.array([measured["measured_xy_mm"]]))[0]
        new_z = measured["focus_z_um"]
        raw_delta = new_z - zraw[i]
        repeat_rows.append({
            "site": row["site"], "minutes_after_start_ref": (time-repeat_refs[0, 0])/60,
            "xy_shift_um": 1000*np.linalg.norm(np.array(measured["measured_xy_mm"])-xy[i]),
            "raw_change_um": raw_delta,
            "map_residual_um": z[i]-plane(xy[[i]])[0],
            "raw_repeat_residual_at_actual_xy_um": new_z-expected,
            "constant_reference_repeat_residual_um": new_z-expected
                + fill_refs[:, 1].mean()-repeat_refs[:, 1].mean(),
            "linear_reference_repeat_residual_um": new_z-expected
                + fill_refs[:, 1].mean()-repeat_ref,
            "up_minus_down_um": row["new_up_minus_down_um"],
        })
    write_csv(out / "repeat_sensitivity.csv", repeat_rows)

    edge = read_json(root / "chip-edge-focus/manual-outline-and-plane.json")
    edge_fit = read_json(root / "chip-edge-focus/edge_plane.json")
    groups = {f"snapshot_{number:04d}": side
              for side, numbers in edge["groups"].items() for number in numbers}
    edge_xy = np.array([site["pose_xyz"][:2] for site in edge["edge_sites"]])
    edge_z = np.array([site["pose_xyz"][2] for site in edge["edge_sites"]])
    side = np.array([groups[Path(site["file"]).stem] for site in edge["edge_sites"]])
    edge_sensitivity = {}
    for omitted in ("none", *sorted(set(side))):
        keep = side != omitted
        edge_coef, edge_plane = fit_model(edge_xy[keep], edge_z[keep])
        edge_sensitivity[omitted] = {
            "slope": edge_coef[1:], "manual_fit": stats(edge_z[keep]-edge_plane(edge_xy[keep])),
            "outer": stats((zraw-edge_plane(xy))[~new & (source != rows[0]["source"])]),
            "interior": stats((zraw-edge_plane(xy))[source == rows[0]["source"]]),
            "gap_fill": stats((zraw-edge_plane(xy))[new]),
        }

    footprint = ConvexHull(xy)
    figure, axes = plt.subplots(1, 3, figsize=(14, 4.4), layout="constrained")
    for name in np.unique(source):
        mask = source == name
        axes[0].scatter(*xy[mask].T, label=name, s=28)
    axes[0].plot(*xy[np.r_[footprint.vertices, footprint.vertices[0]]].T, color=".65")
    axes[0].legend(fontsize=8)
    axes[0].set_title("Where focus was measured")
    p = axes[1].scatter(*xy.T, c=z-plane(xy), cmap="RdBu_r", vmin=-.42, vmax=.42, s=55)
    figure.colorbar(p, ax=axes[1], label="Measured − fitted Z (µm)", shrink=.75)
    axes[1].set_title("Residuals of the 33-point plane")
    for ax in axes[:2]:
        ax.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", aspect="equal")
    ix = np.arange(len(repeat_rows))
    for field, label, marker in [
        ("map_residual_um", "Original map", "o"),
        ("constant_reference_repeat_residual_um", "Repeat, mean reference", "s"),
        ("linear_reference_repeat_residual_um", "Repeat, interpolated reference", "^"),
    ]:
        axes[2].plot(ix, [r[field] for r in repeat_rows], marker, label=label)
    axes[2].axhline(0, color=".7", lw=1)
    axes[2].axhline(.4, color=".7", lw=1, ls="--")
    axes[2].set_xticks(ix, [r["site"].replace("_", " ") for r in repeat_rows],
                      rotation=35, ha="right")
    axes[2].set(ylabel="Measured − original plane (µm)", title="Corner repeat and reference sensitivity")
    axes[2].legend(fontsize=8)
    figure.savefig(out / "focus_surface.png", dpi=180)
    plt.close(figure)
    first_ratios = {
        name: [v["first_to_focused_ratio"] for v in run["sites"] if v["id"] in run["order"]]
        for name, run in zip(run_names, (outer, fill, repeat), strict=True)
    }
    centers = source == "Earlier interior"
    corners = np.char.startswith(ids, "corner_")
    midpoints = np.char.startswith(ids, "row_edge_")
    nearest_center = np.flatnonzero(centers)[np.argmin(
        np.linalg.norm(xy[centers]-xy[corners].mean(axis=0), axis=1))]
    center_anchor = np.arange(len(xy)) == nearest_center
    anchor_comparison = {}
    for label, mask in [
        ("13 local crosses", centers), ("four corners", corners),
        ("four midpoints", midpoints), ("eight perimeter crosses", corners | midpoints),
        ("four corners plus one interior", corners | center_anchor),
        ("all 21 earlier crosses", ~new),
    ]:
        c, evaluate = fit_model(xy[mask], z[mask])
        in_hull = Delaunay(xy[mask]).find_simplex(xy[new]) >= 0
        anchor_comparison[label] = {
            "anchor_sites": ids[mask], "slope_um_per_mm": c[1:],
            "gap_sites_in_hull": sum(in_hull), "all_gap_sites": stats(z[new]-evaluate(xy[new])),
        }
    return {
        "source_counts": dict(Counter(source)), "xy_span_mm": np.ptp(xy, axis=0),
        "footprint_mm2": footprint.volume, "z_span_um": np.ptp(z), "slope_um_per_mm": coef[1:],
        "tilt_degrees": np.degrees(np.arctan(np.linalg.norm(coef[1:])/1000)),
        "plane_in_sample": stats(z-plane(xy)), "quadratic_in_sample": stats(z-curve(xy)),
        "plane_raw_in_sample": stats(zraw-plane_raw(xy)), "validation": summaries,
        "edge_sensitivity": edge_sensitivity, "edge_stack_coverage": edge_fit["coverage"],
        "alternative_anchor_sets": anchor_comparison,
        "first_pair_ratios": {name: {"minimum": min(v), "median": np.median(v), "n": len(v)}
                              for name, v in first_ratios.items()},
        "repeat": repeat_rows,
    }


def load_rgb(path):
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None or img.dtype != np.uint8 or img.ndim != 3 or img.shape[2] != 3:
        raise ValueError(f"Expected original RGB24 image at {path}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def metrics(img, channels):
    gray = cv2.cvtColor(img.astype(np.float32), cv2.COLOR_RGB2GRAY)
    planes = {"gray": gray}
    if channels:
        planes.update(R=img[:, :, 0], G=img[:, :, 1], B=img[:, :, 2])
    values = {
        f"{band} LoG {sigma}": log_energy(plane.astype(np.float32), sigma)
        for band, plane in planes.items() for sigma in (1, 2)
    }
    values["gray Tenengrad"] = tenengrad(img)
    values["gray LoG 2 / mean²"] = values["gray LoG 2"]/float(np.mean(gray))**2
    return values, planes


def replay_curve(rows, folder, channels, details):
    z, groups, values = [], [], defaultdict(list)
    max_score_diff = []
    for row in rows:
        images = [load_rgb(folder / PureWindowsPath(p).name) for p in row["images"]]
        if len(images) != 2:
            raise ValueError(f"Expected two originals at {folder}")
        img = cv2.addWeighted(images[0], .5, images[1], .5, 0)
        scores, planes = metrics(img, channels)
        z.append(row["z_um"])
        groups.append(row["target_um"])
        for metric, value in scores.items():
            values[metric].append(value)
        if "log" in row:
            max_score_diff.append(abs(scores["gray LoG 2"] - row["log"]) / row["log"])
        details.append({
            "folder": folder.name, "direction": row.get("direction", ""),
            "target_um": row["target_um"], "z_um": row["z_um"],
            "gray_mean_dn": float(np.mean(planes["gray"])),
            "pair_gray_mean_diff_dn": abs(float(np.mean(images[0])) - float(np.mean(images[1]))),
            "clip_red_pct": 100*np.mean(img[:, :, 0] == 255),
            "clip_green_pct": 100*np.mean(img[:, :, 1] == 255),
            "clip_blue_pct": 100*np.mean(img[:, :, 2] == 255), **scores,
        })
    fits = {}
    for key, scores in values.items():
        fit = estimate_focus(z, scores, sample_groups=groups)
        peak = max(scores)
        fits[key] = {
            "accepted": fit["accepted"], "flags": "|".join(fit["flags"]),
            "peak_um": fit["z_um"], "sample_um": fit["sampled_z_um"],
            "low_endpoint_fraction": fit["scores"][0]/peak,
            "high_endpoint_fraction": fit["scores"][-1]/peak,
        }
    return fits, max(max_score_diff, default=None)


def objective_pixels(root, out):
    paths = sorted(root.glob("objective-points/*/A*_stack/stack.json"))
    paths += sorted(root.glob("objective-recovery/*/A*_stack/stack.json"))
    rows, details = [], []
    for path in paths:
        data = read_json(path)
        name = str(path.parent.relative_to(root))
        group = defaultdict(list)
        for frame in data["frames"]:
            group[(frame["direction"], frame["target_um"])].append(frame)
        for direction in ("forward", "reverse"):
            pairs = [{
                "direction": direction, "target_um": target,
                "z_um": np.median([f["z_um"] for f in frames]),
                "images": [f["path"] for f in frames],
            } for (d, target), frames in group.items() if d == direction]
            group_details = []
            fits, _ = replay_curve(pairs, path.parent, True, group_details)
            details.extend({"stack": name, "objective": data["objective"], **v} for v in group_details)
            rows.extend({"stack": name, "objective": data["objective"], "direction": direction,
                         "metric": key, **fit} for key, fit in fits.items())
    write_csv(out / "objective_pixel_fits.csv", rows)
    write_csv(out / "objective_pixel_scores.csv", details)
    fig, axes = plt.subplots(1, 3, figsize=(12, 4), layout="constrained")
    trace = [r for r in details if "objective-recovery" in r["stack"]
             and "A0_stack" in r["stack"] and r["direction"] == "forward"]
    for ax, keys, title, colors in [
        (axes[0], ["gray LoG 1", "gray LoG 2", "gray Tenengrad"],
         "5× metric dependence", ["#267c80", "#b75031", "#464682"]),
        (axes[1], ["R LoG 2", "G LoG 2", "B LoG 2", "gray LoG 2"],
         "5× channel dependence at σ = 2 px", ["#bb3e41", "#258347", "#3b64ba", ".25"]),
        (axes[2], ["gray LoG 2", "gray LoG 2 / mean²"],
         "5× global brightness normalization", ["#b75031", "#267c80"]),
    ]:
        for key, color in zip(keys, colors, strict=True):
            y = np.array([r[key] for r in trace])
            ax.plot([r["z_um"] for r in trace], y/max(y), "o-", ms=3, label=key, color=color)
        ax.axhline(.9, color=".7", ls="--", lw=1)
        ax.set(xlabel="Z readback (µm)", ylabel="Fraction of own sampled maximum", title=title)
        ax.legend(fontsize=8)
    fig.savefig(out / "objective_5x.png", dpi=180)
    plt.close(fig)
    summary = {}
    for mag in sorted({r["objective"] for r in rows}):
        group = [r for r in rows if r["objective"] == mag]
        summary[str(mag)] = {
            k: {
                "accepted": sum(r["accepted"] for r in group if r["metric"] == k),
                "total": sum(r["metric"] == k for r in group),
                "accepted_peaks_um": [r["peak_um"] for r in group if r["metric"] == k and r["accepted"]],
                "sampled_peaks_um": [r["sample_um"] for r in group if r["metric"] == k],
            }
            for k in dict.fromkeys(r["metric"] for r in group)
        }
    return summary


def sparse_pixels(root, out):
    visits_csv, fits_csv, contrasts = [], [], []
    for idx, path in enumerate(sorted(root.glob("sample_surface_*/run.json")), start=1):
        label = "first" if idx == 1 else "recovery"
        run = read_json(path)
        frames = read_json(path.with_name("cross_crops.json"))
        grouped = defaultdict(list)
        for frame in frames:
            grouped[(frame["site"], frame["phase"], frame["group"])].append(frame)
        sweeps = defaultdict(list)
        for (site, phase, _), pair in grouped.items():
            if len(pair) != 2:
                raise ValueError(f"{path.parent.name} {site}/{phase}: incomplete pair")
            sweeps[(site, phase)].append({
                "images": [f["path"] for f in pair],
                "target_um": pair[0]["target_um"], "z_um": np.median([f["z_um"] for f in pair]),
                "pair_log": pair[0]["pair_log_energy"],
            })
        for (site, phase), pairs in sweeps.items():
            fits, _ = replay_curve(pairs, path.parent / "cross_crops", False, [])
            recorded = estimate_focus([p["z_um"] for p in pairs], [p["pair_log"] for p in pairs],
                                      sample_groups=[p["target_um"] for p in pairs])
            scores = recorded["scores"]
            fits["recorded tracked LoG 2"] = {
                "accepted": recorded["accepted"], "flags": "|".join(recorded["flags"]),
                "peak_um": recorded["z_um"], "sample_um": recorded["sampled_z_um"],
                "low_endpoint_fraction": scores[0]/max(scores),
                "high_endpoint_fraction": scores[-1]/max(scores),
            }
            fits_csv.extend({"run": label, "site": site, "phase": phase,
                             "metric": key, **fit} for key, fit in fits.items())
        contrasts.append({"run": label, "original_images": len(frames),
                          "paired_heights": len(grouped)})
        for key, row in run["visits"].items():
            visits_csv.append({
                "site": key, "run": label, "status": row["status"], "reason": row.get("reason"),
                "seed_um": row["seed_z_um"], "height_um": row.get("height_um"),
                "direction_gap_um": row.get("direction_gap_um"),
                "elapsed_s": row.get("elapsed_s"),
                "total_run_elapsed_s": seconds(run["ended_utc"])-seconds(run["started_utc"]),
            })
    write_csv(out / "sparse_pixel_fits.csv", fits_csv)
    write_csv(out / "sparse_visits.csv", visits_csv)
    rejected = {r["site"]: r["reason"].split("_", 1)[0] for r in visits_csv
                if r["run"] == "first" and r["status"] != "accepted"}
    recover = [{k: r[k] for k in ("site", "phase", "metric", "accepted", "flags", "peak_um")}
               for r in fits_csv if r["run"] == "first" and rejected.get(r["site"]) == r["phase"]]
    source_groups = defaultdict(dict)
    for row in visits_csv:
        source_groups[row["site"]][row["run"]] = row
    paired_delta = [v["recovery"]["height_um"]-v["first"]["height_um"]
                    for v in source_groups.values() if v["first"]["height_um"] is not None]
    offline = read_json(next(root.glob("sample_surface_*160825*/sparse_review*/comparison.json")))
    return {
        "replay_provenance": contrasts, "failure_phase_sensitivity": recover,
        "both_runs_accepted_difference": stats(paired_delta),
        "recorded_models": offline["models"], "references": offline["references"],
        "causal_rows": offline["rows"],
    }


def later_pixels(root, out):
    rows = []
    for run in ("cross-footprint-check", "cross-surface-fill", "cross-map-repeat"):
        for path in sorted((root / run).glob("*/*/stack.json")):
            data = read_json(path)
            fits, rel = replay_curve(data["rows"], path.parent, True, [])
            rows.extend({"run": run, "site": path.parents[1].name, "stack": path.parent.name,
                         "recorded_accepted": data["fit"]["accepted"],
                         "original_relative_score_error": rel,
                         "metric": key, **fit} for key, fit in fits.items())
    write_csv(out / "later_pixel_fits.csv", rows)
    summary = {}
    for run in sorted({r["run"] for r in rows}):
        group = [r for r in rows if r["run"] == run and r["stack"].startswith("up_")]
        baselines = {(r["site"], r["stack"]): r["peak_um"] for r in group
                     if r["metric"] == "gray LoG 2" and r["accepted"]}
        summary[run] = {
            key: {
                "accepted": sum(r["accepted"] for r in group if r["metric"] == key),
                "n": len(baselines),
                "difference_to_gray_log2": stats([
                    r["peak_um"]-baselines[(r["site"], r["stack"])] for r in group
                    if r["metric"] == key and r["accepted"] and (r["site"], r["stack"]) in baselines]),
            }
            for key in dict.fromkeys(r["metric"] for r in group)
            if any(r["metric"] == key and r["accepted"] and (r["site"], r["stack"]) in baselines for r in group)
        }
    return {"summary": summary, "sweeps": len(rows)//10,
            "max_original_relative_score_error": max(r["original_relative_score_error"] for r in rows)}


def registration(root, out):
    survey_root = root / "chip-edge-focus/survey-5x"
    reg = read_json(survey_root / "registered/registration.json")
    run = read_json(survey_root / "run.json")
    outline = read_json(survey_root / "outline.json")
    matches = reg["matches"]
    xy = np.array([t["actual"]["stage_mm"] for t in run["tiles"]])
    n = len(xy)
    i, j = np.array([(r["i"], r["j"]) for r in matches]).T
    shift = np.array([r["correction"] for r in matches])
    stage_delta = xy[j]-xy[i]
    node_delta = np.eye(n)[j]-np.eye(n)[i]
    full_correction = np.array(reg["per_tile_correction_sensor_px"])
    # The saved match deltas and correction vector are at the half-size
    # registration scale. The report quotes original sensor pixels.
    sensor_per_match_px = 2
    reported_hold = np.array([r["part"] == 1 for r in matches])
    stored_resid = np.linalg.norm(shift-full_correction[j]+full_correction[i], axis=1)
    stored_before = np.linalg.norm(shift, axis=1)
    pairs = list(dict.fromkeys(tuple(sorted(k)) for k in zip(i, j, strict=True)))
    rng = np.random.default_rng(27)
    order = rng.permutation(len(pairs))
    pair_fold = {pairs[p]: k % 4 for k, p in enumerate(order)}
    folds = np.array([pair_fold[tuple(sorted(k))] for k in zip(i, j, strict=True)])
    prediction = {model: np.zeros_like(shift) for model in ("affine", "affine + tiles")}
    for fold in range(4):
        held = folds == fold
        coef = np.linalg.lstsq(stage_delta[~held], shift[~held], rcond=None)[0]
        affine = stage_delta @ coef
        # The weak zero correction prior keeps all nodes anchored if a fold disconnects the graph.
        a = np.vstack([node_delta[~held], .5*np.eye(n)])
        b = np.vstack([(shift-affine)[~held], np.zeros((n, 2))])
        node_coef = np.linalg.lstsq(a, b, rcond=None)[0]
        prediction["affine"][held] = affine[held]
        prediction["affine + tiles"][held] = (affine + node_delta @ node_coef)[held]
    seam_rows = []
    for k, m in enumerate(matches):
        seam_rows.append({
            "tile_i": run["tiles"][m["i"]]["id"], "tile_j": run["tiles"][m["j"]]["id"],
            "axis": m["axis"], "part": m["part"], "fold": folds[k],
            "score": m["score"], "uniqueness": m["uniqueness"],
            "stage_only_px": sensor_per_match_px*stored_before[k],
            "stored_registration_px": sensor_per_match_px*stored_resid[k],
            "pair_held_out_affine_px": sensor_per_match_px*np.linalg.norm(shift[k]-prediction["affine"][k]),
            "pair_held_out_affine_tiles_px": sensor_per_match_px*np.linalg.norm(shift[k]-prediction["affine + tiles"][k]),
        })
    write_csv(out / "mosaic_seams.csv", seam_rows)
    pair_results = {}
    for key in ("stage_only_px", "pair_held_out_affine_px", "pair_held_out_affine_tiles_px"):
        by_pair = defaultdict(list)
        for row in seam_rows:
            by_pair[tuple(sorted((row["tile_i"], row["tile_j"])))].append(row[key])
        z = [np.mean(v) for v in by_pair.values()]
        pair_results[key] = {"median": np.median(z), "p90": np.percentile(z, 90), "worst": max(z)}
    edge_rows = []
    for side, fit in outline["fits"].items():
        for point in fit["measurements"]:
            x, y = point["xy_mm"]
            edge_rows.append({
                "side": side, "tile": point["tile"], "x_mm": x, "y_mm": y,
                "residual_um": 1000*(np.dot(fit["normal"], [x, y])-fit["d"]),
                "strength_dn": point["strength_dn"], "inlier": point["inlier"],
            })
    write_csv(out / "outline_picks.csv", edge_rows)
    by_side = {}
    for side in outline["fits"]:
        group = [p for p in edge_rows if p["side"] == side and p["inlier"]]
        vals = np.array([p["residual_um"] for p in group])
        tiles = sorted({p["tile"] for p in group})
        total_ss = sum(vals**2)
        by_tile = {
            tile: {"n": len(v), "median_um": np.median(v), "rms_um": np.sqrt(np.mean(np.square(v))),
                   "fraction_of_side_squared_error": sum(np.square(v))/total_ss}
            for tile in tiles for v in ([p["residual_um"] for p in group if p["tile"] == tile],)
        }
        by_side[side] = {"inlier_n": len(group), "rms_um": np.sqrt(np.mean(vals**2)),
                         "p90_abs_um": np.percentile(abs(vals), 90), "tiles": by_tile}
    return {
        "tiles": n, "overlap_regions": len(matches), "unique_seams": len(pairs),
        "stored_holdout_reproduced_median_px": sensor_per_match_px*np.median(stored_resid[reported_hold]),
        "stored_holdout_reproduced_p90_px": sensor_per_match_px*np.percentile(stored_resid[reported_hold], 90),
        "stored_raw_holdout_median_px": sensor_per_match_px*np.median(stored_before[reported_hold]),
        "both_parts_seams": sum(
            len({r["part"] for r in matches if tuple(sorted((r["i"], r["j"]))) == pair}) == 2
            for pair in pairs),
        "seam_group_holdout": pair_results,
        "stored_affine_correction": reg["affine_correction"],
        "corners_xy_mm": outline["corners_xy_mm"],
        "within_outline_area_mm2": ConvexHull(np.array(outline["corners_xy_mm"])).volume,
        "outline_edges": by_side,
    }


def camera(root, out):
    stability = read_json(next(root.glob("stability_*/results.json")))
    stability_stats, stream_data = [], []
    for stream in stability["settings"]:
        rows = stream["frames"]
        light = np.array([v["roi_mean_rgb"] for v in rows])
        t = np.array([v["elapsed_s"] for v in rows])
        camera_time = np.array([v["metadata"]["sdk_end_time64"] for v in rows])
        stream_data.append((t, light))
        stability_stats.append({
            "count": len(rows), "duration_s": np.ptp(t), "mean_dn": light.mean(axis=0),
            "range_pct": np.ptp(light, axis=0)/light.mean(axis=0)*100,
            "slope_dn_per_min": np.polyfit(t/60, light, 1)[0],
            "adjacent_difference_sd_dn_over_sqrt2": np.diff(light, axis=0).std(axis=0, ddof=1)/np.sqrt(2),
            "median_sdk_tick_interval": np.median(np.diff(camera_time)),
            "rgb_ratio_range_pct": [100*np.ptp(q)/q.mean()
                                    for q in (light[:, 0]/light[:, 1], light[:, 2]/light[:, 1])],
        })
    exp = {}
    exposure_fit = read_json(root / "exposure-match/analysis.json")
    curves = {}
    for summary in exposure_fit:
        mag = summary["objective"]
        data = read_json(root / "exposure-match" / str(mag) / "measurements.json")
        grouped = defaultdict(list)
        for row in data["rows"]:
            grouped[row["measured_us"]/1000].append(row)
        x = np.array(sorted(grouped))
        y = np.array([np.mean([r["background_y"] for r in grouped[t]]) for t in x])
        curves[mag] = (x, y)
        use = np.isin(x, summary["included_exposures_ms"])
        loo = defaultdict(list)
        for t in x[use]:
            training = use & (x != t)
            xx, yy = x[training], y[training]
            a, b = np.polyfit(xx, yy, 1)
            loo["linear"].append(a*t+b-y[x == t][0])
            init = [0., 3., .9]
            model = least_squares(lambda p: p[0]+p[1]*xx**p[2]-yy, init,
                                  bounds=([-100, 0, .2], [100, 100, 2])).x
            loo["power_with_offset"].append(model[0]+model[1]*t**model[2]-y[x == t][0])
        bg = np.array([v["background_rgb"] for v in data["target_pairs"]])
        core = np.array([v["cross_rgb"] for v in data["target_pairs"]])
        high = [v["measured_us"]/1000 for v in data["rows"] if v["cross_clip"] >= .001]
        exp[str(mag)] = {
            "target_ms": summary["matched_ms"], "verified_mean_gray_dn": summary["background_y"],
            "verified_pair_background_gray_delta_dn": abs(np.diff([v["background_y"] for v in data["target_pairs"]])[0]),
            "verified_cross_to_background_rgb": (core/bg).mean(axis=0),
            "verified_cross_clip_fraction": [v["cross_clip"] for v in data["target_pairs"]],
            "first_measured_at_0_1pct_cross_clip_ms": min(high, default=None),
            "recomputed_loo_rmse_dn": {k: np.sqrt(np.mean(np.square(v))) for k, v in loo.items()},
            "largest_measured_pair_background_gray_gap_dn": max(
                np.ptp([v["background_y"] for v in rows]) for rows in grouped.values()),
        }
    path = root / "sio2-blank-move"
    blank = read_json(path / "run.json")
    x0, y0, w, h = blank["roi"]
    field = load_rgb(path / "observation.png")
    crop = field[y0:y0+h, x0:x0+w, :]
    saved_crop = load_rgb(path / "central_roi.png")
    # One field and one time: spatial variability mixes camera, illumination and sample.
    tiles = [np.median(tile, axis=(0, 1)) for band in np.array_split(crop, 4)
             for tile in np.array_split(band, 4, axis=1)]
    blank_check = {
        "crop_matches_full_pixels": np.array_equal(saved_crop, crop),
        "crop_rgb_median_dn": np.median(crop, axis=(0, 1)),
        "crop_tile_median_range_dn": np.ptp(np.array(tiles), axis=0),
        "neighbor_distance_um": np.linalg.norm(blank["offset_from_reference_um"]),
    }
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), layout="constrained")
    for t, rgb in stream_data:
        for band, label, color in zip(rgb.T, ("R", "G", "B"), ("#bc3f45", "#258347", "#3b64ba"), strict=True):
            axes[0].plot(t, 100*(band/np.mean(band)-1), color=color, alpha=.8,
                         label=label if t is stream_data[0][0] else None)
    axes[0].set(xlabel="Elapsed time in each stream (s)", ylabel="Change from stream mean (%)",
                title="20× neutral ROI across reopen")
    axes[0].legend()
    for mag, (x, y) in sorted(curves.items()):
        axes[1].plot(x, y, "o-", ms=3, label=f"{mag}×")
    axes[1].axhline(120, color=".65", ls="--", lw=1)
    axes[1].set(xlabel="Measured exposure (ms)", ylabel="Background gray level (DN)",
                title="Exposure response on the same substrate area")
    axes[1].legend()
    fig.savefig(out / "camera_and_exposure.png", dpi=180)
    plt.close(fig)
    return {
        "stability": stability_stats, "reopened_profile_matches": stability["reopened_profile_matches"],
        "mean_step_across_reopen_dn": stability_stats[1]["mean_dn"]-stability_stats[0]["mean_dn"],
        "exposure": exp, "blank": blank_check,
    }


def instrument(root, out):
    provenance = read_json(root / "TRANSFER_VERIFICATION.json")
    files = [p for p in root.rglob("*") if p.is_file() and p.name != "TRANSFER_VERIFICATION.json"]
    hashes = [hashlib.sha256((root / PureWindowsPath(item["path"])).read_bytes()).hexdigest()
              == item["sha256"].lower() for item in provenance["sha256_samples"]]

    survey = read_json(root / "survey-7x7/run.json")
    revisit = read_json(root / "revisit-7x7/run.json")
    duplicate_displacements = [
        1000*np.linalg.norm(np.subtract(*(o["stage_center_mm"] for o in row["observations"])))
        for row in survey["candidates"] if len(row["observations"]) == 2
    ]
    candidate_distance = 1000*np.linalg.norm(np.subtract(*(site["xy_mm"] for site in revisit["sites"])))
    optical_records = []
    for site in revisit["sites"]:
        frames = [item["metadata"]["frame_number"] for item in site["pair"]]
        optical_records.append({
            "id": site["id"], "landing_error_um": site["landing_error_um"],
            "predicted_minus_measured_um": site["predicted_minus_measured_um"],
            "sharpness_ratio": site["sharpness_ratio"], "predicted_frame_numbers": frames,
            "direction_gap_um": site["direction_gap_um"],
        })
    # Recover target/source displacement without treating raw pixel shifts as a physical vector.
    optics = read_json(root / "optics-primary/objectives.json")["objectives"]
    five = read_json(root / "optics-primary/5x-repeat-review.json")["geometry"]
    matrix = {int(m): np.array(v["pixel_to_stage_um"]) for m, v in optics.items()}
    matrix[5] = np.array(five["pixel_to_stage_um"])
    offsets = {int(m): np.array(v["parcentric_vs_50_um"]) for m, v in optics.items()}
    offsets[5] = np.array(five["parcentric_vs_50_um"])
    fov = {m: np.linalg.norm(v, axis=0)*np.array([2880, 2048])/1000 for m, v in matrix.items()}
    switches = read_json(root / "optics-primary/fixed-xy-switches.json")
    switch_comparison = []
    for item in switches:
        a, b = item["source"], item["target"]
        center = np.array([1439.5, 1023.5])
        predicted = offsets[b]-offsets[a]
        observed = (matrix[b] @ (item["cross_after_px"]-center)
                    -matrix[a] @ (item["cross_before_px"]-center))
        switch_comparison.append({
            "switch": f"{a}x to {b}x", "calibrated_change_um": predicted, "fixed_xy_change_um": observed,
            "disagreement_um": np.linalg.norm(predicted-observed),
            "automatic_z_step_um": item["z_after_um"]-item["z_before_um"],
        })

    teaching = read_json(root / "surface-points-7x7-verified/teaching.json")
    b = np.array([teaching["columns_mm"], teaching["rows_mm"]]).T*1000
    step_px = np.linalg.solve(matrix[50], b)
    tile_budget = []
    for width, height in [(8., 8.), (12.2, 12.5)]:
        for overlap in (0., .1, .2, .25):
            count = np.ceil((np.array([width, height])-fov[50])/(fov[50]*(1-overlap))).astype(int)+1
            n = int(np.prod(count))
            tile_budget.append({
                "width_mm": width, "height_mm": height, "overlap_pct": overlap*100,
                "columns": count[0], "rows": count[1], "tiles": n,
                "at_1_70_s_min": n*1.70/60, "at_25_nov_full_route_rate_min": n*(329/81)/60,
                "paired_rgb24_gb": n*2*2880*2048*3/1e9,
            })
    # Two axis-aligned rectangular tile families. Row/column centre increments
    # have small cross-axis components, so these are axis components of overlap.
    projected_overlap = 1-abs(np.diag(step_px))/[2880, 2048]
    timing = read_json(root / "stack-timing-pipelined/timing-summary.json")
    paired = timing["pipelined pair"]
    single = timing["pipelined single"]
    stationary = timing["stationary pair"]
    return {
        "transfer": {"acquisition_files": len(files), "bytes": sum(p.stat().st_size for p in files),
                     "hash_matches": sum(hashes), "hash_samples": len(hashes),
                     "file_count_matches": len(files) == provenance["matching_file_count"]},
        "survey": {"detections_total": sum(len(x["observations"]) for x in survey["candidates"]),
                   "unique_crosses": len(survey["candidates"]),
                   "repeated_crosses": len(duplicate_displacements),
                   "repeat_detection_xy_median_um": np.median(duplicate_displacements),
                   "repeat_detection_xy_max_um": max(duplicate_displacements),
                   "survey_elapsed_s": seconds(survey["ended_utc"])-seconds(survey["started_utc"]),
                   "revisit_elapsed_s": seconds(revisit["ended_utc"])-seconds(revisit["started_utc"]),
                   "revisit": optical_records, "revisit_separation_um": candidate_distance},
        "turret_switch": switch_comparison,
        "field_sizes_mm": fov, "lattice_step_sensor_px": step_px,
        "lattice_axis_component_overlap": projected_overlap,
        "lattice_40x40_at_1_70_s_min": 1600*1.7/60,
        "lattice_40x40_paired_rgb24_gb": 1600*2*2880*2048*3/1e9,
        "tile_budget": tile_budget,
        "timing": {k: {n: v for n, v in row.items() if n != "path"} for k, row in timing.items()},
        "stack_wall_time_speedup": stationary["elapsed_s"]/paired["elapsed_s"],
        "paired_wall_cost_pct_vs_single": 100*(paired["elapsed_s"]/single["elapsed_s"]-1),
        "paired_wall_per_height_s": paired["elapsed_s"]/paired["heights"],
        "paired_minus_stationary_focus_um": {d: paired["focus_um"][d]-stationary["focus_um"][d]
                                              for d in ("forward", "reverse")},
    }


def direction(root, out):
    work = root / "z-direction-check"
    stored = read_json(work / "analysis-all.json")
    fit_rows, raw = [], []
    for path in (work, work / "long-wait"):
        run = read_json(path / "run.json")
        for v in run["sweeps"]:
            detail = []
            rows = [{"z_um": r["readback"], "target_um": r["target"],
                     "images": [im["path"] for im in r["images"]]} for r in v["entries"]]
            fits, _ = replay_curve(rows, path / v["id"], True, detail)
            raw.extend({"wait_ms": v["dwell_s"]*1000, "sweep": v["id"], "approach": v["direction"],
                        **d} for d in detail)
            fit_rows.extend({"wait_ms": v["dwell_s"]*1000, "sweep": v["id"], "approach": v["direction"],
                             "metric": key, **fit} for key, fit in fits.items())
    write_csv(out / "direction_pixel_fits.csv", fit_rows)
    write_csv(out / "direction_pixel_scores.csv", raw)
    bins = defaultdict(dict)
    for wait in sorted({r["wait_ms"] for r in fit_rows}):
        for metric in dict.fromkeys(r["metric"] for r in fit_rows):
            group = [r for r in fit_rows if r["wait_ms"] == wait and r["metric"] == metric]
            up = [r["peak_um"] for r in group if r["accepted"] and r["approach"] == 1]
            down = [r["peak_um"] for r in group if r["accepted"] and r["approach"] == -1]
            bins[wait][metric] = {
                "up_n": len(up), "down_n": len(down),
                "mean_up_minus_down_um": np.mean(up)-np.mean(down) if up and down else None,
                "max_same_direction_span_um": max(np.ptp(v) for v in (up, down) if v)
                if up or down else None,
            }
    return {
        "pixel_replay_by_wait_ms": bins, "stored": stored["groups"],
        "max_late_minus_initial_readback_um": stored["max_late_minus_initial_readback_um"],
        "burst_groups": stored["temporal_groups"],
    }


def earlier(root, out):
    base = root.parent
    checks = {}
    historical = base / "2026-11-25/FlakeFinder_2026-11-25_5x_followup"
    for path in sorted(historical.glob("focus_stack_*/measurements.csv")):
        data = read_csv(path)
        groups = defaultdict(list)
        for row in data:
            groups[(row["direction"], float(row["z_um"]))].append(row)
        results = {}
        for z in (675., 677.5, 680.):
            fwd = groups[("forward", z)]
            rev = groups[("reverse", z)]
            def means(rs, key):
                paths = [r[key] for r in rs if r.get(key)]
                if not paths:
                    return []
                img = np.mean([load_rgb(path.parent / p) for p in paths], axis=0)
                return np.array([q.mean(axis=(0, 1)) for band in np.array_split(img, 4)
                                 for q in np.array_split(band, 4, axis=1)])
            row_results = {}
            for key in ("path", "full_frame_path"):
                f, r = means(fwd, key), means(rev, key)
                if len(f) and len(r):
                    values = 100*(r/f-1)
                    row_results[key] = {
                        "reverse_minus_forward_rgb_pct": np.mean(values, axis=0),
                        "tile_range_pct": [values.min(axis=0), values.max(axis=0)],
                    }
            row_results["per_frame_crop_mean_dn"] = {k: [float(r["mean"]) for r in rs]
                                                     for k, rs in (("forward", fwd), ("reverse", rev))}
            results[str(z)] = row_results
        checks[path.parent.name] = results
    archive = next(base.glob("2026-11-25/*/lab_results/unattended*"))
    review = read_json(archive / "session_review.json")
    system_checks = {}
    plane = read_csv(archive / "plane_only_81/sites.csv")
    pairs = [float(r["score_ratio"]) for r in plane if r["score_ratio"]]
    z = [float(r["actual_minus_reference_um"]) for r in plane if r["actual_minus_reference_um"]]
    system_checks["local_archive_csv_all_with_values"] = {
        "n": len(pairs), "optically_passing": sum(v >= .9 for v in pairs),
        "median_ratio": np.median(pairs), "minimum_ratio": min(pairs), "z_stats": stats(z),
    }
    lookup = {}
    for name in ("wide_holdout_autofocus", "wide_holdout_stationary"):
        for row in read_json(archive / "wide_cross_validation" / name / "run.json")["sites"]:
            if row.get("height_um") is not None and row["status"] == "accepted":
                lookup[row["id"]] = row["height_um"]
    for name in ("plane_combined_pairs", "plane_outer_pairs"):
        rows = read_csv(archive / "wide_cross_validation" / name / "sites.csv")
        errors = [float(r["fixed_z_um"])-lookup[r["id"]]
                  for r in rows if r["id"] in lookup and r["fixed_z_um"]]
        comparison = review["wide_cross_validation"]["comparisons"][name]
        ratios = [r["score_ratio"] for r in comparison["sites"]]
        system_checks[name] = {"z": stats(errors), "median_ratio": np.median(ratios),
                               "optically_passing": sum(v >= .9 for v in ratios)}
    rechecks = [r for p in archive.glob("focused_recheck*/comparison.json")
                for r in read_json(p)["sites"]]
    errors = np.array([r["error_um"] for r in rechecks])
    system_checks["selected_wide_rechecks"] = {
        "numerical": stats(errors), "mean_removed": stats(errors-errors.mean()),
        "one_recheck_left_out_offset_diagnostic": stats([
            v - np.delete(errors, i).mean() for i, v in enumerate(errors)]),
    }
    earlier_corners = review["wide_cross_validation"]["corner_focus"]
    wide_xy = np.array([r["xy_mm"] for r in earlier_corners])
    wide_z = np.array([r["z_um"] for r in earlier_corners])
    wide_coef, _ = fit_model(wide_xy, wide_z)
    system_checks["slope_magnitudes_um_per_mm"] = {
        "25Nov_local_perimeter": np.linalg.norm(review["plane_coefficients"][:2]),
        "25Nov_wide_four_crosses": np.linalg.norm(wide_coef[1:]),
    }
    system_checks["25Nov_holdouts_excluding_training"] = review["holdouts"]
    system_checks["observed_full_route_s_per_pair"] = review["plane_elapsed_s"]/review["plane_measured"]
    return {"5x_brightness_on_25th": checks, "25Nov_planes": system_checks}


def edges(root, out):
    folder = root / "chip-edge-focus"
    strict = read_json(folder / "edge_plane.json")
    strict_sites = {p["site"]: PureWindowsPath(p["stack"]).parent.name for p in strict["edges"]}
    rows = []
    for name in ("stacks", "stacks-retry"):
        for path in sorted((folder / name).glob("*/stack.json")):
            d = read_json(path)
            grouped = defaultdict(list)
            for f in d["frames"]:
                grouped[(f["direction"], f["target_um"])].append(f)
            site = path.parent.name
            row = {
                "series": name, "site": site, "side": site.split("_")[0], "x_mm": d["stage_mm"][0],
                "y_mm": d["stage_mm"][1], "manual_z_um": d["initial_z_um"],
                "original_strict_selected": strict_sites.get(site) in (site, name),
            }
            for direction in ("forward", "reverse"):
                pairs = [{
                    "target_um": target, "z_um": np.median([f["z_um"] for f in frames]),
                    "images": [f["path"] for f in frames],
                } for (sweep, target), frames in grouped.items() if sweep == direction]
                fits, _ = replay_curve(pairs, path.parent, False, [])
                live = d["focus"]["log_energy"][direction]
                row[f"{direction}_live_z_um"] = live["z_um"] if live["accepted"] else None
                row[f"{direction}_live_flags"] = "|".join(live["flags"])
                row[f"{direction}_live_fitted"] = live["accepted"]
                for metric, fit in fits.items():
                    row[f"{direction}_{metric}_z_um"] = fit["peak_um"] if fit["accepted"] else None
                    row[f"{direction}_{metric}_flags"] = fit["flags"]
            fields = [row["forward_live_z_um"], row["reverse_live_z_um"]]
            row["live_up_minus_down_um"] = fields[0]-fields[1] if None not in fields else None
            rows.append(row)
    write_csv(out / "physical_edge_fits.csv", rows)
    outer = read_json(root / "cross-footprint-check/run.json")
    new = read_json(root / "cross-surface-fill/run.json")
    comparisons = {
        "earlier interior": [(p["xy_mm"], p["z_um"]) for p in strict["interior"]],
        "outer crosses": [(p["measured_xy_mm"], p["focus_z_um"]) for p in outer["sites"] if p["id"] in outer["order"]],
        "gap crosses": [(p["measured_xy_mm"], p["focus_z_um"]) for p in new["sites"] if p["id"] in new["order"]],
    }
    results = {}
    for label, metric, combination in [
        ("increasing gray LoG2", "gray LoG 2", "forward"),
        ("increasing gray LoG1", "gray LoG 1", "forward"),
        ("increasing Tenengrad", "gray Tenengrad", "forward"),
        ("mean of accepted LoG2 directions", "gray LoG 2", "mean"),
    ]:
        # Precedence is first recorded bracket, then the wider bracket if needed.
        picks = {}
        for row in rows:
            a, b = (row[f"{d}_{metric}_z_um"] for d in ("forward", "reverse"))
            if a is not None and (b is not None or combination == "forward"):
                picks.setdefault(row["site"], (row, a if combination == "forward" else (a+b)/2))
        x = np.array([[v["x_mm"], v["y_mm"]] for v, _ in picks.values()])
        y = np.array([z for _, z in picks.values()])
        c, model = fit_model(x, y)
        results[label] = {"n_sites": len(x), "sides": dict(Counter(v["side"] for v, _ in picks.values())),
                          "slope_um_per_mm": c[1:], "in_sample": stats(y-model(x))}
        for key, points in comparisons.items():
            p, z = zip(*points, strict=True)
            results[label][key] = stats(np.array(z)-model(np.array(p)))
    return {"candidate_models": results, "strict_site_names": sorted(strict_sites),
            "strict_coverage": strict["coverage"], "n_stacks": len(rows)}


def five_roi(root, out):
    rows = []
    widths = (64, 128, 192, 256, 384, 512)
    for path in sorted(root.glob("objective-*/5/A*_stack/stack.json")):
        data = read_json(path)
        grouped = defaultdict(list)
        for f in data["frames"]:
            grouped[(f["direction"], f["target_um"])].append(f)
        for direction in ("forward", "reverse"):
            z, g, values = [], [], defaultdict(list)
            for (sweep, target), pair in grouped.items():
                if sweep != direction:
                    continue
                # One original full frame was saved per pair. Keep that same
                # exposure for every ROI width so width is the only change.
                frame = next(f for f in pair if f.get("full_frame_path"))
                img = load_rgb(path.parent / frame["full_frame_path"])
                x0, y0, w, h = data["roi_xywh"]
                cx, cy = x0+w//2, y0+h//2
                z.append(np.median([f["z_um"] for f in pair]))
                g.append(target)
                for width in widths:
                    cut = img[cy-width//2:cy+width//2, cx-width//2:cx+width//2]
                    if cut.shape[:2] != (width, width):
                        raise ValueError(f"Requested ROI falls outside original field: {path}")
                    for sigma in (1, 2):
                        values[(width, f"LoG {sigma}")].append(log_energy(cut, sigma))
                    values[(width, "Tenengrad")].append(tenengrad(cut))
            for (width, key), v in values.items():
                fit = estimate_focus(z, v, sample_groups=g)
                scores = fit["scores"]
                rows.append({"stack": str(path.parent.relative_to(root)), "direction": direction,
                             "roi_px": width, "metric": key, "accepted": fit["accepted"],
                             "peak_um": fit["z_um"], "sample_um": fit["sampled_z_um"],
                             "low_score_fraction": scores[0]/max(v), "high_score_fraction": scores[-1]/max(v),
                             "flags": "|".join(fit["flags"])})
    write_csv(out / "5x_roi_sensitivity.csv", rows)
    return {
        str(w): {k: {
            "accepted_count": sum(v["accepted"] for v in g),
            "sampled_range_um": [min(v["sample_um"] for v in g), max(v["sample_um"] for v in g)],
            "lowest_high_endpoint_fraction": min(v["high_score_fraction"] for v in g),
        } for k in ("LoG 1", "LoG 2", "Tenengrad")
            for g in ([v for v in rows if v["roi_px"] == w and v["metric"] == k],)}
        for w in widths
    }


def tile_pixels(root, out):
    folder = root / "chip-edge-focus/survey-5x"
    survey = read_json(folder / "run.json")
    rows = []
    for tile in survey["tiles"]:
        paths = [folder / "tiles" / PureWindowsPath(p).name for p in tile["images"]]
        images = [load_rgb(p) for p in paths]
        if any(img.shape != (2048, 2880, 3) for img in images):
            raise ValueError(f"Unexpected image shape for {tile['id']}")
        # Use a uniform sampling grid for relative statistics and the actual
        # center 512² for frame-to-frame image motion.
        a, b = [img[::4, ::4].astype(np.float32) for img in images]
        delta = b-a
        roi1, roi2 = [cv2.cvtColor(im[768:1280, 1184:1696].astype(np.float32), cv2.COLOR_RGB2GRAY)
                      for im in images]
        window = cv2.createHanningWindow((512, 512), cv2.CV_32F)
        shift, corr = cv2.phaseCorrelate(roi1, roi2, window)
        means = (a.mean(axis=(0, 1))+b.mean(axis=(0, 1)))*.5
        mean_delta = delta.mean(axis=(0, 1))
        actual = tile["actual"]
        r = {
            "tile": tile["id"], "x_mm": actual["stage_mm"][0], "y_mm": actual["stage_mm"][1],
            "z_um": actual["z_um"], "expected_z_um": tile["z_um"],
            "file_pair_bytes": sum(p.stat().st_size for p in paths),
            "center_pair_shift_px": np.linalg.norm(shift), "center_pair_phase_response": corr,
            "pixel_sample_clip_any_pct": 50*(np.mean((a == 255).any(axis=2))+np.mean((b == 255).any(axis=2))),
        }
        for k, index in zip("RGB", range(3), strict=True):
            r[f"{k}_mean_dn"] = means[index]
            r[f"{k}_second_minus_first_pct"] = mean_delta[index]/means[index]*100
            r[f"{k}_pixel_difference_rms_dn"] = np.sqrt(np.mean(delta[:, :, index]**2))
        rows.append(r)
    write_csv(out / "whole_chip_tile_pairs.csv", rows)
    reliable = [r for r in rows if r["center_pair_phase_response"] >= .25]
    return {
        "tiles": len(rows), "rgb_images": 2*len(rows),
        "actual_z_span_um": np.ptp([r["z_um"] for r in rows]),
        "z_readback_minus_prediction_um": stats([r["z_um"]-r["expected_z_um"] for r in rows]),
        "median_abs_pair_mean_change_pct_by_channel": {
            k: np.median(np.abs([r[f"{k}_second_minus_first_pct"] for r in rows])) for k in "RGB"},
        "max_abs_pair_mean_change_pct_by_channel": {
            k: max(np.abs([r[f"{k}_second_minus_first_pct"] for r in rows])) for k in "RGB"},
        "tile_averaged_pixel_clip_max_pct": max(r["pixel_sample_clip_any_pct"] for r in rows),
        "reliable_center_pairs": len(reliable),
        "center_pair_shift_median_px": np.median([r["center_pair_shift_px"] for r in reliable]),
        "center_pair_shift_p90_px": np.percentile([r["center_pair_shift_px"] for r in reliable], 90),
    }


def revisit_pixels(root, out):
    replayed = {}
    results = []
    fig, axes = plt.subplots(2, 3, figsize=(9, 6.8), layout="constrained")
    for role in ("survey", "revisit"):
        folder = root / f"{role}-7x7"
        run = read_json(folder / "run.json")
        plan = run["plan"]
        cfg = plan["recipe"]
        recipe = dict(cfg, template=str(
            root.resolve() / "objective-points" / str(cfg["objective"]) / "A0/template.png"))
        objective = objective_for(recipe, root)
        matrix = np.array(objective.pixel_to_stage_um)
        frame_wh = cfg["frame_wh"]
        midpoint = (np.array(frame_wh)-1)/2
        radius = .35*min(1000*plan["pitch_mm"], min(frame_wh)*np.linalg.svd(matrix, compute_uv=False).min())
        rebuilt = {"plan": plan, "candidates": []}
        for i, site in enumerate(run["sites"]):
            pair = [load_rgb(folder / frame["image"]) for frame in site["pair"]]
            xy = np.array(site["pair"][0]["stage_mm"])
            hits = detect(pair[0], xy, objective, frame_wh)
            if role == "survey":
                survey_candidates(rebuilt, hits, site, plan["pitch_mm"])
                continue
            nominal = np.array(site["xy_mm"])
            nearby = [hit for hit in hits if 1000*np.linalg.norm(hit["stage_center_mm"]-nominal) < radius]
            hit, = nearby
            p = hit["pixel"]
            focused = load_rgb(folder / site["image"])
            focus_offset = np.subtract(site["cross_xy_um"], site["stage_xy_um"])
            q = np.linalg.solve(matrix, focus_offset)+midpoint
            ref = patch_energy(gray(focused), q, cfg["sigma_px"])
            a, b = [gray(v) for v in pair]
            pair_score = patch_energy((a+b)*.5, p, cfg["sigma_px"])
            results.append({
                "id": site["id"], "landing_error_um": 1000*np.linalg.norm(hit["stage_center_mm"]-nominal),
                "pair_over_focused": pair_score/ref,
                "first_exposure_over_focused": patch_energy(a, p, cfg["sigma_px"])/ref,
                "second_exposure_over_focused": patch_energy(b, p, cfg["sigma_px"])/ref,
                "pair_ratio_difference_from_archive": pair_score/ref-site["sharpness_ratio"],
            })
            def crop(img, pixel):
                x, y = map(round, pixel)
                return img[y-64:y+64, x-64:x+64]
            for ax, img, loc, title in zip(
                axes[i], [pair[0], pair[1], focused], [p, p, q],
                ["Predicted Z, frame 1", "Predicted Z, frame 2", "Locally refocused pair"], strict=True,
            ):
                ax.imshow(crop(img, loc), interpolation="nearest")
                ax.set_title(f"{site['id']} · {title}", fontsize=9)
                ax.axis("off")
        if role == "survey":
            replayed = rebuilt
    survey_original = read_json(root / "survey-7x7/run.json")["candidates"]
    xy_replay = {r["id"]: r["xy_at_50_mm"] for r in replayed["candidates"]}
    max_xy_diff = max(1000*np.linalg.norm(np.subtract(xy_replay[r["id"]], r["xy_at_50_mm"]))
                      for r in survey_original)
    fig.savefig(out / "revisit_pixel_comparison.png", dpi=190)
    plt.close(fig)
    return {"survey_replayed_candidates": len(xy_replay),
            "max_candidate_position_delta_um": max_xy_diff, "revisit": results}


def serialize(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("friday", type=Path, help="path to the original 2026-11-27 folder")
    parser.add_argument("--output", type=Path, required=True, help="analysis output folder")
    parser.add_argument("--section", action="append", choices=tuple(SECTIONS))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name in args.section or SECTIONS:
        print(f"Analyzing {name}", flush=True)
        result = SECTIONS[name](args.friday, args.output)
        (args.output / f"{name}.json").write_text(
            json.dumps(result, indent=2, default=serialize, allow_nan=False)+"\n",
            encoding="utf-8",
        )


SECTIONS = {"surface": surface, "objectives": objective_pixels,
            "sparse": sparse_pixels, "later_focus": later_pixels,
            "registration": registration, "camera": camera, "instrument": instrument,
            "direction": direction, "earlier": earlier, "edges": edges,
            "5x_roi": five_roi, "tile_pixels": tile_pixels, "revisit_pixels": revisit_pixels}

if __name__ == "__main__":
    main()

