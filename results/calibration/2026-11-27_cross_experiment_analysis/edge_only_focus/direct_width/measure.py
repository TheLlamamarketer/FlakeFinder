"""Measure a physical chip edge from fixed, perpendicular profiles in saved RGB pairs."""

from pathlib import Path, PureWindowsPath
from collections import defaultdict
import sys

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares
from scipy.signal import find_peaks
from scipy.special import ndtr, ndtri

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audit import cv2, load_rgb, read_json
from chip_side_roi import detect_edge

WINDOWS = (14, 22, 32)
PRIMARY = 22
CHANNELS = ("Gray", "R", "G", "B")
ESTIMATORS = ("Erf", "Derivative", "20–80%")
DISTANCE = np.arange(-39, 40, dtype=np.float32)
WIDTH_SCALE = float(ndtri(.8)-ndtri(.2))


def aligned_pair(folder, pair, side):
    first, second = [load_rgb(folder / PureWindowsPath(row["path"]).name) for row in pair]
    rgb = cv2.addWeighted(first, .5, second, .5, 0)
    if side in ("top", "bottom"):
        rgb = rgb.transpose(1, 0, 2)
    if side in ("right", "bottom"):
        rgb = rgb[:, ::-1]
    return rgb


def geometry(seed):
    """Estimate the orientation from grayscale-independent RGB transitions in 12 strips."""
    rough_edge = detect_edge(seed, slice(0, seed.shape[1]))
    block_y = np.array([part.mean() for part in np.array_split(np.arange(seed.shape[0]), len(rough_edge))])
    initial = np.polyfit(block_y, rough_edge, 1)
    fit = least_squares(lambda p: p[0]*(block_y - block_y.mean()) + p[1] - rough_edge,
                        [initial[0], rough_edge.mean()], loss="soft_l1", f_scale=1)
    slope, midpoint = fit.x
    along = np.arange(seed.shape[0], dtype=np.float32)
    centers = slope*(along - block_y.mean()) + midpoint
    normal_across = 1/np.hypot(1, slope)
    across_map = centers[:, None] + DISTANCE[None, :]*normal_across
    along_map = along[:, None] - DISTANCE[None, :]*slope*normal_across
    if (min(centers) - max(DISTANCE) < 0 or max(centers) + max(DISTANCE) >= seed.shape[1]):
        raise ValueError("Insufficient image on both sides of the edge")
    return across_map.astype(np.float32), along_map.astype(np.float32), float(slope), float(midpoint)


def block_profiles(rgb, maps):
    across, along, _, _ = maps
    pixels = cv2.remap(rgb.astype(np.float32), across, along, cv2.INTER_LINEAR,
                       borderMode=cv2.BORDER_REFLECT_101)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    split = np.array_split(np.dstack((gray, pixels)), 24, axis=0)
    return np.array([np.median(tile, axis=0) for tile in split]).transpose(2, 0, 1)


def qualify(blocks, x):
    """Reject weak steps, inconsistent polarity and competing positive transitions."""
    left, right = blocks[:, :6], blocks[:, -6:]
    contrast = np.median(right, axis=1) - np.median(left, axis=1)
    baseline = np.median(left, axis=1)
    polarity = np.sign(np.median(contrast))
    wings = np.column_stack((np.diff(left, axis=1), np.diff(right, axis=1)))
    noise = np.median(abs(wings - np.median(wings, axis=1)[:, None]), axis=1)
    strong = contrast*polarity >= 8
    quiet = abs(contrast) >= 5*noise
    good = strong & quiet
    counts = dict(low_or_reversed_contrast=int((~strong).sum()), noisy_wings=int((strong & ~quiet).sum()),
                  weak_primary_transition=0, competing_transition=0, opposite_lobe=0)
    normalized = np.divide(blocks-baseline[:, None], contrast[:, None],
                           out=np.zeros_like(blocks), where=contrast[:, None] != 0)
    for i in np.flatnonzero(good):
        derivative = gaussian_filter1d(normalized[i], 1.15, order=1)
        peaks, _ = find_peaks(derivative, distance=5)
        in_main = np.flatnonzero(abs(x) <= 6)
        main = in_main[np.argmax(derivative[in_main])]
        competitors = (abs(peaks - main) >= 5) & (abs(x[peaks]) <= 12)
        weak = derivative[main] < .055
        competing = np.any(derivative[peaks[competitors]] > .58*derivative[main])
        opposite = np.min(derivative[abs(x) <= 12]) < -.50*max(derivative[main],.055)
        counts["weak_primary_transition"] += int(weak)
        counts["competing_transition"] += int(competing)
        counts["opposite_lobe"] += int(opposite)
        if weak or competing:
            good[i] = False
    return normalized[good], good, contrast, counts


def interpolated_crossing(profile, x, level, center):
    i = np.flatnonzero((profile[:-1] <= level) & (profile[1:] > level)
                       & (x[:-1] > center - 12) & (x[1:] < center + 12))
    if len(i) != 1:
        return None
    k = i[0]
    return x[k] + (level-profile[k])/(profile[k+1]-profile[k])*(x[k+1]-x[k])


def profile_models(profile, x):
    middle = np.flatnonzero(abs(x) <= 6)
    derivative = gaussian_filter1d(profile, 1.15, order=1)
    center = float(x[middle[np.argmax(derivative[middle])]])
    common = [np.nan, np.nan, np.nan, np.nan, np.nan]
    widths = {name: (np.nan, np.nan, "", common) for name in ESTIMATORS}
    lo, hi = (interpolated_crossing(profile, x, level, center) for level in (.20, .80))
    if lo is not None and hi is not None and .40 <= hi-lo <= 14 and lo-2 <= center <= hi+2:
        widths["20–80%"] = (float(hi-lo), np.nan, "", [float(lo), float(hi), np.nan, np.nan, np.nan])
    else:
        widths["20–80%"] = (np.nan, np.nan, "ambiguous 20–80% crossing", common)
    restrict = abs(x) <= max(abs(x)) - 4
    x_core = x[restrict]
    y_core = profile[restrict]

    def edge_model(p):
        offset, drift, amplitude, mid, sigma = p
        return offset + drift*x + amplitude*ndtr((x-mid)/sigma)

    fit = least_squares(lambda p: edge_model(p)[restrict] - y_core, [0, 0, 1, center, 1.5],
                        bounds=([-.35, -.035, .42, -8, .31], [.35, .035, 1.6, 8, 8]),
                        loss="soft_l1", f_scale=.045, max_nfev=40)
    rms = float(np.sqrt(np.mean((edge_model(fit.x)[restrict]-y_core)**2)))
    flag = "" if fit.success and rms <= .16 and .32 < fit.x[4] < 7.9 else "poor or bounded erf fit"
    widths["Erf"] = (float(fit.x[4]*WIDTH_SCALE) if not flag else np.nan, rms, flag, fit.x.tolist())

    # A camera samples the integrated Gaussian derivative between adjacent pixel
    # centers. Model those finite differences directly, avoiding extra blur.
    difference = np.diff(y_core)

    def gaussian_bins(p):
        amplitude, mid, sigma, constant = p
        return amplitude*np.diff(ndtr((x_core-mid)/sigma)) + constant

    fit = least_squares(lambda p: gaussian_bins(p)-difference, [1, center, 1.5, 0],
                        bounds=([.42, -8, .31, -.035], [1.7, 8, 8, .035]),
                        loss="soft_l1", f_scale=.028, max_nfev=40)
    rms = float(np.sqrt(np.mean((gaussian_bins(fit.x)-difference)**2)))
    flag = "" if fit.success and rms <= .085 and .32 < fit.x[2] < 7.9 else "poor or bounded derivative fit"
    widths["Derivative"] = (float(fit.x[2]*WIDTH_SCALE) if not flag else np.nan,
                            rms, flag, [*fit.x.tolist(), np.nan])
    return widths


def measure_stack(path, *, side_override=None):
    record = read_json(path)
    site = record.get("feature_id") or path.parent.name
    series = path.parents[1].name
    groups = defaultdict(list)
    for row in record["frames"]:
        groups[row["direction"], row["target_um"]].append(row)
    seed = min((k for k in groups if k[0] == "forward"), key=lambda k: abs(k[1]-record["initial_z_um"]))
    side = side_override or record.get("profile_side") or site.split("_")[0]
    maps = geometry(aligned_pair(path.parent, groups[seed], side))
    rows, arrays = [], {}
    for (direction, target), pair in groups.items():
        z = np.median([row["z_um"] for row in pair])
        profile = block_profiles(aligned_pair(path.parent, pair, side), maps)
        for chan, blocks in zip(CHANNELS, profile, strict=True):
            for window in WINDOWS:
                keep = abs(DISTANCE) <= window
                x = DISTANCE[keep]
                clean, mask, contrast, diagnostics = qualify(blocks[:, keep], x)
                profile_key = f"{series}/{site}/{direction}/{target:.4f}/{chan}/{window}"
                if mask.sum() >= 6:
                    normalized = np.median(clean, axis=0).astype(np.float64)
                    raw = np.median(blocks[mask][:, keep], axis=0)
                    values = profile_models(normalized, x.astype(np.float64))
                    arrays[profile_key] = np.array([x, raw, normalized], dtype=np.float32)
                else:
                    values = {name: (np.nan, np.nan, "fewer than six usable blocks", [np.nan]*5)
                              for name in ESTIMATORS}
                    raw = np.median(blocks[:, keep], axis=0)
                    arrays[profile_key] = np.array([x, raw, np.full(len(x), np.nan)], dtype=np.float32)
                for method, (width, rms, flag, params) in values.items():
                    rows.append({"series": series, "site": site, "side": side, "direction": direction,
                                 "x_mm": record["stage_mm"][0], "y_mm": record["stage_mm"][1],
                                 "manual_z_um": record["initial_z_um"], "target_um": target, "z_um": z,
                                 "channel": chan, "window_half_px": window, "estimator": method,
                                 "profile_key": profile_key, "accepted_blocks": int(mask.sum()),
                                 "median_contrast_dn": float(np.median(abs(contrast))),
                                 "width_px": width, "fit_rms": rms, "flags": flag, "parameters": params, **diagnostics})
    geo = {"series": series, "site": site, "angle_deg_from_strip_length": np.degrees(np.arctan(maps[2])),
           "center_perpendicular_px": maps[3]}
    return rows, arrays, geo
