"""Replaceable sharpness scores and conservative local focus estimates."""

import cv2
import numpy as np

from .images import gray


def tenengrad(image):
    g = gray(image)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return float(np.mean(gx * gx + gy * gy))


def laplacian(image):
    return float(cv2.Laplacian(gray(image), cv2.CV_32F, ksize=3).var())


def brenner(image):
    g = gray(image)
    return float(np.mean((g[:, 2:] - g[:, :-2]) ** 2))


def log1(image):
    from .log_backends import grayscale_energy
    return grayscale_energy(gray(image),1)


METRICS = {"tenengrad": tenengrad, "laplacian": laplacian, "brenner": brenner}


def register_metric(name, function):
    """A metric accepts an original RGB/gray ROI and returns a finite >=0 score."""
    if not callable(function):
        raise TypeError("Metric must be callable")
    METRICS[name] = function


def score(image, metric="tenengrad"):
    value = float(log1(image) if metric=="log1" else METRICS[metric](image))
    if not np.isfinite(value) or value < 0:
        raise ValueError("Focus metric returned an invalid score")
    return value


def estimate_focus(z, scores, min_prominence=0.08, sample_groups=None, *, require_five=False):
    """Repeated frames at identical Z are grouped by median.

    sigma_um is a heuristic random-error estimate with a sampling floor, NOT
    calibrated accuracy or a confidence interval. Backlash, scale uncertainty,
    aberrations and drift require physical repeatability measurements.
    """
    z, values = np.asarray(z, float), np.asarray(scores, float)
    if z.ndim != 1 or values.shape != z.shape or not np.isfinite(z).all() or not np.isfinite(values).all():
        raise ValueError("Focus positions and scores must be finite matching vectors")
    if (values < 0).any():
        raise ValueError("Focus scores must be nonnegative")
    # Hardware repeats may differ slightly in measured Z. Group them by the
    # requested position when provided, but fit the median ACTUAL readback.
    groups = z if sample_groups is None else np.asarray(sample_groups, float)
    if groups.shape != z.shape or not np.isfinite(groups).all():
        raise ValueError("Focus sample groups must be finite matching positions")
    memberships = [groups == p for p in np.unique(groups)]
    memberships.sort(key=lambda mask: float(np.median(z[mask])))
    zs = np.array([np.median(z[mask]) for mask in memberships])
    ys = np.array([np.median(values[mask]) for mask in memberships])
    if len(zs) > 1 and (np.diff(zs) <= 0).any():
        raise ValueError("Separate requested positions have indistinguishable Z readback")
    result = {"accepted": False, "flags": [], "z_um": None, "sigma_um": None,
              "sampled_z_um": None, "bracket_um": None, "prominence": 0.0,
              "z_positions_um": zs.tolist(), "scores": ys.tolist(),
              "repeats": [int(mask.sum()) for mask in memberships],
              "readback_std_um": [float(np.std(z[mask])) for mask in memberships]}
    if len(zs) < 5:
        result["flags"].append("insufficient_z_positions")
        return result
    k = int(np.argmax(ys))
    result["sampled_z_um"] = float(zs[k])
    spread = float(np.max(ys) - np.min(ys))
    prominence = spread / max(float(np.max(ys)), 1e-20)
    result["prominence"] = prominence
    if prominence < min_prominence:
        result["flags"].append("flat_curve")
    if k in (0, len(zs) - 1):
        result["flags"].append("peak_at_stack_boundary")
        return result
    # Distinct competing peaks, separated by a meaningful valley.
    peaks = [i for i in range(1, len(ys) - 1) if ys[i] >= ys[i-1] and ys[i] > ys[i+1]]
    if any(abs(i-k) > 1 and ys[i] >= ys[k] - 0.15 * spread
           and min(ys[min(i,k):max(i,k)+1]) < ys[k] - 0.25 * spread for i in peaks):
        result["flags"].append("multiple_focus_peaks")
    left, right = max(0, k-2), min(len(zs), k+3)
    if require_five and right-left != 5:
        result["flags"].append("insufficient_five_point_support")
        return result
    x, y = zs[left:right] - zs[k], ys[left:right]
    # Normalise score only for the fit, never the saved pixels.
    y = y / max(float(ys[k]), 1e-20)
    design = np.column_stack((x*x,x,np.ones(len(x))))
    coefficients,_,rank,_ = np.linalg.lstsq(design,y,rcond=None)
    a, b, _ = coefficients
    norm = max(float(ys[k]),1e-20)
    residuals = (y-design@coefficients)*norm
    result["fit"] = dict(origin_um=float(zs[k]),z_um=zs[left:right].tolist(),coefficients=(coefficients*norm).tolist(),
                         residuals=residuals.tolist(),rmse=float(np.sqrt(np.mean(residuals**2))),vertex_um=None)
    if rank != 3:
        result["flags"].append("degenerate_peak_fit")
        return result
    step = max(zs[k] - zs[k-1], zs[k+1] - zs[k])
    sigma = float(max(step / np.sqrt(12), np.std(z[memberships[k]])))
    peak = float(zs[k])
    if a < -1e-15:
        offset = -b / (2*a)
        result["fit"]["vertex_um"] = float(peak+offset)
        if x[0] <= offset <= x[-1] and zs[k-1] <= peak + offset <= zs[k+1]:
            peak += float(offset)
            variance = float(np.sum((y-design @ coefficients)**2) / max(1, len(x)-3))
            repeat_variance = np.mean([np.var(values[mask]) for mask in memberships[left:right]]) / max(float(ys[k])**2, 1e-20)
            covariance = np.linalg.pinv(design.T @ design) * max(variance, repeat_variance)
            derivative = np.array([b/(2*a*a), -1/(2*a), 0])
            sigma = max(sigma, float(np.sqrt(max(0, derivative @ covariance @ derivative))))
        else:
            result["flags"].append("unstable_peak_fit")
    else:
        result["flags"].append("nonconcave_peak")
    result.update(z_um=peak, sigma_um=sigma,
                  bracket_um=[float(zs[k-1]), float(zs[k+1])])
    result["accepted"] = not result["flags"]
    return result


STACK_METRICS = ("opencv_cached","opencv","numba","tenengrad")
TARGET_TYPES = ("generic","cross","chip-edge","flake")


def stack_sigma(objective,target,sigma,fallback):
    return sigma if sigma is not None else 1.0 if objective==50 and target=="cross" else fallback


def stack_score(image, metric, sigma):
    if metric == "tenengrad":
        return tenengrad(image)
    from .log_backends import grayscale_energy

    return grayscale_energy(image,sigma,metric)
