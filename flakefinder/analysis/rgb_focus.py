"""Compare RGB focus scores and peak estimators offline on fixed lossless crops."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path
import warnings

import numpy as np
from scipy.optimize import OptimizeWarning, curve_fit

from flakefinder.analysis.evidence_plots import manifest, plt, save_figure
from flakefinder.imaging.images import gray, read_image, write_json
from flakefinder.imaging.log_backends import ANALYSIS_BACKENDS, analysis_backend, score
from flakefinder.imaging.focus import estimate_focus
from flakefinder.workflows.focus_experiment import save_png
from flakefinder.analysis.autofocus_benchmark import collect_curve, describe_curve, gaussian, image_path, load_json, write_table


BANDS = {"R": "#b12b46", "G": "#288451", "B": "#2d63bc", "gray": "#222222"}
METHODS = ("parabola3", "quadratic5", "gaussian7", "edge_energy")


def channels(pixels):
    if pixels.ndim != 3 or pixels.shape[-1] != 3:
        raise ValueError("RGB focus replay requires original RGB pixels")
    return dict(zip(BANDS, (*np.moveaxis(pixels, 2, 0), gray(pixels))))


def normalize_shape(metadata):
    keys = ("exposure_us", "gain", "exposure_mode", "trigger_mode", "mode", "color", "width", "height",
            "roi_left", "roi_top")
    info = bytes.fromhex(metadata.get("sdk_image_info_hex", ""))
    codes = tuple(info[a:b].hex() for a, b in ((97, 100), (106, 110), (120, 132), (140, 152)))
    return tuple(metadata.get(key) for key in keys) + codes


def read_stack(path, backend):
    doc = load_json(path)
    if isinstance(doc, list):
        rows = doc
        run = load_json(path.parent/"run.json")
        objective = run["plan"]["recipe"]["objective"]
        roi = None
    else:
        rows = doc["frames"]
        objective = doc["objective"]
        roi = doc.get("roi_xywh")
    signature = {}
    for index, row in enumerate(rows):
        direction = row.get("direction") or row.get("phase") or "unspecified"
        site = row.get("site", "cross")
        source = image_path(path.parent, row.get("crop") or row["path"])
        pixels = read_image(source)
        geometry = tuple(row[k] for k in ("roi_x", "roi_y", "roi_w", "roi_h")) if "roi_x" in row else roi
        if geometry is None:
            geometry = [0, 0, pixels.shape[1], pixels.shape[0]]
        geometry = tuple(geometry)
        if tuple(pixels.shape[1::-1]) != geometry[2:]:
            raise ValueError(f"{source} does not match the recorded fixed RGB ROI")
        metadata = row.get("metadata", {})
        settings = (geometry, pixels.dtype.str, normalize_shape(metadata))
        if signature.setdefault(site, settings) != settings:
            raise ValueError(f"{path}: ROI geometry, bit depth or camera settings changed at {site}")
        limit = np.iinfo(pixels.dtype).max
        for band, values in channels(pixels).items():
            stats = dict(mean_dn=float(values.mean()), std_dn=float(values.std()),
                         floor_fraction=float(np.mean(values == 0)), clip_fraction=float(np.mean(values >= limit)),
                         saturation_dn=int(limit))
            for sigma in (1., 2.):
                yield dict(run=str(path.parent.resolve()), site=site, objective=objective, direction=direction,
                           index=index, image=str(source.resolve()), roi_xywh=geometry, sigma_px=sigma,
                           band=band, z_um=row["z_um"], target_um=row.get("target_um"),
                           frame_number=row.get("frame_number"), repeat=row.get("repeat"),
                           camera_exposure_us=metadata.get("exposure_us"), camera_gain=metadata.get("gain"),
                           camera_frame_format=metadata.get("color_format"),
                           camera_profile_bytes=normalize_shape(metadata)[-4:],
                           log_backend=analysis_backend(values.shape) if backend=="auto" else backend,
                           score=score(values, sigma, backend), **stats)


def archived_rows(path):
    """Use measured DN-derived scores already exported from the missing TIFF archive."""
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for index, row in enumerate(csv.DictReader(stream)):
            if row["metric"] not in ("LoG sigma 1", "LoG sigma 2") or row["band"] not in BANDS:
                continue
            if row.get("region", "cross") != "cross" or row.get("roi", "crop") != "crop":
                continue
            phase = row.get("phase", "forward")
            if phase not in ("forward", "reverse"):
                continue
            yield dict(run=row.get("run", path.stem), site=row.get("site", "cross"), objective=50,
                       direction=phase, index=index, sigma_px=float(row["metric"][-1]), band=row["band"],
                       z_um=float(row["z_um"]), target_um=float(row.get("target_um", row["z_um"])),
                       frame_number=row.get("frame_number"), score=float(row["score"]))


def edge_energy(z, baseline, amplitude, center, width):
    return baseline + amplitude / (1 + ((z-center)/width)**2)**1.5


def predict(method, x, coef):
    if method == "edge_energy":
        return edge_energy(x, *coef)
    if method == "gaussian7":
        return gaussian(x, *coef)
    return np.polyval(coef, x)


def edge_fit(x, y):
    step, span = float(min(np.diff(x))), float(np.ptp(x))
    middle = len(x)//2
    if y[middle]-max(y[0], y[-1]) < .12:
        return None, "unresolved_tail"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", OptimizeWarning)
            coef, _ = curve_fit(edge_energy, x, y, p0=[-.1, 1.1, 0., span/4],
                                bounds=([-2., .05, x[0], step/4], [1., 4., x[-1], span]),
                                maxfev=500)
    except (RuntimeError, ValueError, OptimizeWarning):
        return None, "fit_failed"
    if not step*.26 < coef[3] < span*.98:
        return None, "unresolved_width"
    if not x[middle-1] <= coef[2] <= x[middle+1]:
        return None, "vertex_outside_neighbor_bracket"
    if np.sqrt(np.mean((predict("edge_energy", x, coef)-y)**2)) > .12:
        return None, "poor_local_shape"
    return coef, "ok"


def fit_uncertainty(method, x, coef, residuals):
    dof = len(x)-len(coef)
    if dof <= 0:
        return None
    if method in ("parabola3", "quadratic5"):
        a, b = coef[:2]
        gradient = np.array([b/(2*a*a), -1/(2*a), 0.])
        jac = np.column_stack((x*x, x, np.ones_like(x)))
    else:
        gradient = np.array([0., 0., 1., 0.])
        steps = np.maximum(abs(coef), 1.)*1e-5
        shifts = np.diag(steps)
        jac = np.column_stack([(predict(method, x, coef+d)-predict(method, x, coef-d))/(2*s)
                               for d, s in zip(shifts, steps)])
    if np.linalg.matrix_rank(jac) < len(coef):
        return None
    covariance = np.linalg.pinv(jac.T@jac)*np.sum(residuals**2)/dof
    return float(np.sqrt(max(0., gradient@covariance@gradient)))


def fit_curve(z, y):
    k = int(np.argmax(y))
    observed, peaks, states, fitted = describe_curve(z, y)
    states["edge_energy"] = states["sample"] if states["sample"] != "ok" else "insufficient_bracket"
    half = min(6, k, len(z)-k-1)
    if states["sample"] == "ok" and half >= 3:
        x, points = z[k-half:k+half+1]-z[k], y[k-half:k+half+1]
        normalized = (points-points.min())/max(float(np.ptp(points)), 1e-20)
        coef, states["edge_energy"] = edge_fit(x, normalized)
        if coef is not None:
            peaks["edge_energy"] = float(z[k]+coef[2])
            fitted["edge_energy"] = (x, normalized, coef)
    details = {}
    for method in METHODS:
        detail = dict(status=states[method], peak_um=peaks.get(method))
        if method in fitted:
            x, normalized, coef = fitted[method]
            indices = slice(k-len(x)//2, k+len(x)//2+1)
            scores = y[indices]
            span = max(float(np.ptp(scores)), 1e-20)
            residual = (normalized-predict(method, x, coef))*span
            if method == "edge_energy":
                width = 2*coef[3]*np.sqrt(2**(2/3)-1)
            elif method == "gaussian7":
                width = 2*np.sqrt(2*np.log(2))*coef[3]
            else:
                peak = predict(method, detail["peak_um"]-z[k], coef)
                width = 2*np.sqrt(max(0., -peak/(2*coef[0])))
            detail.update(origin_um=float(z[k]), coefficients=coef.tolist(), span_dn2=span,
                          offset_dn2=float(scores.min()), support_um=(x+z[k]).tolist(),
                          residuals_dn2=residual.tolist(), rmse_dn2=float(np.sqrt(np.mean(residual**2))),
                          fit_se_um=fit_uncertainty(method, x, coef, residual/span),
                          sampling_floor_um=float(max(z[k]-z[k-1], z[k+1]-z[k])/np.sqrt(12)),
                          half_height_width_um=float(width))
        details[method] = detail
    return dict(sample_um=float(z[k]), bracketed=0 < k < len(z)-1, observed=observed, fits=details)


def replay(z, y, base):
    """Use common in-support held-out heights and keep each subsampling phase."""
    cv, sampling = [], []
    for stride in (2, 3, 4):
        for phase in range(stride):
            selection = np.arange(len(z)) % stride == phase
            if selection.sum() < 3:
                continue
            train_z, train_y = z[selection], y[selection]
            fits = fit_curve(train_z, train_y)["fits"]
            for method, detail in fits.items():
                reference = base["fits"][method]["peak_um"]
                offset = detail["peak_um"]-reference if reference is not None and detail["peak_um"] is not None else None
                sampling.append(dict(method=method, stride=stride, phase=phase, samples=len(train_z),
                                     spacing_um=float(np.median(np.diff(train_z))), estimate_um=detail["peak_um"],
                                     delta_um=offset, status=detail["status"]))
    for phase in range(4):
        withheld = np.arange(len(z)) % 4 == phase
        if (~withheld).sum() < 7:
            continue
        fits = fit_curve(z[~withheld], y[~withheld])["fits"]
        if any(f["status"] != "ok" for f in fits.values()):
            continue
        low = max(f["support_um"][0] for f in fits.values())
        high = min(f["support_um"][-1] for f in fits.values())
        common = withheld & (z > low) & (z < high)
        for method, fit in fits.items():
            fitted = fit["offset_dn2"]+fit["span_dn2"]*predict(
                method, z[common]-fit["origin_um"], fit["coefficients"])
            for zz, yy, value in zip(z[common], y[common], fitted):
                cv.append(dict(method=method, phase=phase, z_um=zz, actual_dn2=yy,
                               predicted_dn2=value, residual_dn2=value-yy))
    return cv, sampling


def analyze(rows, z_window):
    groups = defaultdict(list)
    for row in rows:
        if row["direction"] in ("forward", "reverse"):
            groups[row["run"], row["site"], row["objective"], row["direction"], row["sigma_px"], row["band"]].append(row)
    curves, heldout, sampling = [], [], []
    for (run, site, objective, direction, sigma, band), selected in groups.items():
        z, y, repeats, _ = collect_curve(selected)
        fit = fit_curve(z, y)
        dense = np.ones(len(z), dtype=bool) if z_window is None else (z >= z_window[0]) & (z <= z_window[1])
        label = dict(run=run, site=site, objective=objective, direction=direction, sigma_px=sigma, band=band)
        if dense.sum() >= 7:
            dz, dy = z[dense], y[dense]
            cv, grid = replay(dz, dy, fit_curve(dz, dy))
            heldout.extend(dict(label, **row) for row in cv)
            sampling.extend(dict(label, **row) for row in grid)
        sample = min(selected, key=lambda r: (abs(r["z_um"]-fit["sample_um"]), -r["score"]))
        curves.append(dict(label, z_um=z.tolist(), scores=y.tolist(), repeats=repeats.tolist(),
                           max_sample=sample, **fit))
    return curves, heldout, sampling


def peak_offsets(curves):
    groups = defaultdict(dict)
    for c in curves:
        groups[c["run"], c["site"], c["objective"], c["direction"], c["sigma_px"]][c["band"]] = c
    for (run, site, obj, direction, sigma), bands in groups.items():
        for method in METHODS:
            peaks = {band: c["fits"][method]["peak_um"] for band, c in bands.items()}
            for first, second in (("R", "G"), ("B", "G"), ("B", "R"), ("R", "gray"), ("G", "gray"), ("B", "gray")):
                a, b = peaks.get(first), peaks.get(second)
                yield dict(run=run, site=site, objective=obj, direction=direction, sigma_px=sigma,
                           method=method, difference=f"{first}-{second}", delta_um=a-b if None not in (a, b) else None)


def repeatability(curves):
    groups = defaultdict(dict)
    for c in curves:
        groups[c["run"], c["site"], c["objective"], c["band"], c["sigma_px"]][c["direction"]] = c
    for (run, site, objective, band, sigma), directions in groups.items():
        for method in METHODS:
            pair = [directions[d]["fits"][method]["peak_um"] if d in directions else None
                    for d in ("forward", "reverse")]
            yield dict(run=run, site=site, objective=objective, band=band, sigma_px=sigma, method=method,
                       forward_um=pair[0], reverse_um=pair[1],
                       forward_minus_reverse_um=pair[0]-pair[1] if None not in pair else None)


def fixed_width_peak_se(z, variance, center, width, amplitude):
    """Learning's score-variance propagation with fixed edge-energy width."""
    u = (z-center)/width
    shape = (1+u*u)**-1.5
    derivative = (3*amplitude/width)*u*(1+u*u)**-2.5
    nuisance = np.column_stack((np.ones_like(z),shape))
    slopes,_,rank,_ = np.linalg.lstsq(nuisance,derivative,rcond=None)
    effective = derivative-nuisance@slopes
    information = effective@effective
    if rank < 2 or information <= 0:
        return None
    return float(np.sqrt(np.dot(effective**2,variance))/information)


def paired_uncertainty(rows, curves):
    keys = ("run","site","objective","direction","sigma_px","band")
    groups = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row.get("repeat") in (0,1) and row.get("target_um") is not None:
            groups[tuple(row[k] for k in keys)][row["target_um"]].append(row)
    summaries, differences = [], []
    for curve in curves:
        label = {k:curve[k] for k in keys}
        samples = []
        group = groups.get(tuple(label.values()),{})
        for target,repeats in sorted(group.items()):
            if len(repeats)!=2 or {r["repeat"] for r in repeats}!={0,1}:
                continue
            a,b = sorted(repeats,key=lambda r:r["repeat"])
            if a["z_um"] is None or b["z_um"] is None:
                continue
            delta = a["score"]-b["score"]
            sample = ((a["z_um"]+b["z_um"])/2,a["score"],b["score"],delta**2/4)
            samples.append(sample)
            differences.append(dict(label,target_um=target,measured_z_um=sample[0],score_difference_dn2=delta,
                                    variance_of_mean_score_dn4=sample[3]))
        if len(samples)<5:
            continue
        z,a,b,variance = np.asarray(samples).T
        if np.any(np.diff(z)<=0):
            continue
        p0,p1 = [estimate_focus(z,y)["z_um"] for y in (a,b)]
        edge = curve["fits"]["edge_energy"]
        se = None
        if edge["status"]=="ok":
            support = np.array([any(np.isclose(zz,edge["support_um"],rtol=0,atol=1e-8)) for zz in z])
            if support.sum()==len(edge["support_um"]):
                _,amplitude,_,width = edge["coefficients"]
                se = fixed_width_peak_se(z[support],variance[support],edge["peak_um"],width,amplitude*edge["span_dn2"])
        summaries.append(dict(label,pairs=len(samples),first_peak_um=p0,second_peak_um=p1,
                              first_minus_second_peak_um=p0-p1 if None not in (p0,p1) else None,
                              conditional_fixed_width_se_um=se))
    return summaries,differences


def figures(out, curves, offsets, heldout, sampling, *, has_images):
    products = {}
    for objective in sorted({c["objective"] for c in curves}):
        subset = [c for c in curves if c["objective"] == objective]
        for sigma in (1., 2.):
            group = [c for c in subset if c["sigma_px"] == sigma]
            if not group:
                continue
            fig, axes = plt.subplots(2, 2, figsize=(10, 7), layout="constrained")
            for (band, color), ax in zip(BANDS.items(), axes.ravel()):
                for curve in [r for r in group if r["band"] == band]:
                    label = "Reverse" if curve["direction"] == "reverse" else "Forward"
                    scores = np.array(curve["scores"])
                    ax.plot(curve["z_um"], scores/max(float(scores.max()), 1e-20), marker=".", color=color,
                            alpha=.65, linestyle="--" if label == "Reverse" else "-")
                ax.set(title=band, xlabel="Measured Z (µm)", ylabel="LoG / observed peak")
            fig.suptitle(f"{objective}× · LoG σ={sigma:g} px · solid forward, dashed reverse")
            name = f"curves_{objective}x_sigma{sigma:g}"
            products[name] = save_figure(fig, out, name)

        entries = [c for c in subset if c["sigma_px"] == 2 and c["max_sample"].get("image")]
        if not has_images or not entries:
            continue
        first = entries[0]
        for direction in ("forward", "reverse"):
            chosen = {c["band"]: c for c in entries if c["direction"] == direction
                      and (c["run"], c["site"]) == (first["run"], first["site"])}
            if not chosen:
                continue
            fig, axes = plt.subplots(1, 4, figsize=(10, 3.5), layout="constrained")
            for band, ax in zip(BANDS, axes):
                ax.axis("off")
                if band in chosen:
                    curve = chosen[band]
                    rgb = read_image(curve["max_sample"]["image"])
                    original = f"original_{objective}x_{direction}_{band}_sample_max.png"
                    save_png(out/original, rgb)
                    products[original] = [original]
                    ax.imshow(rgb if rgb.dtype == np.uint8 else rgb/np.iinfo(rgb.dtype).max)
                    ax.set_title(f'{band} · {curve["sample_um"]:.2f} µm'
                                 + ("" if curve["bracketed"] else "\nboundary maximum"))
            name = f"original_at_channel_maxima_{objective}x_{direction}"
            fig.suptitle(f"{objective}× · {direction} · LoG σ=2 px")
            products[name] = save_figure(fig, out, name)

    fig, axes = plt.subplots(1, 3, figsize=(12, 4.3), layout="constrained")
    pairs = ("R-G", "B-G", "B-R")
    for i, method in enumerate(METHODS):
        subset = [r for r in offsets if r["method"] == method and r["delta_um"] is not None
                  and r["difference"] in pairs]
        axes[0].scatter([pairs.index(r["difference"])+.09*i for r in subset],
                        [r["delta_um"] for r in subset], s=11, alpha=.55)
        cv = [abs(r["residual_dn2"]) for r in heldout if r["method"] == method]
        if cv:
            axes[1].scatter(np.full(len(cv), i), cv, s=9, alpha=.4, label=method)
        rows = [r for r in sampling if r["method"] == method and r["delta_um"] is not None]
        axes[2].scatter([r["spacing_um"] for r in rows], [r["delta_um"] for r in rows],
                        s=11, alpha=.6, label=method)
    axes[0].axhline(0, color=".7")
    axes[0].set(xticks=range(3), xticklabels=pairs, ylabel="Fitted chromatic offset (µm)")
    axes[1].set(xticks=range(4), xticklabels=METHODS, ylabel="Absolute common held-out error (DN²)")
    axes[1].tick_params(axis="x", labelrotation=30)
    axes[2].set(xlabel="Retained Z spacing (µm)", ylabel="Shift from full window fit (µm)")
    if sampling:
        axes[2].legend(fontsize=7, frameon=False)
    products["peak_offsets_and_sampling"] = save_figure(fig, out, "peak_offsets_and_sampling")

    sample = next((c for c in curves if c["band"] == "gray" and c["sigma_px"] == 2
                   and all(f["status"] == "ok" for f in c["fits"].values())), None)
    if sample:
        fig, axes = plt.subplots(1, 2, figsize=(9, 3.8), layout="constrained")
        axes[0].scatter(sample["z_um"], sample["scores"], color=".4", s=9, label="Observed")
        for method, fit in sample["fits"].items():
            positions = np.linspace(fit["support_um"][0], fit["support_um"][-1], 90)
            values = fit["offset_dn2"]+fit["span_dn2"]*predict(method, positions-fit["origin_um"], fit["coefficients"])
            axes[0].plot(positions, values, label=method)
            axes[1].plot(fit["support_um"], fit["residuals_dn2"], "o-", markersize=3, label=method)
        positions = sample["fits"]["gaussian7"]["support_um"]
        axes[0].set(xlim=(positions[0], positions[-1]), xlabel="Measured Z (µm)", ylabel="LoG (DN²)")
        axes[1].set(xlabel="Measured Z (µm)", ylabel="Observed − fitted (DN²)")
        axes[0].legend(frameon=False, fontsize=7)
        products["fit_functions_and_residuals"] = save_figure(fig, out, "fit_functions_and_residuals")
    return products


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--stack", type=Path, nargs="+", help="stack.json or cross_crops.json")
    sources.add_argument("--archived-scores", type=Path, nargs="+", help="Measured dense_stack_replay CSV exports")
    parser.add_argument("--backend", choices=ANALYSIS_BACKENDS, default="auto")
    parser.add_argument("--z-window", type=float, nargs=2, help="Common dense interval for subsampling and held-out replay")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    paths = args.stack or args.archived_scores
    rows = [row for path in paths for row in (read_stack(path, args.backend) if args.stack else archived_rows(path))]
    if not rows:
        parser.error("No forward or reverse focus observations")
    curves, heldout, sampling = analyze(rows, args.z_window)
    if not curves:
        parser.error("No forward or reverse focus observations")
    offsets = list(peak_offsets(curves))
    paired,score_differences = paired_uncertainty(rows,curves)
    args.output.mkdir(parents=True, exist_ok=False)
    write_json(args.output/"curves.json", curves)
    for name, table in (("frames", rows), ("offsets", offsets), ("repeatability", list(repeatability(curves))),
                        ("paired_focus",paired), ("paired_score_noise",score_differences),
                        ("heldout", heldout), ("sampling", sampling)):
        write_table(args.output/f"{name}.csv", table)
    products = figures(args.output, curves, offsets, heldout, sampling, has_images=bool(args.stack))
    manifest(args.output, paths, products, data_kind="saved microscope measurements or measured score replay",
             code=(__file__, Path(__file__).with_name("autofocus_benchmark.py")))
    print(args.output.resolve())


if __name__ == "__main__":
    main()
