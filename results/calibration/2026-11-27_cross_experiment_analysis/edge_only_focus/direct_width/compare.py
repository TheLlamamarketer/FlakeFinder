"""Compare direct width estimates with Friday's offline focus-plane references."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from measure import CHANNELS, ESTIMATORS, PRIMARY, measure_stack
from audit import MANUAL, REPLAY, cv2, fit_model, input_rows, read_csv, residual_stats, serialize, write_csv, xy_of


MODELS = ("Local quadratic", "Physical")
ROOT = Path(__file__).resolve().parent
RECIPE = ("Gray", PRIMARY, "Erf", "Physical", "forward")
BASELINES = (MANUAL, REPLAY, "Upward LoG σ=2 · 12 edges")


def physical(z, b0, k, z0):
    return np.sqrt(b0*b0 + k*(np.asarray(z)-z0)**2)


def width_focus(z, width, method):
    z, width = np.asarray(z, float), np.asarray(width, float)
    valid = np.isfinite(width)
    z, width = z[valid], width[valid]
    empty = {"accepted": False, "valid_z": len(z), "z0_um": None, "b0_px": None,
             "k_px2_per_um2": None, "quadratic_per_um2": None, "fit_rms_px": None,
             "fit_min_z_um": None, "fit_max_z_um": None}
    if len(z) < 5:
        return {**empty, "flags": "fewer than five widths"}
    k0 = int(np.argmin(width))
    if k0 in (0, len(z)-1):
        return {**empty, "flags": "smallest width at bracket end"}
    if np.ptp(width) < max(.10, .035*np.median(width)):
        return {**empty, "flags": "insufficient width change"}
    ref = z[k0]
    k = quad = None
    if method == "Local quadratic":
        if k0 < 2 or k0 > len(z)-3:
            return {**empty, "flags": "two local samples required per side"}
        x, y = z[k0-2:k0+3], width[k0-2:k0+3]
        quad, linear, constant = np.polyfit(x-ref, y, 2)
        if quad <= 0:
            return {**empty, "flags": "non-convex local quadratic"}
        z0 = ref-linear/(2*quad)
        b0 = constant-linear*linear/(4*quad)
        predicted = b0 + quad*(x-z0)**2
    else:
        x, y = z, width
        fit = least_squares(lambda p: physical(x, p[0], p[1], ref+p[2])-y,
                            [width[k0], 1., 0.],
                            bounds=([.1, .0001, x[0]-ref], [25., 500., x[-1]-ref]),
                            loss="soft_l1", f_scale=.14, max_nfev=85)
        b0, k, offset = fit.x
        z0 = ref + offset
        predicted = physical(x, b0, k, z0)
    rms = np.sqrt(np.mean((predicted-y)**2))
    scale = max(np.ptp(predicted), .10)
    flag = ""
    if not (z[k0-1] <= z0 <= z[k0+1]):
        flag = "fit minimum outside neighbors of sampled minimum"
    elif b0 < .36 or scale < .12 or rms > .38*scale:
        flag = "poorly resolved minimum or curve fit"
    return {"accepted": not flag, "valid_z": len(z), "z0_um": z0, "b0_px": b0,
            "k_px2_per_um2": k, "quadratic_per_um2": quad, "fit_rms_px": rms,
            "fit_min_z_um": x[0], "fit_max_z_um": x[-1], "flags": flag}


def width_curves(rows):
    groups = defaultdict(list)
    for row in rows:
        key = tuple(row[k] for k in ("series", "site", "channel", "window_half_px", "estimator", "direction"))
        groups[key].append(row)
    fits = []
    for group in groups.values():
        group.sort(key=lambda row: row["z_um"])
        z = np.array([r["z_um"] for r in group])
        widths = np.array([r["width_px"] for r in group])
        head = group[0]
        common = {k: head[k] for k in ("series", "site", "side", "x_mm", "y_mm", "manual_z_um", "channel",
                                       "window_half_px", "estimator", "direction")}
        for model in MODELS:
            fits.append({**common, "model": model, **width_focus(z, widths, model)})
    return fits, groups


def recipe(row):
    return tuple(row[k] for k in ("channel", "window_half_px", "estimator", "model", "direction"))


def chosen_fits(fits):
    candidates = defaultdict(dict)
    for row in fits:
        if row["accepted"]:
            candidates[recipe(row)].setdefault(row["site"], row)
    return candidates


def error_stats(values, names):
    result = residual_stats(values, names)
    return {**result, "residual_rms_after_mean_offset_um": np.std(values)}


def plane_results(fits, root):
    choices = chosen_fits(fits)
    baseline_rows = read_csv(ROOT.parent / "edge_fit_inputs.csv")
    baselines = {name: {r["site"]: {**r, "x_mm": float(r["x_mm"]), "y_mm": float(r["y_mm"]),
                                    "z0_um": float(r["z_um"])}
                        for r in baseline_rows if r["model"] == name} for name in BASELINES}
    targets, outline = input_rows(root)
    xy = xy_of(targets)
    z = np.array([r["raw_cross_z_um"] for r in targets])
    names = np.array([r["site"] for r in targets])
    masks = {"All 33": np.ones(len(names), bool)}
    labels = np.array([r["group"] for r in targets])
    masks.update({g: labels == g for g in dict.fromkeys(labels)})
    plane_rows, predictions = [], []

    def compare(points):
        coef, predict = fit_model(xy_of(points), [r["z0_um"] for r in points])
        predicted = predict(xy)
        errors = z - predicted
        stats = {g: error_stats(errors[mask], names[mask]) for g, mask in masks.items()}
        return {"slope_x_um_per_mm": coef[1], "slope_y_um_per_mm": coef[2],
                "z_at_outline_center_um": predict(outline.mean(axis=0)[None, :])[0],
                "metrics": stats}, predicted

    baseline_summary = {name: compare(list(points.values()))[0] for name, points in baselines.items()}
    for chan in CHANNELS:
        for window in (14, 22, 32):
            for estimator in ESTIMATORS:
                for model in MODELS:
                    for direction in ("forward", "reverse"):
                        picks = choices[chan, window, estimator, model, direction]
                        key = {"channel": chan, "window_half_px": window, "estimator": estimator,
                               "model": model, "direction": direction}
                        points = list(picks.values())
                        side_counts = dict(Counter(r["side"] for r in points))
                        row = {**key, "fit_sites": len(points), "fit_side_counts": side_counts,
                               "recheck_sites": [r["site"] for r in points if r["series"] == "stacks-retry"],
                               "omitted_sites": sorted(set(baselines[MANUAL])-set(picks))}
                        if len(points) >= 4 and len(side_counts) == 4:
                            outcome, predicted = compare(points)
                            row.update(outcome)
                            row["same_sites_baselines"] = {name: compare([b[site] for site in picks])[0]["metrics"]["All 33"]
                                                            for name, b in baselines.items()}
                            predictions.extend({**key, **r, "predicted_z_um": p,
                                                "measured_minus_predicted_um": r["raw_cross_z_um"] - p}
                                               for r, p in zip(targets, predicted, strict=True))
                        plane_rows.append(row)
    return plane_rows, predictions, baseline_summary


def matched_directions_and_rechecks(fits):
    accepted = {(*recipe(row), row["site"], row["series"]): row for row in fits if row["accepted"]}
    directions, wider = [], []
    for row in accepted.values():
        key = {k: row[k] for k in ("channel", "window_half_px", "estimator", "model", "site", "series")}
        prefix = recipe(row)[:4]
        if row["direction"] == "forward":
            rev = accepted.get((*prefix, "reverse", row["site"], row["series"]))
            if rev:
                directions.append({**key, "up_z_um": row["z0_um"], "down_z_um": rev["z0_um"],
                                   "up_minus_down_um": row["z0_um"]-rev["z0_um"]})
        if row["series"] == "stacks":
            retry = accepted.get((*recipe(row), row["site"], "stacks-retry"))
            if retry:
                wider.append({**key, "direction": row["direction"], "initial_z_um": row["z0_um"],
                              "wider_z_um": retry["z0_um"], "wider_minus_initial_um": retry["z0_um"]-row["z0_um"]})
    return directions, wider


def reduced_samples(fits, groups):
    """Use other sites' blur parameters and compare fits with omitted Z samples."""
    by_method = chosen_fits(fits)
    results = []
    for row in fits:
        if not (row["accepted"] and row["model"] == "Physical" and row["window_half_px"] == PRIMARY):
            continue
        calibration = [r for r in by_method[recipe(row)].values() if r["site"] != row["site"]]
        if len(calibration) < 5:
            continue
        calibrated_b0 = np.median([r["b0_px"] for r in calibration])
        calibrated_k = np.median([r["k_px2_per_um2"] for r in calibration])
        key = tuple(row[k] for k in ("series", "site", "channel", "window_half_px", "estimator", "direction"))
        group = groups[key]
        z = np.array([r["z_um"] for r in group])
        w = np.array([r["width_px"] for r in group])
        ref = row["manual_z_um"]
        for number in (3, 5):
            # Select evenly spaced recorded *positions* before looking at widths.
            indices = np.rint(np.linspace(0, len(z)-1, number)).astype(int)
            x, y = z[indices]-ref, w[indices]
            if not np.all(np.isfinite(y)):
                continue
            hold = np.isfinite(w)
            hold[indices] = False
            if hold.sum() < 3:
                continue
            for form in ("Free parameters", "Fixed k", "Fixed b0 and k"):
                if form == "Free parameters" and number < 5:
                    continue
                if form == "Free parameters":
                    fit = least_squares(lambda p: physical(x, p[0], p[1], p[2])-y, [y.min(), 1., 0.],
                                        bounds=([.1, .0001, x[0]], [25., 500., x[-1]]), max_nfev=60)
                    b0, k, z0 = fit.x
                elif form == "Fixed k":
                    fit = least_squares(lambda p: physical(x, p[0], calibrated_k, p[1])-y, [y.min(), 0.],
                                        bounds=([.1, x[0]], [25., x[-1]]), max_nfev=60)
                    b0, z0 = fit.x
                    k = calibrated_k
                else:
                    fit = least_squares(lambda p: physical(x, calibrated_b0, calibrated_k, p[0])-y, [0.],
                                        bounds=([x[0]], [x[-1]]), max_nfev=60)
                    z0 = fit.x[0]
                    b0, k = calibrated_b0, calibrated_k
                accepted = fit.success and x[0]+.05 < z0 < x[-1]-.05
                error = z0+ref - row["z0_um"]
                results.append({"series": row["series"], "site": row["site"], "channel": row["channel"],
                                "estimator": row["estimator"], "direction": row["direction"], "samples": number,
                                "parameters": form, "accepted": accepted,
                                "training_edge_sites": len(calibration), "used_z_um": z[indices].tolist(),
                                "sparse_z0_um": z0+ref, "full_z0_um": row["z0_um"], "sparse_minus_full_um": error,
                                "held_out_width_rms_px": np.sqrt(np.mean((physical(z[hold]-ref, b0, k, z0)-w[hold])**2))})
    return results


def run(root, reuse=False):
    if reuse:
        rows = read_csv(ROOT / "measured_widths.csv")
        for row in rows:
            for k in ("x_mm", "y_mm", "z_um", "manual_z_um", "target_um", "width_px", "fit_rms", "median_contrast_dn"):
                row[k] = float(row[k])
            for k in ("window_half_px", "accepted_blocks"):
                row[k] = int(row[k])
            numbers = row["parameters"].replace("np.float64(", "").replace(")", "")
            row["parameters"] = json.loads(numbers.replace("nan", "NaN"))
    else:
        rows, profiles, geom = [], {}, []
        cv2.setNumThreads(1)
        for series in ("stacks", "stacks-retry"):
            for path in sorted((root / "chip-edge-focus" / series).glob("*/stack.json")):
                new, saved, g = measure_stack(path)
                rows.extend(new)
                profiles.update(saved)
                geom.append(g)
                print(f"Measured {series}/{path.parent.name}", flush=True)
        write_csv(ROOT / "measured_widths.csv", rows)
        np.savez_compressed(ROOT / "aligned_edge_profiles.npz", **profiles)
        (ROOT / "geometry.json").write_text(json.dumps(geom, indent=2, default=serialize), encoding="utf-8")
    fits, groups = width_curves(rows)
    planes, predictions, baselines = plane_results(fits, root)
    directions, wider = matched_directions_and_rechecks(fits)
    reduced = reduced_samples(fits, groups)
    for file, data in (("blur_curve_fits.csv", fits), ("cross_predictions.csv", predictions),
                       ("directional_pairs.csv", directions), ("wider_recheck_pairs.csv", wider),
                       ("reduced_z_checks.csv", reduced)):
        if data:
            write_csv(ROOT / file, data)
    payload = {"plane_results": planes, "baselines": baselines,
               "primary_recipe": list(RECIPE), "stack_count": len({(r["series"], r["site"]) for r in rows})}
    (ROOT / "summary.json").write_text(json.dumps(payload, default=serialize, allow_nan=False,
                                                 ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    from width_figures import render
    render(rows, fits, groups, payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("friday", type=Path)
    parser.add_argument("--reuse-profiles", action="store_true")
    args = parser.parse_args()
    run(args.friday, args.reuse_profiles)
