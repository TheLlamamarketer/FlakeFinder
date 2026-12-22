"""Audit archived exposure groups without using the earlier selected exposures."""

import re
from pathlib import Path

import cv2
import numpy as np

from flakefinder.imaging.images import read_image
from tools.lab.dec21_broadband_50x import load


def local_wavelength(day, run, label):
    nm = int(label[:-2])
    if day == "2026-12-16" and "175452" in run and nm == 540:
        return 560, "Documented filter correction from operator note"
    if "154859" in run and nm in (540, 580):
        return None, "Suspect: oxide RGB signature matches the same-field 560 nm group"
    return nm, "Nominal label; passband and physical marking not independently verified"


def read_group(folder, journal):
    record = load(journal)
    if not record["frames"]:
        return None
    means, caps, ceilings, patch_stack = [], [], [], []
    image = None
    for frame in record["frames"]:
        pixels = read_image(folder / frame["file"])
        patches = np.stack([pixels[y:y+h, x:x+w].reshape(-1, 3) for x, y, w, h in record["rois"]])
        mean = patches.mean(axis=1)
        if not np.allclose(mean, frame["mean_dn"], atol=1e-8, rtol=0):
            raise ValueError(f"ROI journal disagrees with saved pixels at {journal}")
        means.append(mean)
        caps.append((patches >= 250).mean(axis=1))
        ceilings.append((pixels == 255).mean(axis=(0, 1)))
        patch_stack.append(patches)
        if image is None:
            image = pixels
    stack = np.asarray(patch_stack, dtype=np.float32)
    if len(stack) > 1:
        diff = np.diff(stack, axis=0)
        noise = np.sqrt(np.mean(np.var(diff, axis=2, ddof=1), axis=0)/2)
    else:
        noise = np.full(stack.shape[1::2], np.nan)
    return dict(name=record["name"], time=record["exposure_us"]/1000,
                mean=np.mean(means, axis=0), cap=np.max(caps, axis=0), ceiling=np.max(ceilings, axis=0),
                noise=noise, image=image[300:1600, 540:2340], count=len(stack),
                origin=np.asarray(record["rois"])[:, :2], recorded=record.get("alignment"))


def register_group(group, anchor, channel):
    def texture(array):
        gray = array[..., channel].astype(np.float32)
        return cv2.GaussianBlur(gray, (0, 0), 1.) - cv2.GaussianBlur(gray, (0, 0), 7.)

    left = texture(anchor["image"])
    right = texture(group["image"])
    window = cv2.createHanningWindow(left.shape[::-1], cv2.CV_32F)
    delta, response = cv2.phaseCorrelate(left, right, window)
    roi_delta = np.median(group["origin"]-anchor["origin"], axis=0)
    error = float(np.linalg.norm(np.asarray(delta)-roi_delta))
    return delta, float(response), error


def fit_groups(lights, channel, darks):
    times = np.asarray([g["time"] for g in lights])
    raw = np.array([g["mean"][:, channel] for g in lights])
    have_dark = np.array([t in darks for t in times])
    dark = np.array([darks[t]["mean"][:, channel] if t in darks else np.zeros(raw.shape[1]) for t in times])
    signal = raw-dark
    cap = np.asarray([g["cap"][:, channel].max() for g in lights])
    position = np.array([g["registration"][1] >= .2 and g["registration"][2] <= 1.5 for g in lights])
    usable = (cap <= .001) & (signal[:, -2:].min(axis=1) >= 8) & (signal[:, :-2].min(axis=1) >= 3) & position
    # Prefer the same usable levels across all specimen/oxide regions of a channel.
    # Assess lack of fit, and retain every passing level even if a different level has higher SNR.
    fit_mask = usable.copy()
    initial = np.flatnonzero(usable)
    if len(initial) >= 4:
        for i in initial:
            training = usable & (np.arange(len(times)) != i)
            a = np.c_[times[training], np.ones(training.sum())]
            co = np.linalg.lstsq(a, signal[training], rcond=None)[0]
            residual = np.abs(signal[i] - (times[i]*co[0]+co[1]))
            if np.max(residual/np.maximum(1., .02*signal[i])) > 2.:
                fit_mask[i] = False
        if fit_mask.sum() < 3:
            fit_mask = usable.copy()
    levels = times[fit_mask]
    slopes = np.full(raw.shape[1], np.nan)
    intercept = slopes.copy()
    affine = slopes.copy()
    residuals = np.full_like(raw, np.nan)
    if len(levels):
        slopes = levels@signal[fit_mask]/(levels@levels)
        residuals = signal-times[:, None]*slopes
    if len(levels) >= 3:
        affine, intercept = np.linalg.lstsq(np.c_[levels, np.ones(len(levels))], signal[fit_mask], rcond=None)[0]
        residuals = signal-times[:, None]*affine-intercept
    return dict(times=times, raw=raw, dark=dark, signal=signal, usable=usable, fit=fit_mask, zero=slopes,
                affine=affine, intercept=intercept, residuals=residuals, have_dark=have_dark)


def relative(value, oxide):
    return 100*(value/oxide-1) if np.isfinite(oxide) and oxide > 0 else None


def finite(x):
    return round(float(x), 7) if np.isfinite(x) else None


def audit_narrowband(history, local):
    attempts, detail, fits = [], [], []
    for day in ("2026-12-16", "2026-12-17"):
        root = history / day / "Spectra"
        for journal in sorted(root.glob("*/run.json")):
            run = load(journal)
            names = list(run.get("rois", {}))
            for attempt in run.get("bands", []):
                label = attempt["label"]
                if not re.fullmatch("[0-9]+nm", label):
                    continue
                location = journal.parent / attempt["attempt"]
                physical, evidence = local_wavelength(day, journal.parent.name, label)
                key = dict(day=day, run=journal.parent.name, attempt=location.name, nominal_label=label,
                           wavelength_nm=physical, wavelength_evidence=evidence, archived_state=attempt["status"],
                           camera_use="optical audit only; detector validation field" if "154859" in journal.parent.name
                           else "optical audit only")
                groups = [read_group(location, file) for file in sorted(location.glob("*/capture.json"))]
                groups = [g for g in groups if g is not None]
                lights = sorted((g for g in groups if g["name"].startswith("light-") and not g["name"].endswith("-return")),
                                key=lambda g: g["time"])
                returns = [g for g in groups if g["name"].endswith("-return")]
                darks = {g["time"]: g for g in groups if g["name"].startswith("dark-")}
                attempts.append(key | dict(light_levels=len(lights), returns=len(returns), dark_levels=len(darks),
                                            archived_frame_files=sum(1 for _ in location.rglob("*.tif"))))
                if not lights or len(names) < 3:
                    continue
                # Choose a registration anchor by signal and headroom, before any model comparison.
                oxide = np.array([g["mean"][-2:].mean(axis=0) for g in lights])
                channel = int(np.median(oxide, axis=0).argmax())
                anchor = min(lights, key=lambda g: abs(g["mean"][-2:, channel].mean()-105)
                             + 250*g["cap"][:, channel].max())
                for group in lights + returns:
                    group["registration"] = register_group(group, anchor, channel)
                for c, color in enumerate("RGB"):
                    f = fit_groups(lights, c, darks)
                    best = np.flatnonzero(f["fit"])
                    selected = min(best, key=lambda i: abs(f["signal"][i, -2:].mean()-105)) if len(best) else None
                    for i, group in enumerate(lights + returns):
                        initial = i < len(lights)
                        delta, response, error = group["registration"]
                        dark = darks.get(group["time"])
                        for k, name in enumerate(names):
                            detail.append(key | dict(group=group["name"], channel=color, region=name,
                                exposure_ms=group["time"], frames=group["count"], mean_dn=finite(group["mean"][k, c]),
                                dark_dn=finite(dark["mean"][k, c]) if dark is not None else None,
                                roi_ge250_fraction=finite(group["cap"][k, c]), full_frame_255_fraction=finite(group["ceiling"][c]),
                                repeat_pixel_noise_dn=finite(group["noise"][k, c]),
                                registration_anchor=anchor["name"], shift_x_px=finite(delta[0]), shift_y_px=finite(delta[1]),
                                phase_response=finite(response), roi_shift_disagreement_px=finite(error),
                                journal_alignment=group["recorded"], fit_used=bool(initial and f["fit"][i]),
                                display_exposure=bool(initial and i == selected), return_holdout=not initial,
                                linearity_residual_dn=finite(f["residuals"][i,k]) if initial else None))
                    for k, name in enumerate(names[:-2]):
                        zero, affine = f["zero"], f["affine"]
                        ret = returns[0] if returns else None
                        same = next((g for g in lights if ret is not None and g["time"] == ret["time"]), None)
                        returned = (ret["mean"][:, c]-darks[ret["time"]]["mean"][:, c]
                                    if ret and ret["time"] in darks else ret["mean"][:, c] if ret else None)
                        first = (same["mean"][:, c]-darks[same["time"]]["mean"][:, c]
                                 if same and same["time"] in darks else same["mean"][:, c] if same else None)
                        first_ratio = relative(first[k], first[-2:].mean()) if first is not None else None
                        return_ratio = relative(returned[k], returned[-2:].mean()) if returned is not None else None
                        chosen = f["signal"][selected] if selected is not None else np.full(len(names), np.nan)
                        fit_status = ("no accepted levels" if selected is None else "single accepted level; no linearity test"
                                      if len(best) == 1 else "two levels; free intercept not qualified"
                                      if len(best) == 2 else "affine residual tested")
                        fits.append(key | dict(channel=color, region=name, preferred_channel=c == channel,
                            fit_status=fit_status, accepted_exposures_ms=f["times"][f["fit"]].tolist(),
                            accepted_dark_matched_levels=int(np.count_nonzero(f["fit"] & f["have_dark"])),
                            oxide_rate_dn_per_ms=finite(zero[-2:].mean()), material_rate_dn_per_ms=finite(zero[k]),
                            zero_origin_contrast_pct=relative(zero[k], zero[-2:].mean()),
                            free_intercept_contrast_pct=relative(affine[k], affine[-2:].mean()),
                            free_intercept_material_dn=finite(f["intercept"][k]),
                            free_intercept_oxide_dn=finite(f["intercept"][-2:].mean()),
                            left_reference_contrast_pct=relative(zero[k], zero[-2]),
                            right_reference_contrast_pct=relative(zero[k], zero[-1]),
                            oxide_mismatch_pct=(None if relative(zero[-2], zero[-2:].mean()) is None
                                                else 2*relative(zero[-2], zero[-2:].mean())),
                            display_exposure_ms=lights[selected]["time"] if selected is not None else None,
                            display_raw_contrast_pct=relative(chosen[k], chosen[-2:].mean()),
                            display_minus_2dn_contrast_pct=relative(chosen[k]-2, chosen[-2:].mean()-2),
                            return_contrast_shift_pp=return_ratio-first_ratio if None not in (return_ratio, first_ratio) else None,
                            return_oxide_change_pct=relative(returned[-2:].mean(), first[-2:].mean()) if
                            returned is not None and first is not None else None))
    locals_by_field = {"Dec16-terrace": "175452", "Dec17-terrace": "151031", "Dec17-terrace-540": "153524",
                       "Dec17-monolayer": "154859"}
    local_values = {(locals_by_field[r["field"]], r["band"], r["region"], r["channel"], float(r["exposure_ms"])): r
                    for r in local if r["field"] in locals_by_field and r["region"].endswith("-seeded")
                    and r["repeat"] == "False"}
    for row in fits:
        region = f"{row['region']}-seeded"
        field = next((key for key in locals_by_field.values() if key in row["run"]), None)
        value = local_values.get((field, f"{row['wavelength_nm']}nm", region, row["channel"], row["display_exposure_ms"]))
        row["archived_local_oxide_contrast_pct"] = value["local_pct"] if value else None
        row["archived_expanded_mask_clip_pct"] = value["clip_pct"] if value else None
    return attempts, detail, fits
