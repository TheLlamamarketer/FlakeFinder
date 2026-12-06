"""Bounded-memory stack analysis and per-cross measurements."""

from dataclasses import asdict
import json
from pathlib import Path

import numpy as np

from flakefinder.calibration.crosses import CrossTracker, detect_crosses
from flakefinder.imaging.focus import estimate_focus, score
from flakefinder.calibration.geometry import fit_grid, fit_plane
from flakefinder.imaging.images import read_image, write_json, write_tiff


class StackAnalyzer:
    def __init__(self, reference, objective, crosses=None):
        self.objective = objective
        self.crosses = detect_crosses(reference, objective) if crosses is None else crosses
        self.tracker = CrossTracker(reference, self.crosses, objective.tracking_radius_px,
                                    objective.tracking_threshold)
        self.rows = [[] for _ in self.crosses]
        self.best = [None for _ in self.crosses]
        self.frame_count = 0
        self.image_shape = reference.shape

    def add(self, image, z_um, metadata=None):
        if not np.isfinite(z_um):
            raise ValueError("Z positions must be finite")
        self.frame_count += 1
        metadata = metadata or {}
        for cross, roi, correlation, shift in self.tracker.extract(image):
            row = {"z_um": float(z_um), "correlation": correlation, "shift_px": list(shift),
                   "requested_z_um": float(metadata.get("requested_z_um", z_um)),
                   "score": None, "saturation_fraction": None, "frame": dict(metadata)}
            if roi is not None:
                value = score(roi, self.objective.metric)
                row["score"] = value
                row["saturation_fraction"] = float(np.mean(roi >= np.iinfo(roi.dtype).max))
                previous = self.best[cross.id]
                if previous is None or value > previous[0]:
                    self.best[cross.id] = (value, roi.copy(), row)
            self.rows[cross.id].append(row)

    def results(self):
        crosses = []
        for cross, rows in zip(self.crosses, self.rows):
            valid = [r for r in rows if r["score"] is not None]
            estimate = estimate_focus([r["z_um"] for r in valid], [r["score"] for r in valid],
                                      sample_groups=[r["requested_z_um"] for r in valid])
            if len(valid) < 0.75*len(rows):
                estimate["flags"].append("tracking_lost_in_stack")
            if valid and max(valid, key=lambda r: r["score"])["saturation_fraction"] > 0.03:
                estimate["flags"].append("saturated_at_peak")
            estimate["accepted"] = estimate["accepted"] and not estimate["flags"]
            crosses.append({**asdict(cross), "focus": estimate, "measurements": rows})
        accepted = [c for c in crosses if c["focus"]["accepted"]]
        plane = {"status": "need_at_least_four_points"}
        scale = self.objective.um_per_pixel
        if len(accepted) >= 4:
            xy = np.array([[c["x"], c["y"]] for c in accepted])
            if scale:
                xy *= scale
            plane = fit_plane(xy, [c["focus"]["z_um"] for c in accepted],
                              [c["focus"]["sigma_um"] for c in accepted])
            plane["cross_ids"] = [c["id"] for c in accepted]
        plane["xy_units"] = "um in image axes" if scale else "pixels"
        if scale and plane["status"] == "fit":
            plane["tilt_deg"] = float(np.degrees(np.arctan(np.linalg.norm(plane["coefficients"][:2]))))
        return {"schema_version": 1, "objective": asdict(self.objective),
                "frame_count": self.frame_count, "image_shape": list(self.image_shape),
                "crosses": crosses, "grid": fit_grid([[c.x, c.y] for c in self.crosses]),
                "plane": plane, "uncertainty_note": "Heuristic random-error estimate with Z sampling floor; "
                "not calibrated accuracy. Repeat stacks to measure backlash, drift and repeatability."}

    def save(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        result = self.results()
        for cross, best in zip(result["crosses"], self.best):
            if best is not None:
                _, pixels, row = best
                name = f"cross_{cross['id']:04d}_best.tif"
                write_tiff(directory/name, pixels, {"sampled_z_um": row["z_um"], "score": row["score"]})
                cross["best_roi"] = name
        write_json(directory/"analysis.json", result)
        from flakefinder.analysis.report import write_report
        write_report(directory, result)
        return result


def load_manifest(path):
    path = Path(path).resolve()
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    if manifest.get("z_units") != "um":
        raise ValueError("Manifest must explicitly declare z_units: um")
    if manifest.get("objective") not in (5, 10, 20, 50, 100):
        raise ValueError("Manifest must declare a supported objective")
    if manifest.get("status", "complete") != "complete":
        raise ValueError("Stack is incomplete; inspect failure.json before analysing a recovered copy")
    frames = manifest.get("frames", [])
    if not frames or len(frames) > 100000:
        raise ValueError("Manifest must list 1..100000 measured frames")
    for entry in frames:
        if not np.isfinite(entry["z_um"]):
            raise ValueError("Manifest contains an invalid Z position")
        entry["resolved_path"] = str((path.parent/entry["path"]).resolve())
        if not Path(entry["resolved_path"]).is_file():
            raise ValueError(f"Missing stack image: {entry['resolved_path']}")
    return manifest


def analyze_manifest(path, objective, output):
    manifest = load_manifest(path)
    if int(manifest["objective"]) != objective.magnification:
        raise ValueError("Manifest objective does not match configuration")
    # First pass finds a reference; second pass measures each cross. Only one
    # full frame and the best ROI per cross need to remain in memory.
    reference, best_score, shape, dtype = None, -1, None, None
    reference_entry = None
    for entry in manifest["frames"]:
        image = read_image(entry["resolved_path"])
        if shape is not None and (image.shape != shape or image.dtype != dtype):
            raise ValueError("Stack image shape or bit depth changed")
        shape, dtype = image.shape, image.dtype
        value = score(image, objective.metric)
        if value > best_score:
            reference, best_score, reference_entry = image, value, entry
    analyzer = StackAnalyzer(reference, objective)
    if not analyzer.crosses:
        raise ValueError("No full crosses detected; inspect template, scale, rotation and threshold")
    for entry in manifest["frames"]:
        image = read_image(entry["resolved_path"])
        metadata = {**entry.get("metadata", {}), "path": entry["path"], "z_um": entry["z_um"]}
        if "requested_z_um" in entry:
            metadata["requested_z_um"] = entry["requested_z_um"]
        analyzer.add(image, entry["z_um"], metadata)
    result = analyzer.save(output)
    result.update(source_manifest=str(Path(path).resolve()), reference_frame=reference_entry["path"],
                  acquisition_settings_checked=manifest.get("constant_settings_checked", False))
    write_json(Path(output)/"analysis.json", result)
    from flakefinder.analysis.report import detection_overlay
    detection_overlay(Path(output)/"detections.png", reference, analyzer.crosses)
    return result
