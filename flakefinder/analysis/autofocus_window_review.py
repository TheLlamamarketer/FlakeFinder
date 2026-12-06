"""Audit search-window coverage and compare RGB at a matched sensor crop."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import numpy as np

from flakefinder.analysis.autofocus_benchmark import (
    METRICS, collect_curve, describe_curve, grayscale, load_pixels, plt,
    read_saved_stack, score_image, write_table,
)


CHANNEL_METRICS = ("LoG sigma 1", "LoG sigma 2", "Tenengrad", "Modified Laplacian")


def load_csv(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def benchmark_curves(folder):
    frames = {(f["run"], f["index"]): f for f in load_csv(folder / "frames.csv")}
    curves = defaultdict(list)
    for row in load_csv(folder / "scores.csv"):
        if row["run"] != "fast" or row["condition"] != "recorded" or row["roi"] != "saved_image":
            continue
        frame = frames[row["run"], row["index"]]
        for metric in METRICS:
            if row[metric]:
                key = (row["site"], row["sweep"], row["channel"], metric)
                curves[key].append(dict(index=int(frame["index"]), z_um=float(frame["z_um"]),
                                        target_um=float(frame["target_um"]), score=float(row[metric])))
    return curves, frames


def diagnose(z, y):
    info, peaks, status, _ = describe_curve(z, y)
    k = np.argmax(y)
    if k == 0 or k == len(y)-1:
        side = "lower" if k == 0 else "upper"
        shoulder = y[:3][::-1] if k == 0 else y[-3:]
        return info, peaks, status, f"{side}_endpoint", bool(np.all(np.diff(shoulder) > 0))
    reason = status["parabola3"]
    if reason == "flat_or_unbracketed":
        reason = "low_score_span" if info["span_fraction"] < .08 else "unresolved_prominence"
    return info, peaks, status, reason, None


def window_rows(curves):
    for (site, sweep, channel, metric), rows in sorted(curves.items()):
        if sweep not in ("forward", "reverse"):
            continue
        z, y, _, unit = collect_curve(rows)
        if unit != "um" or len(z) != 9 or not np.allclose(np.diff(z), .2):
            raise ValueError(f"Expected nine measured 0.2 µm samples for {site}/{sweep}")
        for inset in (0, 1, 2):
            zz, yy = z[inset:len(z)-inset], y[inset:len(z)-inset]
            info, peaks, status, cause, rising = diagnose(zz, yy)
            yield dict(site=site, sweep=sweep, channel=channel, metric=metric,
                       lower_um=zz[0], upper_um=zz[-1], width_um=round(zz[-1]-zz[0], 3), heights=len(zz),
                       sampled_max_um=peaks["sample"], parabola3_um=peaks["parabola3"],
                       quadratic5_um=peaks["quadratic5"], quadratic5_status=status["quadratic5"],
                       diagnosis=cause, endpoint_last_three_rising=rising, **info)


def matched_wide(archive, sensor_box):
    curves = defaultdict(list)
    path = archive / "take_home/01_wide_cross/stack.json"
    for frame in read_saved_stack(path, "wide"):
        x, y, w, h = sensor_box
        source_x, source_y, _, _ = frame.sensor_roi
        x, y = x-source_x, y-source_y
        pixels = load_pixels(frame.path)[y:y+h, x:x+w]
        if frame.z is None or pixels.shape != (h, w, 3):
            raise ValueError(f"Matched sensor crop or measured Z unavailable: {frame.path}")
        for band, image in zip(("gray", "R", "G", "B"), [grayscale(pixels), *pixels.transpose(2, 0, 1)]):
            scores, _ = score_image(image.astype(np.float32, copy=False), None, CHANNEL_METRICS)
            for metric, score in scores.items():
                curves[frame.sweep, band, metric].append(dict(
                    index=frame.index, z_um=frame.z, target_um=frame.target, score=score))
    return curves


def plot_matched(path, wide, fine):
    fig, axes = plt.subplots(3, 2, figsize=(10.5, 8.2), layout="constrained", sharex=True)
    colors = dict(gray="#343b44", R="#b23339", G="#25704e", B="#2e61a7")
    for row, metric in zip(axes, CHANNEL_METRICS[:-1]):
        for ax, label, curves in zip(row, ("Wide, 2.5 µm spacing", "Fast fine, 0.2 µm spacing"), (wide, fine)):
            for band in colors:
                rows = curves["forward", band, metric]
                z, y, _, _ = collect_curve(rows)
                ax.plot(z, 100*y/y.max(), ".-", label=band, color=colors[band], markersize=4)
                if label.startswith("Fast") and (np.argmax(y) in (0, len(y)-1)):
                    k = np.argmax(y)
                    ax.scatter(z[k], 100, marker="x", s=55, color=colors[band], zorder=4)
            if label.startswith("Fast"):
                z, _, _, _ = collect_curve(curves["forward", "gray", metric])
                ax.axvspan(z[0], z[-1], alpha=.18, color="#abc4de")
            ax.set(title=f"{metric} · {label}", xlim=(618, 632), ylabel="Score (% of own peak)")
    axes[0, 0].legend(ncols=4, fontsize=8, loc="lower center")
    fig.supxlabel("Measured Z (µm)")
    fig.suptitle("Same nominal cross and sensor crop · × marks a sampled endpoint, not a fitted peak")
    fig.savefig(path, dpi=145)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    curves, frames = benchmark_curves(args.benchmark)
    f = next(f for f in frames.values() if f["run"] == "fast" and f["site"] == "r002_c002")
    sensor_box = tuple(int(v) for v in f["sensor_roi_xywh"].strip("()").split(","))
    wide = matched_wide(args.archive, sensor_box)
    fine = {k[1:]: v for k, v in curves.items() if k[0] == "r002_c002" and k[1] in ("forward", "reverse")
            and k[-1] in CHANNEL_METRICS}
    args.output.mkdir(parents=True, exist_ok=False)
    write_table(args.output / "nested_fine_windows.csv", window_rows(curves))
    paired = []
    for label, series in (("wide_matched_crop", wide), ("fast_fine", fine)):
        for (sweep, band, metric), rows in series.items():
            z, y, _, _ = collect_curve(rows)
            info, peaks, status, cause, rising = diagnose(z, y)
            paired.append(dict(run=label, sweep=sweep, channel=band, metric=metric,
                               lower_um=z[0], upper_um=z[-1], sampled_max_um=peaks["sample"],
                               parabola3_um=peaks["parabola3"], quadratic5_um=peaks["quadratic5"],
                               gaussian7_um=peaks["gaussian7"], diagnosis=cause,
                               endpoint_last_three_rising=rising, **info))
    write_table(args.output / "matched_rgb.csv", paired)
    plot_matched(args.output / "matched_rgb.png", wide, fine)


if __name__ == "__main__":
    main()
