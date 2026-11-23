"""Recompute autofocus scores from saved cross stacks without opening hardware."""

import argparse
import csv
import json
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from time import perf_counter_ns

import cv2
import matplotlib
import numpy as np
from PIL import Image
from scipy.optimize import OptimizeWarning, curve_fit
from scipy.signal import find_peaks, peak_prominences, peak_widths

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle


@dataclass(frozen=True)
class Frame:
    run: str
    site: str
    attempt: str
    sweep: str
    index: int
    path: Path
    z: float | None
    target: float | None
    number: int | None
    exposure: int | None
    gain: int | None
    exposure_source: str
    anchor_score: float
    sensor_roi: tuple | None = None

    @property
    def group(self):
        return self.run, self.site, self.attempt, self.sweep


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def optional_float(value):
    if value in (None, ""):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) else None


def image_path(directory, name):
    windows = PureWindowsPath(name)
    relative = windows.name if windows.is_absolute() or Path(name).is_absolute() else Path(*windows.parts)
    path = directory / relative
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def read_saved_stack(manifest, name):
    doc = load_json(manifest)
    full = all(row.get("full_frame_path") for row in doc["frames"])
    for index, row in enumerate(doc["frames"]):
        m = row.get("metadata", {})
        roi = doc.get("roi_xywh")
        z = optional_float(row.get("z_um"))
        units = str(doc.get("readback_units") or "um").split(",", 1)[0].strip()
        if units not in ("um", "µm"):
            z = None
        yield Frame(name, "cross", "standard", row.get("direction", "sweep"), index,
                    image_path(manifest.parent, row["full_frame_path"] if full else row["path"]),
                    z, optional_float(row.get("target_um")), row.get("frame_number"),
                    m.get("exposure_us"), m.get("gain"), "frame" if m.get("exposure_us") is not None else "unknown",
                    float(row.get("log_energy", 0)), tuple(roi) if roi and not full else None)


def read_map_crops(manifest, name):
    with manifest.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream)) if manifest.suffix == ".csv" else json.load(stream)
    initial = load_json(manifest.parent / "run.json")["initial_camera"]
    for index, row in enumerate(rows):
        m = row.get("metadata") or initial
        roi = tuple(int(row[k]) for k in ("roi_x", "roi_y", "roi_w", "roi_h")) if "roi_x" in row else None
        yield Frame(name, row["site"], row.get("attempt") or "standard", row["phase"], index,
                    image_path(manifest.parent, row.get("crop") or row["path"]),
                    optional_float(row.get("z_um")), optional_float(row.get("target_um")), int(row["frame_number"]),
                    m.get("exposure_us"), m.get("gain"), "frame" if row.get("metadata") else "run initial camera",
                    float(row["log_energy"]), roi)


def settled_burst(manifest, count=2):
    doc = load_json(manifest)
    index = 0
    for trial in doc["trials"]:
        if trial["direction"] not in ("forward", "reverse"):
            continue
        frames = {(f["number"], f["sdk_end_time64"]): f for f in trial["frames"]}
        keys = trial["baseline_keys"][-count:]
        if len(keys) != count:
            raise ValueError("Expected settled baseline frames for each timing height")
        for key in keys:
            metadata = frames[tuple(key)]
            if metadata["received_s"] < trial["settled_s"]:
                raise ValueError("Timing baseline arrived before settle")
            yield Frame("settled_0p1", doc["site_id"], "baseline", trial["direction"], index,
                        image_path(manifest.parent, metadata["file"]), optional_float(trial["actual_z_um"]),
                        optional_float(trial["target_um"]), metadata["number"], metadata.get("exposure_us"),
                        doc["settings"].get("gain"), "frame exposure; run gain", 0.)
            index += 1


def archive_frames(base):
    home = base / "take_home"
    yield from read_saved_stack(home / "01_wide_cross/stack.json", "wide")
    for name, folder in (
        ("fast", "03_fast_3x3"), ("narrow", "04a_direct_2x2_narrow"), ("wider", "04b_direct_2x2_wider"),
    ):
        yield from read_map_crops(home / folder / "cross_crops.csv", name)
    yield from read_map_crops(base / "outer_plane/plane_scan/cross_crops.json", "outer")
    yield from settled_burst(home / "05_z_timing/0p1um_fine_curve/experiment.json")


def load_pixels(path):
    with Image.open(path) as im:
        pixels = np.asarray(im)
    if pixels.dtype != np.uint8 or pixels.ndim not in (2, 3) or (pixels.ndim == 3 and pixels.shape[2] != 3):
        raise ValueError(f"Expected unscaled 8-bit grayscale or RGB pixels in {path}")
    return pixels


def grayscale(pixels):
    pixels = pixels.astype(np.float32)
    return cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY) if pixels.ndim == 3 else pixels


MARGIN = 8
BORDER = cv2.BORDER_REFLECT_101


@lru_cache
def log_kernels(sigma):
    x = np.arange(-4*sigma, 4*sigma+1, dtype=float)
    g = np.exp(-x*x/(2*sigma*sigma))
    g /= g.sum()
    d2 = (x*x/sigma**4 - 1/sigma**2)*g
    return g, d2-d2.mean()


def log_map(g, sigma):
    smooth, deriv = log_kernels(sigma)
    return (cv2.sepFilter2D(g, -1, smooth, deriv, borderType=BORDER) +
            cv2.sepFilter2D(g, -1, deriv, smooth, borderType=BORDER))**2


def tenengrad(g):
    return (cv2.Sobel(g, -1, 1, 0, scale=.125, borderType=BORDER)**2 +
            cv2.Sobel(g, -1, 0, 1, scale=.125, borderType=BORDER)**2)


def gradient_energy(g):
    return (np.roll(g, -1, axis=0)-g)**2 + (np.roll(g, -1, axis=1)-g)**2


def modified_laplacian(g):
    return sum(abs(2*g-np.roll(g, 1, axis=a)-np.roll(g, -1, axis=a)) for a in (0, 1))


METRICS = {
    "Tenengrad": tenengrad,
    "Brenner X": lambda g: (np.roll(g, -1, axis=1)-np.roll(g, 1, axis=1))**2,
    "Brenner Y": lambda g: (np.roll(g, -1, axis=0)-np.roll(g, 1, axis=0))**2,
    "Gradient energy": gradient_energy,
    "Laplacian variance": lambda g: cv2.Laplacian(g, -1, ksize=1, borderType=BORDER),
    "Modified Laplacian": modified_laplacian,
    "Normalized variance": lambda g: g,
    "LoG sigma 1": lambda g: log_map(g, 1),
    "LoG sigma 2": lambda g: log_map(g, 2),
}
SELECTED = ("Tenengrad", "Modified Laplacian", "LoG sigma 1", "LoG sigma 2")


def score_image(gray, mask, names):
    trim = np.s_[MARGIN:-MARGIN, MARGIN:-MARGIN]
    inside = mask[trim] if mask is not None else None
    if min(gray.shape) <= 2*MARGIN or (inside is not None and not inside.any()):
        raise ValueError("ROI is too small for a common derivative margin")
    scores, times = {}, {}
    for name in names:
        start = perf_counter_ns()
        values = METRICS[name](gray)[trim]
        if inside is not None:
            values = values[inside]
        if name == "Normalized variance":
            score = values.var() / max(float(values.mean()), 1e-6)
        elif name == "Laplacian variance":
            score = values.var()
        else:
            score = values.mean()
        times[name] = (perf_counter_ns()-start)/1e6
        scores[name] = float(score)
    return scores, times


def rois(reference, rectangle=None):
    h, w = reference.shape[:2]
    if rectangle is None:
        width, height = min(w, 400), min(h, 400)
        rectangle = (max(0, (w-width)//2), max(0, (h-height)//2), width, height)
    x, y, width, height = rectangle
    if x < 0 or y < 0 or width < 80 or height < 80 or x+width > w or y+height > h:
        raise ValueError(f"Cross rectangle {rectangle} must fit {w}x{h} and be at least 80x80")
    crop = grayscale(reference)[y:y+height, x:x+width]
    smooth = cv2.GaussianBlur(crop, (0, 0), 1.2)
    gx = abs(cv2.Sobel(smooth, -1, 1, 0, borderType=BORDER))
    gy = abs(cv2.Sobel(smooth, -1, 0, 1, borderType=BORDER))
    strength = cv2.magnitude(gx, gy)
    strong = (strength >= np.quantile(strength[MARGIN:-MARGIN, MARGIN:-MARGIN], .96)) & (strength > 0)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    yield "saved_image", (0, 0, w, h), None
    yield "cross_crop", rectangle, None
    for label, selected in (
        ("edge_band", strong),
        ("horizontal_edge", strong & (gy > 1.5*gx)),
        ("vertical_edge", strong & (gx > 1.5*gy)),
    ):
        mask = cv2.dilate(selected.astype(np.uint8), kernel).astype(bool)
        if mask[MARGIN:-MARGIN, MARGIN:-MARGIN].any():
            yield label, rectangle, mask


def apply_roi(gray, rectangle):
    x, y, w, h = rectangle
    return gray[y:y+h, x:x+w]


def collect_curve(rows):
    """Median by requested height when available, using median actual readback for the fit."""
    physical = all(row["z_um"] is not None for row in rows)
    targets = physical and all(row["target_um"] is not None for row in rows)
    groups = defaultdict(list)
    for row in rows:
        key = row["target_um"] if targets else row["z_um"] if physical else row["index"]
        groups[key].append(row)
    z, y, repeats = [], [], []
    for group in groups.values():
        z.append(np.median([r["z_um"] if physical else r["index"] for r in group]))
        y.append(np.median([r["score"] for r in group]))
        repeats.append(len(group))
    order = np.argsort(z)
    z, y, repeats = np.asarray(z)[order], np.asarray(y)[order], np.asarray(repeats)[order]
    return z, y, repeats, "um" if physical else "frame index"


def gaussian(x, baseline, amplitude, center, sigma):
    return baseline + amplitude*np.exp(-.5*((x-center)/sigma)**2)


def fit_methods(z, score, index, eligible):
    peaks = {"sample": z[index]}
    status = {"sample": "ok" if eligible is None else eligible}
    fitted = {}
    for method, half in (("parabola3", 1), ("quadratic5", 2), ("gaussian7", 3)):
        peaks[method] = None
        if eligible is not None or index < half or index+half >= len(z):
            status[method] = eligible or "insufficient_bracket"
            continue
        sl = slice(index-half, index+half+1)
        x, y = z[sl]-z[index], score[sl]
        y = (y-y.min())/max(float(np.ptp(y)), 1e-20)
        if method == "gaussian7":
            step, span = min(np.diff(x)), np.ptp(x)
            if y[half]-max(y[0], y[-1]) < .12:
                status[method] = "unresolved_tail"
                continue
            # A free background can be below the local minimum after normalization.
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", OptimizeWarning)
                    coef, _ = curve_fit(gaussian, x, y, p0=[-.1, 1.1, 0., span/4],
                                        bounds=([-2., .05, x[0], step/4], [1., 4., x[-1], span]),
                                        maxfev=500)
            except (RuntimeError, ValueError, OptimizeWarning):
                status[method] = "fit_failed"
                continue
            center = coef[2]
            predicted = gaussian(x, *coef)
            if not step*.26 < coef[3] < span*.98:
                status[method] = "unresolved_width"
                continue
        else:
            coef = np.polyfit(x, y, 2)
            if coef[0] >= -1e-15:
                status[method] = "nonconcave"
                continue
            center = -coef[1]/(2*coef[0])
            predicted = np.polyval(coef, x)
        if not z[index-1]-z[index] <= center <= z[index+1]-z[index]:
            status[method] = "vertex_outside_neighbor_bracket"
            continue
        if np.sqrt(np.mean((predicted-y)**2)) > .12:
            status[method] = "poor_local_shape"
            continue
        peaks[method], status[method] = float(z[index]+center), "ok"
        fitted[method] = (x, y, coef)
    return peaks, status, fitted


def describe_curve(z, y):
    k = int(np.argmax(y))
    span = float(np.ptp(y))
    interior = 0 < k < len(y)-1
    prominence, width = 0., None
    if interior and span > 0:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=UserWarning)
            prominence = float(peak_prominences(y, [k])[0][0])
            if prominence > 0:
                _, _, left, right = peak_widths(y, [k])
                width = float(np.diff(np.interp([left[0], right[0]], np.arange(len(z)), z))[0])
    local, _ = find_peaks(y, prominence=max(.05*span, 1e-20))
    secondary = [p for p in local if p != k]
    competing = [p for p in secondary if abs(p-k) > 1 and y[p] >= y[k]-.15*span]
    if len(z) > 2 and span > 0 and np.all(np.diff(z) > 0):
        expected = y[:-2] + np.diff(z)[:-1]/(z[2:]-z[:-2])*(y[2:]-y[:-2])
        roughness = float(np.mean(abs(y[1:-1]-expected))/span)
    else:
        roughness = None
    fraction = span/max(float(y[k]), 1e-20)
    if len(z) < 3 or (np.diff(z) <= 0).any():
        reason = "insufficient_or_repeated_readback"
    elif not interior:
        reason = "boundary_peak"
    elif fraction < .08 or prominence <= 0:
        reason = "flat_or_unbracketed"
    elif competing:
        reason = "competing_peak"
    else:
        reason = None
    peaks, status, fits = fit_methods(z, y, k, reason)
    return dict(sample_max=float(y[k]), span_fraction=fraction, prominence=prominence, width_half_prominence=width,
                roughness=roughness, secondary_count=len(secondary),
                secondary_positions=";".join(f"{z[p]:.5g}" for p in secondary),
                competing_count=len(competing)), peaks, status, fits


def write_table(path, rows):
    rows = list(rows)
    if not rows:
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)


CONDITIONS = ("half_size", "quarter_size", "noise_2", "noise_5", "noise_10",
              "brightness_0p7", "brightness_1p3", "offset_10", "faint_plus_noise_2")


def changed_image(gray, condition, seed):
    if condition.endswith("_size"):
        factor = .5 if condition == "half_size" else .25
        return cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    rng = np.random.default_rng(seed)
    if condition.startswith("noise_"):
        gray = gray + rng.normal(0, int(condition[6:]), gray.shape)
    elif condition == "faint_plus_noise_2":
        mean = gray.mean()
        gray = mean + .30*(gray-mean) + rng.normal(0, 2, gray.shape)
    elif condition == "offset_10":
        gray = gray + 10
    else:
        gray = gray * (.7 if condition == "brightness_0p7" else 1.3)
    return np.clip(np.rint(gray), 0, 255).astype(np.float32)


def reference_for(frames):
    if any(frame.anchor_score for frame in frames):
        return max(frames, key=lambda frame: frame.anchor_score)
    positions = [f.z if f.z is not None else f.index for f in frames]
    return frames[int(np.argmin(abs(np.asarray(positions)-np.median(positions))))]


def benchmark(frames, rectangle):
    by_site = defaultdict(list)
    for frame in frames:
        by_site[frame.run, frame.site].append(frame)
    curves, frame_table, score_table, regions = defaultdict(list), [], [], {}
    for site, group in sorted(by_site.items()):
        anchor = reference_for(group)
        reference = load_pixels(anchor.path)
        selections = list(rois(reference, rectangle))
        regions[site] = (anchor, reference, selections)
        for frame in group:
            loaded = perf_counter_ns()
            pixels = load_pixels(frame.path)
            load_ms = (perf_counter_ns()-loaded)/1e6
            if pixels.shape != reference.shape or frame.sensor_roi != anchor.sensor_roi:
                raise ValueError(f"Saved image/ROI geometry changed at {frame.path}")
            gray = grayscale(pixels)
            metadata = dict(run=frame.run, site=frame.site, attempt=frame.attempt, sweep=frame.sweep,
                            index=frame.index, path=str(frame.path), z_um=frame.z, target_um=frame.target,
                            camera_frame=frame.number, exposure_us=frame.exposure, gain=frame.gain,
                            exposure_source=frame.exposure_source, width=gray.shape[1], height=gray.shape[0],
                            sensor_roi_xywh=frame.sensor_roi, load_ms=load_ms,
                            gray_mean=float(gray.mean()), clipped_fraction=float(np.mean(pixels == 255)))
            frame_table.append(metadata)

            def measure(roi, channel, condition, plane, mask, metrics):
                scores, times = score_image(plane, mask, metrics)
                score_table.append(dict(run=frame.run, site=frame.site, attempt=frame.attempt, sweep=frame.sweep,
                                        index=frame.index, roi=roi, channel=channel, condition=condition,
                                        **scores, **{f"{m} ms": v for m, v in times.items()}))
                for metric in metrics:
                    key = (*frame.group, frame.exposure, frame.gain, roi, channel, condition, metric)
                    curves[key].append(dict(index=frame.index, z_um=frame.z, target_um=frame.target,
                                            score=scores[metric], runtime_ms=times[metric]))

            for label, box, mask in selections:
                measure(label, "gray", "recorded", apply_roi(gray, box), mask, METRICS)
                if pixels.ndim == 3 and label in ("saved_image", "edge_band"):
                    for i, channel in enumerate("RGB"):
                        plane = apply_roi(pixels[..., i], box).astype(np.float32)
                        measure(label, channel, "recorded", plane, mask, SELECTED)
            if frame.run == "fast" and frame.sweep in ("forward", "reverse"):
                for condition in CONDITIONS:
                    changed = changed_image(gray, condition, 20261120+frame.index)
                    measure("saved_image", "gray", condition, changed, None, METRICS)
    return frame_table, score_table, curves, regions


KEYS = ("run", "site", "attempt", "sweep", "exposure_us", "gain", "roi", "channel", "condition", "metric")


def summarize_curves(curves):
    spectra, estimates = {}, []
    for key, rows in curves.items():
        z, y, repeats, unit = collect_curve(rows)
        info, peaks, status, fits = describe_curve(z, y)
        record = dict(dict(zip(KEYS, key)), unit=unit, first_z=z[0], last_z=z[-1], frames=len(rows),
                      positions=len(z), minimum_repeats=int(repeats.min()),
                      median_score_ms=float(np.median([r["runtime_ms"] for r in rows])), **info)
        estimates.append(dict(record, **{f"{k}_z": v for k, v in peaks.items()},
                              **{f"{k}_status": v for k, v in status.items()}))
        spectra[key] = (z, y, peaks, status, fits)
    return estimates, spectra


def compare_estimates(rows, dimension, levels, compare_type):
    pivot = KEYS.index(dimension)
    paired = defaultdict(dict)
    for row in rows:
        if row[dimension] in levels:
            key = tuple(row[k] for k in KEYS)
            paired[key[:pivot]+key[pivot+1:]][row[dimension]] = row
    for group in paired.values():
        left, right = [group.get(value) for value in levels]
        if left is None or right is None or left["unit"] != right["unit"] or min(left["positions"],right["positions"]) < 3:
            continue
        common = {k: left[k] for k in KEYS if k != dimension}
        for method in ("sample", "parabola3", "quadratic5", "gaussian7"):
            a, b = left[f"{method}_z"], right[f"{method}_z"]
            ok = left[f"{method}_status"] == right[f"{method}_status"] == "ok"
            yield dict(common, comparison=compare_type, left=levels[0], right=levels[1],
                       unit=left["unit"], fit=method, left_status=left[f"{method}_status"],
                       right_status=right[f"{method}_status"], left_z=a, right_z=b,
                       right_minus_left=b-a if ok else None)


def resampling(spectra):
    for key, (z, y, peaks, status, _) in spectra.items():
        run, _, _, sweep, _, _, roi, channel, condition, _ = key
        if (run, roi, channel, condition) != ("fast", "saved_image", "gray", "recorded") or sweep not in ("forward", "reverse"):
            continue
        for stride in (2, 3):
            for offset in range(stride):
                _, sub, validity, _ = describe_curve(z[offset::stride], y[offset::stride])
                # Three or more samples support a local parabola. Report failures explicitly.
                for method in ("sample", "parabola3"):
                    ok = status[method] == validity[method] == "ok"
                    yield dict(dict(zip(KEYS, key)), stride=stride, offset=offset, fit=method,
                               reference_z=peaks[method], reduced_z=sub[method],
                               reduced_status=validity[method], original_status=status[method],
                               right_minus_left=sub[method]-peaks[method] if ok else None)


def all_comparisons(estimates):
    recorded = [r for r in estimates if r["condition"] == "recorded"]
    yield from compare_estimates(recorded, "sweep", ("forward", "reverse"), "within_visit")
    yield from compare_estimates(recorded, "sweep", ("coarse", "coarse_shifted"), "shifted_coarse")
    fine = [dict(r, attempt="fine") for r in recorded if r["sweep"] in ("forward", "reverse")
            and (r["run"] in ("fast", "settled_0p1") or r["attempt"] == "full_fallback")]
    for run in ("narrow", "wider", "settled_0p1"):
        yield from compare_estimates(fine, "run", ("fast", run), "between_visits")
    for channel in "RGB":
        yield from compare_estimates(recorded, "channel", ("gray", channel), "color")
    for channel in "RB":
        yield from compare_estimates(recorded, "channel", ("G", channel), "color")
    for roi in ("cross_crop", "edge_band", "horizontal_edge", "vertical_edge"):
        yield from compare_estimates(recorded, "roi", ("saved_image", roi), "roi")
    for condition in CONDITIONS:
        yield from compare_estimates(estimates, "condition", ("recorded", condition), "stress")


def nonempty_groups(spectra):
    grouped = defaultdict(list)
    for key, series in spectra.items():
        if key[8] == "recorded" and key[6] == "saved_image" and len(series[0]) >= 3:
            grouped[key[:3]].append((key, series))
    return grouped


def focus_panels(entries, *, rgb=False, physical=True):
    names = SELECTED if rgb else tuple(METRICS)
    cols = 2 if rgb else 3
    rows = int(np.ceil(len(names)/cols))
    fig, axes = plt.subplots(rows, cols, figsize=(10.5, 2.3*rows), layout="constrained")
    colors = dict(gray="#343b44", R="#b23339", G="#25704e", B="#2e61a7")
    styles = dict(forward="-", reverse="--", coarse=":", coarse_shifted="-.")
    phases = {key[3] for key, _ in entries}
    rgb_phase = "forward" if "forward" in phases else ("reverse" if "reverse" in phases else sorted(phases)[0])
    for ax, metric in zip(axes.flat, names):
        observed = set()
        for key, (z, y, _, _, _) in entries:
            _, _, _, phase, exposure, gain, _, channel, _, name = key
            if name != metric or (not rgb and channel != "gray") or (rgb and phase != rgb_phase):
                continue
            color = colors[channel] if rgb else None
            label = channel if rgb else phase
            if label in observed:
                label = f"{label} {exposure} µs g{gain}"
            observed.add(label)
            values = y/max(y.max(), 1e-20) if rgb else y
            ax.plot(z, values, styles.get(phase, "-"), color=color, marker=".", markersize=2.5, label=label)
        ax.set(title=metric, xlabel="Z (µm)" if physical else "Frame index",
               ylabel="Fraction of own peak" if rgb else "Raw score")
        if observed:
            ax.legend(fontsize=7)
        ax.ticklabel_format(useOffset=False)
    return fig


def image_overview(out, groups, regions, frames):
    chosen = [key for key in (("wide", "cross", "standard"), ("fast", "r002_c002", "standard"),
                              ("outer", "bottom_left", "standard")) if key in groups]
    chosen = chosen or [next(iter(groups))]
    by_group = defaultdict(list)
    for frame in frames:
        by_group[frame.group[:3]].append(frame)
    fig, axes = plt.subplots(len(chosen), 5, figsize=(11, 2.45*len(chosen)), squeeze=False, layout="constrained")
    for row, group in zip(axes, chosen):
        reference = regions[group[:2]][0]
        positions = [f for f in by_group[group] if f.sweep != "verification"]
        physical = all(f.z is not None for f in positions)
        coordinate = (lambda f: f.z) if physical else (lambda f: f.index)
        ordered = sorted(positions, key=coordinate)
        targets = np.linspace(coordinate(ordered[0]), coordinate(ordered[-1]), 5)
        if group[0] == "wide" and physical:
            targets[1:4] = [reference.z-10, reference.z, reference.z+10]
        for i, (ax, target) in enumerate(zip(row, targets)):
            f = min(ordered, key=lambda item: abs(coordinate(item)-target))
            ax.imshow(load_pixels(f.path), cmap="gray", vmin=0, vmax=255)
            value = f"{f.z:.2f} µm" if physical else f"Frame {f.index}"
            ax.set_title(f"{group[0]} {group[1]}\n{value}" if i == 0 else value, fontsize=9)
            ax.set_axis_off()
    fig.savefig(out / "image_overview.png", dpi=145)
    plt.close(fig)


def plot_regions(out, regions):
    examples = [s for s in (("wide","cross"), ("fast","r002_c002"), ("outer","top_left")) if s in regions]
    examples = examples or [next(iter(regions))]
    fig, axes = plt.subplots(len(examples), 4, figsize=(10, 2.45*len(examples)), squeeze=False, layout="constrained")
    for row, site in zip(axes, examples):
        _, pixels, selections = regions[site]
        for ax, label in zip(row, ("cross_crop", "edge_band", "horizontal_edge", "vertical_edge")):
            ax.imshow(pixels, cmap="gray", vmin=0, vmax=255)
            match = next((part for part in selections if part[0] == label), None)
            if match:
                _, (x, y, w, h), mask = match
                ax.add_patch(Rectangle((x-.5,y-.5), w,h, fill=False, ec="#ffd35b", lw=1))
                if mask is not None:
                    overlay = np.zeros((h,w,4))
                    overlay[mask] = (.1,1.,.75,.5)
                    ax.imshow(overlay, extent=(x-.5,x+w-.5,y+h-.5,y-.5))
            ax.set_title(f"{site[0]} {site[1]}\n{label.replace('_',' ')}", fontsize=10)
            ax.set(xlim=(-.5,pixels.shape[1]-.5), ylim=(pixels.shape[0]-.5,-.5))
            ax.set_axis_off()
    fig.savefig(out / "roi_placement.png", dpi=140)
    plt.close(fig)


def plot_fits(out, entries, physical):
    fig, axes = plt.subplots(2, 2, figsize=(9.4,6.4), layout="constrained")
    for ax, metric in zip(axes.flat, SELECTED):
        matches = [(k,v) for k,v in entries if k[7] == "gray" and k[-1] == metric]
        if matches:
            _, (z, scores, peaks, status, fitted) = next(
                ((k,v) for k,v in matches if k[3] == "forward"), matches[0])
            ax.plot(z, scores, "ko", label="Samples", markersize=3)
            center_idx = np.argmax(scores)
            for method, (x, _, coef) in fitted.items():
                line = np.linspace(x[0], x[-1], 100)
                half = (len(x)-1)//2
                sample = scores[center_idx-half:center_idx+half+1]
                y = gaussian(line, *coef) if method == "gaussian7" else np.polyval(coef, line)
                points, = ax.plot(line+z[center_idx], sample.min()+y*np.ptp(sample),
                                  label=f"{method} at {peaks[method]:.3f}")
                ax.axvline(peaks[method], color=points.get_color(), alpha=.35)
            rejected = [f"{m}: {status[m].replace('_',' ')}" for m in ("parabola3","quadratic5","gaussian7") if m not in fitted]
            if rejected:
                ax.text(.02,.02, "\n".join(rejected), transform=ax.transAxes, fontsize=7, va="bottom")
            ax.legend(fontsize=7)
        ax.set(title=metric, xlabel="Z (µm)" if physical else "Frame index", ylabel="Raw score")
        ax.ticklabel_format(useOffset=False)
    fig.savefig(out / "peak_fits.png", dpi=145)
    plt.close(fig)


def generate_plots(out, spectra, regions, frames, estimates):
    groups = nonempty_groups(spectra)
    if not groups:
        return
    units = {tuple(r[k] for k in KEYS):r["unit"] for r in estimates}
    with PdfPages(out / "focus_curves_all.pdf") as pdf:
        for group, entries in groups.items():
            for coordinate in sorted({units[key] for key, _ in entries}):
                matching = [(key,series) for key,series in entries if units[key] == coordinate]
                fig = focus_panels(matching, physical=coordinate == "um")
                fig.suptitle(" / ".join(group))
                pdf.savefig(fig)
                plt.close(fig)
    group = ("fast", "r002_c002", "standard")
    group = group if group in groups else next(iter(groups))
    entries = [(k,v) for k,v in groups[group] if k[3] in ("forward","reverse")] or groups[group]
    unit = units[entries[0][0]]
    entries = [(k,v) for k,v in entries if units[k] == unit]
    for rgb, name in ((False,"focus_curves"), (True,"rgb_focus_curves")):
        fig = focus_panels(entries, rgb=rgb, physical=unit == "um")
        fig.suptitle(" / ".join(group))
        fig.savefig(out / f"{name}.png", dpi=145)
        plt.close(fig)
    image_overview(out, groups, regions, frames)
    plot_regions(out, regions)
    plot_fits(out, entries, unit == "um")


def write_overview(out, frame_table, estimates):
    def existing_links(links):
        return " · ".join(f"[{title}]({path})" for title, path in links if (out/path).is_file())

    contents = [
        "# Offline autofocus replay", "",
        existing_links([("Frame inventory", "frames.csv"), ("Per-frame scores", "scores.csv"),
                        ("Peak estimates", "estimates.csv"), ("Paired comparisons", "comparisons.csv"),
                        ("Reduced sampling", "resampling.csv")]), "",
        "| Run | Frames | Measured Z available | Image sizes | Exposure records (µs) | Median image load (ms) |",
        "| --- | ---: | ---: | --- | --- | ---: |",
    ]
    for run in sorted({r["run"] for r in frame_table}):
        frames = [r for r in frame_table if r["run"] == run]
        sizes = ", ".join(sorted({f'{r["width"]}×{r["height"]}' for r in frames}))
        exposures = ", ".join(sorted({str(r["exposure_us"] or "unknown") for r in frames}))
        physical = sum(r["z_um"] is not None for r in frames)
        contents.append(f"| {run} | {len(frames)} | {physical} | {sizes} | {exposures} | "
                        f"{np.median([r['load_ms'] for r in frames]):.2f} |")
    contents.extend(["", "Image load includes decoding. Metric runtime includes the derivative and ROI reduction. "
                     "Grayscale conversion, disk read and fixed-mask construction are outside metric runtime.",
                     "", f"Curve estimates, including rejected fits and single-position records: {len(estimates)}. "
                     "Raw scores are in native metric units. Frame-index curves preserve manifest order within each sweep.",
                     "", existing_links([("Raw grayscale curves", "focus_curves_all.pdf"),
                                         ("Example focus curves", "focus_curves.png"),
                                         ("RGB comparison", "rgb_focus_curves.png"),
                                         ("Image overview", "image_overview.png"),
                                         ("ROI placement", "roi_placement.png"), ("Peak fits", "peak_fits.png")])])
    (out/"README.md").write_text("\n".join(contents)+"\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Dated archive with take_home and outer_plane subfolders")
    parser.add_argument("--stack", type=Path, action="append", default=[], help="Additional stack.json (repeatable)")
    parser.add_argument("--map-crops", type=Path, action="append", default=[],
                        help="Additional cross_crops.json or cross_crops.csv next to its run.json")
    parser.add_argument("--roi", type=int, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="Fixed feature rectangle in saved-image pixels")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args(argv)
    if not (args.archive or args.stack or args.map_crops):
        parser.error("Provide --archive, --stack or --map-crops")
    frames = list(archive_frames(args.archive)) if args.archive else []
    for index, manifest in enumerate(args.stack, start=1):
        frames.extend(read_saved_stack(manifest, f"stack_{index}_{manifest.parent.name}"))
    for index, manifest in enumerate(args.map_crops, start=1):
        frames.extend(read_map_crops(manifest, f"map_{index}_{manifest.parent.name}"))
    if not frames:
        parser.error("The supplied manifests contain no frames")
    args.output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    print(f"Scoring {len(frames)} images from {len({f.run for f in frames})} runs", flush=True)
    frame_table, score_table, curves, regions = benchmark(frames, args.roi)
    print(f"Fitting {len(curves)} curves", flush=True)
    estimates, spectra = summarize_curves(curves)
    out = args.output
    write_table(out/"frames.csv", frame_table)
    write_table(out/"scores.csv", score_table)
    write_table(out/"estimates.csv", estimates)
    write_table(out/"comparisons.csv", all_comparisons(estimates))
    write_table(out/"resampling.csv", resampling(spectra))
    write_table(out/"roi_definitions.csv", (
        dict(run=run, site=site, reference=str(anchor.path), reference_z=anchor.z, roi=label, x=box[0], y=box[1],
             width=box[2], height=box[3], scored_pixels=int(mask[MARGIN:-MARGIN, MARGIN:-MARGIN].sum())
             if mask is not None else (box[2]-2*MARGIN)*(box[3]-2*MARGIN))
        for (run, site), (anchor, _, selections) in regions.items() for label, box, mask in selections
    ))
    print("Writing focus-curve and ROI figures", flush=True)
    generate_plots(out, spectra, regions, frames, estimates)
    write_overview(out, frame_table, estimates)
    print(f"Benchmarked {len(frames)} saved images. Results: {out.resolve()}")


if __name__ == "__main__":
    main()
