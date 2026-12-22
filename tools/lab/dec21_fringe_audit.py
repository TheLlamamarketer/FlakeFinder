"""Re-evaluate wavelength-specific and broadband edge traces with fixed optical priors."""

from dataclasses import replace

import cv2
import numpy as np

from flakefinder.detection.compare_views import register_views
from flakefinder.imaging.images import read_image
from flakefinder.optics.directional_physics import material_edge_from_angles
from flakefinder.optics.edge_profiles import cross_edges, sample
from flakefinder.optics.fresnel import gold_cross_pair, wse2_on_oxide
from flakefinder.optics.research_physical import FIT_FILE, optical_terms
from tools.lab.dec21_aperture_models import annotated_edges, average_records, inputs
from tools.lab.dec21_aperture_recheck import image_stack
from tools.lab.dec21_broadband_50x import load
from tools.lab.dec21_diffraction_replay import X
from tools.lab.dec21_narrowband_audit import finite


def metrics(x, y):
    near = abs(x) <= 14
    left = np.mean(y[x <= -19])
    right = np.mean(y[x >= 19])
    if not np.isfinite(y[near]).all() or not np.isfinite(left+right):
        return {}
    x = x[near]
    y = y[near]
    upper = np.maximum(0., y-max(left, right))
    lower = np.maximum(0., min(left, right)-y)

    def peak(a):
        k = int(a.argmax())
        if a[k] == 0:
            return 0., None, None
        inside = a >= .5*a[k]
        lo = k
        hi = k
        while lo > 0 and inside[lo-1]:
            lo -= 1
        while hi+1 < len(x) and inside[hi+1]:
            hi += 1
        width = None if lo == 0 or hi == len(x)-1 else (
            np.interp(a[k]/2, a[lo-1:lo+1], x[lo-1:lo+1]) -
            np.interp(a[k]/2, a[hi:hi+2][::-1], x[hi:hi+2][::-1]))
        location = x[k] if k not in (0, len(x)-1) else None
        return a[k], location, -width if width is not None else None

    top, top_x, top_w = peak(upper)
    bottom, bottom_x, bottom_w = peak(lower)
    total = top+bottom
    return dict(overshoot_pp=top, undershoot_pp=bottom, excursion_pp=total,
                overshoot_x_px=top_x, undershoot_x_px=bottom_x,
                overshoot_fwhm_px=top_w, undershoot_fwhm_px=bottom_w,
                amplitude_asymmetry=(top-bottom)/total if total else None,
                plateau_step_pp=right-left)


def compare(key, measured, model=None):
    observed = metrics(X, measured)
    predicted = metrics(X, model) if model is not None else {}
    if not observed:
        return []
    defocus = key.get("defocus_um")
    if model is not None and (defocus is None or abs(defocus) <= .11):
        key = key | dict(measured_profile_pp=[finite(v) for v in measured],
                         predicted_profile_pp=[finite(v) for v in model])
    rows = []
    for metric, y in observed.items():
        p = predicted.get(metric)
        rows.append(key | dict(metric=metric, measured=y, predicted=p,
                               signed_residual=p-y if None not in (p, y) else None))
    if model is not None and predicted:
        keep = abs(X) <= 14
        error = float(np.sqrt(np.mean((model[keep]-measured[keep])**2)))
        # A target-fitted normal shift is only a sensitivity bound for geometry.
        # Both stacks and plateau amplitudes stay fixed.
        shifts = np.arange(-3, 3.01, .25)
        sequence = [np.interp(X[keep]-dx, X, model) for dx in shifts]
        errors = np.sqrt(np.mean((sequence-measured[keep])**2, axis=1))
        idx = int(errors.argmin())
        rows.extend((key | dict(metric="profile_rms_fixed_pp", measured=None, predicted=None, signed_residual=error),
                     key | dict(metric="profile_rms_target_shift_diagnostic_pp", measured=None, predicted=None,
                                signed_residual=float(errors[idx]), diagnostic_normal_shift_px=float(shifts[idx]))))
    return rows


def measured_trace(image, edge, channel, clip=None):
    signal, _, affected = sample(image, edge, X, point_clipping=True)
    signal = signal[:, channel]
    if affected[:, channel].any():
        return np.full_like(signal, np.nan)
    if clip is not None and np.any(sample(clip[..., None].astype(np.float32), edge, X)[0] > 0):
        return np.full_like(signal, np.nan)
    substrate = signal[X <= -19].mean()
    if substrate < 7:
        return np.full_like(signal, np.nan)
    return 100*(signal/substrate-1)


def forward_profile(wave, aperture, heights, edges, optics, coefficients):
    # Integrate multiple points across this nominal band. No effective RGB wavelengths.
    # The transmission within the nominal ±10 nm passband is unmeasured.
    nodes, weights = np.polynomial.legendre.leggauss(5)
    normals = tuple(tuple(-np.asarray(e.normal_xy)) for e in edges)
    signal, oxide = [], []
    for w in wave+nodes*.010:
        basis = optical_terms(optics["parameters"], w, aperture, heights, -X, optics["matrix"],
                              normals, angle_resolved=True)
        scaled = []
        for scale in (0., 1., 2.):
            def at_angle(na, pol):
                bg, flake = coefficients(w, na, pol)
                return bg, scale*flake

            curves, base = material_edge_from_angles(basis, at_angle, normalize=False)
            scaled.append(curves)
        signal.append(scaled)
        oxide.append(base)
    zero, one, two = (np.einsum("w,wszex->szex", weights, signal) /
                      np.einsum("w,wz->z", weights, oxide)[None, :, None, None])
    square = (two-2*one+zero)/2
    linear = one-zero-square
    return 100*(one-1), np.stack((square, linear, zero), axis=-1)


def condition_on_plateau(polynomial, measured):
    """Keep the physical phase and fit only the positive amplitude to the measured tail ratio."""
    if not np.isfinite(measured).all():
        return None
    left = polynomial[X <= -19].mean(axis=0)
    right = polynomial[X >= 19].mean(axis=0)
    desired = (1+measured[X >= 19].mean()/100)/(1+measured[X <= -19].mean()/100)
    if desired <= 0:
        return None
    roots = np.roots(right-desired*left)
    feasible = [float(root.real) for root in roots if abs(root.imag) < 1e-8 and root.real > 0]
    if not feasible:
        return None
    scale = min(feasible, key=lambda root: abs(root-1))
    curve = polynomial @ [scale**2, scale, 1.]
    base = curve[X <= -19].mean()
    if base <= 0:
        return None
    return 100*(curve/base-1), scale


def gold_profiles(history, cache):
    root = history / "2026-11-30/Spectra/filter-cross50"
    optics = load(FIT_FILE)
    rows = []
    rejected = load(cache / "dec11-review/gold-unscored-filtered-visits.json")
    qualified = load(cache / "dec11-review/gold-filtered-inputs.json")["visits"]
    selected = {}
    channels = {}
    for row in qualified:
        wave = int(row["wavelength_nm"])
        selected.setdefault(wave, set()).add(row["visit"].split("/")[-1])
        channels[wave] = "RGB".index(row["channel"])
    for wave, visits in selected.items():
        c = channels[wave]
        for visit in sorted(visits):
            folder = root / f"{wave}-nm" / visit / "stack"
            journal = folder / "stack.json"
            if not journal.is_file():
                rejected.append(dict(visit=visit, wavelength_nm=wave, reason="manifest unavailable"))
                continue
            data = load(journal)
            focus_frame = data.get("best_sample", {}).get("measurement")
            if not focus_frame:
                rejected.append(dict(visit=visit, wavelength_nm=wave, reason="no independent recorded image-focus anchor"))
                continue
            focus = focus_frame["z_um"]
            frames = [f for f in data["frames"] if f["direction"] == "forward"]
            anchor_row = min(frames, key=lambda f: abs(f["z_um"]-focus))
            anchor = read_image(folder / anchor_row["path"])
            # cross_edges normals point out of the gold. Reverse to expose oxide on x<0.
            edges = [replace(e, normal_xy=tuple(-np.asarray(e.normal_xy))) for e in cross_edges(anchor, channel=c)]
            if len(edges) < 4:
                rejected.append(dict(visit=visit, wavelength_nm=wave, reason="fewer than four valid native cross boundaries"))
                continue
            heights = np.array([f["z_um"]-focus for f in frames])
            # Nominal Au prior is explicitly provisional; never infer response from a gold fit here.
            predicted, polynomial = forward_profile(wave/1000, 2., heights, edges, optics,
                                                    lambda w, na, pol: gold_cross_pair(
                                                        w, gold_um=.150, oxide_um=.280,
                                                        transverse_na=na, polarization=pol))
            for frame, at, model, basis in zip(frames, heights, predicted, polynomial, strict=True):
                image = read_image(folder / frame["path"])
                for e, y, poly in zip(edges, model, basis, strict=True):
                    measured = measured_trace(image, e, c)
                    key = dict(sample="gold cross", visit=visit, wavelength_nm=wave, channel="RGB"[c],
                               edge=e.name, z_um=frame["z_um"], defocus_um=at, frame=frame["path"],
                               model="fixed Au 150 nm / oxide 280 nm; historical pupil; nominal 2 mm source")
                    rows.extend(compare(key, measured, y))
                    conditional = condition_on_plateau(poly, measured)
                    if conditional is not None:
                        curve, scale = conditional
                        rows.extend(compare(key | dict(model="conditional: gold phase + measured plateau",
                                                       fitted_amplitude_factor=scale), measured, curve))
    return rows, rejected


def terrace_profiles(history, cache, fits, measurement):
    """Compare local wavelength-specific terrace boundaries, never the detector holdout."""
    records = inputs(history, include_clipped=True, full_stacks=True)
    wide = records[-1]
    source = next(frame for frame in wide["frames"] if frame["path"] == "roi_0024.tif")
    full_anchor = read_image(wide["folder"] / source["full_frame_path"])
    pooled = np.rint(read_image(measurement).astype(np.float32)/257).astype(np.uint8)
    support = np.full(pooled.shape[:2], 255, np.uint8)
    reference = register_views(pooled, full_anchor, support, {}, exclude_bottom=0)
    def verified(proof):
        return (proof is not None and proof["inliers"] >= 15 and proof["inlier_rmse_target_px"] <= 1.5
                and .97 <= proof["pixel_scale_relative_to_reference"] <= 1.03)

    if not verified(reference):
        raise ValueError(f"Unverified December 11 narrowband geometry bridge: {reference}")
    inverse = np.vstack((cv2.invertAffineTransform(np.asarray(reference["matrix_reference_to_target"])), (0, 0, 1)))
    x, y, w, h = wide["crop"]
    crop_to_full = np.array([[1, 0, x], [0, 1, y], [0, 0, 1]])
    edges, pairs = annotated_edges(cache / "dec11-review")
    optics = load(FIT_FILE)
    rows, flags = [], []
    visits = {}
    valid = [row for row in fits if row["preferred_channel"] and row["display_exposure_ms"] is not None and
             row["wavelength_nm"] is not None and row["region"] == "A"]
    for row in valid:
        run = history / row["day"] / "Spectra" / row["run"]
        if run not in visits:
            choices = sorted(run.glob("unfiltered-end-*/light-wb0-[0-9]*/capture.json"))
            candidates = [(path, load(path)) for path in choices]
            verified_candidate = None
            for path, group in sorted(candidates, key=lambda item: abs(item[1]["exposure_us"]-30000)):
                broad = read_image(path.parent.parent / group["frames"][0]["file"])
                proof = register_views(pooled, broad, support, {}, exclude_bottom=0)
                if verified(proof):
                    verified_candidate = (proof, group)
                    break
            visits[run] = verified_candidate
        if visits[run] is None:
            flags.append(dict(visit=row["attempt"], reason="no verified broadband geometry bridge"))
            continue
        proof, anchor_capture = visits[run]
        transform = (np.vstack((proof["matrix_reference_to_target"], (0, 0, 1))) @ inverse @ crop_to_full)[:2]
        location = run / row["attempt"]
        journal = location / f"light-wb0-{int(round(row['display_exposure_ms']*1000))}" / "capture.json"
        capture = load(journal)
        motion = np.median(np.asarray(capture["rois"])[:, :2]-np.asarray(anchor_capture["rois"])[:, :2], axis=0)
        transform[:, 2] += motion
        c = "RGB".index(row["channel"])
        samples = []
        for frame in capture["frames"]:
            image = read_image(location / frame["file"])
            mapped = cv2.warpAffine(image, transform, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            clipped = cv2.warpAffine((image[..., c] >= 250).astype(np.float32), transform, (w, h),
                                     flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP) > 0
            samples.append([measured_trace(mapped, edge, c, clipped) for edge in edges])
        traces = np.mean(samples, axis=0)
        for pair in ((0, 1), (0, 2), (1, 2)):
            idx = np.all(pairs == pair, axis=1)
            chosen = [edge for edge, keep in zip(edges, idx, strict=True) if keep]
            forward, polynomial = forward_profile(row["wavelength_nm"]/1000, 2.4, [0.], chosen, optics,
                lambda w, na, pol: tuple(wse2_on_oxide(w, layer, transverse_na=na, polarization=pol) for layer in pair))
            for edge, obs, predict, poly in zip(chosen, traces[idx], forward[0], polynomial[0], strict=True):
                key = dict(sample="WSe2 provisional terrace", visit=row["attempt"], wavelength_nm=row["wavelength_nm"],
                           channel=row["channel"], edge=edge.name, layer_pair=pair, z_um=None, defocus_um=None,
                           frame=journal.parent.name, model="fixed 90 nm; nominal recorded focus proxy; historical pupil",
                           broadband_registration_inliers=proof["inliers"],
                           broadband_registration_rms_px=proof["inlier_rmse_target_px"],
                           bridge_to_Dec11_rms_px=reference["inlier_rmse_target_px"], capture_roi_shift_px=motion.tolist())
                rows.extend(compare(key, obs, predict))
                conditional = condition_on_plateau(poly, obs)
                if conditional is not None:
                    curve, scale = conditional
                    rows.extend(compare(key | dict(model="conditional: WSe2 phase + measured plateau",
                                                   fitted_amplitude_factor=scale), obs, curve))
    return rows, flags


def broadband_geometry(history, cache):
    """Broadband stack geometry control. No three-wavelength RGB optical fit."""
    records = inputs(history, include_clipped=True, full_stacks=True)
    average_records(records, cache / "dec21-aperture-ladder")
    edges, _ = annotated_edges(cache / "dec11-review")
    # Per Z fringe metrics remain measured camera-channel observations.
    rows = []
    for row in records:
        heights = row["frames"] if row["is_stack"] else row["selected"]
        for frame in heights:
            image = image_stack(row["folder"], [frame], crop=row["crop"])[0]
            for edge in edges:
                if not edge.name.startswith("P"):
                    continue
                moved = replace(edge, center_xy=tuple(np.array(edge.center_xy)+row["registration"]))
                trace = measured_trace(image, moved, 0)
                z = frame.get("z_um", frame.get("z_before_um"))
                key = dict(sample="WSe2 provisional terrace", visit=row["name"], wavelength_nm=None, channel="R",
                           edge=edge.name, z_um=z, defocus_um=z-row["focus"], frame=frame["path"],
                           model="measured broadband Z control", aperture_mm=row["iris"],
                           broadband_registration_rms_px=None, capture_roi_shift_px=row["registration"].tolist())
                rows.extend(compare(key, trace))
    return rows, records
