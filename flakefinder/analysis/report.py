"""Export tables and static diagnostic figures; no plotting in acquisition callbacks."""

import csv
from pathlib import Path

import numpy as np


def pyplot():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def detection_overlay(path, image, crosses):
    plt = pyplot()
    fig, ax = plt.subplots(figsize=(10, 7))
    display = image
    if image.dtype == np.uint16 and image.ndim == 3:
        display = image.astype(float)/65535
    ax.imshow(display, cmap="gray" if image.ndim == 2 else None)
    for cross in crosses:
        ax.plot(cross.x, cross.y, "+", color="cyan")
        ax.text(cross.x+3, cross.y, str(cross.id), color="yellow", fontsize=8)
    ax.set(title="Detected full crosses (local IDs)", xlabel="x [pixels]", ylabel="y [pixels]")
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def write_report(directory, result):
    directory = Path(directory)
    crosses = result["crosses"]
    columns = ["cross_id", "x_px", "y_px", "correlation", "accepted", "z_um",
               "sigma_um_estimate", "sampled_z_um", "bracket_low_um", "bracket_high_um", "flags"]
    with (directory/"heights.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        for c in crosses:
            f = c["focus"]
            writer.writerow([c["id"], c["x"], c["y"], c["correlation"], f["accepted"],
                             f["z_um"], f["sigma_um"], f["sampled_z_um"],
                             *(f["bracket_um"] or [None, None]), ";".join(f["flags"])])
    with (directory/"focus_samples.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["cross_id", "z_um", "score", "tracking_correlation", "dx_px", "dy_px", "saturation_fraction"])
        for c in crosses:
            for row in c["measurements"]:
                writer.writerow([c["id"], row["z_um"], row["score"], row["correlation"],
                                 *row["shift_px"], row["saturation_fraction"]])
    plt = pyplot()
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5))
    for c in crosses[:64]:
        f = c["focus"]
        ys = np.asarray(f["scores"])
        if len(ys):
            axes[0].plot(f["z_positions_um"], ys/max(float(ys.max()), 1e-20), ".-", alpha=0.55)
    axes[0].set(title="Focus curves (first 64 crosses)", xlabel="Z [um]", ylabel="Score / peak")
    accepted = [c for c in crosses if c["focus"]["accepted"]]
    if accepted:
        points = axes[1].scatter([c["x"] for c in accepted], [c["y"] for c in accepted],
                                 c=[c["focus"]["z_um"] for c in accepted], cmap="viridis")
        fig.colorbar(points, ax=axes[1], label="Focus Z [um]")
    rejected = [c for c in crosses if not c["focus"]["accepted"]]
    if rejected:
        axes[1].scatter([c["x"] for c in rejected], [c["y"] for c in rejected], marker="x", c="red", label="rejected")
        axes[1].legend()
    axes[1].set(title="Measured cross heights", xlabel="x [pixels]", ylabel="y [pixels]")
    axes[1].invert_yaxis()
    plane = result["plane"]
    if plane["status"] == "fit":
        indices = plane["cross_ids"]
        colours = ["tab:blue" if yes else "tab:red" for yes in plane["inliers"]]
        axes[2].scatter(indices, plane["residuals_um"], c=colours)
        axes[2].axhline(0, c="black", lw=0.5)
        axes[2].set_title(f"Plane residuals; inlier RMS {plane['rms_um']:.3g} um")
    else:
        axes[2].set_title("Plane unavailable: " + plane["status"])
    axes[2].set(xlabel="Cross ID", ylabel="Measured Z - plane [um]")
    fig.tight_layout()
    fig.savefig(directory/"focus_report.png", dpi=140)
    plt.close(fig)


def write_run_report(directory, result):
    directory = Path(directory)
    with (directory/"sites.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "status", "reason", "stage_x_um", "stage_y_um", "z_um", "sigma_um_estimate", "verification_ratio"])
        for site in result["sites"]:
            focus = site.get("focus", {})
            writer.writerow([site["id"], site["status"], site.get("reason"), *site["stage_xy_um"],
                             focus.get("z_um"), focus.get("sigma_um"), site.get("verification_ratio")])
    plt = pyplot()
    fig, axes = plt.subplots(1, 2, figsize=(11, 5))
    accepted = [s for s in result["sites"] if s["status"] == "accepted"]
    if accepted:
        xy = np.array([s["stage_xy_um"] for s in accepted])
        points = axes[0].scatter(xy[:, 0], xy[:, 1], c=[s["focus"]["z_um"] for s in accepted])
        fig.colorbar(points, ax=axes[0], label="Focus Z [um]")
    other = [s for s in result["sites"] if s["status"] != "accepted"]
    if other:
        xy = np.array([s["stage_xy_um"] for s in other])
        axes[0].scatter(xy[:, 0], xy[:, 1], c="red", marker="x", label="skipped/rejected")
        axes[0].legend()
    axes[0].set(title=f"{result['objective']}x focus map", xlabel="Stage X [um]", ylabel="Stage Y [um]")
    axes[0].set_aspect("equal", adjustable="datalim")
    plane = result["plane"]
    if plane["status"] == "fit":
        axes[1].scatter(range(len(accepted)), plane["residuals_um"],
                        c=["tab:blue" if v else "tab:red" for v in plane["inliers"]])
        axes[1].axhline(0, c="black", lw=0.5)
    axes[1].set(title="Plane: " + plane["status"], xlabel="Accepted site index", ylabel="Z residual [um]")
    fig.tight_layout()
    fig.savefig(directory/"height_map.png", dpi=140)
    plt.close(fig)
