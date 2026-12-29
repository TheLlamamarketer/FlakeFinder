"""Synthetic fixtures, independent of the measurement archive."""
import json

import numpy as np
import pytest
from PIL import Image

from flakefinder.analysis.stack_io import image_path
from flakefinder.analysis.stack_replay import replay_stack
from flakefinder.analysis.surface_replay import linear_plane, predict, replay_visits


def stack(tmp_path, levels):
    frames = []
    for i, level in enumerate(levels):
        image = np.full((32, 32), 20, np.uint8)
        image[:, 16:] += level
        Image.fromarray(image).save(tmp_path / f"{i}.png")
        frames.append(dict(path=f"{i}.tif", z_um=i + 0.02, target_um=i, direction="forward",
                           metadata={"exposure_us": 100}))
    path = tmp_path / "stack.json"
    path.write_text(json.dumps(dict(status="complete", readback_units="um", frames=frames)))
    return path


def test_replay_native_companions_and_measured_z(tmp_path):
    path = stack(tmp_path, [1, 2, 4, 8, 4, 2, 1])
    sweep = replay_stack(path)["sweeps"][0]
    assert sweep["usable"]
    assert sweep["fit"]["sampled_z_um"] == pytest.approx(3.02)
    assert sweep["frames"][0]["image"] == "0.png"
    assert image_path(tmp_path, r"C:/archive/0.tif") == tmp_path / "0.png"
    (tmp_path / "0.source.png").write_bytes((tmp_path / "0.png").read_bytes())
    assert image_path(tmp_path, "0.tif").name == "0.source.png"
    with pytest.raises(FileNotFoundError):
        image_path(tmp_path, "missing.tif")


def test_sparse_repeats_are_not_extra_heights(tmp_path):
    path = stack(tmp_path, [1, 2, 3, 5, 3, 2, 1])
    doc = json.loads(path.read_bytes())
    frames = doc["frames"]
    doc["frames"] = frames + [dict(f, direction="reverse") for f in reversed(frames)]
    doc["frames"].append(dict(frames[0], z_um=0.04))
    path.write_text(json.dumps(doc))
    sweeps = replay_stack(path, stride=2)["sweeps"]
    assert [len(s["frames"]) for s in sweeps] == [5, 3, 4, 3]
    assert all(not s["usable"] for s in sweeps)
    assert sweeps[0]["fit"]["repeats"][0] == 2


@pytest.mark.parametrize("levels,reason", [
    ([0]*7, "blank_stack"), ([1, 2, 3, 235, 3, 2, 1], "clipping_review"),
    (range(7), "peak_at_stack_boundary"), ([1, 9, 1, 2, 1, 9, 1], "multiple_focus_peaks"),
])
def test_review_reasons(tmp_path, levels, reason):
    sweep = replay_stack(stack(tmp_path, levels))["sweeps"][0]
    assert reason in sweep["reasons"]
    assert not sweep["usable"]


def test_incompatible_sweep(tmp_path):
    path = stack(tmp_path, range(6))
    doc = json.loads(path.read_bytes())
    doc["frames"][1]["metadata"]["exposure_us"] = 200
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="incompatible"):
        replay_stack(path)
    doc["readback_units"] = "ticks"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="units"):
        replay_stack(path)


def test_historical_plane_equivalence():
    xy = np.array([[10, 4], [11, 4], [11, 7], [10, 7]])
    z = np.array([3, 5, 9, 8])
    origin = xy.mean(0)
    design = np.column_stack([xy-origin, np.ones(len(xy))])
    coef = np.linalg.lstsq(design, z, rcond=None)[0]
    model = linear_plane(xy, z)
    np.testing.assert_allclose(predict(model, xy), design @ coef)
    assert model["rms_um"] == pytest.approx(np.sqrt(np.mean((z-design @ coef)**2)))
    assert predict(linear_plane(xy, z, origin=[10, 4], anchor=3), [10, 4]) == 3


def test_hidden_warp_and_rejection_never_leak():
    visits = [(0, 0, 1, True), (1, 0, 2, True), (0, 1, 4, True),
              (1, 1, 100, False), (2, 1, None, True), (2, 2, 9, False)]
    rows = replay_visits(visits)
    assert not rows[0]["predictions_um"]
    assert rows[2]["fallback"] == ["global", "local"]
    assert not rows[4]["added"] and not rows[4]["errors_um"]
    assert rows[-1]["predictions_um"]["global"] == pytest.approx(9)
    assert rows[-1]["predictions_um"]["last"] == 4
    assert rows[3]["errors_um"]["local"] == pytest.approx(-95)


def test_local_surface_and_rank_fallback():
    visits = [(x, y, 4, True) for x in range(3) for y in range(3)]
    result = replay_visits(visits + [(20, 20, 40, True), (1, 1, 4, False)])[-1]
    assert result["predictions_um"]["local"] == pytest.approx(4)
    assert result["predictions_um"]["global"] != pytest.approx(4)
    collinear = replay_visits([(x, 0, x, True) for x in (0, 1, 2, 0)])
    assert collinear[-1]["predictions_um"]["local"] == 0
    with pytest.raises(ValueError):
        replay_visits([(0, 0, float("nan"), True)])


def test_replay_rejects_mixed_sites_and_changes_in_crop_origin(tmp_path):
    path = stack(tmp_path, range(7))
    doc = json.loads(path.read_bytes())
    doc["frames"][0]["site"] = "elsewhere"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="one site"):
        replay_stack(path)
    doc["frames"][0].pop("site")
    doc["roi_xywh"] = [0, 0, 32, 32]
    doc["frames"][1].update(roi_x=1, roi_y=0, roi_w=32, roi_h=32)
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="incompatible"):
        replay_stack(path)


def test_partial_or_blank_observations_require_review(tmp_path):
    path = stack(tmp_path, [0, 2, 4, 8, 4, 2, 1])
    doc = json.loads(path.read_bytes())
    doc["status"] = "failed"
    path.write_text(json.dumps(doc))
    row = replay_stack(path)["sweeps"][0]
    assert set(row["reasons"]) >= {"blank_frame", "incomplete_stack"}
    assert not row["usable"]
    json.dumps(row, allow_nan=False)
