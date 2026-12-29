"""Offline audit of fixed-ROI stacks. No stage targets or motion commands."""

import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np

from flakefinder.analysis.stack_io import image_path, normalize_shape
from flakefinder.imaging.focus import estimate_focus, score
from flakefinder.imaging.images import read_image
from flakefinder.imaging.log_backends import grayscale_energy


def replay_stack(manifest, *, metric="log", sigma_px=1.0, stride=1):
    """Score each retained ROI once. Fit directions and sparse phases separately."""
    path = Path(manifest)
    doc = json.loads(path.read_bytes())
    if str(doc.get("readback_units")).split(",")[0].strip() not in ("um", "\u00b5m"):
        raise ValueError("Measured Z units must be recorded in micrometres")
    if type(stride) is not int or stride < 1:
        raise ValueError("Expected a positive integer stride")
    if metric == "log" and (not np.isfinite(sigma_px) or sigma_px <= 0):
        raise ValueError("Invalid LoG scale")
    if not doc.get("frames"):
        raise ValueError("No saved frames")
    groups = defaultdict(list)
    signature = None
    roi = doc.get("roi_xywh")
    sites = {row.get("site") for row in doc["frames"]}
    if len(sites) > 1:
        raise ValueError("A stack must contain one site")
    for row in doc["frames"]:
        source = image_path(path.parent, row["path"])
        pixels = read_image(source)
        geometry = [row[k] for k in ("roi_x", "roi_y", "roi_w", "roi_h")] if "roi_x" in row else roi
        if geometry and list(pixels.shape[1::-1]) != geometry[2:]:
            raise ValueError(f"{source}: crop dimensions disagree with journal")
        metadata = row.get("metadata") or {}
        profile = metadata.get("recorded_camera_profile") or {}
        if not np.isfinite([float(row["z_um"]), float(row["target_um"])]).all():
            raise ValueError("Nonfinite stack position")
        settings = (geometry, pixels.shape, pixels.dtype, normalize_shape(metadata),
                    profile.get("processing"), profile.get("white_balance_rgb"))
        if signature is not None and settings != signature:
            raise ValueError(f"{source}: incompatible camera settings or crop")
        signature = settings
        value = grayscale_energy(pixels, sigma_px) if metric == "log" else score(pixels, metric)
        limit = np.iinfo(pixels.dtype).max
        groups[row.get("direction", "sweep")].append(dict(
            image=source.relative_to(path.parent).as_posix(), z_um=float(row["z_um"]),
            target_um=float(row["target_um"]), score=value,
            clipped_fraction=float(np.mean(pixels == limit)),
            constant=bool(np.all(pixels == pixels[0, 0])),
            frame_number=row.get("frame_number"), exposure_us=metadata.get("exposure_us"),
            gain=metadata.get("gain"), scene=profile.get("processing", {}).get("scene")))

    results = []
    for direction, frames in groups.items():
        targets = list(dict.fromkeys(f["target_um"] for f in frames))
        for phase in range(min(stride, len(targets))):
            selected = set(targets[phase::stride])
            samples = [f for f in frames if f["target_um"] in selected]
            fit = estimate_focus([f["z_um"] for f in samples], [f["score"] for f in samples],
                                 sample_groups=[f["target_um"] for f in samples], require_five=True)
            reasons = list(fit["flags"])
            if doc.get("status") != "complete":
                reasons.append("incomplete_stack")
            if all(f["constant"] for f in samples):
                reasons.append("blank_stack")
            if any(f["constant"] for f in samples) and "blank_stack" not in reasons:
                reasons.append("blank_frame")
            if any(f["clipped_fraction"] for f in samples):
                reasons.append("clipping_review")
            results.append(dict(direction=direction, phase=phase, fit=fit, reasons=reasons,
                                usable=fit["accepted"] and not reasons, frames=samples))
    return dict(manifest=str(path), objective=doc.get("objective"), roi_xywh=geometry,
                optics=doc.get("optics"), status=doc.get("status"), site=next(iter(sites)),
                metric=metric, sigma_px=sigma_px if metric == "log" else None,
                stride=stride, sweeps=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--stride", type=int, default=1)
    parser.add_argument("--metric", default="log", choices=("log", "tenengrad", "brenner", "laplacian"))
    parser.add_argument("--sigma-px", type=float, default=1.0)
    print(json.dumps(replay_stack(**vars(parser.parse_args())), indent=2, allow_nan=False))
