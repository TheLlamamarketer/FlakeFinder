"""Prepare, run and review one supervised 50x focus-surface validation."""

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
import socket
from time import perf_counter

import numpy as np

from flakefinder.calibration.crosses import detect_crosses
from flakefinder.imaging.focus import tenengrad
from flakefinder.workflows.focus_experiment import log_energy, save_png
from flakefinder.imaging.images import gray, read_image, write_json, write_tiff
from flakefinder.storage.local_output import local_run_path
from flakefinder.ui.map_preview import OperatorStop
from flakefinder.calibration.map_recipe import (
    FRIDAY_LOG_SIGMA_PX, XY_TOL_MM, Z_TOL, check_xy, example, finite_array, prepare, read_recipe, snapped_z, window,
)
from flakefinder.workflows.recover_scan import Scan, SiteRejected, check_order
from flakefinder.calibration import surface_models
from flakefinder.workflows.recover_map import checked_rotation, devices


TRAIN3 = ("top_left", "top_right", "bottom_right")
TRAIN4 = (*TRAIN3, "bottom_left")
HOLDOUTS = ("center_mid", "top_mid", "right_interior", "bottom_mid")
REFERENCES = ("center_start", "center_mid", "center_end")
ROUTE = (
    ("center_start", "center"),
    *[(name, name) for name in TRAIN4],
    ("center_mid", "center"),
    *[(name, name) for name in HOLDOUTS[1:]],
    ("center_end", "center"),
)
SPARSE_TRAINING = (*TRAIN4, "anchor_west", "anchor_east", "anchor_north", "anchor_south")
SPARSE_HOLDOUTS = tuple(f"holdout_{i}" for i in range(1, 6))
SPARSE_ROUTE = (
    ("reference_0", "center"),
    *[(name, name) for name in TRAIN4],
    ("reference_1", "center"),
    *[(name, name) for name in SPARSE_TRAINING[4:]],
    ("reference_2", "center"),
    *[(name, name) for name in SPARSE_HOLDOUTS[:2]],
    ("reference_3", "center"),
    *[(name, name) for name in SPARSE_HOLDOUTS[2:]],
    ("reference_4", "center"),
)
CAMERA = dict(width=2880, height=2048, color_format="RGB24", exposure_us=60_000, gain=200,
              exposure_mode=2, trigger_mode=0, shutter_delay_us=22933)
MAX_DIRECTION_GAP = .20
MAX_REFERENCE_SPAN = .20
MAX_PREDICTION_ERROR = .40
MIN_QUALITY_RATIO = .90


def route_for(plan):
    return SPARSE_ROUTE if plan.get("protocol") == "sparse" else ROUTE


def draft(sparse=False):
    plan = dict(mounting_id="", recipe=dict(example(50), rows=1, columns=1, repeats=2),
                starting_xy_mm=None, starting_z_um=None,
                landmarks={})
    if sparse:
        plan.update(protocol="sparse", expected_white_balance_rgb=None, illumination=None)
        plan["recipe"]["sigma_px"] = FRIDAY_LOG_SIGMA_PX
    for _, name in route_for(plan):
        plan["landmarks"][name] = dict(xy_mm=None, seed_z_um=None, observation=None)
    return plan


def load_plan(path, plan=None):
    if plan is None:
        plan = read_recipe(path)
    cfg = plan["recipe"]
    sparse = plan.get("protocol") == "sparse"
    if sparse:
        finite_array(cfg.get("stage_rotation_deg"), (), "fresh rotation readback")
        wb = finite_array(plan.get("expected_white_balance_rgb"), (3,), "verified camera RGB codes")
        if (wb < 0).any() or (wb > 799).any() or (wb != np.rint(wb)).any() or not plan.get("illumination"):
            raise ValueError("Record delivered white-balance codes and the illumination preset")
    expected = dict(objective=50, frame_wh=[CAMERA["width"], CAMERA["height"]], repeats=2, settle_s=.1, xy_settle_s=.2,
                    fine_half_um=.8, fine_step_um=.2, coarse_half_um=1.5, coarse_step_um=.3,
                    rows=1, columns=1)
    for key, value in expected.items():
        if cfg.get(key) != value:
            raise ValueError(f"Baseline requires recipe {key} = {value}")
    if not plan["mounting_id"].strip() or not cfg.get("template"):
        raise ValueError("Record the new mounting ID and a newly taught cross template")
    landmarks = plan["landmarks"]
    if set(landmarks) != {name for _, name in route_for(plan)}:
        raise ValueError("Supply the named landmarks from this mounting")
    cfg["seed_z_um"] = landmarks["center"]["seed_z_um"]
    obj, _, radius = prepare(cfg, path.parent)
    start_xy = finite_array(plan["starting_xy_mm"], (2,), "fresh starting XY")
    start_z = float(finite_array(plan["starting_z_um"], (), "fresh starting Z"))
    check_xy(start_xy, cfg)
    snapped_z(start_z, cfg["z_bounds_um"])
    taught = {}
    for name, landmark in landmarks.items():
        xy = finite_array(landmark["xy_mm"], (2,), f"{name} XY")
        check_xy(xy, cfg)
        seed = float(finite_array(landmark["seed_z_um"], (), f"{name} visual Z seed"))
        if not landmark.get("observation"):
            raise ValueError(f"{name}: record the fresh observation identifier or path")
        half, step = (3., .6) if name == "bottom_left" else (1.5, .3)
        initial_window = window(seed, half, step, cfg["z_bounds_um"])
        if len(initial_window) != 11:
            raise ValueError(f"{name}: initial coarse window would be clipped by the approved bounds")
        taught[name] = (xy, seed, initial_window)
    if any(np.linalg.norm(taught[a][0]-taught[b][0])*1000 < 2*radius
           for i, a in enumerate(taught) for b in list(taught)[i+1:]):
        raise ValueError("Two named landmarks are too close to identify as different crosses")
    if np.linalg.norm(start_xy-taught["center"][0])*1000 >= radius:
        raise ValueError("Start at the freshly taught center reference cross")
    corners = np.array([taught[name][0] for name in (*TRAIN3, "bottom_left")])
    if np.linalg.matrix_rank(corners[:3]-corners[:3].mean(axis=0)) != 2:
        raise ValueError("The three historical anchor labels must identify noncollinear fresh crosses")
    edges = np.roll(corners, -1, axis=0)-corners
    next_edges = np.roll(edges, -1, axis=0)
    turns = edges[:, 0]*next_edges[:, 1]-edges[:, 1]*next_edges[:, 0]
    sign = np.sign(turns[0])
    if not (sign*turns > 0).all():
        raise ValueError("Check the order and identity of the four corner labels")
    interior = (*SPARSE_TRAINING[4:], *SPARSE_HOLDOUTS) if sparse else HOLDOUTS[1:]
    for name in ("center", *interior):
        offsets = taught[name][0]-corners
        side = edges[:, 0]*offsets[:, 1]-edges[:, 1]*offsets[:, 0]
        if not (sign*side > 0).all():
            raise ValueError(f"{name}: choose a holdout inside the taught four-corner footprint")
    return plan, obj, radius, taught


def preview_plan(plan, radius, taught):
    cfg = plan["recipe"]
    previous = plan["starting_xy_mm"]
    print(f'{plan["mounting_id"]} on {cfg["host"]} · 50x at slot 4 · no rotary moves')
    print(f'XY rectangle in mm: {cfg["xy_bounds_mm"]}; Z interval in µm: {cfg["z_bounds_um"]}')
    print(f'Start XY {previous}, Z {plan["starting_z_um"]}; cross-identity radius {radius:.1f} µm')
    print('Nominal path: X axis first, then Y. Allow room for centering corrections inside the rectangle.')
    for visit, label in route_for(plan):
        (x, y), seed, coarse = taught[label]
        print(f'{visit:15s} via ({x:9.4f}, {previous[1]:9.4f}) -> '
              f'({x:9.4f}, {y:9.4f}) mm; seed {seed:.2f}; coarse {coarse[0]:.2f}..{coarse[-1]:.2f} µm')
        previous = (x, y)
    print('Also review Z at each XY transition, one possible shifted coarse sweep, '
          'the fine brackets and the predicted-focus return paths inside the same bounds.')


def valid_focus(visit):
    return visit is not None and visit.get("status") == "accepted" and visit["direction_gap_um"] <= MAX_DIRECTION_GAP


def fit_plane(visits, labels):
    rows = [visits.get(label) for label in labels]
    if not all(map(valid_focus, rows)):
        return None
    xy = np.array([r["cross_xy_um"] for r in rows])/1000
    z = np.array([r["height_um"] for r in rows])
    center = xy.mean(axis=0)
    design = np.column_stack((xy-center, np.ones(len(xy))))
    coeff, _, rank, _ = np.linalg.lstsq(design, z, rcond=None)
    if rank != 3:
        raise ValueError("Verified corners do not determine a plane")
    return dict(training=list(labels), origin_xy_mm=center.tolist(), coefficients=coeff.tolist(),
                residuals_um=(z-design@coeff).tolist())


def sparse_rows(run, labels):
    rows = []
    for label in labels:
        visit = run["visits"].get(label)
        if valid_focus(visit):
            rows.append(dict(id=label, xy_mm=(np.asarray(visit["cross_xy_um"])/1000).tolist(),
                             z_um=visit["height_um"], time_s=visit["focus_time_s"]))
    return rows


def sparse_predictions(run, xy):
    training = sparse_rows(run, SPARSE_TRAINING)
    refs = sparse_rows(run, tuple(f"reference_{i}" for i in range(5)))
    if len(training) != len(SPARSE_TRAINING) or len(refs) < 3 or refs[0]["id"] != "reference_0":
        return {}
    if refs[-1]["time_s"] < max(row["time_s"] for row in training):
        return {}
    models, _, _ = surface_models.model_set(training, refs)
    result = {}
    for name, evaluate in models.items():
        z = evaluate(xy)
        if np.isfinite(z):
            adjust = 0. if name == "static_plane" else refs[-1]["z_um"]-refs[0]["z_um"]
            result[name] = dict(z_um=z+adjust)
    return result


def predict(plane, xy):
    a, b, c = plane["coefficients"]
    return float(np.dot([a, b], np.asarray(xy)-plane["origin_xy_mm"])+c)


def optical_pair(scan, phase):
    measurements = []
    frames = scan.frames(("fresh", "repeat"), phase)
    check_order([frame.metadata for frame, _, _ in frames])
    full = scan.site.get("full_quality_frames")
    sigma = scan.cfg.get("sigma_px", 1.) if full else 1.
    crops = [centered_crop(frame.pixels) for frame, _, _ in frames]
    score = log_energy((gray(crops[0])+gray(crops[1]))*.5, sigma) if full else None
    for index, ((frame, xy, z), crop) in enumerate(zip(frames, crops), start=1):
        path = f'{scan.site["id"]}_{phase}_{index}.tif'
        write_tiff(scan.out/path,frame.pixels if full else crop,frame.metadata)
        measurements.append(dict(path=path, frame=frame.metadata["frame_number"], z_um=z,
                                 xy_mm=xy.tolist(), log=log_energy(crop, sigma),
                                 tenengrad=tenengrad(crop), camera=frame.metadata))
        if full:
            measurements[-1]["pair_log"] = score
    return measurements


def centered_crop(pixels):
    h, w = pixels.shape[:2]
    return pixels[max(0, h//2-256):h//2+256, max(0, w//2-256):w//2+256]


class EvidenceScan(Scan):
    """Retain the RGB crops of the frames already scored by the baseline."""

    def __init__(self, *args):
        super().__init__(*args)
        self.crops = []

    def sample_group(self, tracker, phase, target, observations):
        result = None
        try:
            result = super().sample_group(tracker, phase, target, observations)
        finally:
            self.retain_crops(phase, target, observations, result[0] if result is not None else None)
        return result

    def retain_crops(self, phase, target, observations, pair_score):
        group = len(self.crops)
        for repeat, (frame, xy, z) in enumerate(observations):
            crop = centered_crop(frame.pixels).copy()
            h, w = frame.pixels.shape[:2]
            self.crops.append((dict(site=self.site["id"], phase=phase, z_um=z, target_um=target,
                                   xy_mm=xy.tolist(), log_energy=log_energy(crop, self.cfg.get("sigma_px", 1.)),
                                   pair_log_energy=pair_score, frame_number=frame.metadata["frame_number"],
                                   group=group, repeat=repeat,
                                   roi_x=max(0, w//2-256), roi_y=max(0, h//2-256),
                                   roi_w=crop.shape[1], roi_h=crop.shape[0],
                                   metadata=frame.metadata), crop))


def export_crops(out, crops):
    if not crops:
        return 0
    (out/"cross_crops").mkdir(exist_ok=False)
    rows = []
    with (out/"cross_crops.jsonl").open("x", encoding="utf-8") as stream:
        for i, (metadata, pixels) in enumerate(crops):
            path = f"cross_crops/cross_{i:04d}.tif"
            write_tiff(out/path,pixels,metadata["metadata"])
            metadata = dict(metadata, path=path)
            stream.write(json.dumps(metadata, allow_nan=False)+"\n")
            rows.append(metadata)
    write_json(out/"cross_crops.json", rows)
    return len(rows)


def predicted_pairs(scan, bounds):
    point = scan.site
    if not point["predictions"] or not valid_focus(point):
        return
    try:
        best_target = snapped_z(point["image_z_um"], bounds)
        best_approach = snapped_z(best_target-.2, bounds)
    except ValueError:
        for prediction in point["predictions"].values():
            prediction["quality_status"] = "focused_approach_outside_approved_z"
        return
    scan.move_z(best_approach)
    scan.move_z(best_target)
    reference = optical_pair(scan, "focused")
    point["focused_pair"] = reference
    by_z = {best_target: reference}
    for model, prediction in point["predictions"].items():
        try:
            target = snapped_z(prediction["z_um"], bounds)
            approach = snapped_z(target-.2, bounds)
        except ValueError:
            prediction["quality_status"] = "outside_approved_z_or_approach"
            continue
        if target not in by_z:
            scan.move_z(approach)
            scan.move_z(target)
            by_z[target] = optical_pair(scan, model)
        prediction.update(target_um=target, pair=by_z[target], quality_status="measured")
        for metric in ("log", "tenengrad"):
            key = "pair_log" if metric == "log" and "pair_log" in reference[0] else metric
            best = np.mean([r[key] for r in reference])
            prediction[f"{metric}_ratio"] = float(np.mean([r[key] for r in by_z[target]])/best) if best else None


def preflight(scan, plan, radius, taught):
    xy, z = scan.position()
    if np.max(abs(xy-plan["starting_xy_mm"])) > XY_TOL_MM or abs(z-plan["starting_z_um"]) > Z_TOL:
        raise RuntimeError("Starting readback differs from the reviewed center pose")
    frame, _, _ = scan.frame()
    mismatches = {k: frame.metadata.get(k) for k, v in CAMERA.items() if frame.metadata.get(k) != v}
    if mismatches:
        raise RuntimeError(f"Camera is outside the verified fast 50x mode: {mismatches}")
    if plan.get("protocol") == "sparse":
        from flakefinder.hardware.camera import white_balance_codes
        from flakefinder.calibration.objective_review import verify_profile
        if white_balance_codes(frame.metadata) != tuple(plan["expected_white_balance_rgb"]):
            raise RuntimeError("Delivered white balance differs from the approved profile")
        if plan.get("camera_profile"):
            from flakefinder.hardware.optics import imaging_optics
            expected = plan["camera_profile"]
            verify_profile(frame.metadata,expected,
                           optics=imaging_optics(getattr(scan.z, "owner", None)) if "optics" in expected else None)
    mid = (np.array(scan.cfg["frame_wh"])-1)/2
    center = taught["center"][0]
    candidates = [c for c in detect_crosses(frame.pixels, scan.obj)
                  if np.linalg.norm(1000*(xy-center)+scan.matrix@([c.x, c.y]-mid)) < radius]
    if len(candidates) != 1:
        raise RuntimeError("Fresh frame does not uniquely identify the taught center reference")
    return dict(xy_mm=xy.tolist(), z_um=z, camera=frame.metadata, **scan.configure_sweep(frame.metadata))


def acquire(plan, objective, radius, taught, out, dll=None):
    cfg = plan["recipe"]
    run = dict(status="incomplete", plan=plan, planes={}, visits={},
               started_utc=datetime.now(timezone.utc).isoformat())
    write_json(out/"run.json", run)
    save_png(out/"cross_template.png", read_image(objective.template))
    scan = None
    try:
        with devices(cfg, dll, True, True) as (camera, xy, z, verify, slot), \
                (out/"events.jsonl").open("x", encoding="utf-8") as stream:
            if slot != 4:
                raise RuntimeError("Expected the verified Nikon 50× slot 4")
            scan = EvidenceScan(cfg, objective, radius, out, camera, xy, z, verify, stream)
            scan.preview = camera
            try:
                run["initial"] = preflight(scan, plan, radius, taught)
                run["initial_camera"] = run["initial"]["camera"]
                write_json(out/"run.json", run)
                sparse = plan.get("protocol") == "sparse"
                for visit, label in route_for(plan):
                    rotation = verify_rotation(xy, cfg) if sparse else None
                    started = perf_counter()
                    target_xy, seed, _ = taught[label]
                    if sparse:
                        predictions = sparse_predictions(run, target_xy) if visit in SPARSE_HOLDOUTS else {}
                    else:
                        models = ("plane3",) if visit == "bottom_left" else (
                            ("plane3", "plane4") if visit in HOLDOUTS else ())
                        predictions = {name: {"z_um": predict(run["planes"][name], target_xy)}
                                       for name in models if run["planes"].get(name) is not None}
                    site = dict(id=visit, landmark=label, x_um=target_xy[0]*1000, y_um=target_xy[1]*1000,
                                seed_z_um=seed, predictions=predictions, status="incomplete")
                    if sparse:
                        site["full_quality_frames"] = True
                        site["rotation_readback"] = rotation
                    run["visits"][visit] = site
                    scan.site = site
                    scan.cfg = dict(cfg, coarse_half_um=3., coarse_step_um=.6) if visit == "bottom_left" else cfg
                    write_json(out/"run.json", run)
                    print(f"{visit}: seed {seed:.2f} µm; predicted {predictions}", flush=True)
                    try:
                        scan.visit(site, seed)
                    except SiteRejected as exc:
                        site.update(status="skipped", reason=str(exc))
                    if sparse and site["status"] == "accepted":
                        site["focus_time_s"] = min(
                            (row for row, _ in scan.crops if row["site"] == visit and row["phase"] == "forward"),
                            key=lambda row: abs(row["z_um"]-site["height_um"])
                        )["metadata"]["received_monotonic_s"]
                    site["focus_elapsed_s"] = perf_counter()-scan.started
                    if not sparse and visit == "bottom_right":
                        run["planes"]["plane3"] = fit_plane(run["visits"], TRAIN3)
                    elif not sparse and visit == "bottom_left":
                        run["planes"]["plane4"] = fit_plane(run["visits"], TRAIN4)
                    write_json(out/"run.json", run)
                    predicted_pairs(scan, cfg["z_bounds_um"])
                    site["elapsed_s"] = perf_counter()-started
                    write_json(out/"run.json", run)
                    print(f'{visit}: {site["status"]}, {site.get("height_um", site.get("reason"))}', flush=True)
                final_xy, final_z = scan.position()
                if sparse:
                    run["final_rotation_readback"] = verify_rotation(xy, cfg)
                run.update(status="complete", final_xy_mm=final_xy.tolist(), final_z_um=final_z)
            except OperatorStop:
                run["status"] = "stopped"
            except BaseException:
                if scan.motion_started:
                    try:
                        z.abort()
                    except Exception as exc:
                        run["z_abort_error"] = str(exc)
                raise
    except KeyboardInterrupt:
        run["status"] = "stopped"
    except BaseException as exc:
        run.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        run["ended_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(out/"run.json", run)
        if scan is not None and scan.crops:
            started = perf_counter()
            try:
                run["rgb_crop_count"] = export_crops(out, scan.crops)
                run["rgb_export_s"] = perf_counter()-started
            except OSError as exc:
                run["rgb_export_error"] = str(exc)
                print(f"RGB export stopped: {exc}", flush=True)
            write_json(out/"run.json", run)
    return run


def verify_rotation(xy, cfg):
    r, unit = checked_rotation(xy, cfg.get("stage_rotation_unit_code", 3))
    if abs(r-cfg["stage_rotation_deg"]) > .02:
        raise RuntimeError("Tango rotation changed during acquisition")
    return dict(value=r, tango_dim=unit)


def results(run):
    rows = []
    for visit in run["visits"].values():
        forward, reverse = visit.get("forward", {}), visit.get("reverse", {})
        base = dict(visit=visit["id"], landmark=visit["landmark"], status=visit["status"],
                    reason=visit.get("reason"), taught_x_mm=visit["x_um"]/1000, taught_y_mm=visit["y_um"]/1000,
                    fitted_forward_um=visit.get("height_um"), fitted_reverse_um=reverse.get("z_um"),
                    fit_sigma_um=forward.get("sigma_um"), direction_gap_um=visit.get("direction_gap_um"),
                    best_image_z_um=visit.get("image_z_um"), best_image=visit.get("image"),
                    focus_elapsed_s=visit.get("focus_elapsed_s"))
        if not visit["predictions"]:
            rows.append(dict(base, model=""))
        for model, prediction in visit["predictions"].items():
            measured = visit.get("height_um")
            error = measured-prediction["z_um"] if measured is not None else None
            quality = prediction.get("log_ratio")
            pair = prediction.get("pair", [])
            rows.append(dict(base, model=model, model_z_um=prediction["z_um"],
                             measured_minus_model_um=error, prediction_target_um=prediction.get("target_um"),
                             actual_predicted_image_z_um=pair[0]["z_um"] if pair else None,
                             predicted_images=" ".join(r["path"] for r in pair),
                             focused_images=" ".join(r["path"] for r in visit.get("focused_pair", [])),
                             log_ratio=quality, tenengrad_ratio=prediction.get("tenengrad_ratio"),
                             quality_status=prediction.get("quality_status", "unmeasured"),
                             passed=(valid_focus(visit) and error is not None and abs(error) <= MAX_PREDICTION_ERROR
                                     and quality is not None and quality >= MIN_QUALITY_RATIO)))
    return rows


def report(source, run):
    if run["plan"].get("protocol") == "sparse":
        return sparse_report(source, run)
    dest = local_run_path("surface_review", source)
    dest.mkdir(exist_ok=False)
    rows = results(run)
    if rows:
        with (dest/"visits.csv").open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, list(dict.fromkeys(k for row in rows for k in row)))
            writer.writeheader()
            writer.writerows(rows)
    refs = [run["visits"].get(name) for name in REFERENCES]
    values = [r["height_um"] for r in refs if valid_focus(r)]
    reference_span = max(values)-min(values) if len(values) == len(REFERENCES) else None
    p4 = {r["visit"]:r for r in rows if r["model"] == "plane4"}
    p3 = {r["visit"]:r for r in rows if r["model"] == "plane3"}
    n = sum(r["passed"] for r in p4.values())
    confident_holdouts = all(
        site in p4 and p4[site]["log_ratio"] is not None for site in HOLDOUTS
    )
    if run["status"] != "complete" or not confident_holdouts or not valid_focus(run["visits"].get("bottom_left")):
        conclusion = "Inconclusive. The run did not verify every required site and prediction image."
    elif reference_span is None or reference_span > MAX_REFERENCE_SPAN:
        conclusion = "Inconclusive. Missing or shifting reference heights limit separation of drift and spatial error."
    elif n == len(HOLDOUTS):
        conclusion = "The four-corner plane meets the proposed Z and image-score criteria at every tested holdout."
    else:
        conclusion = "The four-corner plane misses the proposed criteria at one or more holdouts. Inspect residuals and pairs before testing denser anchors or interpolation."
    notes = ["# Supervised 50× focus-surface check", "", conclusion, "",
             f'Run status **{run["status"]}**. Four-corner plane passes **{n}/{len(HOLDOUTS)}** holdouts.']
    if run.get("started_utc") and run.get("ended_utc"):
        elapsed = (datetime.fromisoformat(run["ended_utc"])-datetime.fromisoformat(run["started_utc"])).total_seconds()
        notes.append(f"Acquisition and paired images took **{elapsed:.1f} s** before bulk export.")
    notes.extend(["", "## Center reference", ""])
    corner = run["visits"].get("bottom_left")
    if valid_focus(corner):
        notes[4:4] = [f'Bottom-left verified at **{corner["height_um"]:.3f} µm**.']
    elif corner:
        reason = corner.get("reason") or "direction gap above the criterion or interrupted acquisition"
        notes[4:4] = [f"Bottom-left unresolved. {reason}."]
    for label, r in zip(REFERENCES, refs):
        if valid_focus(r):
            notes.append(f'- {label} at {r["focus_elapsed_s"]:.1f} s: Z {r["height_um"]:.3f} µm.')
        else:
            notes.append(f"- {label}: no verified height.")
    if reference_span is not None:
        notes.append(f"- Measured reference span **{reference_span:.3f} µm**.")
    notes += ["", "## Frozen predictions", "",
              "| Visit | Model | Measured − model (µm) | Predicted/focused LoG | Outcome |",
              "| --- | --- | ---: | ---: | --- |"]
    for row in rows:
        if row["model"]:
            error = row["measured_minus_model_um"]
            score = row["log_ratio"]
            error_text = f"{error:+.3f}" if error is not None else "—"
            score_text = f"{score:.3f}" if score is not None else "—"
            result = "pass" if row["passed"] else row["quality_status"] if score is None else "outside criteria"
            notes.append(f'| {row["visit"]} | {row["model"]} | {error_text} | {score_text} | {result} |')
    if p3:
        n3 = sum(r["passed"] for r in p3.values())
        notes += ["", f"Three-corner plane passes **{n3}/{len(p3)}** paired sites, including bottom-left when measured."]
    notes += ["", "Fit sigma describes local curve and sample spacing. Direction gaps and center returns measure "
              "repeatability. Predicted-image scores and visit residuals measure transfer to the tested crosses.",
              "", "Per-visit values, fitted curves, controller events and original quality pairs are in the parent run directory."]
    (dest/"REPORT.md").write_text("\n".join(notes)+"\n", encoding="utf-8")
    print(dest / "REPORT.md")
    return conclusion


def sparse_report(source, run):
    from flakefinder.analysis.evidence_plots import surface_figures

    dest = local_run_path("sparse_review", source)
    dest.mkdir(exist_ok=False)
    training = sparse_rows(run, SPARSE_TRAINING)
    holdouts = sparse_rows(run, SPARSE_HOLDOUTS)
    refs = sparse_rows(run, tuple(f"reference_{i}" for i in range(5)))
    result = dict(source=str(source.resolve()), data_kind="physical", run_status=run["status"],
                  planned_holdouts=len(SPARSE_HOLDOUTS), training=training,
                  holdouts=holdouts, references=refs, optical_checks=results(run))
    try:
        if len(training) != len(SPARSE_TRAINING) or len(refs) != 5 or not holdouts:
            raise ValueError("Need all planned anchors and reference visits, and at least one independent holdout")
        result.update(surface_models.compare(training, holdouts, refs))
    except ValueError as exc:
        result["analysis_error"] = str(exc)
    optical = result["optical_checks"]
    for name, model in result.get("models", {}).items():
        model["paired_passes"] = sum(row.get("passed", False) for row in optical if row["model"] == name)
        model["paired_count"] = sum(row.get("log_ratio") is not None for row in optical if row["model"] == name)
        model["ready"] = (run["status"] == "complete" and model["covered"] == result["planned_holdouts"]
                          and model["causal_max_abs_um"] <= MAX_PREDICTION_ERROR
                          and model["paired_passes"] == result["planned_holdouts"])
    write_json(dest/"comparison.json", result)
    surface_figures(source, dest, run, result)
    print(dest/"comparison.json")
    for name, values in result.get("models", {}).items():
        print(name, values)
    if result.get("analysis_error"):
        print(result["analysis_error"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "plan", "capture"):
        cmd = commands.add_parser(command)
        cmd.add_argument("plan", type=Path)
        if command == "init":
            cmd.add_argument("--sparse", action="store_true")
        if command == "capture":
            cmd.add_argument("--approve-motion", action="store_true")
            cmd.add_argument("--output-root", type=Path)
            cmd.add_argument("--dll", type=Path)
    review = commands.add_parser("report")
    review.add_argument("run", type=Path)
    comparison = commands.add_parser("compare", help="Compare models on a prepared independent dataset")
    comparison.add_argument("dataset", type=Path, help="JSON with training, holdouts and references lists")
    comparison.add_argument("output", type=Path)
    comparison.add_argument("--quadratic-reason", help="Independent curvature evidence, for a dataset with ≥9 anchors")
    args = parser.parse_args(argv)
    if args.command == "init":
        with args.plan.open("x", encoding="utf-8") as stream:
            json.dump(draft(args.sparse), stream, indent=2)
        return 0
    if args.command == "report":
        run = read_recipe(args.run/"run.json")
        report(args.run, run)
        return 0
    if args.command == "compare":
        data = read_recipe(args.dataset)
        result = surface_models.compare(data["training"], data["holdouts"], data["references"],
                                        quadratic_reason=args.quadratic_reason)
        if args.output.exists():
            raise FileExistsError(args.output)
        write_json(args.output, dict(source=str(args.dataset.resolve()), data_kind=data["data_kind"], **result))
        return 0
    if args.command == "capture" and not args.approve_motion:
        parser.error("Review the current plan and explicitly approve the motion envelope at the instrument")
    plan, objective, radius, taught = load_plan(args.plan)
    preview_plan(plan, radius, taught)
    if args.command == "plan":
        return 0
    if socket.gethostname().casefold() != plan["recipe"]["host"].casefold():
        parser.error("Capture requires the configured microscope host")
    out = local_run_path("sample_surface", args.output_root)
    out.mkdir(parents=True, exist_ok=False)
    print(f"Local evidence directory: {out.resolve()}", flush=True)
    run = acquire(plan, objective, radius, taught, out, args.dll)
    report(out, run)
    return 0 if run["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
