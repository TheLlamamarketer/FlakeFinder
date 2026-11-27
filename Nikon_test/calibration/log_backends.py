"""Offline LoG comparisons on the production interior and DN scale."""

from functools import lru_cache
import math

import cv2
import numpy as np

from .focus_experiment import log_energy


BACKENDS = ("opencv", "opencv_cached", "numba")


def geometry(image, sigma):
    sigma = float(sigma)
    if not math.isfinite(sigma) or sigma <= 0:
        raise ValueError("LoG sigma must be positive, finite and representable")
    image = np.asarray(image)
    if image.ndim != 2 or 8*sigma >= min(image.shape):
        raise ValueError("LoG needs a 2D ROI larger than twice the kernel radius")
    if sigma**4 == 0:
        raise ValueError("LoG sigma is too small for the derivative kernel")
    radius = math.ceil(4*sigma)
    if min(image.shape) <= 2*radius:
        raise ValueError("LoG ROI has no valid interior")
    return np.ascontiguousarray(image, dtype=np.float32), sigma, radius


@lru_cache(maxsize=32)
def kernels(sigma, radius):
    x = np.arange(-radius, radius+1, dtype=np.float64)
    smooth = np.exp(-x*x/(2*sigma*sigma))
    smooth /= smooth.sum()
    derivative = (x*x/sigma**4 - 1/sigma**2)*smooth
    derivative -= derivative.mean()
    # The row-buffer implementation uses the user's scale-normalized kernel.
    return smooth, derivative, smooth.astype(np.float32), (derivative*sigma**2).astype(np.float32)


def score(image, sigma, backend="opencv_cached"):
    image, sigma, radius = geometry(image, sigma)
    if backend == "opencv":
        return log_energy(image, sigma)
    smooth, derivative, g32, d32 = kernels(sigma, radius)
    if backend == "opencv_cached":
        response = cv2.sepFilter2D(image, cv2.CV_32F, derivative, smooth)
        response += cv2.sepFilter2D(image, cv2.CV_32F, smooth, derivative)
        return float(np.mean(response[radius:-radius, radius:-radius]**2))
    if backend == "numba":
        try:
            from numba import get_num_threads
            from .log_numba import interior_energy
        except ImportError as exc:
            raise RuntimeError("The optional Numba backend requires numba in this analysis environment") from exc
        return float(interior_energy(image, g32, d32, get_num_threads())/(sigma**4))
    raise ValueError(f"Unknown LoG backend {backend!r}")
