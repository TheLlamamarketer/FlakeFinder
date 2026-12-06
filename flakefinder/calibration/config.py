"""Explicit per-objective calibration and bounded acquisition settings."""

from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path

import numpy as np


NIKON_Z_UNITS_PER_UM = 20  # BOLOTIN18 MoveRelative units. Position already reads in µm.


def positive(value, name, allow_zero=False):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{name} must be {'nonnegative' if allow_zero else 'positive'}")


@dataclass
class Objective:
    magnification: int
    template: str | None = None
    cross_length_px: int | None = None
    arm_fraction: float = 0.22
    um_per_pixel: float | None = None
    # Stage displacement that brings a feature at pixel offset (dx,dy) to centre.
    # Measure using two independent stage moves; includes sign/rotation/reflection.
    pixel_to_stage_um: list | None = None
    match_threshold: float = 0.65
    rotation_range_deg: float = 15.0
    rotation_step_deg: float = 5.0
    scales: list = field(default_factory=lambda: [0.9, 1.0, 1.1])
    tracking_radius_px: int = 8
    tracking_threshold: float = 0.30
    max_crosses: int = 256
    metric: str = "tenengrad"
    coarse_half_range_um: float | None = None
    coarse_step_um: float | None = None
    fine_half_range_um: float | None = None
    fine_step_um: float | None = None

    def validate(self, acquisition=False):
        from flakefinder.imaging.focus import METRICS
        if self.metric not in METRICS:
            raise ValueError(f"Unknown focus metric: {self.metric}")
        if self.magnification not in (5, 10, 20, 50, 100):
            raise ValueError("Objective must be 5, 10, 20, 50 or 100")
        if self.cross_length_px is not None and (
            not isinstance(self.cross_length_px, int) or self.cross_length_px < 7
        ):
            raise ValueError("cross_length_px must be an integer >= 7")
        if not 0 < self.arm_fraction < 1:
            raise ValueError("arm_fraction must be between 0 and 1")
        for name in ("match_threshold", "tracking_threshold"):
            if not 0 < getattr(self, name) <= 1:
                raise ValueError(f"{name} must be in (0,1]")
        positive(self.rotation_step_deg, "rotation_step_deg")
        if not 0 <= self.rotation_range_deg <= 45:
            raise ValueError("rotation_range_deg must be in [0,45]")
        if self.rotation_range_deg / self.rotation_step_deg > 90:
            raise ValueError("Too many template rotations")
        if not self.scales or len(self.scales) > 10:
            raise ValueError("Use 1..10 template scales")
        for scale in self.scales:
            positive(scale, "template scale")
            if not 0.25 <= scale <= 4:
                raise ValueError("Template scales must be in [0.25,4]")
        if not isinstance(self.tracking_radius_px, int) or not 0 <= self.tracking_radius_px <= 100:
            raise ValueError("tracking_radius_px must be an integer in [0,100]")
        if not isinstance(self.max_crosses, int) or not 1 <= self.max_crosses <= 1024:
            raise ValueError("max_crosses must be an integer in [1,1024]")
        if self.um_per_pixel is not None:
            positive(self.um_per_pixel, "um_per_pixel")
        if self.pixel_to_stage_um is not None:
            matrix = np.asarray(self.pixel_to_stage_um, dtype=float)
            if matrix.shape != (2, 2) or not np.isfinite(matrix).all() or np.linalg.cond(matrix) > 100:
                raise ValueError("pixel_to_stage_um must be a finite, nonsingular 2x2 matrix")
        if acquisition:
            for name in ("coarse_half_range_um", "coarse_step_um", "fine_half_range_um", "fine_step_um"):
                positive(getattr(self, name), name)
            if self.fine_step_um >= self.coarse_step_um:
                raise ValueError("fine_step_um must be smaller than coarse_step_um")
            for prefix in ("coarse", "fine"):
                if getattr(self, prefix + "_half_range_um") < 2 * getattr(self, prefix + "_step_um"):
                    raise ValueError(f"{prefix} range needs at least five Z positions")
        return self


@dataclass
class MotionSettings:
    z_backend: str = "direct"
    z_units_per_um: float | None = None  # Legacy key: relative command counts per um only.
    z_min_um: float | None = None
    z_max_um: float | None = None
    z_tolerance_um: float = 0.05
    settle_s: float = 0.15
    timeout_s: float = 15.0
    backlash_um: float = 0.0
    xy_port: str = "COM7"
    xy_baud: int = 9600
    # Existing TangoStage.py uses mm. Confirm controller configuration first.
    xy_units_per_um: float | None = None
    xy_limits_um: list | None = None  # [[xmin,xmax],[ymin,ymax]]
    xy_tolerance_um: float = 1.0

    def validate(self, xy=False):
        if self.z_backend not in ("direct", "generated", "dispatch", "active"):
            raise ValueError("z_backend must be direct or active")
        for name in ("z_units_per_um", "z_tolerance_um", "timeout_s"):
            positive(getattr(self, name), name)
        for name in ("settle_s", "backlash_um"):
            positive(getattr(self, name), name, allow_zero=True)
        if self.settle_s >= self.timeout_s:
            raise ValueError("settle_s must be shorter than timeout_s")
        if self.z_min_um is None or self.z_max_um is None or not (
            math.isfinite(self.z_min_um) and math.isfinite(self.z_max_um)
            and self.z_min_um < self.z_max_um
        ):
            raise ValueError("Set verified z_min_um and z_max_um")
        if self.z_tolerance_um < 0.5 / self.z_units_per_um:
            raise ValueError("Z tolerance is below half a controller unit")
        if xy:
            positive(self.xy_units_per_um, "xy_units_per_um")
            positive(self.xy_tolerance_um, "xy_tolerance_um")
            limits = np.asarray(self.xy_limits_um, dtype=float)
            if limits.shape != (2, 2) or not np.isfinite(limits).all() or not (limits[:, 0] < limits[:, 1]).all():
                raise ValueError("Set verified xy_limits_um: [[xmin,xmax],[ymin,ymax]]")
        return self


def load_config(path, magnification):
    path = Path(path).resolve()
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    profile = dict(data["objectives"][str(magnification)])
    objective = Objective(magnification=int(magnification), **profile).validate()
    if objective.template:
        objective.template = str((path.parent / objective.template).resolve())
    motion = MotionSettings(**data.get("motion", {}))
    return objective, motion


def snapshot(objective, motion=None):
    return {"objective": asdict(objective), "motion": asdict(motion) if motion else None}


def z_positions(start, stop, step, max_frames=2001):
    positive(step, "Z step")
    if not math.isfinite(start) or not math.isfinite(stop) or stop <= start:
        raise ValueError("Z stop must be finite and greater than start")
    count = int(math.ceil((stop - start) / step)) + 1
    if count > max_frames:
        raise ValueError(f"Stack exceeds {max_frames} positions")
    # Includes both endpoints, with no accidentally smaller last interval.
    return np.linspace(start, stop, count).tolist()
