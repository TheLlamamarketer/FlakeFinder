"""Offline summaries of the 2 December Flake Chip A archive."""
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

OUT = Path(__file__).resolve().parent
ARCHIVE = Path(sys.argv[1])
sys.path.insert(0, str(Path.cwd()))
from flakefinder.imaging.images import read_image
from flakefinder.analysis.monday_products import frame_cadence
from flakefinder.workflows.predicted_raster import pair_quality


def load(name):
    return json.loads((ARCHIVE / f"{name}.json").read_text(encoding="utf-8-sig"))


def csv_rows(name, rows):
    with (OUT / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def audit_rasters():
    rows, summary = [], []
    for mag in (5, 10, 20, 50):
        run = load(f"mosaic{mag}/run")
        attempts, tiles = run["attempts"], run["tiles"]
        cadence = frame_cadence(tiles, attempts)
        elapsed = (datetime.fromisoformat(attempts[-1]["ended_utc"]) -
                   datetime.fromisoformat(attempts[0]["started_utc"])).total_seconds()
        subset = []
        for tile in tiles:
            paths = [ARCHIVE / f"mosaic{mag}" / Path(path).with_suffix(".png")
                     for path in tile["images"]]
            assert all(path.is_file() for path in paths)
            evidence = tile.get("pair_quality")
            final = evidence["final"] if evidence else pair_quality(*(read_image(path) for path in paths))
            initial = evidence["initial"] if evidence else {}
            row = dict(objective=mag, tile=tile["id"], commanded_z_um=tile["z_um"],
                       measured_z_um=tile["actual"]["z_um"], initial_stable=initial.get("stable"),
                       initial_score_first=initial.get("scores", [None]*2)[0],
                       initial_score_second=initial.get("scores", [None]*2)[1],
                       final_score_first=final["scores"][0], final_score_second=final["scores"][1],
                       final_rms_dn=final["rms_dn"], final_stable=final["stable"],
                       evidence="live logged" if evidence else "recomputed from recovered PNGs",
                       discarded_frame_number=evidence.get("discarded_frame_number") if evidence else None,
                       quality_and_retry_s=tile.get("timings_s", {}).get("pair_quality_and_retry"),
                       png_first=str(paths[0]), png_second=str(paths[1]))
            subset.append(row)
        rows.extend(subset)
        summary.append(dict(objective=mag, fields=len(tiles), exposure_ms=run["plan"]["profile"]["exposure_us"]/1000,
                            first_start_last_end_s=elapsed, sum_attempt_wall_s=sum(a["wall_s"] for a in attempts),
                            median_contiguous_field_cadence_s=cadence["median_s"],
                            mean_contiguous_field_cadence_s=cadence["mean_s"], p95_cadence_s=cadence["p95_s"],
                            suspect_initial=sum(row["initial_stable"] is False for row in subset),
                            missing_initial=sum(row["initial_stable"] is None for row in subset),
                            unstable_final=sum(row["final_stable"] is False for row in subset)))
    csv_rows("frame-pair-audit", rows)
    csv_rows("scan-summary", summary)


def focus():
    records = []
    fig, axes = plt.subplots(2, 2, figsize=(10, 7), layout="constrained")
    for mag, ax in zip((5, 10, 20, 50), axes.flat, strict=True):
        probes = load(f"probe{mag}/run")
        selection = load(f"focus{mag}-selection")["focus_um"]
        for index, (row, selected) in enumerate(zip(probes["rows"], selection, strict=True)):
            z = np.array([item["pose"]["z_um"] for item in row["samples"]])
            scores = np.array([item["score"] for item in row["samples"]])
            delta = z-selected
            line, = ax.plot(delta, scores/scores.max(), "o-", label=f"Site {index+1}")
            peak = int(np.argmax(scores))
            ax.scatter(delta[peak], 1, s=95, facecolors="none", edgecolors=line.get_color())
            for item in row["samples"]:
                records.append(dict(objective=mag, site=row["site"], measured_z_um=item["pose"]["z_um"],
                                    selected_z_um=selected, recorded_score=item["score"]))
        ax.axvline(0, color="0.5", ls=":", lw=1)
        ax.set(title=f"{mag}×", xlabel="Z relative to chosen height (µm)", ylabel="Score / sampled maximum")
        if mag == 5:
            ax.legend(frameon=False)
        ax.grid(alpha=.22)
    fig.suptitle("Focus probes, 2 December 2026\nEvery highest score occurs at a sampled boundary")
    fig.savefig(OUT/"focus-probes.png", dpi=170)
    plt.close(fig)
    csv_rows("focus-probes", records)


def spectral():
    metadata = {row["label"]: row for row in load("filter-summary")["runs"]}
    balanced = load("unfiltered-50x-balanced/result")
    metadata["unfiltered-50x-balanced"] = dict(
        pose=balanced["pose"],
        exposure_us=balanced["metadata"]["exposure_us"],
        gain=balanced["metadata"]["gain"],
    )
    reference = load("filter-contrast")
    series = []
    for label, meta in metadata.items():
        paths = sorted((ARCHIVE/label).glob("rgb_*.png"))
        extras = sorted((ARCHIVE/label).glob("fixed-*.png"))
        for path in [*paths, *extras]:
            rgb = read_image(path)
            is_fixed = path in extras
            for site, (signal, substrate) in enumerate(zip(reference["signals"], reference["substrate"]), 1):
                sx, sy, sw, sh = signal
                bx, by, bw, bh = substrate
                roi = rgb[sy:sy+sh, sx:sx+sw].astype(np.float64)
                background = rgb[by:by+bh, bx:bx+bw].astype(np.float64)
                signal_dn = roi.mean(axis=(0, 1))
                substrate_dn = background.mean(axis=(0, 1))
                delta_dn = signal_dn-substrate_dn
                noise = np.sqrt((roi.var(axis=(0, 1))+background.var(axis=(0, 1)))/2)
                for i, channel in enumerate("RGB"):
                    series.append(dict(label=label, wavelength_nm=meta.get("nm"), site=site, channel=channel,
                                       exposure_ms=300 if is_fixed else meta["exposure_us"]/1000,
                                       gain=200 if is_fixed else meta["gain"], measured_z_um=meta["pose"]["z_um"],
                                       frame=path.name, signal_dn=signal_dn[i], substrate_dn=substrate_dn[i],
                                       contrast_pct=100*delta_dn[i]/substrate_dn[i] if substrate_dn[i] else None,
                                       signed_spatial_cnr=delta_dn[i]/noise[i] if noise[i] else None,
                                       saturation_roi=max((roi[...,i]==255).mean(), (background[...,i]==255).mean())))
    csv_rows("wavelength-rgb-by-frame", series)
    fig, axes = plt.subplots(2, 2, figsize=(11, 6.7), sharex=True, layout="constrained")
    for site, column in enumerate(axes.T, 1):
        for channel, color in zip("RGB", ("#bd363c", "#128354", "#2457af")):
            for index, metric in enumerate(("contrast_pct", "signed_spatial_cnr")):
                all_values, lo, hi = [], [], []
                wavelengths = np.arange(440, 621, 20)
                for nm in wavelengths:
                    candidates = [row for row in series if row["wavelength_nm"] == nm and row["site"] == site
                                  and row["channel"] == channel and row["frame"].startswith("rgb")
                                  and row["exposure_ms"] == (2000 if nm == 480 else 950)]
                    values = [row[metric] for row in candidates if row["substrate_dn"] >= 10 and row[metric] is not None]
                    all_values.append(np.mean(values) if values else np.nan)
                    lo.append(min(values) if values else np.nan)
                    hi.append(max(values) if values else np.nan)
                column[index].plot(wavelengths, all_values, "o-", color=color, label=channel)
                column[index].vlines(wavelengths, lo, hi, color=color, lw=1.5)
                column[index].axhline(0, color="0.65", lw=.7, zorder=-1)
                column[index].grid(alpha=.19)
        column[0].set_title("F1 · operator-identified monolayer" if site == 1 else "F2 · layer unassigned")
        column[0].set_ylabel("Flake vs substrate (%)")
        column[1].set(xlabel="Filter wavelength (nm)", ylabel="Signed spatial CNR")
        column[1].set_xticks(np.arange(440, 621, 20))
    axes[0, 0].legend(frameon=False, loc="lower left")
    fig.suptitle("50× fixed-Z filter series at 626.15 µm\n"
                 "Three saved frames per setting · 2 s at 480 nm, 950 ms elsewhere · display floor 10 DN")
    fig.savefig(OUT/"wavelength-contrast.png", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    cv2.setNumThreads(3)
    audit_rasters()
    focus()
    spectral()


