"""Last-step RGB quantization for display copies. Never modify sensor measurements."""

import numpy as np


QUANTIZATION = "shared RGB stochastic rounding in display DN / coordinate hash v1"


def quantize_rgb(rgb, *, origin=(0, 0)):
    """Round a display image once with one deterministic threshold per pixel.

    A gradual gain field must not round entire contours at once. Sharing a
    threshold across R/G/B keeps neutral colors neutral. Anchor it to the
    final canvas so crops, parallel tiles and repeated exports agree.
    """
    rgb = np.asarray(rgb)
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype.kind != "f":
        raise ValueError("Expected floating-point RGB display values")
    h, w = rgb.shape[:2]
    x, y = origin
    if min(x, y) < 0:
        raise ValueError("Display origin must be nonnegative")
    output = np.empty(rgb.shape, dtype=np.uint8)
    for start in range(0, h, 128):
        part = rgb[start:start+128]
        if not np.isfinite(part).all():
            raise ValueError("Nonfinite display value")
        threshold = display_threshold((len(part),w), (x,y+start))
        bounded = np.clip(part, 0, 255)
        integer = np.floor(bounded)
        output[start:start+len(part)] = integer + ((bounded-integer) > threshold[..., None])
    return output



def display_threshold(shape, origin=(0, 0)):
    """Deterministic per-pixel threshold, shareable across camera frames."""
    h, w = shape
    x, y = origin
    cols = np.arange(x, x+w, dtype=np.uint32)
    rows = np.arange(y, y+h, dtype=np.uint32)
    # Integer avalanche mixer (lowbias32). Overflow is modulo 2**32.
    key = (rows[:, None] * 0x9E3779B9 + cols) ^ 0x9A7F542B
    key ^= key >> 16
    key *= 0x7FEB352D
    key ^= key >> 15
    key *= 0x846CA68B
    key ^= key >> 16
    return (key >> 8).astype(np.float32) * np.float32(2**-24)
