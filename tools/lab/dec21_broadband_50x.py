"""Pool registered broadband images of the December 17 WSe2 terrace."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from flakefinder.history import history_path
from flakefinder.imaging.images import read_image, write_json, write_png


Y0, Y1, X0, X1 = 380, 1420, 850, 1980
VISITS = ("151031_619455_ecb0ae", "153524_184053_7dcf89")


def load(path):
    return json.loads(path.read_bytes())


def entries(history):
    for visit in VISITS:
        run = history_path(history, f"2026-12-17/local/research/winter-2026/filter_reflectance_50x_20261217_{visit}")
        record = load(run / "run.json")
        if (record["specimen"] != "wse2-chip" or record["objective_operator_confirmed"] != 50
                or record["optics"]["aperture_mm"] != 2.4):
            raise ValueError(f"Unexpected specimen or optics at {run}")
        for path in sorted(run.glob("unfiltered-*/light-wb0-*/capture.json")):
            group = load(path)
            if not 20000 <= group["exposure_us"] <= 40000:
                # This also excludes the resumed visit's filtered first reference.
                continue
            for frame in group["frames"]:
                yield visit, path.parent.parent / frame["file"], frame["metadata"]


def texture(image):
    red = image[Y0:Y1, X0:X1, 0].astype(np.float32)
    return abs(cv2.GaussianBlur(red, (0, 0), 1.) - cv2.GaussianBlur(red, (0, 0), 7.))


def oxide_level(pixels):
    # A clean area next to the flake, in the coordinates of the published crop.
    return np.median(pixels[620:680, 1010:1080], axis=(0, 1))


def oxide_noise(delta):
    patch = delta[620:680, 1010:1080]
    return patch.std((0, 1), ddof=1)


def replay(history, output):
    candidates = list(entries(history))
    anchor_entry = next(item for item in candidates if item[0] == VISITS[0]
                        and item[2]["exposure_us"] == 30000 and "unfiltered-end" in item[1].as_posix())
    anchor_image = read_image(anchor_entry[1])
    anchor_profile = anchor_entry[2]["recorded_camera_profile"]
    keys = ("gain", "white_balance_rgb", "processing", "sensor_mode_code", "frame_wh", "trigger_mode")
    anchor_crop = anchor_image[Y0:Y1, X0:X1]
    anchor_oxide = oxide_level(anchor_crop)
    anchor_texture = texture(anchor_image)
    window = cv2.createHanningWindow(anchor_texture.shape[::-1], cv2.CV_32F)
    sums = np.zeros((2, *anchor_crop.shape), dtype=np.float64)
    weights = np.zeros_like(sums)
    records, repeat_frames = [], []
    for visit, path, metadata in candidates:
        profile = metadata["recorded_camera_profile"]
        if any(profile[k] != anchor_profile[k] for k in keys):
            raise ValueError(f"Camera profile changed at {path}")
        image = read_image(path)
        shift, score = cv2.phaseCorrelate(anchor_texture.copy(), texture(image), window)
        if score < .8 or np.linalg.norm(shift) > 10:
            raise ValueError(f"Registration failed at {path}: {shift}, {score:g}")
        dx, dy = np.rint(shift).astype(int)
        # Integer translation preserves native samples and avoids interpolation blur.
        crop = image[Y0+dy:Y1+dy, X0+dx:X1+dx]
        level = oxide_level(crop)
        if np.any(level < 12) or np.any(abs(level/level[1] - anchor_oxide/anchor_oxide[1]) > .12):
            raise ValueError(f"Incompatible broadband oxide signal at {path}")
        normalized = crop * (anchor_oxide / level)
        usable = crop < 250
        weight = float(level[1])
        parity = len(records) % 2
        sums[parity] += normalized * weight * usable
        weights[parity] += weight * usable
        if ("unfiltered-end" in path.as_posix() and visit == VISITS[0] and metadata["exposure_us"] == 30000):
            repeat_frames.append(normalized)
        records.append(dict(path=path.relative_to(history).as_posix(), exposure_us=metadata["exposure_us"],
                            subpixel_shift=shift, applied_integer_shift=[int(dx), int(dy)],
                            phase_response=score, oxide_rgb_dn=level.tolist(), weight=weight))
    common = weights.sum(axis=0)
    fallback = anchor_crop.astype(np.float64)
    merged = np.divide(sums.sum(axis=0), common, out=fallback, where=common > 0)
    halves = np.divide(sums, weights, out=np.zeros_like(sums), where=weights > 0)
    if not (weights[:, 620:680, 1010:1080] > 0).all():
        raise ValueError("The oxide noise test requires valid pixels in both halves")
    first, second, *_ = repeat_frames
    pair_noise = oxide_noise(first-second) / np.sqrt(2)
    pool_noise = oxide_noise(halves[0]-halves[1]) / 2
    write_png(output / "broadband-average-50x.png", np.rint(np.clip(merged, 0, 255)*257).astype(np.uint16))
    write_json(output / "broadband-average-50x.json",
               dict(crop_xyxy=[X0, Y0, X1, Y1], objective=50, aperture_mm=2.4,
                    anchor=anchor_entry[1].relative_to(history).as_posix(),
                    fallback_channel_samples=int(np.count_nonzero(common == 0)),
                    oxide_noise_single_rgb_dn=pair_noise.tolist(), oxide_noise_pool_rgb_dn=pool_noise.tolist(),
                    frames=records))
    print("Pooled images:", len(records), "oxide noise DN", pair_noise.round(3), "to", pool_noise.round(3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    replay(args.history, args.output)


if __name__ == "__main__":
    main()
