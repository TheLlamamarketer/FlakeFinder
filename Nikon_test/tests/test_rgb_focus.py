"""Regression checks for the experimental scores and offline focus comparisons."""

from pathlib import Path

import numpy as np
import pytest

from Nikon_test.calibration.focus_experiment import save_png
from Nikon_test.calibration.focus import estimate_focus
from Nikon_test.calibration.images import frame_pair, read_image, write_json
from Nikon_test.calibration.log_backends import score
from Nikon_test.reports.rgb_focus import channels, edge_energy, fit_curve, paired_uncertainty, read_stack, replay


def test_log_backends_agree_on_microscope_rgb():
    numba = pytest.importorskip("numba")
    from flakefinder.workspace import evidence
    source = evidence("cross_50x02.png")
    if not source.is_file():
        pytest.skip("External 50x cross regression image unavailable")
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


def test_frame_pair_is_signed_and_keeps_half_counts():
    mean,delta = frame_pair(np.array([0,255],np.uint8),np.array([255,0],np.uint8))
    np.testing.assert_array_equal(mean,[127.5,127.5])
    np.testing.assert_array_equal(delta,[-255.,255.])


def test_paired_score_variance_and_conditional_peak_uncertainty():
    z = np.linspace(-2,2,33)
    scores = edge_energy(z,.05,1.4,.035,.65)
    label = dict(run="synthetic",site="cross",objective=50,direction="forward",sigma_px=1.,band="gray")
    delta = .02*np.sin(z)+.005
    rows = [dict(label,z_um=zz,target_um=zz,repeat=repeat,score=y+(1-2*repeat)*d/2)
            for zz,y,d in zip(z,scores,delta) for repeat in (0,1)]
    summary,paired = paired_uncertainty(rows,[dict(label,**fit_curve(z,scores))])
    np.testing.assert_allclose([r["variance_of_mean_score_dn4"] for r in paired],delta**2/4)
    assert summary[0]["conditional_fixed_width_se_um"]>0
    assert summary[0]["first_minus_second_peak_um"] != 0


def test_auto_broad_roi_without_numba_uses_cached_opencv(monkeypatch):
    from Nikon_test.calibration import log_backends

    monkeypatch.setattr(log_backends,"numba_kernel",lambda:None)
    roi = np.random.default_rng(2).integers(0,256,(256,256),dtype=np.uint8)
    assert score(roi,1.35,"auto") == score(roi,1.35,"opencv_cached")


def test_five_point_fit_uses_irregular_measured_z_and_logs_residuals():
    measured = np.array([626.,626.12,626.38,626.59,626.84])
    commanded = np.linspace(626.,626.8,5)
    scores = 10.-20*(measured-626.43)**2
    fitted = estimate_focus(measured,scores,sample_groups=commanded,require_five=True)
    assert fitted["accepted"] and fitted["z_um"]==pytest.approx(626.43)
    assert fitted["fit"]["z_um"]==measured.tolist()
    assert fitted["fit"]["coefficients"][0]==pytest.approx(-20.)
    assert fitted["fit"]["rmse"]<1e-12
    assert "peak_at_stack_boundary" in estimate_focus(measured,np.arange(5.),require_five=True)["flags"]
    nearby = estimate_focus(measured,20-20*(measured-626.12)**2,require_five=True)
    assert not nearby["accepted"] and "insufficient_five_point_support" in nearby["flags"]
    assert "nonconcave_peak" in estimate_focus(np.arange(5),[9.5,1.,10.,1.,9.5],require_five=True)["flags"]
