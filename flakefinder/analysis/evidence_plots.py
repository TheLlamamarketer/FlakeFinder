"""Offline figures and provenance for the calibration session."""

import hashlib
import os
from pathlib import Path
import subprocess

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from flakefinder.imaging.images import read_image, write_json


COLORS = ("#176087", "#ad511e", "#40764a", "#805592")


def manifest(dest, sources, figures, *, data_kind="physical measurements", code=()):
    root = Path(__file__).resolve().parents[2]
    files = [Path(__file__), *map(Path, code)]
    try:
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,
                                  text=True, check=False).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True,
                                    text=True, check=False).stdout.strip())
    except OSError:
        revision = dirty = None
    write_json(dest/"presentation_manifest.json", dict(
        data_kind=data_kind, git_head=revision or None, working_tree_has_changes=dirty,
        analysis_sha256={path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
        sources=[dict(path=str(Path(p).resolve()),
                      relative_to_manifest=_relative_source(Path(p).resolve(), dest.resolve()))
                 for p in sources], figures=figures))


def _relative_source(path, base):
    try:
        return os.path.relpath(path, base)
    except ValueError:  # Different Windows volume.
        return None


def save_figure(fig, dest, stem):
    for extension in ("svg", "pdf"):
        fig.savefig(dest/f"{stem}.{extension}", bbox_inches="tight")
    plt.close(fig)
    return [f"{stem}.svg", f"{stem}.pdf"]


def surface_figures(source, dest, run, result):
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.7), layout="constrained")
    refs = result["references"]
    if refs:
        t = np.array([r["time_s"] for r in refs])
        z = np.array([r["z_um"] for r in refs])
        axes[0].plot((t - t[0])/60, z-z[0], "o-", color=COLORS[0])
    axes[0].axhline(0, color=".6", linewidth=.8)
    axes[0].set(xlabel="Time since first reference (min)", ylabel="Reference focus shift (µm)")
    rows = result.get("rows", [])
    ids = [row["id"] for row in result["holdouts"]]
    for i, name in enumerate(result.get("models", {})):
        points = [r for r in rows if r["model"] == name and r["status"] == "evaluated"]
        x = [ids.index(p["id"])+.11*i for p in points]
        axes[1].plot(x, [p["causal_error_um"] for p in points], "o", color=COLORS[i],
                     label=name.replace("_", " "))
        if name != "static_plane":
            axes[1].plot(x, [p["error_um"] for p in points], "x", color=COLORS[i])
    axes[1].axhspan(-.4, .4, color=".92")
    axes[1].axhline(0, color=".6", linewidth=.8)
    axes[1].set(xticks=range(len(ids)), xticklabels=[x.replace("holdout_", "H") for x in ids],
                ylabel="Predicted − measured Z (µm)", xlabel="Independent holdout")
    if rows:
        axes[1].set_title("Circles use prior reference · crosses use both neighbors", fontsize=9)
        axes[1].legend(frameon=False, fontsize=8)
    figures = {"reference_and_holdouts": save_figure(fig, dest, "reference_and_holdouts")}

    fig, ax = plt.subplots(figsize=(6, 4.4), layout="constrained")
    visits = result["training"]+result["holdouts"]
    if visits:
        points = np.asarray([r["xy_mm"] for r in visits])
        n = len(result["training"])
        color_min = min(r["z_um"] for r in visits)
        color_max = max(r["z_um"] for r in visits)
        for group, symbol, label in ((visits[:n], "o", "Training"), (visits[n:], "^", "Holdout")):
            if group:
                xy = np.asarray([r["xy_mm"] for r in group])
                dots = ax.scatter(*xy.T, c=[r["z_um"] for r in group], marker=symbol, label=label,
                                  cmap="viridis", vmin=color_min, vmax=color_max, edgecolors="black", zorder=3)
        order = [v for v in run["visits"].values() if v.get("cross_xy_um") is not None]
        route = np.array([v["cross_xy_um"] for v in order])/1000
        ax.plot(*route.T, color=".7", linewidth=.7, zorder=1)
        fig.colorbar(dots, ax=ax, label="Measured focus Z (µm)")
        ax.legend(frameon=False)
    ax.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", aspect="equal")
    figures["measured_heights_and_route"] = save_figure(fig, dest, "measured_heights_and_route")

    site = next((v for v in run["visits"].values() if v.get("focused_pair") and
                 any(p.get("pair") for p in v["predictions"].values())), None)
    if site is not None:
        name, pred = next((n, p) for n, p in site["predictions"].items() if p.get("pair"))
        fig, axes = plt.subplots(1, 3, figsize=(10, 3.1), layout="constrained")
        for ax, frame, title in zip(axes[:2], (site["focused_pair"][0], pred["pair"][0]),
                                    ("Measured best focus", name.replace("_", " ").capitalize())):
            pixels = read_image(source/frame["path"])
            y, x = np.array(pixels.shape[:2])//2
            ax.imshow(pixels[y-256:y+256, x-256:x+256])
            ax.set_title(f"{title}\nZ {frame['z_um']:.2f} µm", fontsize=10)
            ax.axis("off")
        for direction, color in zip(("forward", "reverse"), COLORS):
            curve = site[direction]
            axes[2].plot(curve["z_positions_um"], curve["scores"], "o-", color=color, label=direction)
            axes[2].axvline(curve["z_um"], color=color, linestyle=":")
        axes[2].set(xlabel="Measured Z (µm)", ylabel="LoG energy")
        axes[2].legend(frameon=False, fontsize=8)
        figures["focus_pair_and_curve"] = save_figure(fig, dest, "focus_pair_and_curve")
    manifest(dest, [source/"run.json", source/"events.jsonl", dest/"comparison.json"], figures,
             code=(Path(__file__).parents[1]/"calibration/surface_models.py",
                   Path(__file__).parents[1]/"workflows/sample_surface.py"))


def route_figures(source, dest, run):
    from PIL import Image, ImageDraw
    import json
    from flakefinder.analysis.map_products import mosaic

    cfg = run["plan"]["recipe"]
    data_kind = run.get("data_kind", "physical cross chip")
    sites = [site for site in run["sites"] if site.get("pair")]
    if not sites:
        raise ValueError("The run contains no recorded route frames")
    journal = source/"events.jsonl"
    events = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines() if line.strip()]
    selected = [event for event in events if event["kind"] == "frame"
                and event.get("phase") == "predicted" and event.get("capture") == "fresh"]
    timing = {event["site"]: event["elapsed_s"] for event in selected}
    trajectory = [event["actual_mm"] for event in events if event["kind"] == "xy_settled"]
    trajectory.insert(0, run["plan"]["start"]["stage_mm"])
    trajectory = np.asarray(trajectory)
    photos = [read_image(source/site["pair"][0]["image"]) for site in sites]
    sources = [source/"run.json", journal, *(source/site["pair"][0]["image"] for site in sites)]
    fig, axes = plt.subplots(2, len(sites), squeeze=False, figsize=(3*len(sites), 4.5), layout="constrained")
    for i, site in enumerate(sites):
        ax = axes[0, i]
        ax.imshow(photos[i])
        ax.set_title(f'{site["id"]} at {site["pair"][0]["z_um"]:.2f} µm', fontsize=9)
        ax.axis("off")
        ax = axes[1, i]
        if site.get("image"):
            path = source/site["image"]
            sources.append(path)
            ax.imshow(read_image(path))
            ax.set_title(f'Autofocus at {site["image_z_um"]:.2f} µm', fontsize=9)
        ax.axis("off")
    fig.suptitle(f'DS-Fi3 {cfg["objective"]}× {run["plan"]["mode"]} · {data_kind}')
    figures = {"recorded_fields": save_figure(fig, dest, "recorded_fields")}

    points = np.array([site["pair"][0]["stage_mm"] for site in sites])
    z = [site["pair"][0]["z_um"] for site in sites]
    times = [timing.get(site["id"], float(i)) for i, site in enumerate(sites)]
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.6), layout="constrained")
    axes[0].plot(*trajectory.T, "-", color=".65", label="Settled legs")
    axes[0].plot(*points.T, "o", color=COLORS[0], label="Captured fields")
    axes[0].set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", aspect="equal")
    axes[0].legend(frameon=False, fontsize=8)
    axes[1].plot(times, z, "o-", color=COLORS[1])
    axes[1].set(xlabel="Elapsed run time (s)", ylabel="Readback at image (µm)")
    figures["acquisition_trajectory"] = save_figure(fig, dest, "acquisition_trajectory")

    if run["plan"]["mode"] == "survey":
        fields = []
        for site in sites:
            frame = site["pair"][0]
            center_um = (1000*np.asarray(frame["stage_mm"])).tolist()
            fields.append(dict(stage_xy_um=center_um, cross_xy_um=center_um, image=frame["image"]))
        write_json(dest/"mosaic_layout.json", mosaic(source, dest, fields, cfg))
        figures["mosaic"] = ["mosaic.png", "mosaic_layout.json"]

    low = np.minimum(points.min(axis=0), trajectory.min(axis=0))
    extent = np.maximum(points.max(axis=0), trajectory.max(axis=0))-low
    scale = 180/max(float(np.max(extent)), .001)
    xy_for_draw = [tuple((float(516+(p[0]-low[0])*scale), float(265-(p[1]-low[1])*scale))) for p in points]
    animation = []
    for i, (pixels, site) in enumerate(zip(photos, sites)):
        frame = Image.new("RGB", (750, 395), "white")
        photo = Image.fromarray(pixels)
        photo.thumbnail((490, 345), Image.Resampling.LANCZOS)
        frame.paste(photo, (8, 23))
        draw = ImageDraw.Draw(frame)
        if i:
            draw.line(xy_for_draw[:i+1], fill=COLORS[0], width=2)
        for x, y in xy_for_draw[:i+1]:
            draw.ellipse((x-4, y-4, x+4, y+4), fill=COLORS[1])
        x_mm, y_mm = points[i]
        draw.text((510, 24), "Recorded camera fields", fill="#202020")
        draw.text((510, 45), "XY landings, +X right / +Y up", fill="#202020")
        draw.text((510, 300), f'X {x_mm:.4f} mm  Y {y_mm:.4f} mm', fill="#202020")
        draw.text((510, 322), f'Z {z[i]:.2f} um  t {times[i]:.1f} s', fill="#202020")
        draw.text((8, 374), f'{site["id"]} | {data_kind}, playback compressed', fill="#202020")
        animation.append(frame)
    durations = [int(np.clip((b-a)*150, 350, 1300)) for a, b in zip(times, times[1:])]+[1200]
    animation[0].save(dest/"recorded_scan.gif", save_all=True, append_images=animation[1:], duration=durations, loop=0)
    figures["scan_animation"] = ["recorded_scan.gif"]
    manifest(dest, sources, figures, data_kind=data_kind,
             code=(Path(__file__).parents[1]/"workflows/friday_route.py",))


def color_figures(source, dest, result):
    fig, axes = plt.subplots(1, 3, figsize=(10.8, 3.5), layout="constrained")
    channels = ("#a12b33", "#417b42", "#255b9e")
    x_axis = "Elapsed within stream (s)"
    legend = ("Red", "Green", "Blue")
    sources = [source]
    if result.get("settings"):
        groups = result["settings"]
        test = result.get("test") or ("exposure" if len({g["exposure_us"] for g in groups}) > 1 else "white-balance")
        rows = [row for group in groups for row in group["frames"]]
        image_paths = [source.parent/row["image"] for row in rows if row.get("image")]
        if test in ("exposure", "gain"):
            x_axis = "Exposure (ms)" if test == "exposure" else "Gain code"
            x = [row["metadata"]["exposure_us"]/1000 if test == "exposure" else row["metadata"]["gain"]
                 for row in rows]
        else:
            raw = [r["metadata"]["received_monotonic_s"] for r in rows]
            x = np.subtract(raw, raw[0])
        for i, (label, color) in enumerate(zip(legend, channels)):
            means = [(r["roi_mean_rgb"] if "roi_mean_rgb" in r else r["mean_rgb"])[i] for r in rows]
            clipped = [100*(r["roi_ceiling_fraction"] if "roi_ceiling_fraction" in r
                            else r["ceiling_fraction"])[i] for r in rows]
            axes[0].scatter(x, means, s=11, label=label, color=color)
            axes[1].scatter(x, clipped, s=11, color=color)
        axes[1].set(xlabel=x_axis, ylabel="Clipped ROI pixels (%)")
        axes[0].legend(frameon=False, fontsize=8)
    elif result.get("frames"):
        rows = result["frames"]
        image_paths = [Path(result["source"]).parent/(r["record"].get("full_frame_path") or
                       r["record"].get("full_path") or r["record"].get("full_image") or
                       r["record"].get("roi_path") or r["record"].get("roi_image") or r["record"]["path"])
                       for r in rows]
        for i, (label, color) in enumerate(zip(legend, channels)):
            for j, (region, marker) in enumerate((("full", "o"), ("stored ROI", "x"))):
                group = [r for r in rows if r["region"] == region]
                if group:
                    axes[0].scatter([r["record"]["z_um"] for r in group], [r["roi_mean_rgb"][i] for r in group],
                                    s=18, marker=marker, color=color, label=f"{label} · {region}")
        axes[0].legend(frameon=False, fontsize=7)
        x_axis = "Measured Z (µm)"
        axes[1].axis("off")
    else:
        raise ValueError("No camera sequence found in the results")
    axes[0].set(xlabel=x_axis, ylabel="ROI mean (DN)")
    for index in dict.fromkeys((0, len(image_paths)-1)):
        path = image_paths[index]
        sources.append(path)
        pixels = read_image(path)
        for i, color in enumerate(channels):
            histogram = np.bincount(pixels[..., i].ravel(), minlength=256)
            axes[2].plot(histogram/histogram.sum(), color=color, lw=1.,
                         linestyle="-" if index == 0 else "--")
    axes[2].set(xlabel="Pixel intensity (DN)", ylabel="Fraction of image pixels", xlim=(0, 255))
    if pixels.dtype == np.uint16:
        axes[2].set_xlim(0, 65535)
    axes[2].set_title("First (solid) and last (dashed)", fontsize=9)
    paths = save_figure(fig, dest, "camera_response")
    manifest(dest, sources, {"camera_response": paths},
             code=(Path(__file__).parents[1]/"workflows/color_test.py",))


def overview_mosaic(dest, paths, optics):
    from flakefinder.analysis.map_products import mosaic
    from flakefinder.calibration.objective_review import observation, verify_profile

    records = [observation(path) for path in paths]
    mag = records[0]["objective"]
    lens = optics["objectives"][str(mag)]
    rows = []
    for path, record in zip(paths, records):
        if (record["objective"] != mag or record["slot"] != lens["slot"]
                or record["stage_rotation_unit_code"] != optics["stage_rotation_unit_code"]
                or abs(record["stage_rotation_deg"]-optics["stage_rotation_deg"]) > .02):
            raise ValueError("Use overview fields from the same optical path and rotation")
        verify_profile(record["metadata"], lens["profile"], optics=record.get("optics"))
        xy = (1000*np.array(record["stage_mm"])).tolist()
        rows.append(dict(stage_xy_um=xy, cross_xy_um=xy, image=str((path/"observation.png").resolve())))
    dest.mkdir(parents=True, exist_ok=False)
    write_json(dest/"mosaic_layout.json", mosaic(dest, dest, rows, lens))
    sources = [path/f"observation.{ext}" for path in paths for ext in ("json", "png")]
    manifest(dest, sources, {"measured_overview": ["mosaic.png", "mosaic_layout.json"]})
