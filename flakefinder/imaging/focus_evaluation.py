"""Offline sharpness comparisons. All Z values are recorded micrometres."""
from time import perf_counter

import cv2
import numpy as np
from scipy.signal import find_peaks, peak_prominences

from .focus import estimate_focus, score
from .images import gray
from .log_backends import grayscale_energy


def measures(image):
    """Yield named metrics on a single native crop. RGB channels are in camera order."""
    g = gray(image)
    for name in ("laplacian", "tenengrad", "brenner"):
        yield name, score(image, name)
    for sigma in (1, 2, 4):
        yield f"log{sigma}", grayscale_energy(g, sigma)
    yield "gradient", float(np.mean(np.diff(g, axis=0)**2) + np.mean(np.diff(g, axis=1)**2))
    if image.ndim == 3:
        for i, channel in enumerate("RGB"):
            yield channel, grayscale_energy(image[:, :, i], 1)
    h, w = g.shape
    window = cv2.createHanningWindow((w, h), cv2.CV_32F)
    power = abs(np.fft.rfft2((g - g.mean()) * window))**2
    radius2 = np.fft.fftfreq(h)[:, None]**2 + np.fft.rfftfreq(w)**2
    yield "fft", float(power[(radius2 >= .1**2) & (radius2 <= .35**2)].mean())
    tiles = [grayscale_energy(tile, 1) for band in np.array_split(g, 3)
             for tile in np.array_split(band, 3, axis=1)]
    for i, value in enumerate(tiles):
        yield f"region{i}", value
    yield "regional_median", float(np.median(tiles))


def peaks(z, values, methods=("maximum", "quadratic", "median3"), *, targets=None):
    """Group repeats before fitting. Return candidate positions even for rejected curves."""
    start = perf_counter()
    z, values = np.asarray(z, float), np.asarray(values, float)
    if z.ndim != 1 or not z.size or z.shape != values.shape or not np.isfinite([z, values]).all() or (values < 0).any():
        raise ValueError("Expected finite Z and nonnegative scores of equal length")
    targets = z if targets is None else np.asarray(targets, float)
    if targets.shape != z.shape or not np.isfinite(targets).all():
        raise ValueError("Invalid target groups")
    levels, groups = np.unique(targets, return_inverse=True)
    x = np.array([np.median(z[groups == i]) for i in range(len(levels))])
    if (np.diff(x) <= 0).any():
        raise ValueError("Readbacks overlap or reverse between target groups")
    y = np.array([np.median(values[groups == i]) for i in range(len(x))])
    common = dict(frames=len(z), positions=len(x), targets_um=targets.tolist(), curve=list(zip(z.tolist(), values.tolist())))
    grouping_s = perf_counter() - start
    for method in methods:
        start = perf_counter()
        if method not in ("maximum", "quadratic", "median3"):
            raise ValueError(method)
        v = y.copy()
        if method == "median3" and len(y) >= 3:
            v[1:-1] = np.median(np.lib.stride_tricks.sliding_window_view(y, 3), axis=1)
        k = int(v.argmax())
        maxima = find_peaks(v, plateau_size=True)[0].tolist()
        if len(v) > 1:
            if v[0] > v[1]:
                maxima.append(0)
            if v[-1] > v[-2]:
                maxima.append(len(v)-1)
        top = next((i for i in maxima if v[i] == v[k]), k)
        prominence = 0.
        if 0 < top < len(v)-1 and top in maxima:
            prominence = float(peak_prominences(v, [top])[0][0] / max(v[top], 1e-30))
        rivals = [float(x[i]) for i in maxima if i != top and v[i] >= v[top] - .1 * np.ptp(v)]
        reasons = []
        if len(x) < 3:
            reasons.append("insufficient_positions")
        if np.ptp(v) == 0:
            reasons.append("flat")
        if top in (0, len(x)-1) or v[0] == v[top] or v[-1] == v[top]:
            reasons.append("boundary")
        if prominence < .08:
            reasons.append("weak_prominence")
        if rivals:
            reasons.append("competing_peaks")
        candidate = float(x[top]) if np.ptp(v) else None
        sigma = None
        if method == "quadratic" and len(x) >= 3:
            fit = estimate_focus(z, values, sample_groups=targets)
            reasons.extend(fit["flags"])
            candidate = fit.get("z_um") if np.ptp(v) else None
            sigma = fit.get("sigma_um")
        yield dict(common, method=method, z_um=candidate, prominence=prominence,
                   competitors_um=rivals, sigma_um=sigma, reasons=sorted(set(reasons)),
                   accepted=not reasons and candidate is not None,
                   processing_s=grouping_s + perf_counter() - start)
