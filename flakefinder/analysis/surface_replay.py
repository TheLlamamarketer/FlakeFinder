"""Offline height comparisons. These unconstrained fits do not authorize stage motion."""
import numpy as np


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
    residuals = np.asarray(z) - design @ coefficients
    return dict(origin=origin.tolist(), coefficients=coefficients.tolist(),
                residuals_um=residuals.tolist(),
                rms_um=float(np.sqrt(np.mean(np.square(residuals)))))


def predict(model, xy):
    a, b, c = model["coefficients"]
    return (np.asarray(xy) - model["origin"]) @ np.array([a, b]) + c


def replay_visits(visits, *, neighbors=8):
    """Replay (x_mm, y_mm, trusted_z_um or None, reveal) in one profile.

    Hidden measurements are only used for scoring. A missing value represents
    a rejected observation. Preserve acquisition order and input row indices.
    """
    if not isinstance(neighbors, int) or neighbors < 3:
        raise ValueError("A local plane needs at least three anchors")
    history = []
    results = []
    for index, (x, y, z, reveal) in enumerate(visits):
        if not isinstance(reveal, bool) or not np.isfinite([x, y]).all():
            raise ValueError("Expected finite XY and an explicit boolean reveal mask")
        if z is not None and not np.isfinite(z):
            raise ValueError("Missing or rejected heights must use None")
        row = dict(index=index, xy_mm=[x, y], observed_um=z, added=reveal and z is not None,
                   predictions_um={}, fallback=[], errors_um={})
        if history:
            points = np.asarray(history, float)
            distances = np.linalg.norm(points[:, :2] - [x, y], axis=1)
            order = np.argsort(distances, kind="stable")
            row["nearest_mm"] = float(distances[order[0]])
            predictions = row["predictions_um"]
            predictions["last"] = history[-1][2]
            for name, ids in (("global", order), ("local", order[:neighbors])):
                anchors = points[ids, :2]
                if len(ids) < 3 or np.linalg.matrix_rank(anchors - anchors.mean(0)) < 2:
                    predictions[name] = float(points[order[0], 2])
                    row["fallback"].append(name)
                else:
                    model = linear_plane(anchors, points[ids, 2])
                    predictions[name] = float(predict(model, [x, y]))
            if z is not None:
                row["errors_um"] = {key: value - z for key, value in predictions.items()}
        results.append(row)
        if row["added"]:
            history.append((x, y, z))
    return results
