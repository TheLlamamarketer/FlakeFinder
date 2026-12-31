"""Postprocess completed TIFF writes without retaining camera frames in the queue."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import math
from pathlib import Path
from time import perf_counter

import numpy as np

from flakefinder.imaging.display_rgb import QUANTIZATION, quantize_rgb
from flakefinder.imaging.images import read_image, write_png
from flakefinder.imaging.flatfield import FlatFields, apply_gain
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.calibration.objective_review import verify_profile
from flakefinder.analysis.compact_tiff_archive import convert_frame, finalize, png_parameters


class CaptureArchive:
    def __init__(self, root, *, png=False, profile=None):
        self.root = root.resolve()
        self.png = png
        self.profile_path = profile
        self.profile = read_recipe(profile) if profile else None
        self.fields = FlatFields()
        self.calibration = None
        self.measurement_context = None
        self.gain = None
        self.optics = None
        self.jobs = {}
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capture-archive")

    def check_profile(self, objective, illumination, metadata, *, optics=None):
        if self.profile is None:
            if illumination in ("unfiltered","operator-confirmed white light, unfiltered"):
                illumination = "broadband"
            self.measurement_context = dict(objective=objective,optics=optics,illumination=illumination)
            self.calibration = self.fields.measurement([metadata],self.measurement_context)
            return
        profile = self.profile
        if profile["objective"] != objective or profile["camera"]["illumination"] != illumination:
            raise ValueError("Flat-field objective or recorded illumination differs from the capture")
        verify_profile(metadata, profile["camera"],optics=optics)
        self.optics = optics
        if self.gain is None:
            path = self.profile_path.parent / profile["gain_file"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != profile["sha256"]:
                raise ValueError("Flat-field gain checksum differs from the capture profile")
            gain = np.load(path, allow_pickle=False)
            if (gain.shape != tuple(profile["frame_wh"][::-1]) or not np.isfinite(gain).all()
                    or gain.min() <= 0):
                raise ValueError("Flat-field gain must be positive, finite and match the native sensor")
            self.gain = gain.astype(np.float32, copy=False)

    def submit(self, path, *, roi=None, metadata=None):
        if not (self.png or self.gain is not None or self.calibration and self.calibration.field):
            return
        path = path.resolve()
        if not path.is_relative_to(self.root) or path.suffix.lower() not in (".tif", ".tiff"):
            raise ValueError("Background processing expects a TIFF from the current capture")
        self.jobs[path] = self.pool.submit(self.process, path, roi, metadata)

    def process(self, path, roi, metadata):
        started = perf_counter()
        display = None
        automatic = self.calibration.field if self.calibration is not None else None
        if (self.gain is not None or automatic is not None) and metadata is not None:
            if self.profile is not None:
                verify_profile(metadata, self.profile["camera"],optics=self.optics)
            elif self.fields.measurement([metadata],self.measurement_context).evidence()!=self.calibration.evidence():
                raise ValueError("Flat-field calibration changed within the captured series")
            rgb = read_image(path)
            if rgb.ndim!=3 or rgb.shape[2]!=3 or rgb.dtype!=np.uint8:
                raise ValueError("Flat-field display expects the native RGB24 image or a mapped sensor crop")
            corrected = (self.calibration.saved_pixels(rgb,roi) if automatic is not None else
                         apply_gain(rgb,self.gain,origin=tuple(roi[:2]) if roi else (0,0)))
            # Cap all three channels together for the viewer. Quantitative
            # analysis uses the original RGB and the gain in floating point.
            multiplier = np.minimum(1, np.float32(255)/np.maximum(1,corrected.max(axis=2)))
            pixels = quantize_rgb(corrected*multiplier[...,None], origin=tuple(roi[:2]) if roi else (0,0))
            display = self.root / "flatfield-display" / path.relative_to(self.root).with_suffix(".png")
            display.parent.mkdir(parents=True, exist_ok=True)
            if not display.exists():
                temporary = display.with_suffix(".partial")
                source = path.with_suffix(".png") if self.png else path
                try:
                    write_png(temporary, pixels, dict(source=source.relative_to(self.root).as_posix(), camera=metadata,
                                                      gain_sha256=self.profile["sha256"] if self.profile else automatic.digest, roi_xywh=roi,
                                                      quantization=QUANTIZATION, purpose="8-bit display derivative"),
                              encoder_parameters=png_parameters(1, fast=True))
                    temporary.rename(display)
                finally:
                    temporary.unlink(missing_ok=True)
        converted = convert_frame(self.root, path, level=1, fast=True) if self.png else None
        return converted, display, perf_counter() - started

    def finish(self, *, complete):
        """Publish the PNG archive only after acquisition closes its journals."""
        started = perf_counter()
        try:
            if complete and self.png:
                for path in sorted(self.root.rglob("*.tif")):
                    if path not in self.jobs:
                        self.submit(path)
            self.pool.shutdown(wait=True, cancel_futures=not complete)
            if not complete:
                return {"status": "incomplete", "queued_files": len(self.jobs)}
            results = [job.result() for job in self.jobs.values()]
            converted = [entry for entry, _, _ in results if entry is not None]
            if converted:
                finalize(self.root, converted, keep=False)
        except Exception as exc:
            self.pool.shutdown(wait=True, cancel_futures=True)
            return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        elapsed = sorted(seconds for _, _, seconds in results)
        return dict(status="complete", verified_pngs=len(converted),
                    display_pngs=sum(display is not None for _, display, _ in results),
                    median_background_s=elapsed[len(elapsed)//2] if elapsed else None,
                    p95_background_s=elapsed[math.ceil(.95*len(elapsed))-1] if elapsed else None,
                    closeout_s=perf_counter()-started,
                    flatfield_gain_sha256=(self.profile["sha256"] if self.profile else
                                           self.calibration.evidence()["sha256"] if self.calibration else None),
                    flatfield_status=self.calibration.status if self.calibration else None)
