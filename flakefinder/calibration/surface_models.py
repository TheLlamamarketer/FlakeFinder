"""Compare focus surfaces on independent sites using a separate time reference."""

import numpy as np
from matplotlib.tri import LinearTriInterpolator, Triangulation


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
                             median_abs_um=float(np.median(np.abs(errors))) if errors else None,
                             max_abs_um=float(np.max(np.abs(errors))) if errors else None,
                             causal_max_abs_um=float(np.max(np.abs(operational))) if operational else None)
    return dict(rows=rows, models=summary, static_plane=static, drift_plane=drift,
                reference_span_um=float(np.ptp(z)), training=training, holdouts=holdouts,
                references=references, quadratic_reason=quadratic_reason)
