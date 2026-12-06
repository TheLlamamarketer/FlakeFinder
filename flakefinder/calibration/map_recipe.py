"""Measured geometry and objective-specific search intervals for cross mapping."""
import json
import math
from pathlib import Path

import numpy as np

from flakefinder.calibration.config import NIKON_Z_UNITS_PER_UM, Objective
from flakefinder.calibration.crosses import load_template
from flakefinder.calibration.geometry import centering_move
from flakefinder.hardware.motion import make_plan


# Candidate spacings in um. The 50x coarse and fine spacings have cross-stack replay evidence.
# coarse half-width, coarse step, fine half-width, fine step
PROFILES = {5: (12, 3, 4, 1), 10: (8, 2, 3, .5), 20: (4, 1, 1.5, .25),
            50: (1.5, .3, .8, .2), 100: (1, .2, .5, .05)}
Z_SCALE = NIKON_Z_UNITS_PER_UM
Z_TOL = .02
XY_TOL_MM = .0005
FRIDAY_LOG_SIGMA_PX = 2.


def example(mag):
    coarse, cs, fine, fs = PROFILES[mag]
    return dict(host="BOLOTIN18", objective=mag, template=None, frame_wh=[2880, 2048],
                pixel_to_stage_um=None, xy_port="COM7", xy_baud=9600, stage_rotation_deg=None,
                origin_mm=None, column_neighbor_mm=None, row_neighbor_mm=None,
                rows=2, columns=2, stride=1, sigma_px=1., xy_bounds_mm=None, z_bounds_um=None,
                seed_z_um=None, coarse_half_um=coarse, coarse_step_um=cs,
                fine_half_um=fine, fine_step_um=fs, settle_s=.1 if mag == 50 else .4, xy_settle_s=.2,
                repeats=2, rough_single_frame=False,
                match_threshold=.65, rotation_range_deg=0, rotation_step_deg=5)


def objective_for(cfg, base):
    path = cfg["template"]
    if path:
        path = Path(base) / path
    elif cfg["objective"] == 50:
        path = Path(__file__).with_name("assets") / "cross_50x_181117.png"
    else:
        raise ValueError("Set template to a centered cross crop from this objective and camera mode")
    return Objective(cfg["objective"], template=str(path), scales=[1.0],
                     rotation_range_deg=cfg["rotation_range_deg"], rotation_step_deg=cfg["rotation_step_deg"],
                     match_threshold=cfg["match_threshold"], pixel_to_stage_um=cfg["pixel_to_stage_um"]).validate()


def read_recipe(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def finite_array(value, shape, name):
    arr = np.asarray(value, float)
    if arr.shape != shape or not np.isfinite(arr).all():
        raise ValueError(f"Supply {name} with shape {shape}")
    return arr


def measured_matrix(stage_mm, pixels):
    stage = finite_array(stage_mm, (3, 2), "three XY positions in mm")
    pix = finite_array(pixels, (3, 2), "three positions of the same cross in pixels")
    shifts = pix[1:] - pix[0]
    if np.linalg.cond(shifts) > 100:
        raise ValueError("Teach two independent image displacements")
    # Fixed feature: stage_position + M @ pixel_offset is constant.
    matrix = np.linalg.solve(shifts, -1000 * (stage[1:] - stage[0])).T
    centering_move([0, 0], matrix)
    return matrix.tolist()


def check_xy(point_mm, cfg):
    xy = finite_array(point_mm, (2,), "Tango XY")
    bounds = finite_array(cfg["xy_bounds_mm"], (2, 2), "xy_bounds_mm [[xmin,xmax],[ymin,ymax]]")
    if (bounds[:, 0] >= bounds[:, 1]).any() or (xy < bounds[:, 0]).any() or (xy > bounds[:, 1]).any():
        raise ValueError(f"XY {xy.tolist()} outside approved bounds {bounds.tolist()} mm")


def snapped_z(value, bounds):
    low, high = bounds
    first, last = int(np.ceil(low*Z_SCALE)), int(np.floor(high*Z_SCALE))
    if first > last or not low <= value <= high:
        raise ValueError(f"No approved Z target for {value} um in {bounds}")
    return min(max(round(value*Z_SCALE), first), last)/Z_SCALE


def window(seed, half, step, bounds):
    # Work in controller ticks to avoid fractional uncommandable targets.
    tick = round(snapped_z(seed,bounds) * Z_SCALE)
    low, high = bounds
    radius, stride = round(half * Z_SCALE), round(step * Z_SCALE)
    if stride <= 0 or radius < 2*stride or radius % stride or not np.allclose(
            [radius, stride], np.array([half, step])*Z_SCALE, atol=1e-8, rtol=0):
        raise ValueError("Half-width must be a multiple of its step (>=2 steps), both in 0.05 um ticks")
    if radius // stride > 40:
        raise ValueError("Search window exceeds 81 sampled heights")
    positions = [n / Z_SCALE for n in range(tick-radius, tick+radius+1, stride)
                 if low <= n / Z_SCALE <= high]
    if len(positions) < 5:
        raise ValueError(f"Only {len(positions)} legal heights around {seed:g} um; need five")
    return positions


def prepare(cfg, base, pilot=False):
    obj = objective_for(cfg, base)
    template = load_template(obj)
    wh = finite_array(cfg["frame_wh"], (2,), "frame_wh")
    sigma = float(finite_array(cfg.get("sigma_px", 1.), (), "numeric LoG sigma in pixels"))
    if not 0 < sigma <= 10:
        raise ValueError("LoG sigma must be greater than zero and at most 10 pixels")
    min_size = 2*math.ceil(4*sigma) + 1
    if min(template.shape) < min_size:
        raise ValueError(f"LoG sigma {sigma:g} needs a template at least {min_size} pixels wide and tall")
    if (wh < template.shape[::-1]).any() or (wh != np.round(wh)).any():
        raise ValueError("Template must fit the configured full-resolution image")
    centering_move([0, 0], obj.pixel_to_stage_um)
    origin, col, row = [1000*finite_array(cfg[k], (2,), k)
                        for k in ("origin_mm", "column_neighbor_mm", "row_neighbor_mm")]
    basis = np.column_stack((col-origin, row-origin))
    if np.linalg.cond(basis) > 10:
        raise ValueError("Teach separate, roughly perpendicular column and row neighbors")
    for key in ("rows", "columns", "repeats"):
        if type(cfg[key]) is not int:
            raise ValueError(f"{key} must be an integer")
    if type(cfg.get("rough_single_frame", False)) is not bool:
        raise ValueError("rough_single_frame must be a boolean")
    if not .02 <= cfg.get("xy_settle_s", .2) < 4:
        raise ValueError("XY settle must be at least 0.02 s and below its 4 s timeout")
    if not 1 <= cfg["repeats"] <= 5 or not .02 <= cfg["settle_s"] < 10:
        raise ValueError("Use 1..5 repeats and a finite settle time in [0.02,10) seconds")
    lo, hi = finite_array(cfg["z_bounds_um"], (2,), "z_bounds_um")
    seed = float(finite_array(cfg["seed_z_um"], (), "numeric seed_z_um"))
    if not lo <= seed <= hi or cfg["fine_step_um"] >= cfg["coarse_step_um"]:
        raise ValueError("Check the starting Z, approved Z limits and coarse/fine spacing")
    for phase in ("coarse", "fine"):
        window(seed, cfg[phase+"_half_um"], cfg[phase+"_step_um"], (lo, hi))
    sites = make_plan(origin, basis[:, 0], basis[:, 1], cfg["rows"], cfg["columns"], seed,
                      stride=cfg.get("stride", 1))["sites"]
    if pilot:
        if len(sites) < 2:
            raise ValueError("Pilot needs at least two selected cells")
        sites = [sites[0], sites[1], dict(sites[0], id=sites[0]["id"]+"_return")]
    for site in sites:
        check_xy(np.array([site["x_um"], site["y_um"]])/1000, cfg)
    # Smaller than half the distance to any neighboring cell, including a skewed grid.
    capture_radius_um = .4 * np.linalg.svd(basis, compute_uv=False).min()
    return obj, sites, float(capture_radius_um)
