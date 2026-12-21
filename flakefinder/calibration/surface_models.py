"""Compare focus surfaces on independent sites using a separate time reference."""

import numpy as np
from matplotlib.tri import LinearTriInterpolator, Triangulation

from flakefinder.history import history_path


def design(xy, quadratic=False):
    x, y = np.atleast_2d(xy).T
    terms = [x, y, np.ones_like(x)]
    if quadratic:
        terms.extend((x*x, x*y, y*y))
    return np.column_stack(terms)


def fit(xy, heights, quadratic=False):
    xy = np.asarray(xy, float)
    origin = xy.mean(axis=0)
    scale = np.ptp(xy, axis=0)
    if not np.all(scale > 0):
        raise ValueError("Spatial anchors must span both stage axes")
    a = design((xy-origin)/scale, quadratic)
    coefficients, _, rank, singular = np.linalg.lstsq(a, heights, rcond=None)
    if rank != a.shape[1] or singular[0]/singular[-1] > 100:
        raise ValueError("Poorly conditioned spatial anchors")
    return dict(origin_mm=origin.tolist(), scale_mm=scale.tolist(), coefficients=coefficients.tolist())


def predict(model, xy):
    point = (np.asarray(xy)-model["origin_mm"])/model["scale_mm"]
    return (design(point, len(model["coefficients"]) == 6) @ model["coefficients"]).item()


def _ordered_references(references):
    t = np.array([row["time_s"] for row in references])
    z = np.array([row["z_um"] for row in references])
    if len(t) < 3 or not np.isfinite(t).all() or not np.isfinite(z).all() or not np.all(np.diff(t) > 0):
        raise ValueError("Need at least three verified, chronological same-cross references")
    return t, z


def triangle_interpolator(xy, values):
    try:
        linear = LinearTriInterpolator(Triangulation(*np.asarray(xy).T), values)
    except (ValueError, RuntimeError) as exc:
        raise ValueError("Training anchors do not support spatial interpolation") from exc

    def evaluate(point):
        return float(linear(*point).filled(np.nan))

    return evaluate


def model_set(training, references, *, quadratic_reason=None):
    xy = np.array([row["xy_mm"] for row in training])
    z = np.array([row["z_um"] for row in training])
    if len(np.unique(xy, axis=0)) != len(xy):
        raise ValueError("Use distinct training crosses")
    t, r = _ordered_references(references)
    anchor_times = [row["time_s"] for row in training]
    if not np.isfinite(anchor_times).all() or min(anchor_times) < t[0] or max(anchor_times) > t[-1]:
        raise ValueError("Interleave references before and after the training observations")
    corrected = z - (np.interp(anchor_times, t, r)-r[0])
    static = fit(xy, z)
    drift = fit(xy, corrected)
    linear = triangle_interpolator(xy, corrected)
    models = dict(static_plane=lambda p: predict(static, p),
                  drift_plane=lambda p: predict(drift, p),
                  piecewise_linear=linear)
    if quadratic_reason:
        if len(xy) < 9:
            raise ValueError("Quadratic comparison requires at least nine distributed anchors")
        quadratic = fit(xy, corrected, quadratic=True)
        models["quadratic"] = lambda p: predict(quadratic, p)
    return models, static, drift


def compare(training, holdouts, references, *, quadratic_reason=None):
    labels = [row["id"] for row in (*training, *holdouts, *references)]
    xy = np.array([row["xy_mm"] for row in (*training, *holdouts)], float)
    if (len(set(labels)) != len(labels) or not np.isfinite(xy).all()
            or len(np.unique(xy, axis=0)) != len(xy)):
        raise ValueError("Training and holdout crosses must be distinct")
    models, static, drift = model_set(training, references, quadratic_reason=quadratic_reason)
    t, z = _ordered_references(references)
    rows = []
    for row in holdouts:
        rt = row["time_s"]
        if not t[0] < rt < t[-1]:
            raise ValueError("Reference visits must bracket every verified holdout")
        bracket_drift = float(np.interp(rt, t, z)-z[0])
        causal_drift = float(z[np.searchsorted(t, rt, side="right")-1]-z[0])
        for name, evaluate in models.items():
            base = evaluate(row["xy_mm"])
            if not np.isfinite(base):
                rows.append(dict(id=row["id"], model=name, status="outside_training_hull"))
                continue
            bracket = base if name == "static_plane" else base+bracket_drift
            causal = base if name == "static_plane" else base+causal_drift
            rows.append(dict(id=row["id"], model=name, status="evaluated", **{
                key: row[key] for key in ("xy_mm", "time_s", "z_um")},
                predicted_um=bracket, error_um=bracket-row["z_um"],
                causal_prediction_um=causal, causal_error_um=causal-row["z_um"]))
    summary = {}
    for name in models:
        errors = [row["error_um"] for row in rows if row["model"] == name and row["status"] == "evaluated"]
        operational = [row["causal_error_um"] for row in rows if row["model"] == name
                       and row["status"] == "evaluated"]
        summary[name] = dict(covered=len(errors), planned=len(holdouts),
                             bias_um=float(np.mean(errors)) if errors else None,
                             rms_um=float(np.sqrt(np.mean(np.square(errors)))) if errors else None,
                             mae_um=float(np.mean(np.abs(errors))) if errors else None,
                             median_abs_um=float(np.median(np.abs(errors))) if errors else None,
                             max_abs_um=float(np.max(np.abs(errors))) if errors else None,
                             causal_max_abs_um=float(np.max(np.abs(operational))) if operational else None)
    return dict(rows=rows, models=summary, static_plane=static, drift_plane=drift,
                reference_span_um=float(np.ptp(z)), training=training, holdouts=holdouts,
                references=references, quadratic_reason=quadratic_reason)


def audit_holdouts(holdouts, frozen, *, interior=(), references=(), perimeter=None):
    """Score common holdouts against immutable coefficients and separate fitted models."""
    from scipy.spatial import ConvexHull, QhullError
    from flakefinder.calibration.geometry import fit_plane

    def hull(rows):
        if len(rows) >= 3:
            try:
                return ConvexHull([row["xy_mm"] for row in rows]).equations
            except QhullError:
                pass
        return None

    times = np.asarray([r["time_s"] for r in references])
    levels = np.asarray([r["z_um"] for r in references])
    if len(times) and (len(times)<2 or np.any(np.diff(times)<=0)):
        raise ValueError("Provide chronological repeat visits of the same reference cross")

    def drift(row):
        t = row.get("time_s")
        if t is not None and len(times) and times[0]<=t<=times[-1]:
            return float(np.interp(t,times,levels)-levels[0])
        return None

    surfaces = {name:(model,model.get("coverage"),False) for name,model in frozen.items()}
    for name, points in (perimeter or {}).items():
        robust = fit_plane([p["xy_mm"] for p in points],[p["z_um"] for p in points],
                           [p.get("sigma_um",.05) for p in points])
        if robust["status"]=="fit":
            surfaces[name] = (robust,hull(points),False)
    excluded = set()
    for name,quadratic in (("interior_plane",False),("quadratic",True)):
        if len(interior)<(9 if quadratic else 3):
            continue
        train = np.array([r["xy_mm"] for r in interior])
        checks = np.array([r["xy_mm"] for r in holdouts]).reshape(-1,2)
        if len(checks) and np.min(np.linalg.norm(train[:,None]-checks[None,:],axis=2)) < .001:
            raise ValueError("Interior-model holdouts must be spatially distinct from training sites")
        for corrected in (False,True) if len(times) and all(drift(r) is not None for r in interior) else (False,):
            tag = name+("_drift_corrected" if corrected else "")
            z = [r["z_um"]-(drift(r) if corrected else 0) for r in interior]
            try:
                surfaces[tag] = (fit(train,z,quadratic),hull(interior),corrected)
            except ValueError:
                excluded.add(tag)
    rows, summary = [], {}
    for name,(model,coverage,corrected) in surfaces.items():
        coverage = None if coverage is None else np.asarray(coverage)
        for h in holdouts:
            xy = np.asarray(h["xy_mm"])
            inside = bool((coverage[:,:2]@xy+coverage[:,2]<=1e-8).all()) if coverage is not None else None
            delta = drift(h)
            if "scale_mm" in model:
                base = predict(model,xy)
            else:
                origin = model.get("origin_xy",model.get("origin_xy_mm"))
                base = float(np.r_[xy-origin,1.]@model["coefficients"])
            rows.append(dict(**h,model=name,in_training_hull=inside,
                             error_um=None if corrected else base-h["z_um"],
                             drift_corrected_error_um=base+delta-h["z_um"] if delta is not None else None))
        results = [r for r in rows if r["model"]==name]
        summary[name] = dict(holdouts=len(results),within_training_hull=sum(r["in_training_hull"] is True for r in results)
                             if coverage is not None else None)
        for key in ("error_um","drift_corrected_error_um"):
            errors = np.array([r[key] for r in results if r[key] is not None])
            summary[name][key] = dict(count=len(errors),rms_um=float(np.sqrt(np.mean(errors**2))),
                mae_um=float(abs(errors).mean()),max_um=float(abs(errors).max())) if len(errors) else None
    return dict(models=summary,rows=rows,unqualified_fits=sorted(excluded),
                reference_span_um=float(np.ptp(levels)) if len(levels) else None)


def historical_review(history):
    import json
    from pathlib import Path
    from scipy.spatial import ConvexHull
    root = Path(history)
    edge = history_path(root, "2026-11-27/chip-edge-focus")
    manual = json.loads((edge/"manual-outline-and-plane.json").read_bytes())
    auto = json.loads((edge/"edge_plane.json").read_bytes())
    points = [dict(xy_mm=e["edge_xy_mm"],z_um=e["pose_xyz"][2]) for e in manual["edge_sites"]]
    report = audit_holdouts(manual["independent_crosses"],
        dict(manual_perimeter=dict(coefficients=manual["manual_plane_coefficients"],
                                  origin_xy_mm=manual["manual_plane_origin_mm"],
                                  coverage=ConvexHull(manual["corners_xy_mm"]).equations),
             automatic_edge_stack=dict(auto["plane"],coverage=ConvexHull([r["xy_mm"] for r in auto["edges"]]).equations)),
        perimeter=dict(robust_manual_perimeter=points))
    anchor = json.loads(history_path(root, "2026-12-02/flake-session-20261202/plane50.json").read_bytes())
    fitted = anchor["models"]["remount_fit"]["rows"]
    p = anchor["plane"]
    residual = [float(np.r_[np.subtract(r["xy_mm"],p["origin_xy_mm"]),1.]@p["coefficients"]-r["z_um"])
                for r in fitted]
    report["december_2_anchored"] = dict(fitted_rms_um=float(np.sqrt(np.mean(np.square(residual)))),
                                        independent_holdouts=0)
    return report


def grid_review(path):
    import json
    from pathlib import Path
    path = Path(path)
    scope = json.loads((path/"frozen-models.json").read_bytes())
    run = json.loads((path/"run.json").read_bytes())
    models = [scope["active"],*scope["comparisons"]]
    frozen, perimeters = {}, {}
    for model in models:
        name = model.get("label") or ("anchored" if model.get("manual_anchor") else
                    "manual_perimeter" if model.get("manual_survey") else "automatic_perimeter")
        frozen[name] = dict(model["surface"],coverage=model["coverage"])
        rows = [dict(xy_mm=r.get("xy_mm",r.get("xy")),z_um=r.get("z_um",r.get("z")),
                     sigma_um=r.get("sigma",.05)) for r in model["surface_sites"]]
        perimeters[f"robust_{name}"] = rows
    sites = run["sites"]
    middle = len(run["plan"][1:-1])**.5//2
    interior,holdouts,references,center = [],[],[],[]
    for site in sites:
        if site["status"]!="accepted":
            continue
        sample = dict(id=site["id"],xy_mm=(np.asarray(site["cross_xy_um"])/1000).tolist(),
                      z_um=site["height_um"],time_s=site.get("run_elapsed_s"))
        if site["id"].startswith("central_") or site["row"]==site["column"]==middle:
            if sample["time_s"] is not None:
                references.append(sample)
            if not site["id"].startswith("central_"):
                center.append(sample)
        elif site["row"]%2:
            holdouts.append(sample)
        else:
            interior.append(sample)
    if len(references) < 2 or np.max(np.linalg.norm(np.subtract(
            [r["xy_mm"] for r in references],references[0]["xy_mm"]),axis=1)) > .002:
        references = []
    perimeter_audit = audit_holdouts([*interior,*holdouts,*center],frozen,references=references,perimeter=perimeters)
    complexity = audit_holdouts(holdouts,frozen,interior=interior,references=references,perimeter=perimeters)
    return dict(mounting_id=scope["active"]["id"],coverage_fraction=scope.get("hull_area_fraction"),
                perimeter_validation=perimeter_audit,spatial_holdouts=complexity,
                interior_training=interior,independent_holdouts=holdouts,references=references)
