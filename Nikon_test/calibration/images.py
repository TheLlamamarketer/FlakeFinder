"""Lossless TIFF storage and explicitly RGB image arrays."""

import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

from .latency_trace import span


def validate_pixels(pixels):
    pixels = np.asarray(pixels)
    if pixels.dtype not in (np.dtype("uint8"), np.dtype("uint16")):
        raise ValueError("Images must contain uint8 or uint16 pixels")
    if pixels.ndim != 2 and not (pixels.ndim == 3 and pixels.shape[2] == 3):
        raise ValueError("Expected a single grayscale or RGB image")
    if min(pixels.shape[:2]) < 1:
        raise ValueError("Empty image")
    return pixels


def read_image(path):
    path = Path(path)
    if path.suffix.lower() in (".tif", ".tiff"):
        with tifffile.TiffFile(path) as tif:
            if len(tif.pages) != 1:
                raise ValueError("Use one TIFF per Z position, with a stack manifest")
            page = tif.pages[0]
            if int(page.photometric) not in (1, 2):
                raise ValueError("TIFF must be min-is-black grayscale or RGB")
            if page.tags.get("Orientation") and page.tags["Orientation"].value != 1:
                raise ValueError("TIFF orientation must be top-left; export explicitly first")
            try:
                data = page.asarray()
            except ValueError as exc:
                if "requires the 'imagecodecs' package" not in str(exc):
                    raise
                # OpenCV can also decode lossless Nikon LZW exports. Refuse a
                # decoder result that changes the TIFF's geometry or bit depth.
                data = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
                expected = (page.imagelength, page.imagewidth)
                if int(page.photometric) == 2 and page.samplesperpixel == 3:
                    expected += (3,)
                if data is None or data.shape != expected or data.dtype != page.dtype:
                    raise ValueError(f"Could not decode TIFF at its original shape and bit depth: {path}") from exc
                if data.ndim == 3:
                    data = cv2.cvtColor(data, cv2.COLOR_BGR2RGB)
    else:
        data = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if data is None:
            raise ValueError(f"Cannot read image {path}")
        if data.ndim == 3 and data.shape[2] == 3:
            data = cv2.cvtColor(data, cv2.COLOR_BGR2RGB)
    return validate_pixels(data)


def write_tiff(path, pixels, metadata=None):
    pixels = validate_pixels(pixels)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents overwriting measurements, even on reruns.
    with path.open("xb") as stream:
        tifffile.imwrite(stream, pixels, compression=None,
                         photometric="rgb" if pixels.ndim == 3 else "minisblack",
                         metadata=None, description=json.dumps(metadata or {}, allow_nan=False))


def gray(image):
    image = validate_pixels(image).astype(np.float32)
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    return image


def write_json(path, data):
    """Atomic replacement for progress manifests; TIFFs remain exclusive."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with span("storage.json_encode"):
        content = json.dumps(data, indent=2, allow_nan=False) + "\n"
    with span("storage.json_write"):
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)


def new_run_directory(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=False)
    return path
