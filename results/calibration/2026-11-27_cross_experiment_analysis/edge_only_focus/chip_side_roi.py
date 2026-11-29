"""Replay Friday's full edge frames with fixed ROIs on the chip surface."""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path, PureWindowsPath

import numpy as np
from matplotlib.colors import TwoSlopeNorm
from scipy.ndimage import gaussian_filter1d

from audit import (cv2, estimate_focus, fit_model, input_rows, load_rgb,
                   read_json, residual_stats, serialize, write_csv, xy_of)
from analyze import log_energy, plt
from map_view import cross_lattice

PRIMARY = "Chip 12–128 px"
CONTROL = "Original strip, one frame"
PAIRED_CONTROL = "Original strip, paired"
PAIRED_CHIP = "Chip side of saved strip, paired"
ROI_SPECS = {"Chip 12–64 px": (12, 64), PRIMARY: (12, 128), "Chip 12–256 px": (12, 256),
             "Chip 64–256 px": (64, 256)}
METRICS = (1, 2)


def indexed_strip(frame, roi, side):
    x, y, w, h = roi
    if side in ("left", "right"):
        bounds = (x-128, x+w+320) if side == "left" else (x-320, x+w+128)
        strip = frame[y:y+h, bounds[0]:bounds[1]]
        start = x - bounds[0]
        width = w
    else:
        bounds = (y - 128, y+h+320) if side == "top" else (y - 320, y+h+128)
        strip = frame[bounds[0]:bounds[1], x:x+w].transpose(1, 0, 2)
        start = y - bounds[0]
        width = h
    if side in ("bottom", "right"):
        strip = strip[:, ::-1]
        start = strip.shape[1] - start - width
    return strip, slice(start, start + width)


def detect_edge(strip, narrow):
    # Locate the transition separately along the edge, then use the full range
    # of observed positions to keep a rectangular crop entirely inside the chip.
    narrow_rgb = strip[:, narrow]
    profiles = [np.median(lines, axis=0) for lines in np.array_split(narrow_rgb, 12)]
    gradients = np.linalg.norm(gaussian_filter1d(np.array(profiles), 4, axis=1, order=1), axis=2)
    central = np.argmax(np.median(gradients, axis=0)[16:-16]) + 16
    a, b = max(16, central - 24), min(narrow_rgb.shape[1]-16, central + 25)
    return gradients[:, a:b].argmax(axis=1) + a + narrow.start


def pick_windows(seed_chip):
    tiles = []
    for row in range(0, seed_chip.shape[0]-127, 128):
        for col in range(0, seed_chip.shape[1]-63, 64):
            index = np.s_[row:row+128, col:col+64]
            pixels = seed_chip[index]
            tiles.append((log_energy(pixels, 2), index))
    return [index for _, index in sorted(tiles, key=lambda t: -t[0])[:3]]


def replay_stack(path):
    stack = read_json(path)
    site = path.parent.name
    side = site.split("_")[0]
    roi = stack["roi_xywh"]
    groups = defaultdict(list)
    for row in stack["frames"]:
        groups[row["direction"], row["target_um"]].append(row)
    seed_key = min((k for k in groups if k[0] == "forward"), key=lambda k: abs(k[1]-stack["initial_z_um"]))
    geometry = {}

    def pair(key):
        frames = groups[key]
        full_record, = [frame for frame in frames if frame["full_frame_path"]]
        first, second = [load_rgb(path.parent / PureWindowsPath(r["path"]).name) for r in frames]
        averaged = cv2.addWeighted(first, .5, second, .5, 0)
        rgb = load_rgb(path.parent / PureWindowsPath(full_record["full_frame_path"]).name)
        strip, narrow = indexed_strip(rgb, roi, side)
        if key == seed_key:
            x, y, w, h = roi
            saved = first if full_record is frames[0] else second
            np.testing.assert_array_equal(rgb[y:y+h, x:x+w], saved)
        if side in ("top", "bottom"):
            averaged = averaged.transpose(1, 0, 2)
        if side in ("right", "bottom"):
            averaged = averaged[:, ::-1]
        return strip, narrow, averaged, full_record["z_um"], np.median([r["z_um"] for r in frames])

    seed, narrow, seed_avg, seed_z, seed_pair_z = pair(seed_key)
    edge = detect_edge(seed, narrow)
    inside = int(max(edge))
    outside = int(min(edge))
    crops = {k: slice(inside + margin, inside + depth) for k, (margin, depth) in ROI_SPECS.items()}
    crops["Holder 12–128 px"] = slice(outside-128, outside-12)
    crops[CONTROL] = narrow
    chip_start = inside + 12 - narrow.start
    windows = pick_windows(seed[:, crops["Chip 12–256 px"]])
    geometry.update(site=site, series=path.parents[1].name, seed_z_um=seed_z,
                    edge_positions_in_strip_px=edge, strip_width_px=seed.shape[1],
                    primary_bounds_in_strip_px=[crops[PRIMARY].start, crops[PRIMARY].stop],
                    texture_windows_strip_px=[(rows.start, rows.stop, cols.start+crops["Chip 12–256 px"].start,
                                               cols.stop+crops["Chip 12–256 px"].start) for rows, cols in windows])
    scores = defaultdict(list)
    for key in groups:
        pixels, _, averaged, actual_z, pair_z = (seed, narrow, seed_avg, seed_z, seed_pair_z) if key == seed_key else pair(key)
        direction, target_z = key
        for sigma in METRICS:
            values = {name: log_energy(pixels[:, crop], sigma) for name, crop in crops.items()}
            texture = pixels[:, crops["Chip 12–256 px"]]
            values["Three chip texture windows"] = np.mean([log_energy(texture[window], sigma) for window in windows])
            for name, value in values.items():
                scores[direction, name, sigma].append((actual_z, value, target_z))
            scores[direction, PAIRED_CONTROL, sigma].append((pair_z, log_energy(averaged, sigma), target_z))
            if averaged.shape[1] - chip_start > 16:
                scores[direction, PAIRED_CHIP, sigma].append((pair_z, log_energy(averaged[:, chip_start:], sigma), target_z))

    fits, curves = [], []
    for (direction, name, sigma), points in scores.items():
        z, values, targets = map(np.array, zip(*points, strict=True))
        fit = estimate_focus(z, values, sample_groups=targets)
        plane_x, plane_y = stack["stage_mm"]
        info = {"series": geometry["series"], "site": site, "side": side, "x_mm": plane_x, "y_mm": plane_y,
                "roi": name, "sigma_px": sigma, "direction": direction}
        fits.append({**info, "accepted": fit["accepted"], "peak_um": fit["z_um"],
                     "sample_peak_um": fit["sampled_z_um"], "prominence": fit["prominence"],
                     "flags": "|".join(fit["flags"]), "seed_z_um": seed_z})
        curves.extend({**info, "z_um": zz, "score": v} for zz, v in zip(z, values, strict=True))
        if name == PAIRED_CONTROL and sigma == 2:
            recorded = stack["focus"]["log_energy"][direction]
            np.testing.assert_allclose(fit["scores"], recorded["scores"], rtol=1e-6)
    return fits, curves, geometry, seed, crops


def models(fits, targets):
    groups = defaultdict(dict)
    for row in fits:
        groups[row["roi"], row["sigma_px"], row["site"], row["series"]][row["direction"]] = row
    eligible = defaultdict(dict)
    for (roi, sigma, site, _), directions in groups.items():
        up, down = directions["forward"], directions["reverse"]
        if up["accepted"]:
            eligible[roi, sigma, "Upward"].setdefault(site, (up, up["peak_um"]))
        if up["accepted"] and down["accepted"]:
            z = (up["peak_um"]+down["peak_um"])/2
            eligible[roi, sigma, "Two-way mean"].setdefault(site, (up, z))

    summary, predictions, inputs = [], [], []
    xy = xy_of(targets)
    names = np.array([s["site"] for s in targets])
    reference_index = np.flatnonzero(names == "top_left").item()
    hold = np.arange(len(names)) != reference_index
    labels = np.array([s["group"] for s in targets])
    measured = np.array([s["raw_cross_z_um"] for s in targets])
    for (roi, sigma, method), picks in eligible.items():
        rows, z = zip(*picks.values(), strict=True)
        tag = {"roi": roi, "sigma_px": sigma, "method": method}
        inputs.extend({**tag, "site": row["site"], "series": row["series"], "x_mm": row["x_mm"],
                       "y_mm": row["y_mm"], "selected_z_um": height, "manual_z_um": row["seed_z_um"]}
                      for row, height in zip(rows, z, strict=True))
        if len(rows) < 4 or len({r["side"] for r in rows}) < 4:
            summary.append({**tag, "fit_sites": len(rows), "scored": False})
            continue
        _, evaluate = fit_model(xy_of(rows), z)
        predicted = evaluate(xy)
        errors = measured - predicted
        masks = {"all": np.ones(len(xy), dtype=bool), **{g: labels == g for g in dict.fromkeys(labels)}}
        reference_offset = errors[reference_index]
        summary.append({**tag, "fit_sites": len(rows), "scored": True,
                        "cross_validation": {g: residual_stats(errors[m], names[m]) for g, m in masks.items()},
                        "one_cross_offset_sensitivity": {
                            "reference_site": names[reference_index], "offset_um": reference_offset,
                            **residual_stats(errors[hold]-reference_offset, names[hold]),
                        }})
        for row, pred, error in zip(targets, predicted, errors, strict=True):
            predictions.append({**tag, **row, "prediction_um": pred, "measured_minus_predicted_um": error})
    return summary, predictions, inputs


def plot_rois(out, stacks):
    fig, axes = plt.subplots(3, 4, figsize=(13, 10), layout="constrained")
    fig.suptitle("50× chip-side focus crops at all 12 edges", fontsize=20, weight="bold")
    for ax, (_, _, geo, seed, crops) in zip(axes.T.flat, stacks, strict=True):
        ax.imshow(seed, interpolation="nearest")
        along = np.linspace(31.5, seed.shape[0]-32.5, len(geo["edge_positions_in_strip_px"]))
        ax.plot(geo["edge_positions_in_strip_px"], along, color="white", ls="--", lw=1.2)
        ax.axvspan(crops[PRIMARY].start, crops[PRIMARY].stop, facecolor="#1ce4ed", alpha=.18,
                   ec="#2cf4fb", lw=1.6)
        for a, b, c, d in geo["texture_windows_strip_px"]:
            ax.add_patch(plt.Rectangle((c, a), d-c, b-a, fill=False, edgecolor="#ffbd39", lw=1.2))
        ax.set_title(geo["site"].replace("_", " ").title(), loc="left", fontsize=11)
        ax.set(xlim=(-.5, seed.shape[1]-.5), ylim=(seed.shape[0]-.5, -.5))
        ax.set_xticks([])
        ax.set_yticks([])
    fig.supxlabel("The chip is to the right of the dashed boundary. Cyan shows the fixed chip-side strip, and amber shows the texture windows.", fontsize=10)
    fig.savefig(out / "chip-side-roi-locations.png", dpi=155)
    plt.close(fig)


def plot_errors(out, root, targets, outline, summary, predictions, inputs):
    qualified = [r for r in summary if r["fit_sites"] == 12 and r["roi"] != "Holder 12–128 px"]
    winners = sorted([r for r in qualified if r["roi"] not in (CONTROL, PAIRED_CONTROL)],
                     key=lambda r: r["cross_validation"]["all"]["rmse"])
    primary = next((r for r in qualified if r["roi"] == PRIMARY and r["method"] == "Upward"
                    and r["sigma_px"] == 2), None)
    control = next(r for r in qualified if r["roi"] == CONTROL and r["method"] == "Upward" and r["sigma_px"] == 2)
    panels = [control] + ([primary] if primary else [])
    if winners and winners[0] not in panels:
        panels.append(winners[0])
    fig, axes = plt.subplots(1, len(panels), figsize=(5.0*len(panels), 5.3), layout="constrained", squeeze=False)
    fig.suptitle("Edge-only prediction on the same 33 held-out 50× crosses", fontsize=16, weight="bold")
    corners, _ = cross_lattice(root, {r["site"]: xy for r, xy in zip(targets, xy_of(targets), strict=True)})
    chip_loop = np.vstack((outline, outline[0]))
    limit = np.ceil(10*max(r["cross_validation"]["all"]["max_abs"] for r in panels))/10
    norm = TwoSlopeNorm(vmin=-limit, vcenter=0, vmax=limit)
    for ax, panel in zip(axes[0], panels, strict=True):
        rows = [r for r in predictions if all(r[k] == panel[k] for k in ("roi", "sigma_px", "method"))]
        points = [r for r in inputs if all(r[k] == panel[k] for k in ("roi", "sigma_px", "method"))]
        stats = panel["cross_validation"]["all"]
        ax.plot(*chip_loop.T, color="#455e75", lw=1, ls="--")
        ax.fill(*corners.T, facecolor="#edf3f6", edgecolor="#8194a3", lw=.8)
        ax.scatter(*xy_of(points).T, marker="D", c="#ffc55a", edgecolors="#1f2a35", s=21, linewidths=.45)
        dots = ax.scatter(*xy_of(rows).T, c=[r["measured_minus_predicted_um"] for r in rows],
                          norm=norm, cmap="RdBu_r", edgecolors="#1f2a35", linewidths=.45, s=27)
        ax.set_title(f"{panel['roi']} · {panel['method']} LoG σ={panel['sigma_px']}\n"
                     f"{stats['median_abs']:.3f} µm median · {stats['max_abs']:.3f} µm worst", fontsize=10)
        ax.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", aspect="equal")
    fig.colorbar(dots, ax=axes.ravel().tolist(), shrink=.73, label="Measured cross Z − predicted Z (µm)")
    fig.supxlabel("Gold diamonds mark the 12 edge inputs in each fit.", fontsize=10)
    fig.savefig(out / "chip-side-roi-cross-errors.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("friday", type=Path)
    args = parser.parse_args()
    root = args.friday
    folder = root / "chip-edge-focus"
    out = Path(__file__).resolve().parent / "chip_side_roi"
    out.mkdir(exist_ok=True)
    paths = [p for series in ("stacks", "stacks-retry") for p in sorted((folder / series).glob("*/stack.json"))]
    cv2.setNumThreads(1)
    with ThreadPoolExecutor(max_workers=3) as pool:
        stacks = []
        for path, replay in zip(paths, pool.map(replay_stack, paths), strict=True):
            stacks.append(replay)
            print(f"Replayed {path.parents[1].name}/{path.parent.name}", flush=True)
    fits = [row for results, *_ in stacks for row in results]
    targets, outline = input_rows(root)
    summary, predictions, inputs = models(fits, targets)
    for fname, rows in (("peak_fits.csv", fits), ("score_curves.csv", [r for _, curves, *_ in stacks for r in curves]),
                        ("plane_fit_inputs.csv", inputs), ("cross_predictions.csv", predictions)):
        write_csv(out / fname, rows)
    payload = {"models": summary, "geometry": [geo for _, _, geo, *_ in stacks]}
    (out / "summary.json").write_text(json.dumps(payload, indent=2, default=serialize,
                                                ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    plot_rois(out, [stack for stack in stacks if stack[2]["series"] == "stacks"])
    plot_errors(out, root, targets, outline, summary, predictions, inputs)


if __name__ == "__main__":
    main()
