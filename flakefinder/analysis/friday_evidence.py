"""Render the archived measurements available before Friday's run."""

import argparse
import json
from pathlib import Path
import re
from zipfile import ZipFile

from matplotlib.animation import FuncAnimation, PillowWriter
import numpy as np

from flakefinder.analysis.evidence_plots import COLORS, manifest, plt, save_figure
from flakefinder.imaging.images import write_json


def render(dest):
    repo = Path(__file__).resolve().parents[2]
    final_report = repo/"docs/lab/reports/2026-11-25_FINAL_RECHECK.md"
    text = final_report.read_text(encoding="utf-8")
    records = [(label, float(ratio), float(z)) for label, ratio, z in re.findall(
        r"\| (inside_\d+) \| ([\d.]+)% \| ([+\-\d.]+) \|", text)]
    if len(records) != 4:
        raise ValueError("The source report does not contain the four documented rechecks")
    labels, lo, values = zip(*records)
    mean = float(np.mean(values))
    dest.mkdir(parents=True, exist_ok=False)
    fig, axes = plt.subplots(1, 2, figsize=(8.5, 3.6), layout="constrained")
    names = [label.replace("inside_", "") for label in labels]
    axes[0].plot(names, values, "o", color=COLORS[0])
    axes[0].axhline(mean, color=".45", linestyle="--", label="Mean of these four checks")
    axes[0].axhline(0, color=".75", linewidth=.8)
    axes[0].set(xlabel="Selected interior cross", ylabel="Predicted − measured Z (µm)", ylim=(-.05, .65))
    axes[0].legend(frameon=False, fontsize=8)
    axes[1].plot(names, lo, "o", color=COLORS[1])
    axes[1].axhline(90, color=".45", linestyle="--", label="Image acceptance")
    axes[1].set(xlabel="Selected interior cross", ylabel="Retained LoG sharpness (%)", ylim=(75, 105))
    axes[1].legend(frameon=False, fontsize=8)
    fig.suptitle("25 November · selected 50× cross rechecks", fontsize=12)
    figures = {"wide_area_rechecks": save_figure(fig, dest, "wide_area_rechecks")}

    archive = repo/"results/calibration/2026-11-20_50x_grid_review.zip"
    with ZipFile(archive) as handle:
        events = [json.loads(line) for line in handle.read("grid/original/events.jsonl").splitlines()]
        run = json.loads(handle.read("grid/original/run.json"))
    captures = [row for row in events if row["kind"] == "frame" and row.get("fresh", False)]
    times = np.array([row["elapsed_s"] for row in captures])
    xy = np.array([row["xy_mm"] for row in captures])
    z = np.array([row["z_um"] for row in captures])
    good = [row for row in run["sites"] if row["status"] == "accepted"]
    fig, axes = plt.subplots(1, 2, figsize=(8.6, 3.6), layout="constrained")
    axes[0].plot(*xy.T, color=".8")
    pos, = axes[0].plot([], [], "o", color=COLORS[0])
    axes[0].set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", aspect="equal")
    axes[1].plot(times, z, linewidth=.7, color=".7")
    height, = axes[1].plot([], [], "o", color=COLORS[1])
    axes[1].set(xlabel="Recorded elapsed time (s)", ylabel="Z at frame readback (µm)")
    title = fig.suptitle("20 November · archived controller readbacks", fontsize=12)

    def step(index):
        pos.set_data(xy[index:index+1, 0], xy[index:index+1, 1])
        height.set_data(times[index:index+1], z[index:index+1])
        title.set_text(f"20 November · archived controller readbacks · frame {captures[index]['frame_number']}")

    indices = np.linspace(0, len(times)-1, 45, dtype=int)
    FuncAnimation(fig, step, frames=indices).save(dest/"archived_trajectory.gif", writer=PillowWriter(fps=6), dpi=90)
    plt.close(fig)
    figures["archived_trajectory"] = ["archived_trajectory.gif"]
    write_json(dest/"measurements.json", dict(
        rechecks=[dict(site=site, retained_log_percent=score, predicted_minus_measured_um=error)
                  for site, score, error in records],
        recheck_mean_um=mean, recheck_only_centered_residual_um=np.subtract(values, mean).tolist(),
        archived_trajectory=dict(archive_member="grid/original/events.jsonl", fresh_frame_events=len(captures),
                                 accepted_sites=len(good), first_readback=captures[0], last_readback=captures[-1],
                                 camera_pixels="Not included in the archived trajectory animation")))
    manifest(dest, [final_report, archive], figures, data_kind="Report-derived rechecks and archived controller readbacks",
             code=(__file__,))
    print(dest.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    render(parser.parse_args().output)
