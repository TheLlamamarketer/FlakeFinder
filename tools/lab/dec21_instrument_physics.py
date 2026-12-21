"""Replay the camera and illumination controls on the archived WSe2 terrace."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.history import history_path
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from tools.lab.dec21_50x_contrast import register
from tools.lab.dec21_color_physics import integrated_bands, read_csv, reflectance


def load(path):
    return json.loads(path.read_bytes())


def measure(image, masks):
    values = np.array([image[mask].mean(0) for mask in masks])
    clipped = np.array([(image[mask] >= 255).mean(0) for mask in masks])
    return values, clipped


def rows_for(case, iris, exposure, z, values, clipped):
    return [dict(case=case, iris_mm=iris, exposure_ms=exposure, z_um=z, layer=layer,
                 channel=channel, mean_dn=values[layer, c], oxide_dn=values[0, c],
                 contrast_pct=100*(values[layer, c]/values[0, c]-1),
                 max_roi_clip_fraction=max(clipped[layer, c], clipped[0, c]))
            for layer in (1, 2) for c, channel in enumerate("RGB")]


def aperture_sweeps(history, image, labels):
    clean = distance_transform_edt(~np.isin(labels, (3, 4, 5))) > 25
    masks = [(distance_transform_edt(labels == layer) > 13) & clean for layer in range(3)]
    source = np.rint(image).astype(np.uint8)
    rows, proofs = [], {}
    for kind in ("layers/multilayer-aperture", "diffraction/multilayer-boundary"):
        root = history_path(history, f"2026-12-11/research/2026-12-11/{kind}")
        for result in sorted(root.glob("*/result.json")):
            record = load(result)
            iris = record["context"]["optics"]["aperture_mm"]
            if iris == 4:
                # The earlier audit established saturation of 95% of the central green crop.
                continue
            folder = root / record["product_path"]
            journal = folder / ("stack.json" if kind.startswith("diffraction") else "frames.json")
            frames = load(journal)["frames"]
            focus = record["reference_focus_um"]
            closest = min(frames, key=lambda row: abs(row.get("z_um", focus)-focus))
            anchor = read_image(folder / (closest.get("full_frame_path") or closest["path"]))
            proof = register_views(source, anchor, np.full(source.shape[:2], 255, np.uint8), {}, exclude_bottom=0)
            if (not proof or proof["inliers"] < 15 or proof["inlier_rmse_target_px"] > 1.5
                    or not .97 <= proof["pixel_scale_relative_to_reference"] <= 1.03):
                raise ValueError(f"Unverified aperture registration in {folder}: {proof}")
            proofs[result.parent.name] = proof | {"best_focus_um": focus}
            moved = [cv2.warpAffine(mask.astype(np.uint8), np.asarray(proof["matrix_reference_to_target"]),
                                    anchor.shape[1::-1], flags=cv2.INTER_NEAREST).astype(bool) for mask in masks]
            for frame in frames:
                profile = frame["metadata"]["recorded_camera_profile"]
                if profile["processing"]["scene"] != 80 or profile["gain"] != 200 or profile["white_balance_rgb"] != [234, 100, 73]:
                    raise ValueError(f"Unexpected camera profile in {journal}")
                array = read_image(folder / (frame.get("full_frame_path") or frame["path"]))
                signal, clip = measure(array, moved)
                rows.extend(rows_for(result.parent.name, iris, profile["exposure_us"]/1000,
                                     frame.get("z_um", focus), signal, clip))
    return rows, proofs, masks


def exposure_sweep(history, results, masks):
    manifest = load(results / "broadband-average-50x.json")
    x0, y0, x1, y1 = manifest["crop_xyxy"]
    rows = []
    for frame in manifest["frames"]:
        dx, dy = frame["applied_integer_shift"]
        image = read_image(history / frame["path"])[y0+dy:y1+dy, x0+dx:x1+dx]
        signal, clip = measure(image, masks)
        path = Path(frame["path"])
        rows.extend(rows_for(path.parents[1].name, 2.4, frame["exposure_us"]/1000, None, signal, clip))
    return rows


def white_balance(dec16):
    inputs = [r for r in read_csv(dec16 / "terrace-contrasts.csv")
              if r["source"].endswith("185334_292080_353258") and float(r["exposure_ms"]) == 145]
    regions = ("0L", "1L eroded mask", "2L eroded mask")
    lookup = {name: [r for r in inputs if r["region"] == name] for name in regions}
    baseline = (246, 100, 195)
    blocks = list(zip(*(lookup[name] for name in regions), strict=True))
    reference = np.array([json.loads(r["rgb_dn"]) for r in blocks[0]])
    rows = []
    for block in blocks:
        wb = tuple(json.loads(block[0]["wb_rgb"]))
        if any(tuple(json.loads(r["wb_rgb"])) != wb for r in block):
            raise ValueError("Unpaired WB controls")
        observed = np.array([json.loads(r["rgb_dn"]) for r in block])
        oxide_factor = observed[0] / reference[0]
        predicted = reference * oxide_factor
        clip = np.array([json.loads(r["clipped_rgb_fraction"]) for r in block])
        for axis, offset in (("R", 0), ("B", 2)):
            other = 2 if offset == 0 else 0
            if wb[other] != baseline[other]:
                continue
            for layer in (1, 2):
                rows.append(dict(wb_channel=axis, code=wb[offset], layer=layer,
                                 oxide_scale=oxide_factor[offset],
                                 contrast_pct=100*(observed[layer, offset]/observed[0, offset]-1),
                                 diagonal_residual_dn=observed[layer, offset]-predicted[layer, offset],
                                 clipped=max(clip[layer, offset], clip[0, offset]) > .001))
    return rows


def angular(response, bands):
    rates = {(int(r["band"][:-2]), r["channel"]): float(r["substrate_rate_dn_per_ms"])
             for r in response if r["region"] == "1L" and r["band"].endswith("nm")}
    wave = np.arange(430, 631)
    reference = integrated_bands(reflectance(wave, 90, .35), wave, bands)
    # Infer a throughput proxy by dividing the oxide signal by its baseline modeled reflectance.
    # Reuse the same proxy at each cone angle and integrate sample/oxide intensities separately.
    throughput = np.array([[rates[band, c] for c in "RGB"] for band in bands]) / reference[:, :1]
    rows = []
    for na in np.linspace(0, .50, 11):
        bands_r = integrated_bands(reflectance(wave, 90, na), wave, bands)
        p = throughput.T @ bands_r
        c = 100*(p[:, 1:]/p[:, :1]-1)
        rows.extend(dict(disk_na=na, layer=n, channel=channel, contrast_pct=c[i, n-1])
                    for n in (1, 2) for i, channel in enumerate("RGB"))
    return rows


def plot(out, aperture, proofs, exposure, wb, model):
    plt = pyplot()
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 7.5), layout="constrained")
    for n, color in ((1, "C0"), (2, "C1")):
        for iris, shape in ((2.4, "o"), (8.5, "s")):
            sweep = [r for r in aperture if r["layer"] == n and r["channel"] == "R" and r["iris_mm"] == iris
                     and r["max_roi_clip_fraction"] <= .001]
            axes[0, 0].scatter([r["z_um"] for r in sweep], [r["contrast_pct"] for r in sweep],
                               s=13, marker=shape, color=color, label=f"{n}L · {iris:g} mm")
            if not sweep:
                raise ValueError(f"No valid red aperture samples for {iris}, {n}L")
            focus = proofs[sweep[0]["case"]]["best_focus_um"]
            best = min(sweep, key=lambda row: abs(row["z_um"]-focus))
            axes[0, 0].scatter(best["z_um"], best["contrast_pct"], facecolor="none", edgecolor=color,
                               marker=shape, s=90)
        exp = [r for r in exposure if r["layer"] == n and r["channel"] == "R" and r["max_roi_clip_fraction"] <= .001]
        axes[0, 1].scatter([r["exposure_ms"] for r in exp], [r["contrast_pct"] for r in exp],
                           alpha=.65, s=13, color=color, label=f"{n}L")
        for channel, shape in (("R", "o"), ("B", "s")):
            for row in (r for r in wb if r["wb_channel"] == channel and r["layer"] == n):
                axes[1, 0].scatter(row["oxide_scale"], row["diagonal_residual_dn"], s=25, color=color,
                                   marker="x" if row["clipped"] else shape)
        m = [r for r in model if r["layer"] == n and r["channel"] == "R"]
        axes[1, 1].plot([r["disk_na"] for r in m], [r["contrast_pct"] for r in m],
                        color=color, label=f"{n}L planar model")
    axes[0, 0].set(title="50× iris test · same exposure/WB", xlabel="Recorded focus height (µm)",
                   ylabel="Red contrast (%)")
    axes[0, 0].legend(frameon=False, ncols=2, fontsize=8, loc="upper center", bbox_to_anchor=(.5, .76))
    axes[0, 1].set(title="50× exposure sweep · 2.4 mm iris", xlabel="Exposure (ms)", ylabel="Red contrast (%)")
    axes[0, 1].legend(frameon=False)
    axes[1, 0].set(title="White-balance transfer from oxide",
                   xlabel="Gain measured on oxide · ○ red, □ blue, × clipped", ylabel="Observed minus gain-only (DN)")
    axes[1, 0].axhline(0, color="0.7", linewidth=.7)
    axes[1, 1].set(title="Angle-only model · fixed spectrum and stack",
                   xlabel="Assumed illumination NA", ylabel="Red contrast (%)")
    axes[1, 1].legend(frameon=False)
    for axis in axes.flat:
        axis.grid(alpha=.2)
    fig.suptitle("WSe₂ contrast · camera controls and illumination geometry")
    fig.savefig(out / "instrument-physics-50x.png", dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("dec16_results", type=Path)
    parser.add_argument("dec17_results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output
    image = read_image(out / "broadband-average-50x.png").astype(np.float32)/257
    labels, _ = register(args.history, image)
    aperture, proofs, masks = aperture_sweeps(args.history, image, labels)
    exposure = exposure_sweep(args.history, out, masks)
    wb = white_balance(args.dec16_results)
    bands = (440, 460, 480, 500, 520, 560, 600, 620)
    model = angular(read_csv(args.dec17_results / "spectra.csv"), bands)
    for name, rows in (("aperture", aperture), ("exposure", exposure), ("white-balance", wb), ("angular-model", model)):
        write_rows(out / f"physics-{name}.csv", rows)
    write_json(out / "physics-aperture-registration.json", proofs)
    plot(out, aperture, proofs, exposure, wb, model)


if __name__ == "__main__":
    main()
