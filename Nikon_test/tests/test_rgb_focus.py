"""Regression checks for the experimental scores and offline focus comparisons."""

from pathlib import Path

import numpy as np
import pytest

from Nikon_test.calibration.focus_experiment import save_png
from Nikon_test.calibration.images import read_image, write_json
from Nikon_test.calibration.log_backends import score
from Nikon_test.reports.rgb_focus import channels, edge_energy, fit_curve, read_stack, replay


def test_log_backends_agree_on_microscope_rgb():
    numba = pytest.importorskip("numba")
    source = Path(__file__).resolve().parents[2]/"cross_50x02.png"
    pixels = read_image(source)[100:172, 100:200]
    old = numba.get_num_threads()
    try:
        numba.set_num_threads(min(old, 2))
        for values in channels(pixels).values():
            for sigma in (1., 1.35, 2.):
                reference = score(values, sigma, "opencv")
                assert score(values, sigma, "opencv_cached") == reference
                assert score(values, sigma, "numba") == pytest.approx(reference, rel=1e-4, abs=1e-6)
    finally:
        numba.set_num_threads(old)


@pytest.mark.parametrize("sigma", [0, -2, float("inf"), float("nan"), 1e-300, 15])
def test_experimental_log_rejects_invalid_sigma_or_empty_interior(sigma):
    with pytest.raises(ValueError):
        score(np.zeros((64, 64), np.float32), sigma)


def test_edge_model_and_replay_hold_out_identical_heights():
    z = np.linspace(-2, 2, 33)
    y = edge_energy(z, .05, 1.4, .035, .65)
    baseline = fit_curve(z, y)
    edge = baseline["fits"]["edge_energy"]
    assert edge["peak_um"] == pytest.approx(.035, abs=.002)
    assert edge["half_height_width_um"] == pytest.approx(2*.65*np.sqrt(2**(2/3)-1), rel=.01)
    assert baseline["fits"]["parabola3"]["fit_se_um"] is None
    cv, sampling = replay(z, y, baseline)
    assert sampling and cv
    keys = {(line["phase"], line["z_um"]) for line in cv}
    assert all(sum((line["phase"], line["z_um"]) == key for line in cv) == 4 for key in keys)
    boundary = fit_curve(z[:10], y[:10])
    assert not boundary["bracketed"]
    assert all(item["status"] == "boundary_peak" for item in boundary["fits"].values())


def test_rgb_stack_reads_both_original_repeats(tmp_path):
    crop = np.full((32, 32, 3), 40, np.uint8)
    crop[4:28, 12:20] = [255, 70, 110]
    manifest = tmp_path/"stack.json"
    rows = []
    for repeat in (0, 1):
        name = f"roi_{repeat}.png"
        save_png(tmp_path/name, crop+0)
        rows.append(dict(direction="forward", repeat=repeat, z_um=12., target_um=12.,
                         path=name, frame_number=5+repeat, metadata={"gain": 100}))
    write_json(manifest, dict(objective=50, frames=rows, roi_xywh=[10, 20, 32, 32]))
    output = list(read_stack(manifest, "opencv_cached"))
    assert len(output) == 16
    assert {r["repeat"] for r in output} == {0, 1}
    assert [r["clip_fraction"] for r in output if r["band"] == "R"] == [192/1024]*4
    rows[1]["metadata"]["gain"] = 101
    write_json(manifest, dict(objective=50, frames=rows, roi_xywh=[10, 20, 32, 32]))
    with pytest.raises(ValueError, match="changed"):
        list(read_stack(manifest, "opencv_cached"))
