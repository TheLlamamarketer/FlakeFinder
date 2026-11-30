"""Shared LoG scoring on the production interior and DN scale."""

from functools import lru_cache
import math

import cv2
import numpy as np

from .images import gray


BACKENDS = ("opencv", "opencv_cached", "numba")
ANALYSIS_BACKENDS = (*BACKENDS, "auto")
NUMBA_MIN_PIXELS = 256*256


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


def reference_kernels(sigma, radius):
    x = np.arange(-radius, radius+1, dtype=np.float64)
    smooth = np.exp(-x*x/(2*sigma*sigma))
    smooth /= smooth.sum()
    derivative = (x*x/sigma**4 - 1/sigma**2)*smooth
    derivative -= derivative.mean()
    return smooth,derivative


@lru_cache(maxsize=32)
def kernels(sigma, radius):
    smooth,derivative = reference_kernels(sigma,radius)
    # Learning/New/autofocus.py generate_LoG_kernel, including operation order.
    taps = np.arange(-radius,radius+1,dtype=np.float64)
    u2 = (taps/sigma)**2
    g = np.exp(-u2/2)
    g /= np.sum(g)
    g2 = (u2-1)*g
    g2 -= np.mean(g2)
    return smooth,derivative,g.astype(np.float32),g2.astype(np.float32)


def reference_response(image,sigma):
    """Convolve the complete input and return the response and interior radius."""
    image,sigma,radius = geometry(image,sigma)
    g,d,_,_ = kernels(sigma,radius)
    return (cv2.sepFilter2D(image,cv2.CV_32F,d,g)+cv2.sepFilter2D(image,cv2.CV_32F,g,d)),radius


@lru_cache(maxsize=1)
def numba_kernel():
    try:
        import numba
        from .log_numba import interior_energy
    except ImportError:
        return None
    return numba, interior_energy


def analysis_backend(shape):
    return "numba" if math.prod(shape) >= NUMBA_MIN_PIXELS and numba_kernel() else "opencv_cached"


def score(image, sigma, backend="opencv_cached"):
    image, sigma, radius = geometry(image, sigma)
    resolved = analysis_backend(image.shape) if backend == "auto" else backend
    if resolved in ("opencv", "opencv_cached"):
        # The uncached benchmark also retains the original OpenCV arithmetic.
        smooth,derivative = reference_kernels(sigma,radius) if resolved=="opencv" else kernels(sigma,radius)[:2]
        response = (cv2.sepFilter2D(image,cv2.CV_32F,derivative,smooth) +
                    cv2.sepFilter2D(image,cv2.CV_32F,smooth,derivative))
        return float(np.mean(response[radius:-radius,radius:-radius]**2))
    if resolved == "numba":
        kernel = numba_kernel()
        if kernel is None:
            raise RuntimeError("The optional Numba backend requires numba in this analysis environment")
        numba, interior_energy = kernel
        _, _, g32, d32 = kernels(sigma,radius)
        previous = numba.get_num_threads()
        threads = min(previous,3) if backend == "auto" else previous
        if threads != previous:
            numba.set_num_threads(threads)
        try:
            return float(interior_energy(image,g32,d32,threads)/sigma**4)
        finally:
            if threads != previous:
                numba.set_num_threads(previous)
    raise ValueError(f"Unknown LoG backend {backend!r}")


def grayscale_energy(pixels, sigma, backend="opencv_cached"):
    """Production OpenCV score with cached kernels and unchanged input convention."""
    image = pixels if pixels.ndim == 2 and pixels.dtype == np.float32 else gray(pixels)
    return score(image,sigma,backend)
