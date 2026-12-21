"""Replay the 30-second broadband bursts on registered layer masks."""

import json

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.layer_profiles import masks_from_archive, ref_data
from flakefinder.history import history_path
from flakefinder.imaging.images import read_image


def load(path):
    return json.loads(path.read_bytes())


def native_average(files):
    total = read_image(files[0]).astype(np.float64)
    for path in files[1:]:
        total += read_image(path)
    return (total / len(files)).astype(np.float32)


def summarize(path, masks, dark=0):
    files = sorted(path.parent.glob("frame-*.tif"))
    patches = []
    for frame in files:
        image = read_image(frame)
        patches.append([image[mask].astype(np.float32) - (dark[mask] if np.ndim(dark) else dark) for mask in masks])
    levels = [np.stack(layer) for layer in zip(*patches, strict=True)]
    all_means = np.array([layer.mean((0, 1)) for layer in levels])
    first_means = np.array([layer[:5].mean((0, 1)) for layer in levels])
    return len(files), 100*(all_means/all_means[0]-1), 100*(first_means/first_means[0]-1)


def annotated_inputs(history):
    site, records = ref_data(history / "2026-12-15")
    reference = read_image(records[1.2][1][0])
    truth, evidence = masks_from_archive(history / "2026-12-15", reference.shape[:2])
    x, y, w, h = evidence["boxes"]["0L"]
    truth[y:y+h, x:x+w] = 0

    def gradient(image):
        red = image[..., 0].astype(np.float32)
        return abs(cv2.GaussianBlur(red, (0, 0), 1.) - cv2.GaussianBlur(red, (0, 0), 7.))

    for path in sorted(site.glob("*/high-snr/burst.json")):
        record = load(path)
        x, y, w, h = record["roi_xywh"]
        ref = gradient(reference[y:y+h, x:x+w])
        first = gradient(read_image(path.parent / "frame-000001.tif"))
        window = cv2.createHanningWindow((w, h), cv2.CV_32F)
        (dx, dy), score = cv2.phaseCorrelate(ref, first, window)
        if score < .25 or np.hypot(dx, dy) > 4:
            raise ValueError(f"Unverified burst registration at {path}")
        local = truth[y:y+h, x:x+w]
        local = cv2.warpAffine(local, np.float32([[1, 0, dx], [0, 1, dy]]), (w, h),
                               flags=cv2.INTER_NEAREST, borderValue=255)
        masks = [distance_transform_edt(local == layer) > 3 for layer in (0, 1, 2)]
        iris = record["context"]["optics"]["aperture_mm"]
        crop_to_reference = np.array([[1., 0., x-dx], [0., 1., y-dy], [0., 0., 1.]])
        yield iris, path, masks, crop_to_reference


def annotated_bursts(history):
    for iris, path, masks, _ in annotated_inputs(history):
        yield f"Dec 15 · {iris:g} mm", summarize(path, masks)


def verified_bursts(history, dec16):
    from pathlib import Path

    campaign = Path("2026-12-16/research/winter-2026")
    site = next(history_path(history, campaign / "layers").glob("verified-mono-*"))
    mask = np.load(next(history_path(history, campaign / "reviews").glob("offline-*/independent-mask.npy")),
                   allow_pickle=False)
    review = load(dec16 / "separate-monolayer.json")
    shifts = {review["mask_reference_iris_mm"]: (0, 0)}
    shifts.update({a["iris_mm"]: a["shift_px"] for a in review["alignment"] if a["status"] == "registered"})
    calibration = history / "2026-12-16/Calibration"
    if not calibration.is_dir():
        calibration = history / campaign
    darks = {}
    for path in calibration.glob("high-snr*/burst.json"):
        journal = load(path)
        label = journal["context"].get("illumination", "")
        if "matched light " in label:
            darks[label.split("matched light ")[-1]] = (path, journal)
    for path in sorted(site.glob("*/high-snr/burst.json")):
        record = load(path)
        iris = record["context"]["optics"]["aperture_mm"]
        x, y, w, h = record["roi_xywh"]
        dx, dy = shifts[iris]
        moved = cv2.warpAffine(mask, np.float32([[1, 0, dx], [0, 1, dy]]), mask.shape[::-1],
                               flags=cv2.INTER_NEAREST, borderValue=255)[y:y+h, x:x+w]
        masks = [distance_transform_edt(moved == layer) > 2 for layer in (0, 1)]
        dark_path, dark_record = darks[f"layers/{site.name}/{path.parent.parent.name}/high-snr"]
        keys = ("exposure_us", "gain", "white_balance_rgb", "processing", "sensor_mode_code", "frame_wh", "trigger_mode")
        light = record["context"]["reference_metadata"]["recorded_camera_profile"]
        profiles = [json.loads(line)["metadata"]["recorded_camera_profile"]
                    for line in dark_path.with_name("frames.jsonl").read_text().splitlines()]
        if (not profiles or dark_record["roi_xywh"] != record["roi_xywh"]
                or any(any(item[k] != light[k] for k in keys) for item in profiles)):
            raise ValueError(f"Unmatched dark burst for {path}")
        with np.load(dark_path.parent / dark_record["moments"]) as moments:
            dark = moments["unconditional_mean_dn"]
        yield f"Dec 16 · {iris:g} mm", summarize(path, masks, dark)
