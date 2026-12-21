"""Reproduce the archived surface fits and audit December 11 native evidence offline."""

import argparse
import csv
import json
import subprocess
from pathlib import Path

from flakefinder.history import history_path

import cv2
import numpy as np
from scipy.spatial import ConvexHull

from flakefinder.analysis.optical_research import recorded_image
from flakefinder.analysis.report import pyplot
from flakefinder.calibration.geometry import fit_plane
from flakefinder.imaging.focus import estimate_focus
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics import research_autofocus, research_calibration as calibration, research_physical as optics
from flakefinder.optics.camera_response import linear_exposure_dn
from flakefinder.optics.diffraction import disk_source
from flakefinder.optics.edge_profiles import Edge, sample
from flakefinder.optics.fresnel import integrated_reflectance, optical_constants, reflection, tabulated_index, wse2_on_oxide
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.focus_experiment import summarize
from flakefinder.workflows.optical_research import focus_height
from flakefinder.workflows.research_mount import NAV_MATRIX


def read(path):
    return json.loads(path.read_bytes())


def csv_rows(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def historical_gold_model():
    path = "flakefinder/calibration/assets/research-physical-gold-dec11.json"
    return json.loads(subprocess.check_output(["git", "show", "9a3fc9d:" + path]))


def rms(values):
    return float(np.sqrt(np.mean(np.square(values))))


def linear_plane(xy, z, *, origin=None, anchor=None):
    xy = np.asarray(xy)
    origin = xy.mean(0) if origin is None else np.asarray(origin)
    basis = xy - origin
    design = np.c_[basis, np.ones(len(xy))]
    if anchor is None:
        coefficients = np.linalg.lstsq(design, z, rcond=None)[0]
    else:
        slopes = np.linalg.lstsq(basis, np.asarray(z) - anchor, rcond=None)[0]
        coefficients = np.r_[slopes, anchor]
    return dict(origin=origin.tolist(), coefficients=coefficients.tolist(),
                residuals_um=(np.asarray(z) - design @ coefficients).tolist(),
                rms_um=rms(np.asarray(z) - design @ coefficients))


def predict(model, xy):
    return np.r_[np.asarray(xy) - model["origin"], 1.] @ model["coefficients"]


def surface(history, campaign, out):
    table = {}
    source = next((history/"2026-11-25").glob("**/perimeter_plane.json"))
    a = read(source)
    points = [p for p in a["points"] if not p["review"]]
    model = linear_plane([p["xy_mm"] for p in points], [p["forward_um"] for p in points],
                         origin=a["origin_xy_mm"])
    assert np.allclose(model["coefficients"], a["coefficients"], atol=1e-10)
    table["nov25_perimeter_crosses"] = dict(**model, source=str(source))
    source = history_path(history, "2026-11-27/chip-edge-focus/manual-outline-and-plane.json")
    a = read(source)
    model = linear_plane([p["edge_xy_mm"] for p in a["edge_sites"]], [p["pose_xyz"][2] for p in a["edge_sites"]])
    assert np.allclose(model["coefficients"], a["manual_plane_coefficients"], atol=1e-10)
    errors = [p["z_um"] - predict(model, p["xy_mm"]) for p in a["independent_crosses"]]
    table["nov27_manually_taught_rim"] = dict(**model, source=str(source), heldout_errors_um=errors,
                                             heldout_rms_um=rms(errors))
    source = next((history/"2026-12-01").glob("**/edge-plane.json"))
    a = read(source)
    points = a["models"][a["selected"]]["rows"]
    model = linear_plane([p["xy_mm"] for p in points], [p["z_um"] for p in points], origin=a["plane"]["origin_xy_mm"])
    assert np.allclose(model["coefficients"], a["plane"]["coefficients"], atol=1e-10)
    table["dec01_upper_substrate"] = dict(**model, source=str(source))
    source = history_path(history, "2026-12-02/flake-session-20261202/plane50.json")
    a = read(source)
    points = a["models"][a["selected"]]["rows"]
    model = linear_plane([p["xy_mm"] for p in points], [p["z_um"] for p in points], origin=a["plane"]["origin_xy_mm"],
                         anchor=a["plane"]["coefficients"][2])
    assert np.allclose(model["coefficients"], a["plane"]["coefficients"], atol=1e-10)
    table["dec02_manually_anchored_remount"] = dict(**model, source=str(source), heldout="No independent holdout in source")

    source = next((campaign/"mounts/cross-chip").glob("*/progress.json"))
    progress = read(source)
    points = [p for p in progress["attempts"] if p["status"] == "focused"]
    xy, z = [p["measured_xy_mm"] for p in points], [p["focus_um"] for p in points]
    ordinary = linear_plane(xy, z)
    weighted = fit_plane(xy, z, [p["sigma_um"] for p in points])
    independent = read(campaign/"a2-cross-1-diagnostic-comparison.json")
    for label, model in (("ordinary", ordinary), ("robust", weighted)):
        if label == "robust":
            model["origin"] = model["origin_xy"]
        model["independent_error_um"] = float(independent["measured_focus_z_um"] - predict(model, independent["xy_mm"]))
    table["dec11"] = dict(ordinary=ordinary, robust=weighted, source=str(source), attempts=progress["attempts"],
                           independent=independent)
    write_json(out/"dec11-surface-baselines.json", table)
    return source.parent, progress, weighted, points


def peak(z, scores, groups):
    fit = estimate_focus(z, scores, sample_groups=groups, require_five=True)
    return fit["z_um"] if fit["accepted"] else None, "|".join(fit["flags"])


def edge_replay(mount, progress, model, out):
    outline = read(mount/progress["outline_path"]/"targets.json")
    corners = np.asarray(outline["corners_xy_mm"])
    tangent_by_id = {r["id"]: r["tangent_xy"] for r in outline["edges"] + outline["alternatives"]}
    summaries, curves, subsets, normals = [], [], [], []
    for attempt in progress["attempts"]:
        parent = mount/attempt["path"]
        p = parent/"fine/stack.json"
        if not p.is_file():
            summaries.append(dict(site=attempt["id"], acquisition=attempt["path"],
                                  status=attempt["status"], failure=attempt.get("reason", "No fine bracket")))
            continue
        j = read(p)
        edge_xy = np.asarray(read(parent/"edge.json")["pixel"]) - np.asarray(j["roi_xywh"][:2])
        xy = j["stage_mm"]
        tangent = tangent_by_id.get(attempt["id"])
        if tangent is None:
            i = np.argmin(np.linalg.norm((corners + np.roll(corners, -1, axis=0))/2 - xy, axis=1))
            tangent = corners[(i+1) % 4] - corners[i]
        v = np.linalg.solve(NAV_MATRIX / 10, tangent)
        v /= np.linalg.norm(v)
        n = np.array([-v[1], v[0]])
        if (NAV_MATRIX @ n) @ (corners.mean(0) - xy) < 0:
            n = -n
        ids = j["frames"]
        rows_by_view = {}
        for direction in ("forward", "reverse"):
            heights = sorted({f["target_um"] for f in ids if f["direction"] == direction})
            for height in heights:
                shots = [f for f in ids if f["direction"] == direction and f["target_um"] == height]
                images = [read_image(recorded_image(p.parent, f)) for f in shots]
                image = images[0] if len(images) == 1 else cv2.addWeighted(images[0], .5, images[1], .5, 0)
                ys, xs = np.indices(image.shape[:2])
                dx, dy = xs-edge_xy[0], ys-edge_xy[1]
                normal, along = dx*n[0]+dy*n[1], dx*v[0]+dy*v[1]
                log = cv2.Laplacian(cv2.GaussianBlur(image.astype(np.float32), (0, 0), j["log_sigma_px"]), cv2.CV_32F)
                for segment, bounds in enumerate(((-120, -40), (-40, 40), (40, 120))):
                    tangent_mask = (along >= bounds[0]) & (along < bounds[1])
                    for region, lim in (("holder", (-95, -25)), ("rim", (-12, 12)), ("upper", (25, 95))):
                        mask = tangent_mask & (normal >= lim[0]) & (normal < lim[1])
                        if mask.sum() < 100:
                            continue
                        pixels = image[mask]
                        for ci, color in enumerate("RGB"):
                            sq = float(np.mean(log[..., ci][mask]**2))
                            row = dict(site=attempt["id"], region=region, segment=segment, channel=color,
                                       direction=direction, z_um=np.mean([f["z_um"] for f in shots]),
                                       target_um=height, log=sq, clipped_fraction=float((pixels[:,ci]==255).mean()))
                            curves.append(row)
                            rows_by_view.setdefault((region, segment, color, direction), []).append(row)
                if abs(height - np.mean([heights[0], heights[-1]])) < .101:
                    for segment, center in enumerate((-80, 0, 80)):
                        e = Edge("rim", tuple(edge_xy + center*v), tuple(v), tuple(n), 34.)
                        distance = np.arange(-45., 46.)
                        try:
                            measured, _, clipped = sample(image, e, distance, point_clipping=True)
                        except ValueError:
                            continue
                        normals.extend(dict(site=attempt["id"], segment=segment, direction=direction, z_um=height,
                                            distance_px=x, r=rgb[0], g=rgb[1], b=rgb[2],
                                            clipped_r=c[0], clipped_g=c[1], clipped_b=c[2])
                                       for x,rgb,c in zip(distance,measured,clipped,strict=True))
        predicted = predict(model, xy)
        for (region, segment, color, direction), rows in rows_by_view.items():
            z, score, groups = ([r[key] for r in rows] for key in ("z_um", "log", "target_um"))
            fitted, flags = peak(z, score, groups)
            summaries.append(dict(site=attempt["id"], acquisition=attempt["path"], status="accepted" if fitted is not None else "rejected",
                                  region=region, segment=segment, channel=color, direction=direction,
                                  fitted_um=fitted, flags=flags, predicted_um=predicted,
                                  measured_minus_plane_um=None if fitted is None else fitted-predicted))
        heights = sorted({f["target_um"] for f in ids})
        mid = np.mean([heights[0], heights[-1]])
        full = j["focus"][j["selected_focus_curve"]]
        baseline = (full["forward"]["z_um"]+full["reverse"]["z_um"])/2 if full["direction_difference_um"] is not None else None
        for length in (5, 7, 9, len(heights)):
            chosen = sorted(heights,key=lambda item:abs(item-mid))[:length]
            for repeats in (1, 2):
                subset = [dict(f) for f in ids if f["target_um"] in chosen and f["repeat"] < repeats]
                if repeats == 1:
                    for f in subset:
                        for metric in ("log_energy", "tenengrad"):
                            f.pop("combined_"+metric,None)
                candidate = {**j, "focus": summarize(subset, require_five=True)}
                try:
                    z = focus_height(candidate)
                except (RuntimeError, TypeError):
                    z = None
                one = candidate["focus"][candidate["selected_focus_curve"]]
                subsets.append(dict(site=attempt["id"], heights=length, repeats=repeats, frames=len(subset),
                                    original_accepted=attempt["status"]=="focused", fitted_um=z,
                                    fitted_minus_full_um=None if z is None or baseline is None else z-baseline,
                                    forward_flags="|".join(one["forward"]["flags"]),
                                    reverse_flags="|".join(one["reverse"]["flags"]),
                                    direction_gap_um=one["direction_difference_um"]))
    for name,rows in (("edge-rgb-focus",summaries),("edge-rgb-scores",curves),
                      ("edge-normal-rgb",normals),("adaptive-brackets",subsets)):
        write_rows(out/f"dec11-{name}.csv",rows)
    plt = pyplot()
    sites = ["right_1_alt2", "right_2_alt", "top_3"]
    fig, axes = plt.subplots(1, len(sites), figsize=(11,3.8), layout="constrained")
    for ax, site in zip(axes,sites,strict=True):
        for region in ("upper","rim","holder"):
            rows = [r for r in curves if (r["site"],r["channel"],r["direction"],r["segment"],r["region"]) ==
                    (site,"G","forward",1,region)]
            if rows:
                ax.plot([r["z_um"] for r in rows],np.array([r["log"] for r in rows])/max(r["log"] for r in rows),
                        label=region)
        ax.set(title=site, xlabel="Readback Z (µm)", ylabel="Green LoG / region maximum")
        ax.legend()
    fig.savefig(out/"dec11-edge-region-focus.png",dpi=150)
    plt.close(fig)


def camera(campaign, out):
    source = next((campaign/"transfer/cross-1").glob("*d29d42e1/observation.json"))
    context = read(source)
    actual = research_autofocus.signature(context["reference_metadata"])
    library = research_autofocus.load_calibration()
    expected = json.loads(str(library["camera_signature"]))
    changes = {key:dict(calibrated=expected[key], actual=actual[key]) for key in expected if expected[key]!=actual[key]}
    write_json(out/"dec11-camera-compatibility.json",dict(source=str(source), compared=actual, calibrated=expected,
               changed=changes, exposure_us=context["reference_metadata"]["exposure_us"],
               calibrated_exposure_us=[30000,40000], result=research_autofocus.incompatibility(context,library)))


def camera_transfer(history, out):
    source = history_path(history, "2026-12-04/flakefinder/dec04-candidate/linear50-spectrum-summary.json")
    rows = []
    for band, condition in read(source).items():
        if not isinstance(condition,dict) or "dark_subtracted_rgb" not in condition:
            continue
        x = np.asarray(condition["exposure_us"],float)/1000
        y = np.asarray(condition["dark_subtracted_rgb"],float)
        # Freeze the short-exposure transfer before scoring the longer exposures.
        index = min(3,len(x)-1)
        design = np.c_[x,np.ones(len(x))]
        fit = np.linalg.lstsq(design[:index],y[:index],rcond=None)[0]
        through_zero = (x[:index] @ y[:index]) / np.dot(x[:index],x[:index])
        for i, t in enumerate(x):
            radiometric = (linear_exposure_dn(np.ones(3),t*1000,through_zero,0)
                           if condition["opening_scene"] == 80 and (through_zero > 0).all() else np.full(3,np.nan))
            rows.append(dict(band=band, scene=condition["opening_scene"], exposure_ms=t,
                             group="calibration" if i<index else "holdout",
                             dark_subtracted_measured_dn=y[i].tolist(),
                             dark_subtracted_predicted_dn=(design[i]@fit).tolist(),
                             residual_dn=(design[i]@fit-y[i]).tolist(), slope_dn_per_ms=fit[0].tolist(),
                             dark_corrected_linear_predicted_dn=radiometric.tolist(),
                             dark_corrected_linear_residual_dn=(radiometric-y[i]).tolist()))
    write_rows(out/"dec11-historical-camera-transfer.csv",rows)


def transfer_check(out):
    """Cross-check interface recursion against explicit characteristic matrices."""
    constants = optical_constants()
    errors = []
    for wavelength in (.44,.54,.60,.62):
        layers = np.array([1.,tabulated_index(wavelength,constants["au_johnson"]),1.46,
                           tabulated_index(wavelength,constants["si"])],complex)
        thickness = [.0317,.124]
        for angle in (0.,.20,.45):
            kz = np.sqrt(layers**2-angle**2)
            for polarization in ("s","p"):
                q = kz if polarization=="s" else layers**2/kz
                matrix = np.eye(2,dtype=complex)
                for d,k,a in zip(thickness,kz[1:-1],q[1:-1],strict=True):
                    phase = 2*np.pi*k*d/wavelength
                    c,s = np.cos(phase), -1j*np.sin(phase)
                    matrix = matrix @ np.array([[c,s/a],[s*a,c]])
                e,h = matrix @ np.array([1,q[-1]])
                direct = (q[0]*e-h)/(q[0]*e+h)
                cascade = reflection(wavelength,layers,thickness,transverse_na=angle,polarization=polarization)
                errors.append(dict(wavelength_um=wavelength, transverse_na=angle, polarization=polarization,
                                   field_error=abs(direct-cascade)))
    assert max(r["field_error"] for r in errors)<1e-12
    write_rows(out/"dec11-transfer-matrix-check.csv",errors)


def cross_interior(campaign, out, responses):
    """Compare native two-dimensional interiors without using an edge fit."""
    model = historical_gold_model()
    centers = (((176,155),(340,155),(176,324),(340,324)), ((254,151),(254,330),(164,239),(347,239)))
    rows = []
    for mf in sorted((campaign/"aperture-cross").glob("*/manifest.json")):
        for step, entry in read(mf)["steps"].items():
            result = read(mf.parent/entry["attempt"]/"result.json")
            folder = mf.parent/result["product_path"]
            if (folder/"stack.json").is_file():
                frames = read(folder/"stack.json")["frames"]
                height = min(frames,key=lambda f:abs(f["z_um"]-result["reference_focus_um"]))["z_um"]
                frames = [f for f in frames if abs(f["z_um"]-height)<1e-8]
            else:
                frames = read(folder/"frames.json")["frames"]
            images = np.stack([read_image(recorded_image(folder,f)) for f in frames])
            if images.shape[1:3] != (512,512):
                raise ValueError(f"{folder} has an unexpected native cross crop")
            aperture = result["context"]["optics"]["aperture_mm"]
            settings = optics.fit_settings(model["optics"],.540,aperture)
            source = disk_source(settings["source_na"],radial=4,azimuth=8)
            waves, weights, method = optics.spectral_weights("broadband",responses)
            gold, oxide = (model["material"][name] for name in ("gold_um","oxide_um"))
            def pair(wave,angle,pol):
                return calibration.reflect_at(wave,gold,oxide,angle,pol)
            reflectance = integrated_reflectance(pair,waves,weights,source,[.5,.5])
            ratio = reflectance[1]/reflectance[0]
            patches = np.stack([[images[:,y-8:y+8,x-8:x+8] for x,y in group] for group in centers])
            dn = patches.mean(axis=(1,2,3,4))
            clipped = ((patches == 255) | (patches == 0)).mean(axis=(1,2,3,4))
            for c,color in enumerate("RGB"):
                usable = not clipped[:,c].any() and dn[0,c]>0
                measured = dn[1,c]/dn[0,c] if usable else None
                rows.append(dict(site=mf.parent.name, step=step, aperture_mm=aperture, exposure_us=result["exposure_us"],
                                 channel=color, substrate_dn=dn[0,c], cross_dn=dn[1,c], measured_ratio=measured,
                                 maximum_clipped_fraction=float(clipped[:,c].max()), predicted_reflectance_ratio=ratio[c],
                                 ratio_residual=None if measured is None else ratio[c]-measured, spectral_method=method,
                                 note="Raw DN ratio, matched dark frame unavailable"))
    write_rows(out/"dec11-cross-interior-reflectance.csv",rows)


def multilayer(campaign, out, responses):
    """Measure hand-selected interior patches in the annotated 1024 px native crop."""
    source = campaign/"diffraction/multilayer-boundary"
    directory = out/"diffraction/multilayer-boundary"
    manual = read(directory/"manual-edges.json")
    # Interior coordinates reviewed against the original manual strokes and native image.
    regions = {0: [(244,455), (155,514), (690,700)],
               1: [(223,650), (280,641), (345,630)],
               2: [(323,733), (380,709), (422,691)]}
    probes = {"B1":(760,80),"B2":(755,267),"B3":(755,267),"B4":(526,470),"B5":(421,520),
              "B6":(332,553),"B7":(225,600),"B8":(200,678),"R1":(306,739),"R2":(552,768),
              "R3":(552,768),"P1":(715,414),"P2":(593,524),"P3":(565,556),"P4":(524,612),
              "P5":(338,718),"P6":(267,739),"Y1":(807,377),"G1":(840,345),"T1":(849,285)}
    positive = {"blue":"1L","red":"2L","purple":"2L","yellow":"4L","green":"5L","teal":"5L"}
    orientation = []
    for stroke in manual["strokes"]:
        toward = probes[stroke["short"]]
        a = positive[stroke["color"]]
        b = next(name for name in stroke["pair"].split("-") if name != a)
        plus = np.dot(np.subtract(toward,stroke["center"]),stroke["normal"]) > 0
        orientation.append(dict(segment=stroke["id"], positive_normal_layer=a if plus else b,
                                negative_normal_layer=b if plus else a, evidence="visual side inference",
                                identity=stroke["identity"], probe_xy=toward))
    write_rows(out/"dec11-wse2-layer-sides.csv",orientation)
    signed_edges = []
    by_id = {row["segment"]: row for row in orientation}
    for row in csv_rows(directory/"manual-near-focus-contrast.csv"):
        side = by_id[row["segment"]]
        plus, minus = side["positive_normal_layer"], side["negative_normal_layer"]
        a = np.asarray(json.loads(row["near_start_dn"]))
        b = np.asarray(json.loads(row["near_end_dn"]))
        if int(plus.removesuffix("L")) < int(minus.removesuffix("L")):
            a,b = b,a
        contrast = (100*(b-a)/a).tolist() if (a>0).all() and float(row["max_near_focus_clipped_fraction"])==0 else None
        signed_edges.append(dict(**row, positive_normal_layer=plus, negative_normal_layer=minus,
                                 higher_vs_lower_edge_contrast_pct=contrast))
    write_rows(out/"dec11-wse2-signed-edges.csv",signed_edges)
    anchor = read_image(directory/"02-aperture-8.5/roi_0024.png")
    def high(rgb):
        x = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        return cv2.GaussianBlur(x,(0,0),1) - cv2.GaussianBlur(x,(0,0),6)
    reference = high(anchor)
    hann = cv2.createHanningWindow(reference.shape[::-1],cv2.CV_32F)
    conditions = []
    for group in (source, campaign/"layers/multilayer-aperture"):
        manifest = read(group/"manifest.json")
        for step, entry in manifest["steps"].items():
            if entry["status"] != "complete":
                continue
            result = read(group/entry["attempt"]/"result.json")
            folder = group/result["product_path"]
            if group==source:
                frames = read(folder/"stack.json")["frames"]
                height = min(frames,key=lambda f:abs(f["z_um"]-result["reference_focus_um"]))["z_um"]
                frames = [f for f in frames if abs(f["z_um"]-height)<1e-8]
            else:
                frames = read(folder/"frames.json")["frames"]
            conditions.append((step, result, folder, frames))
    rows = []
    for step,result,folder,frames in conditions:
        images = [read_image(recorded_image(folder,f)) for f in frames]
        if images[0].shape[:2] != reference.shape:
            x,y = (images[0].shape[1]-1024)//2,(images[0].shape[0]-1024)//2
            images = [im[y:y+1024,x:x+1024] for im in images]
        shift, score = cv2.phaseCorrelate(reference.copy(),high(images[0]),hann)
        if score < .2 or np.linalg.norm(shift)>5:
            rows.append(dict(site=folder.parent.parent.name, step=step, status="image registration unsupported",
                             phase_response=score, shift_xy_px=shift))
            continue
        images = np.stack(images)
        aperture = result["context"]["optics"]["aperture_mm"]
        model = historical_gold_model()["optics"]
        source_distribution = disk_source(optics.fit_settings(model,.540,aperture)["source_na"],radial=4)
        waves, weights, method = optics.spectral_weights("broadband",responses)
        region_rows = {}
        for layer, centers in regions.items():
            blocks = []
            for center in centers:
                x,y = np.rint(np.asarray(center)+shift).astype(int)
                blocks.append(images[:,y-7:y+7,x-7:x+7].reshape((len(images),-1,3)))
            blocks = np.stack(blocks).astype(float)
            valid = np.all((blocks > 0) & (blocks < 255), axis=(1,2))
            means = blocks.mean(axis=(1,2))
            means[~valid] = np.nan
            mean = np.array([mb[np.isfinite(mb)].mean() if np.isfinite(mb).any() else np.nan for mb in means.T])
            complete = np.isfinite(means).all(axis=1)
            temporal = blocks - blocks.mean(axis=1,keepdims=True)
            cov = np.cov(temporal[complete].reshape(-1,3),rowvar=False) if complete.any() and len(images)>1 else np.full((3,3),np.nan)
            spatial = np.cov(means[complete],rowvar=False) if complete.sum()>1 else np.full((3,3),np.nan)
            region_rows[layer] = dict(site=folder.parent.parent.name, step=step, layer=layer,
                aperture_mm=result["context"]["optics"]["aperture_mm"], exposure_us=result["exposure_us"],
                phase_response=score, shift_xy_px=shift, regions_xy=centers, frames=len(images),
                included_blocks=valid.sum(0).tolist(), clip_255=(blocks==255).mean(axis=(0,1,2)).tolist(),
                clip_255_entire_crop=(images==255).mean(axis=(0,1,2)).tolist(),
                rgb_mean_dn=mean.tolist(), rgb_temporal_covariance_dn2=cov.tolist(), spatial_patch_covariance_dn2=spatial.tolist(),
                patch_rgb_dn=means.tolist())
        bg = np.asarray(region_rows[0]["rgb_mean_dn"])
        for layer,row in region_rows.items():
            film = np.asarray(row["rgb_mean_dn"])
            contrast = np.divide(100*(film-bg),bg,out=np.full(3,np.nan),where=bg>0)
            row["signed_contrast_pct"] = contrast.tolist()
            if layer in (1,2):
                def pair(wave,angle,pol):
                    return tuple(wse2_on_oxide(wave,n,transverse_na=angle,polarization=pol,oxide_um=.090)
                                 for n in (0,layer))
                reflection = integrated_reflectance(pair,waves,weights,source_distribution,[.5,.5])
                row["candidate_reflectance_contrast_pct"] = (100*(reflection[1]/reflection[0]-1)).tolist()
                row["candidate_spectral_method"] = method
                a,b = np.asarray(row["patch_rgb_dn"]),np.asarray(region_rows[0]["patch_rgb_dn"])
                pairs = 100*(a[:,None]-b[None,:])/b[None,:]
                row["contrast_patch_min_pct"] = [float(np.min(v[np.isfinite(v)])) if np.isfinite(v).any() else None
                                                  for v in pairs.reshape(-1,3).T]
                row["contrast_patch_max_pct"] = [float(np.max(v[np.isfinite(v)])) if np.isfinite(v).any() else None
                                                  for v in pairs.reshape(-1,3).T]
            if layer == 2:
                other = region_rows[1]
                variance = (np.diag(row["rgb_temporal_covariance_dn2"])+
                            np.diag(other["rgb_temporal_covariance_dn2"]))/2
                row["separation_from_1l_rgb_dn"] = (film-np.asarray(other["rgb_mean_dn"])).tolist()
                row["separation_from_1l_temporal_dprime"] = np.divide(
                    abs(np.asarray(row["separation_from_1l_rgb_dn"])),np.sqrt(variance),
                    out=np.full(3,np.nan),where=variance>0).tolist()
            rows.append(row)
    write_rows(out/"dec11-wse2-interior.csv",rows)
    fig,ax = pyplot().subplots(figsize=(7,7),layout="constrained")
    ax.imshow(anchor)
    for layer, centers in regions.items():
        for x,y in centers:
            ax.add_patch(pyplot().Rectangle((x-7,y-7),14,14,fill=False,color=("white","cyan","yellow")[layer]))
            ax.text(x+8,y,f"{layer}L",color=("white","cyan","yellow")[layer])
    ax.set(title="Interior patches on native 8.5 mm frame")
    fig.savefig(out/"dec11-wse2-interior-regions.png",dpi=150)
    pyplot().close(fig)


def spectral(history, archive, out, responses):
    """Score the frozen material hypothesis on complete archived groups."""
    model = historical_gold_model()
    parameters, material = model["optics"], model["material"]
    failures = []
    aperture, rotation, narrow, site, matrix = calibration.visits_from(
        archive,history,all_filters=True,failures=failures)
    visits = [*aperture,*rotation,*narrow,*site]
    packed = calibration.spectral_terms(visits,parameters,matrix,responses)
    rows = []
    for v,terms,grids,support,method in packed:
        def pair(wave,angle,pol):
            return calibration.reflect_at(wave,material["gold_um"],material["oxide_um"],angle,pol)
        settings = optics.fit_settings(parameters,v.wave,v.aperture)
        source = disk_source(settings["source_na"],radial=4,azimuth=8,imbalance=settings["imbalance"])
        wavelengths = [w for w,_,_ in terms]
        weights = [q for _,q,_ in terms]
        reflectance = integrated_reflectance(pair,wavelengths,weights,source,[.5,.5])
        ratio = reflectance[1]/reflectance[0]
        observed_ratio = float(np.nanmedian(v.ratio))
        physical = calibration.physical_prediction((v,terms,grids,support,method),material["gold_um"],material["oxide_um"])
        baseline = optics.predict(calibration.BASELINE,v,matrix,phase_rad=calibration.PHASE_COMPARISON[v.channel])
        def normalized_shape(y):
            far = np.median(y[...,-8:],axis=-1,keepdims=True)
            step = np.median(y[...,:8],axis=-1,keepdims=True)-far
            return (y-far)/np.where(np.abs(step)>.03,step,np.nan)
        observed_shape = (v.observed-1)/np.where(np.abs(v.ratio-1)>.03,v.ratio-1,np.nan)[None,:,None]
        rows.append(dict(visit=v.name, group=v.split, channel=v.channel, aperture_mm=v.aperture,
                         spectral_method=method, observed_profile_plateau_ratio=observed_ratio,
                         independent_reflectance_ratio=ratio, plateau_ratio_error=ratio-observed_ratio,
                         combined_material_rms=calibration.masked_rms(physical-v.observed),
                         contrast_normalized_shape_rms=calibration.masked_rms(normalized_shape(physical)-observed_shape),
                         effective_phase_baseline_rms=calibration.masked_rms(baseline-v.observed)))
    write_rows(out/"dec11-spectral-holdouts.csv",rows)
    write_json(out/"dec11-spectral-unscored.json",failures)
    # Use the existing empirical fit/holdout implementation on the same recorded visits.
    optics.empirical_validation(visits,out)
    fig,ax = pyplot().subplots(figsize=(6,5),layout="constrained")
    for color, paint in zip("RGB",("tab:red","tab:green","tab:blue"),strict=True):
        selected = [r for r in rows if r["channel"]==color and r["group"]!="fit"]
        ax.scatter([r["observed_profile_plateau_ratio"] for r in selected],
                   [r["independent_reflectance_ratio"] for r in selected],label=color,color=paint)
    low, high = ax.get_xlim()
    ax.plot([low,high],[low,high],color=".5",linewidth=1)
    ax.set(xlabel="Recorded profile plateau ratio (camera DN)", ylabel="Angular reflectance ratio (hypothesis)")
    ax.legend()
    fig.savefig(out/"dec11-heldout-reflectance.png",dpi=150)
    pyplot().close(fig)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("history",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--historical-optical-archive",type=Path)
    p.add_argument("--spectral-response",type=Path)
    args = p.parse_args()
    if not args.output.is_dir():
        p.error("Supply the existing review output directory")
    campaign = history_path(args.history, "2026-12-11/research/2026-12-11")
    mount, progress, model, _ = surface(args.history, campaign, args.output)
    camera(campaign, args.output)
    camera_transfer(args.history,args.output)
    transfer_check(args.output)
    edge_replay(mount, progress, model, args.output)
    spectra = read(args.spectral_response) if args.spectral_response else {}
    multilayer(campaign,args.output,spectra)
    cross_interior(campaign,args.output,spectra)
    if args.historical_optical_archive:
        spectral(args.history,args.historical_optical_archive,args.output,spectra)


if __name__ == "__main__":
    main()
