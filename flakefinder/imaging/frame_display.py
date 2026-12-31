"""Calibrated viewer derivatives. No camera access or changes to sensor pixels."""
from dataclasses import dataclass
import os

import cv2
import numpy as np

from .display_rgb import QUANTIZATION, display_threshold
from .flatfield import FlatFields


@dataclass(frozen=True)
class DisplayFrame:
    pixels: np.ndarray
    status: str
    digest: str | None = None

    def evidence(self):
        info = dict(status=self.status, gain_sha256=self.digest)
        if self.digest:
            info["quantization"] = QUANTIZATION
        return info


class FrameDisplay:
    """Resolve the current field anew on every delivered preview, even after a switch."""

    def __init__(self, fields=None):
        self.threshold_key = None
        self.threshold = None
        self.fields = fields
        self.error = None
        if fields is None:
            try:
                self.fields = FlatFields()
            except (OSError, ValueError, TypeError) as exc:
                self.error = str(exc)

    def render(self, frame, context, *, roi=None):
        raw = frame.pixels
        if self.error is not None:
            return DisplayFrame(raw, "invalid_profile")
        if not self.fields.records:
            return DisplayFrame(raw, "no_profiles")
        if raw.ndim != 3 or raw.shape[2] != 3 or raw.dtype not in (np.uint8, np.uint16):
            return DisplayFrame(raw, "unsupported_camera_format")
        try:
            field = self.fields.measurement([frame.metadata], context)
            if field.field is None:
                return DisplayFrame(raw, field.status)
            pixels = field.saved_pixels(raw, roi)
            if raw.dtype == np.uint16:
                pixels /= np.float32(257)
            # Use OpenCV for the full-frame display conversion. Cache only the
            # geometry-dependent dither; the calibration is resolved every time.
            key = (raw.shape[:2], tuple(roi[:2]) if roi else (0, 0))
            if self.threshold_key != key:
                threshold = display_threshold(*key)
                # Center each discrete threshold bin before the final nearest-
                # integer conversion. All color channels share the same offset.
                offset = np.float32(.5) - ((threshold * 65536).astype(np.int32) + .5).astype(np.float32)/65536
                self.threshold = cv2.merge([offset]*3)
                self.threshold_key = key
            peak = np.maximum(np.maximum(pixels[...,0], pixels[...,1]), pixels[...,2])
            cap = np.minimum(1, np.float32(255)/np.maximum(1, peak))
            cv2.multiply(pixels, cv2.merge([cap]*3), dst=pixels)
            image = cv2.add(pixels, self.threshold, dtype=cv2.CV_8U)
            return DisplayFrame(image, "applied", field.field.digest)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, IndexError, AttributeError, EOFError):
            return DisplayFrame(raw, "invalid_profile")


def viewer_display(frame, stage, resolver, args):
    """Stage data are read from the existing monitor. Never initiate a hardware query."""
    if resolver.fields is None or not resolver.fields.records:
        return resolver.render(frame, {})
    reading = stage.snapshot() if stage else None
    if not reading or reading.get("age_s", 0) >= 2:
        return DisplayFrame(frame.pixels, "no_fresh_optics")
    band = getattr(args, "view_band", None) or os.getenv("FLAKEFINDER_VIEW_BAND")
    placement = getattr(args, "view_filter_placement", None) or os.getenv("FLAKEFINDER_VIEW_FILTER_PLACEMENT")
    if not band:
        return DisplayFrame(frame.pixels, "unconfirmed_band")
    if band != "broadband" and not placement:
        return DisplayFrame(frame.pixels, "unconfirmed_filter_placement")
    context = dict(objective=reading.get("objective_magnification"), optics=reading.get("optics"),
                   band=band, filter_placement=placement)
    return resolver.render(frame, context)
