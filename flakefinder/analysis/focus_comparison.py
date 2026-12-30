"""Paired sweep statistics. No algorithm provides surface truth."""
import csv
import gzip
import json
from pathlib import Path

import numpy as np


def compare_operator(runs, out):
    """Match both methods on the same recorded sweep. Keep repeated visits explicit."""
    with (out / "operator.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["journal", "site", "direction", "metric", "method", "operator_um",
                         "offset_um", "log1_offset_um", "accepted", "paired"])
        for i, d in enumerate(runs, 1):
            ref = d.get("operator_um")
            if ref is None:
                continue
            full = {(r["metric"], r["method"], r["direction"]): r for r in d["results"] if r["stride"] == 1}
            for (metric, method, direction), row in full.items():
                base = full["log1", method, direction]
                offset = row["z_um"] - ref if row["z_um"] is not None else None
                baseline = base["z_um"] - ref if base["z_um"] is not None else None
                writer.writerow([i, Path(d["path"]).parent.name, direction, metric, method, ref,
                                 offset, baseline, row["accepted"], row["accepted"] and base["accepted"]])


def spatial_checks(runs, out):
    """Audit spatial agreement separately from curve shape. No spatial surface prior."""
    with (out / "spatial.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["journal", "direction", "accepted_tiles", "tile_span_um",
                         "median_tile_um", "sampled_log1_um", "accepted_log1",
                         "spot_shift_um", "noise_shift_um", "max_clipped_fraction"])
        for i, d in enumerate(runs, 1):
            sweeps = {}
            for r in d["results"]:
                if r["method"] == "maximum" and r["stride"] == 1:
                    sweeps.setdefault(r["direction"], {})[r["metric"]] = r
            for direction, metrics in sweeps.items():
                z = [r["z_um"] for m, r in metrics.items() if m.startswith("region")
                     and m[-1].isdigit() and r["accepted"]]
                base = metrics["log1"]
                shifts = []
                for key in ("spot", "noise"):
                    value = metrics[key]["z_um"]
                    shifts.append(value-base["z_um"] if value is not None and base["z_um"] is not None else None)
                writer.writerow([i, direction, len(z), np.ptp(z) if z else None, np.median(z) if z else None,
                                 base["z_um"], base["accepted"], *shifts, base["clipped"]])


def write_report(runs, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    compare_operator(runs, out)
    spatial_checks(runs, out)
    with gzip.open(out / "curves.jsonl.gz", "wt", encoding="utf8") as file:
        for run in runs:
            print(json.dumps(run, allow_nan=False, separators=(",", ":")), file=file)
    fields = ("path", "objective", "aperture_mm", "feature", "status", "frames", "rejection", "error")
    with (out / "inventory.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        for run in runs:
            writer.writerow([run.get(k) for k in fields])
    curves = {(i, r["metric"], r["method"], r["direction"], r["stride"], r["phase"]): r
              for i, d in enumerate(runs) for r in d["results"]}
    summary = []
    for metric, method, stride in sorted({(k[1], k[2], k[4]) for k in curves}):
        rows = [(k, r) for k, r in curves.items() if (k[1], k[2], k[4]) == (metric, method, stride)]
        paired, offsets, manual = [], [], []
        for (i, _, _, direction, _, phase), r in rows:
            if not r["accepted"]:
                continue
            if runs[i].get("operator_um") is not None:
                manual.append(r["z_um"] - runs[i]["operator_um"])
            other = curves.get((i, metric, method, "reverse", stride, phase))
            if direction == "forward" and other and other["accepted"]:
                paired.append(abs(r["z_um"] - other["z_um"]))
            baseline = curves[i, "log1", "maximum", direction, 1, 0]
            if baseline["accepted"]:
                offsets.append(abs(r["z_um"] - baseline["z_um"]))
        summary.append(dict(metric=metric, method=method, stride=stride, sweeps=len(rows),
                            accepted=sum(r["accepted"] for _, r in rows),
                            operator_pairs=len(manual), median_signed_vs_operator_um=np.median(manual) if manual else None,
                            direction_pairs=len(paired), median_abs_direction_um=np.median(paired) if paired else None,
                            matched_log1=len(offsets), median_abs_vs_dense_log1_um=np.median(offsets) if offsets else None))
    if summary:
        with (out / "comparison.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=summary[0].keys())
            writer.writeheader()
            writer.writerows(summary)
    selected = {}
    for i, run in enumerate(runs):
        if run["results"]:
            selected.setdefault((run["feature"], run["objective"]), i)
    if not selected:
        return
    fig, axes = plt.subplots(len(selected), 1, figsize=(9, 2.45*len(selected)), squeeze=False)
    for ax, i in zip(axes[:, 0], selected.values()):
        run = runs[i]
        for metric, color in zip(("log1", "tenengrad", "regional_median", run["feature"]), ("#20588a", "#be5429", "#00775e", "#8c4594")):
            for direction, style in (("forward", "-"), ("reverse", "--"), ("unknown", ":")):
                row = curves.get((i, metric, "maximum", direction, 1, 0))
                if not row:
                    continue
                z, y = np.array(row["curve"]).T
                levels = np.unique(row["targets_um"])
                v = np.array([np.median(y[np.array(row["targets_um"]) == x]) for x in levels])
                levels = np.array([np.median(z[np.array(row["targets_um"]) == x]) for x in levels])
                ax.plot(levels, v / max(v.max(), 1e-30), style, color=color,
                        label=metric if direction != "reverse" else None, lw=1.6)
                if row["z_um"] is not None:
                    ax.scatter(row["z_um"], 1, marker="o" if row["accepted"] else "x", color=color, s=22)
        if run.get("operator_um") is not None:
            ax.axvline(run["operator_um"], color=".35", linestyle=":", label="operator")
        ax.set_title(f"Journal {i+1}   {run['feature']}   {run['objective']}×   iris {run['aperture_mm'] or 'unknown'} mm", loc="left")
        ax.set_ylabel("Score / maximum")
        ax.legend(ncol=4, fontsize=8, loc="lower center")
        ax.ticklabel_format(useOffset=False)
        ax.grid(alpha=.15)
    ax.set_xlabel("Recorded Z (µm)    • forward solid    • reverse dashed    • × rejected maximum")
    fig.tight_layout(h_pad=2.2)
    fig.savefig(out / "curves.png", dpi=145)
    plt.close(fig)
