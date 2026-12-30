"""Evaluate measured focus sweeps offline. No hardware entry points."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d

from flakefinder.replay import Recording
from flakefinder.imaging.focus_evaluation import measures, peaks
from flakefinder.imaging.images import gray
from flakefinder.analysis.focus_comparison import write_report
from flakefinder.imaging.log_backends import grayscale_energy
from flakefinder.analysis.stack_io import normalize_shape
from flakefinder.analysis.autofocus_benchmark import rois, apply_roi
from flakefinder.analysis.focus_metric_replay import orient, edge_geometry, gradient_peak


def feature_metric(run, seed, feature):
    if feature == "cross":
        bands = {name: (box, mask) for name, box, mask in rois(seed)}
        if "edge_band" in bands:
            box, mask = bands["edge_band"]
            def cross(image):
                crop = apply_roi(gray(image), box)
                from flakefinder.analysis.autofocus_benchmark import log_map
                return float(np.mean(log_map(crop, 1)[mask]))
            return cross
    if feature == "chip-edge":
        side = run.journal.parent.name.split("_")[0]
        if side in ("left", "right", "top", "bottom") and seed.ndim == 3:
            _, x, mx, my, _ = edge_geometry(orient(seed, side))
            def edge(image):
                aligned = orient(image, side).astype(np.float32)
                profile = np.median(cv2.remap(aligned, mx, my, cv2.INTER_LINEAR), axis=0)
                derivative = gaussian_filter1d(profile @ [.299, .587, .114], 1., order=1)
                return gradient_peak(x, derivative)[0]
            return edge


def evaluate(path, feature=None, seed=0):
    run = Recording(path)
    doc = run.document
    feature = feature or doc.get("target_type", "unknown")
    primary = [f for f in run.frames if not f.record.get("path") or f.reference == f.record["path"]]
    header = dict(objective=run.objective, aperture_mm=(doc.get("optics") or {}).get("aperture_mm"),
                  feature=feature, status=run.status, error=run.error, frames=len(primary))
    if run.status != "complete" or not run.frames:
        return dict(header, rejection="incomplete_acquisition", results=[])
    if not str(doc.get("readback_units")).startswith(("um,", "µm,")) or len({f.record.get("site") for f in run.frames}) != 1:
        return dict(header, rejection="unknown_units_or_multiple_sites", results=[])
    groups = defaultdict(list)
    rng = np.random.default_rng(seed)
    signature = None
    for entry in primary:
        capture = run.capture(entry.index)
        frame, image = capture.exposure, capture.pixels
        if capture.unavailable or frame.z_um is None:
            return dict(header, rejection=capture.unavailable or "missing_readback", results=[])
        current = (image.shape, image.dtype, normalize_shape(frame.metadata), frame.metadata.get("recorded_camera_profile"))
        if signature is None:
            signature = current
            special = feature_metric(run, image, feature)
            h, w = image.shape[:2]
            yy, xx = np.ogrid[:h, :w]
            spot = (xx-w*.25)**2 + (yy-h*.25)**2 < (.04*min(h, w))**2
        if current != signature:
            return dict(header, rejection="camera_or_geometry_changed", results=[])
        start = perf_counter()
        values = dict(measures(image))
        if special:
            values[feature] = special(image)
        g = gray(image)
        scale = np.iinfo(image.dtype).max
        values["noise"] = grayscale_energy(g + rng.normal(0, scale/255, g.shape).astype(np.float32), 1)
        dirty = g.copy()
        dirty[spot] = 0
        values["spot"] = grayscale_energy(dirty, 1)
        groups[frame.record.get("direction", "unknown")].append(
            (frame.z_um, values, perf_counter()-start, frame.index, float(np.mean(image == scale)), frame.record.get("target_um", frame.z_um)))
    results = []
    for direction, rows in groups.items():
        for metric in rows[0][1]:
            variants = [(1, 0)]
            if metric in ("log1", "tenengrad", "regional_median"):
                variants += [(2, 0), (2, 1), (3, 0), (3, 1), (3, 2)]
            for stride, phase in variants:
                positions = sorted({r[5] for r in rows})[phase::stride]
                samples = [r for r in rows if r[5] in positions]
                if not samples:
                    continue
                for result in peaks([r[0] for r in samples], [r[1][metric] for r in samples], targets=[r[5] for r in samples]):
                    results.append(dict(result, direction=direction, metric=metric, stride=stride, phase=phase,
                                        indices=[r[3] for r in samples], clipped=max(r[4] for r in samples),
                                        batch_s=sum(r[2] for r in samples)))
    return dict(header, results=results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Local archive root")
    parser.add_argument("selection", type=Path, help="CSV with relative path and optional feature")
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    import csv
    from flakefinder.datasets import relative
    runs = []
    with args.selection.open(encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            path = args.root / relative(row["path"])
            try:
                result = evaluate(path, row.get("feature") or None)
            except (OSError, ValueError, KeyError, cv2.error) as exc:
                result = dict(results=[], rejection=str(exc))
            reference = float(row["operator_um"]) if row.get("operator_um") else None
            runs.append(dict(path=row["path"], operator_um=reference, **result))
    write_report(runs, args.output)
    print(f"{sum(bool(d['results']) for d in runs)} scored / {len(runs)} journals")
    return int(any(d.get("rejection") and d.get("status") != "failed" for d in runs))


if __name__ == "__main__":
    raise SystemExit(main())
