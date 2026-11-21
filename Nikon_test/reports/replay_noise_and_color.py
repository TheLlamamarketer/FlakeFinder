"""Offline focus replay with synthetic RGB perturbations and saved 50x crops."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from Nikon_test.calibration.focus import estimate_focus, tenengrad
from Nikon_test.calibration.focus_experiment import log_energy


NOISE_LEVELS = (0, 2, 5, 10)
CHANNELS = "RGB"
SYNTHETIC_SEEDS = 12
LATERAL_PX = ((1.25, -0.75), (0., 0.), (-1.25, 0.75))


def add_noise(image, noise, rng):
    if noise == 0:
        return image
    return np.clip(np.rint(image + rng.normal(0, noise, image.shape)), 0, 255).astype(np.uint8)


def focus_scores(image):
    return {
        "log_1": log_energy(image, 1.),
        "log_1_5": log_energy(image, 1.5),
        "log_2": log_energy(image, 2.),
        "tenengrad": tenengrad(image),
        **{f"log_1_5_{c}": log_energy(image[..., i], 1.5) for i, c in enumerate(CHANNELS)},
    }


def fit_stack(z, targets, measurements):
    peaks = {}
    for metric in measurements[0]:
        fit = estimate_focus(z, [m[metric] for m in measurements], sample_groups=targets)
        peaks[metric] = {key: fit[key] for key in ("accepted", "z_um", "flags", "prominence")}
    channels = [peaks[f"log_1_5_{c}"]["z_um"] for c in CHANNELS if peaks[f"log_1_5_{c}"]["accepted"]]
    peaks["channel_median"] = {
        "accepted": len(channels) == 3,
        "z_um": float(np.median(channels)) if len(channels) == 3 else None,
        "flags": [] if len(channels) == 3 else ["channel_fit_rejected"],
    }
    return peaks


def edge_shift(image):
    """Estimate displacement of gradient magnitude in R/B relative to G."""
    window = cv2.createHanningWindow(image.shape[:2][::-1], cv2.CV_32F)
    edges = []
    for band in cv2.split(image.astype(np.float32)):
        smoothed = cv2.GaussianBlur(band, (0, 0), 1.2)
        gx = cv2.Sobel(smoothed, cv2.CV_32F, 1, 0)
        gy = cv2.Sobel(smoothed, cv2.CV_32F, 0, 1)
        edges.append(cv2.magnitude(gx, gy))
    result = {}
    for i in (0, 2):
        shift, response = cv2.phaseCorrelate(edges[1].copy(), edges[i].copy(), window)
        result[CHANNELS[i]] = {"xy_px": shift, "response": response}
    return result


def synthetic_scene():
    canvas = np.zeros((192, 192), np.uint8)
    # Antialiased rounded cross with an off-axis mark to break symmetry.
    cv2.line(canvas, (42, 96), (150, 96), 255, 14, cv2.LINE_AA)
    cv2.line(canvas, (96, 42), (96, 150), 255, 14, cv2.LINE_AA)
    cv2.circle(canvas, (128, 67), 5, 255, -1, cv2.LINE_AA)
    return canvas.astype(np.float32) / 255


def simulated_frame(scene, z, channel_focus, shifts, contrast=(54, 30, 18)):
    bands = []
    for best_z, (dx, dy), level in zip(channel_focus, shifts, contrast):
        sigma = float(np.hypot(.65, 1.6 * (z - best_z)))
        blurred = cv2.GaussianBlur(scene, (0, 0), sigma)
        bands.append(32 + level * cv2.warpAffine(blurred, np.float32([[1, 0, dx], [0, 1, dy]]),
                                                    scene.shape[::-1]))
    return np.rint(np.stack(bands, axis=-1)).astype(np.uint8)


def run_synthetic():
    scene = synthetic_scene()
    nominal_z = .07
    group_z = np.round(np.arange(-1.0, 1.01, .2), 2)
    z = np.repeat(group_z, 2)
    scenarios = {
        "aligned": ((nominal_z,) * 3, ((0., 0.),) * 3),
        "axial_and_lateral": ((nominal_z - .35, nominal_z, nominal_z + .35), LATERAL_PX),
    }
    trials = []
    for scenario, (focus, shifts) in scenarios.items():
        clean = [simulated_frame(scene, height, focus, shifts) for height in group_z]
        for noise in NOISE_LEVELS:
            for seed in range(SYNTHETIC_SEEDS if noise else 1):
                rng = np.random.default_rng(seed)
                scores = [focus_scores(add_noise(image, noise, rng)) for image in clean for _ in range(2)]
                center = add_noise(simulated_frame(scene, nominal_z, focus, shifts), noise, rng)
                trials.append({"scenario": scenario, "noise_sd_dn": noise, "seed": seed,
                               "nominal_z_um": nominal_z, "true_rgb_z_um": dict(zip(CHANNELS, focus)),
                               "true_rgb_shift_px": dict(zip(CHANNELS, shifts)),
                               "fits": fit_stack(z, z, scores), "shift_estimate": edge_shift(center)})
    return trials


def read_rgb(path):
    with Image.open(path) as image:
        if image.mode != "RGB":
            raise ValueError(f"Expected RGB pixels in {path}")
        return np.asarray(image)


def run_real(directory):
    by_sweep = defaultdict(list)
    with (directory / "cross_crops.csv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            if row["phase"] in ("forward", "reverse"):
                by_sweep[row["site"], row["phase"]].append(row)
    if not by_sweep:
        raise ValueError("The crop archive has no forward/reverse sweeps")
    rng = np.random.default_rng(20261120)
    trials = []
    for (site, phase), rows in sorted(by_sweep.items()):
        z = [float(row["z_um"]) for row in rows]
        targets = [float(row["target_um"]) for row in rows]
        measurements = defaultdict(list)
        for row in rows:
            image = read_rgb(directory / row["crop"])
            for noise in NOISE_LEVELS:
                measurements[noise].append(focus_scores(add_noise(image, noise, rng)))
        for noise, scores in measurements.items():
            trials.append({"site": site, "phase": phase, "noise_sd_dn": noise, "frames": len(rows),
                           "fits": fit_stack(z, targets, scores)})
    run = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    shifts = {}
    for site in run["sites"]:
        if site["status"] == "accepted":
            image = read_rgb(directory / site["image"])
            y, x = np.array(image.shape[:2]) // 2
            shifts[site["id"]] = edge_shift(image[y-256:y+256, x-256:x+256])
    return {"focus_trials": trials, "verification_image_shifts": shifts,
            "source_run_started_utc": run["started_utc"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fast_grid", type=Path)
    parser.add_argument("output", type=Path, help="New JSON output path")
    args = parser.parse_args()
    evidence = {
        "synthetic": run_synthetic(),
        "real_fast_grid": run_real(args.fast_grid),
        "noise_model": "Independent additive Gaussian per channel and pixel, in 8-bit digital levels (DN)",
        "focus_method": "Repository LoG and Tenengrad scores with unchanged peak fitter",
    }
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
