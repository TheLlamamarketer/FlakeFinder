"""Lossless image storage and explicitly RGB image arrays."""

import json
from pathlib import Path
import struct
from time import sleep
import zlib

import cv2
import numpy as np
import tifffile

from flakefinder.trace import span


def validate_pixels(pixels):
    pixels = np.asarray(pixels)
    if pixels.dtype not in (np.dtype("uint8"), np.dtype("uint16")):
        raise ValueError("Images must contain uint8 or uint16 pixels")
    if pixels.ndim != 2 and not (pixels.ndim == 3 and pixels.shape[2] == 3):
        raise ValueError("Expected a single grayscale or RGB image")
    if min(pixels.shape[:2]) < 1:
        raise ValueError("Empty image")
    return pixels


def preview_pixels(pixels):
    """Use a fixed 0..65535 to 0..255 mapping for 16-bit display."""
    pixels = validate_pixels(pixels)
    return pixels if pixels.dtype == np.uint8 else (pixels >> 8).astype(np.uint8)


def native_image_path(path):
    """Resolve a saved TIFF or its lossless archive companion in original priority order."""
    path = Path(path)
    if path.suffix.lower() in (".tif", ".tiff") and not path.is_file():
        for suffix in (".source.png", ".png"):
            companion = path.with_suffix(suffix)
            if companion.is_file():
                path = companion
                break
    return path


def read_image(path):
    path = native_image_path(path)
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


SCAN_TIFF_LEVELS = (1, 5)
DEFAULT_SCAN_TIFF_LEVEL = 5


def require_scan_tiff(level):
    if level not in SCAN_TIFF_LEVELS:
        raise ValueError("Compressed scan TIFF level must be 1 or 5")
    try:
        tifffile.TIFF.COMPRESSORS[50000]
        tifffile.TIFF.DECOMPRESSORS[50000]
    except KeyError as exc:
        raise RuntimeError("Scan TIFFs require ZSTD support. Install the project imagecodecs dependency.") from exc


def write_tiff(path, pixels, metadata=None, *, zstd_level=None):
    pixels = validate_pixels(pixels)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents overwriting measurements, even on reruns.
    if zstd_level is not None:
        require_scan_tiff(zstd_level)
    options = {} if zstd_level is None else dict(compression="zstd", compressionargs={"level": zstd_level}, predictor=2)
    with path.open("xb") as stream:
        tifffile.imwrite(stream, pixels, **options,
                         photometric="rgb" if pixels.ndim == 3 else "minisblack",
                         metadata=None, description=json.dumps(metadata or {}, allow_nan=False))


def write_png(path, pixels, metadata=None, *, compression=3, encoder_parameters=None):
    """Write an exclusive lossless PNG, optionally with embedded JSON Description."""
    pixels = validate_pixels(pixels)
    with span("storage.png_encode"):
        data = cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR) if pixels.ndim == 3 else pixels
        parameters = [cv2.IMWRITE_PNG_COMPRESSION, compression] if encoder_parameters is None else encoder_parameters
        ok, encoded = cv2.imencode(".png", data, parameters)
    if not ok:
        raise RuntimeError("PNG encoding failed")
    data = encoded.tobytes()
    if metadata is not None:
        description = b"Description\0" + json.dumps(metadata, allow_nan=False).encode("ascii")
        chunk = b"tEXt" + description
        # The first 33 bytes are the fixed PNG signature and IHDR chunk.
        data = data[:33] + struct.pack(">I", len(description)) + chunk + struct.pack(">I", zlib.crc32(chunk)) + data[33:]
    with span("storage.png_write"):
        with Path(path).open("xb") as stream:
            stream.write(data)


def gray(image):
    image = validate_pixels(image).astype(np.float32)
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    return image


def frame_pair(first, second):
    """Floating pixel mean and signed first-minus-second difference of aligned frames."""
    first,second = (np.asarray(frame,dtype=np.float32) for frame in (first,second))
    if first.shape != second.shape:
        raise ValueError("Frame shapes differ")
    return (first+second)*np.float32(.5),first-second


def write_json(path, data):
    """Atomic replacement for progress manifests; TIFFs remain exclusive."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with span("storage.json_encode"):
        content = json.dumps(data, indent=2, allow_nan=False) + "\n"
    with span("storage.json_write"):
        temporary.write_text(content, encoding="utf-8")
        for attempt in range(7):
            try:
                temporary.replace(path)
                break
            except PermissionError as exc:
                # A Windows reader can briefly block replacement of the journal.
                if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 6:
                    raise
                sleep(.025 * 2**attempt)


def new_run_directory(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=False)
    return path
