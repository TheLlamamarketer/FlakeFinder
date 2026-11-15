"""Separate in-plane lattice rotation from the out-of-plane focus surface."""

from itertools import combinations

import numpy as np


def fit_grid(points):
    """Estimate a square lattice modulo 90 degrees; IDs are local, not OCR IDs.

    Missing sites are reported only within the detected bounding rectangle.
    At least four matching centres are needed to attempt a grid estimate.
    """
    points = np.asarray(points, float).reshape(-1, 2)
    if len(points) < 4:
        return {"status": "insufficient_crosses", "angle_deg": None, "missing_cells": []}
    distances = np.linalg.norm(points[:, None] - points[None, :], axis=2)
    np.fill_diagonal(distances, np.inf)
    neighbours = np.argmin(distances, axis=1)
    pitch = float(np.median(distances[np.arange(len(points)), neighbours]))
    if pitch <= 0:
        return {"status": "duplicate_centres", "angle_deg": None, "missing_cells": []}
    vectors = points[neighbours] - points
    lengths = np.linalg.norm(vectors, axis=1)
    vectors = vectors[(lengths > 0.7*pitch) & (lengths < 1.3*pitch)]
    angles = np.arctan2(vectors[:, 1], vectors[:, 0])
    circular = np.mean(np.exp(4j*angles))
    if abs(circular) < 0.7:
        return {"status": "no_consistent_grid", "angle_deg": None, "missing_cells": []}
    angle = float(np.angle(circular)/4)
    axes = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    # Test origins so one dirt-induced false positive cannot define the grid.
    best = None
    for origin in points:
        cells = np.rint((points-origin) @ axes / pitch).astype(int)
        predicted = origin + cells @ (axes*pitch).T
        residuals = np.linalg.norm(points-predicted, axis=1)
        inliers = residuals < 0.16*pitch
        if best is None or inliers.sum() > best[0].sum():
            best = inliers, cells
    inliers, cells = best
    design = np.column_stack((np.ones(len(points)), cells))
    if inliers.sum() < 4 or np.linalg.matrix_rank(design[inliers]) < 3:
        return {"status": "insufficient_2d_grid", "angle_deg": float(np.degrees(angle)), "missing_cells": []}
    coefficients = np.linalg.lstsq(design[inliers], points[inliers], rcond=None)[0]
    residuals = np.linalg.norm(points - design @ coefficients, axis=1)
    inliers = residuals < 0.16*pitch
    occupied = {tuple(cell) for cell in cells[inliers]}
    if len(occupied) != int(inliers.sum()):
        return {"status": "ambiguous_grid_assignment", "angle_deg": None, "missing_cells": []}
    low, high = cells[inliers].min(axis=0), cells[inliers].max(axis=0)
    missing = []
    if np.prod(high-low+1) <= 10000:
        missing = [[i, j] for j in range(int(low[1]), int(high[1])+1)
                   for i in range(int(low[0]), int(high[0])+1) if (i, j) not in occupied]
    return {"status": "estimated", "angle_deg": float(np.degrees(np.arctan2(coefficients[1, 1], coefficients[1, 0]))),
            "pitch_px": [float(np.linalg.norm(c)) for c in coefficients[1:]],
            "origin_px": coefficients[0].tolist(), "basis_px": coefficients[1:].T.tolist(),
            "cells": cells.tolist(), "inliers": inliers.tolist(), "residuals_px": residuals.tolist(),
            "missing_cells": missing, "ambiguity": "local origin; square-grid angle modulo 90 degrees"}


def fit_plane(xy, z, sigma, residual_floor=0.1):
    """Robust weighted z = a*(x-x0)+b*(y-y0)+c; retains every residual."""
    xy, z, sigma = np.asarray(xy, float), np.asarray(z, float), np.asarray(sigma, float)
    if xy.shape != (len(z), 2) or sigma.shape != z.shape or not np.isfinite(xy).all() or not np.isfinite(z).all() or not np.isfinite(sigma).all() or (sigma <= 0).any():
        raise ValueError("Plane inputs must be finite with positive uncertainty")
    if len(z) < 4:
        return {"status": "need_at_least_four_points"}
    centre = xy.mean(axis=0)
    design = np.column_stack((xy-centre, np.ones(len(z))))
    scale = np.std(design[:, :2], axis=0)
    if (scale <= 1e-10).any():
        return {"status": "collinear_points"}
    normal = design / np.r_[scale, 1]
    if np.linalg.matrix_rank(normal) < 3 or np.linalg.cond(normal) > 1e5:
        return {"status": "collinear_points"}
    threshold = np.maximum(3*sigma, residual_floor)
    if len(z) <= 12:
        triples = list(combinations(range(len(z)), 3))
    else:
        rng = np.random.default_rng(0)
        triples = [rng.choice(len(z), 3, replace=False) for _ in range(256)]
    best, best_cost = None, None
    for triple in triples:
        idx = list(triple)
        if np.linalg.matrix_rank(normal[idx]) < 3:
            continue
        coefficients = np.linalg.solve(normal[idx], z[idx])
        residuals = abs(z-normal @ coefficients)
        mask = residuals <= threshold
        cost = (-int(mask.sum()), float(np.sum(np.minimum(residuals/threshold, 1)**2)))
        if best_cost is None or cost < best_cost:
            best, best_cost = mask, cost
    if best is None or best.sum() < 4:
        return {"status": "no_plane_consensus"}
    for _ in range(5):
        if best.sum() < 4 or np.linalg.matrix_rank(normal[best]) < 3:
            return {"status": "insufficient_plane_inliers"}
        weights = 1/sigma[best]
        a = normal[best] * weights[:, None]
        coefficients = np.linalg.lstsq(a, z[best]*weights, rcond=None)[0]
        residuals = z - normal @ coefficients
        updated = abs(residuals) <= threshold
        if np.array_equal(updated, best):
            break
        best = updated
    if best.sum() < 4 or np.linalg.matrix_rank(normal[best]) < 3:
        return {"status": "insufficient_plane_inliers"}
    # Refit final inliers, including when iteration limit was reached.
    a = normal[best]/sigma[best, None]
    coefficients = np.linalg.lstsq(a, z[best]/sigma[best], rcond=None)[0]
    residuals = z-normal @ coefficients
    reduced_chi2 = float(np.sum((residuals[best]/sigma[best])**2)/(best.sum()-3))
    transform = np.diag(1/np.r_[scale, 1])
    covariance = transform @ np.linalg.inv(a.T @ a) @ transform * max(1, reduced_chi2)
    coefficients = coefficients / np.r_[scale, 1]
    return {"status": "fit", "origin_xy": centre.tolist(), "coefficients": coefficients.tolist(),
            "coefficient_sigma": np.sqrt(np.diag(covariance)).tolist(), "covariance": covariance.tolist(),
            "inliers": best.tolist(), "residuals_um": residuals.tolist(),
            "rms_um": float(np.sqrt(np.mean(residuals[best]**2))),
            "all_points_rms_um": float(np.sqrt(np.mean(residuals**2))),
            "max_abs_residual_um": float(np.max(abs(residuals))), "reduced_chi2": reduced_chi2,
            "equation": "z_um=a*(x-x0)+b*(y-y0)+c"}


def centering_move(pixel_offset, matrix):
    matrix = np.asarray(matrix, float)
    if matrix.shape != (2, 2) or not np.isfinite(matrix).all() or np.linalg.cond(matrix) > 100:
        raise ValueError("A measured pixel_to_stage_um matrix is required for centering")
    return matrix @ np.asarray(pixel_offset, float)
