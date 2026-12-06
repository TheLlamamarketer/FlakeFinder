"""Explicitly synthetic regressions for the Friday offline calculations."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from flakefinder.workflows import friday, sample_surface
from flakefinder.workflows import friday_route
from flakefinder.calibration import surface_models
from flakefinder.imaging.images import write_json
from flakefinder.calibration.objective_review import width_at_ratio


ROOT = Path(__file__).resolve().parents[2]


def synthetic_points():
    def measured(label, xy, t):
        x, y = xy
        return dict(id=label, xy_mm=xy, time_s=t, z_um=600+.1*x+.3*y+.02*t)

    grid = [(0, 0), (4, 0), (4, 4), (0, 4), (1, 2), (3, 2), (2, 1), (2, 3)]
    training = [measured(f"A{i}", xy, i+1) for i, xy in enumerate(grid)]
    refs = [measured(f"R{i}", (2, 2), t) for i, t in enumerate((0, 4.5, 9, 12, 16))]
    independent = [measured("H1", (1.5, 1.5), 10.5), measured("H2", (2.5, 2.5), 14.)]
    return training, independent, refs


def test_independent_drift_and_outside_interpolation():
    training, holdouts, refs = synthetic_points()
    result = surface_models.compare(training, holdouts, refs)
    for model in ("drift_plane", "piecewise_linear"):
        rows = [r for r in result["rows"] if r["model"] == model]
        assert [r["error_um"] for r in rows] == pytest.approx([0., 0.])
        assert [r["causal_error_um"] for r in rows] == pytest.approx([-.03, -.04])
    assert result["models"]["static_plane"]["max_abs_um"] > .1
    outside = dict(holdouts[0], id="H3", xy_mm=[7, 7])
    result = surface_models.compare(training, [*holdouts, outside], refs)
    assert result["models"]["piecewise_linear"]["covered"] == 2
    assert result["models"]["piecewise_linear"]["planned"] == 3
    with pytest.raises(ValueError, match="distinct"):
        surface_models.compare(training, holdouts + [dict(training[0], id="duplicate")], refs)
    with pytest.raises(ValueError, match="nine"):
        surface_models.compare(training, holdouts, refs, quadratic_reason="synthetic curvature")


def test_zoom_transfer_uses_measured_coordinate_basis(tmp_path):
    training, holdouts, refs = synthetic_points()
    comparison = surface_models.compare(training, holdouts, refs)
    comparison["models"]["drift_plane"]["ready"] = True
    comparison["source"] = str(tmp_path)
    write_json(tmp_path/"focus.json", comparison)
    write_json(tmp_path/"run.json", {"plan": {"mounting_id": "synthetic"}})
    template = ROOT/"flakefinder/calibration/assets/cross_50x_181117.png"
    lens = dict(ready=True, frame_wh=[2880, 2048], pixel_to_stage_um=[[.5, 0], [0, .5]],
                parcentric_vs_50_um=[10, -20], parfocal_vs_50_um=2, profile={})
    optics = dict(mounting_id="synthetic", stage_rotation_deg=190.5, stage_rotation_unit_code=2,
                  objectives={"20": lens})
    pose = {key: optics[key] for key in ("mounting_id", "stage_rotation_deg", "stage_rotation_unit_code")}
    pose.update(objective=20, slot=3, stage_mm=[1.51, 1.48], z_um=603.15, metadata={})
    write_json(tmp_path/"optics.json", optics)
    write_json(tmp_path/"observation.json", pose)
    args = SimpleNamespace(start=tmp_path, objectives=tmp_path/"optics.json", focus=tmp_path/"focus.json",
                           survey=None, model="drift_plane", local_validation=None, reference=None,
                           tile=[[1.51, 1.48], [2.51, 2.48]], template=template,
                           xy_bounds=[0, 4, 0, 4], z_bounds=[600, 610], pitch=.2, output=tmp_path/"route.json")
    with patch.object(friday_route, "verify_profile"):
        friday_route.build(args)
    plan = friday.read_recipe(args.output)
    assert plan["recipe"]["stage_rotation_unit_code"] == 2
    assert plan["sites"][0]["z_um"] == pytest.approx(602.9)
    assert plan["sites"][0]["xy_mm"] == [1.51, 1.48]
    hits = [{"stage_center_mm": [1.51, 1.48], "pixel": [1450, 900], "correlation": .9}]
    run = dict(plan=plan, candidates=[])
    site = dict(id="tile_01", pair=[{"image": "test.png"}])
    friday_route.survey_candidates(run, hits, site, .2)
    friday_route.survey_candidates(run, hits, site, .2)
    candidate, = run["candidates"]
    assert candidate["xy_at_50_mm"] == pytest.approx([1.5, 1.5])
    assert len(candidate["observations"]) == 2


def test_lvsetup_archive_reads_declared_encoding():
    from flakefinder.workspace import evidence
    source = evidence("hardware_reference/glovebox/ECON.xml")
    if not source.is_file():
        pytest.skip("External Nikon controller configuration unavailable")
    record = friday.read_lvsetup(source)
    assert record["NOSEPIECE/ITEM"][4]["CODE"] == "178"
    assert record["NOSEPIECE/SAFETY"] == [{"LOCK": "ON"}]


def test_reference_is_separate_from_holdouts_and_focus_width_is_bracketed():
    names = [site for site, _ in sample_surface.SPARSE_ROUTE]
    assert len(names) == len(set(names)) == 18
    assert all(label == "center" for site, label in sample_surface.SPARSE_ROUTE if "reference" in site)
    curve = dict(z_positions_um=[-2, -1, 0, 1, 2], scores=[.5, .8, 1, .8, .5])
    assert width_at_ratio(curve)["width_um"] == pytest.approx(1.)
    curve["scores"] = [.91, .96, 1, .8, .5]
    assert width_at_ratio(curve)["width_um"] is None
