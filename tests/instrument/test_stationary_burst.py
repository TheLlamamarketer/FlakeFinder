"""Offline checks for the campaign's bounded burst and exposure controller."""
import json
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest

from flakefinder.hardware.camera import ConstantSettings, Frame
from flakefinder.imaging.images import read_image
from flakefinder.workflows import color_test, optical_research, stationary_burst


def frame(number, dn=40, exposure=10000):
    return Frame(np.full((20, 20, 3), dn, np.uint8),
                 dict(frame_number=number, received_monotonic_s=float(number), exposure_us=exposure,
                      exposure_mode=2, trigger_mode=0, sdk_image_info_hex="00"*256))


def test_bounded_burst_retention_and_masked_moments(tmp_path):
    first, two, last = frame(65535), frame(0, 60), frame(2, 255)
    for i, sample in enumerate((first,two,last)):
        sample.metadata["received_monotonic_s"] = float(i)
    frames = iter([two, last])
    result = stationary_burst.acquire_burst(SimpleNamespace(next_frame=lambda:next(frames)), tmp_path,
              first, ConstantSettings(), duration=None, limit=3, fps=0, retain=2, depth=1)
    assert (result["received"], result["saved"], result["intentionally_not_saved"],
            result["missing_camera_ids"], result["maximum_pending"]) == (3, 2, 1, 1, 1)
    with np.load(tmp_path/"temporal-moments.npz") as m:
        np.testing.assert_array_equal(m["sample_count"], np.full(first.pixels.shape, 2))
        np.testing.assert_allclose(m["mean_dn"], (first.pixels.astype(float)+two.pixels)/2)
        np.testing.assert_allclose(m["sample_variance_dn2"], 200)
        np.testing.assert_allclose(m["unconditional_mean_dn"], (40+60+255)/3, rtol=1e-6)
        np.testing.assert_allclose(m["unconditional_sample_variance_dn2"], np.var([40,60,255],ddof=1),rtol=1e-6)
        assert np.unpackbits(m["ceiling_mask_packed"],count=last.pixels.size).all()
    np.testing.assert_array_equal(read_image(tmp_path/"frame-000001.tif"), first.pixels)
    color_test.review_burst(tmp_path,tmp_path/"offline",(0,0,20,20))
    assert (tmp_path/"offline/burst-review.json").is_file()


def test_burst_preserves_completed_frames_after_writer_failure(tmp_path, monkeypatch):
    original = stationary_burst.write_tiff
    def write(path, *args, **kwargs):
        if path.name == "frame-000002.tif":
            raise OSError("fixture writer failed")
        return original(path,*args,**kwargs)
    monkeypatch.setattr(stationary_burst,"write_tiff",write)
    frames = iter([frame(2),frame(3)])
    with pytest.raises(OSError,match="fixture writer"):
        stationary_burst.acquire_burst(SimpleNamespace(next_frame=lambda:next(frames)), tmp_path,
                    frame(1), ConstantSettings(),duration=None,limit=3,fps=0,depth=1)
    result=json.loads((tmp_path/"burst.json").read_bytes())
    assert result["status"]=="partial" and result["received"]==2 and result["saved"]==1 and result["failed"]==1
    assert (tmp_path/"frame-000001.tif").is_file()


def test_ordinary_illuminated_moments_preserve_zero_in_unconditional_statistics(tmp_path):
    moments = stationary_burst.PixelMoments((1,1,3))
    for level in (0,10,20,255):
        moments.add(np.full((1,1,3),level,np.uint8))
    path = tmp_path/"moments.npz"
    moments.write(path,np.full((1,1),2.,np.float32))
    with np.load(path) as stats:
        assert stats["unconditional_samples"] == 4
        np.testing.assert_array_equal(stats["sample_count"],2)
        np.testing.assert_allclose(stats["mean_dn"],15)
        np.testing.assert_allclose(stats["unconditional_mean_dn"],np.mean([0,10,20,255]))
        np.testing.assert_allclose(stats["unconditional_sample_variance_dn2"],np.var([0,10,20,255],ddof=1))
        np.testing.assert_allclose(stats["measurement_mean_dn"],30)
        np.testing.assert_allclose(stats["measurement_variance_dn2"],200)
        np.testing.assert_allclose(stats["measurement_unconditional_mean_dn"],
                                   2*stats["unconditional_mean_dn"])
        np.testing.assert_array_equal(np.unpackbits(stats["ceiling_mask_packed"],count=3),1)


def test_duration_stops_before_requesting_another_frame(tmp_path, monkeypatch):
    clock = SimpleNamespace(now=0., frames=1)
    def wait(seconds):
        clock.now += seconds
    def deliver():
        clock.frames += 1
        return frame(clock.frames)
    monkeypatch.setattr(stationary_burst,"perf_counter",lambda:clock.now)
    monkeypatch.setattr(stationary_burst,"sleep",wait)
    result = stationary_burst.acquire_burst(SimpleNamespace(next_frame=deliver), tmp_path,
              frame(1), ConstantSettings(),duration=1.,fps=2,depth=1)
    assert result["capture_s"] == 1. and clock.frames == result["saved"] == 2


def test_exposure_checks_small_protected_region(tmp_path, monkeypatch):
    initial = frame(1,80)
    initial.pixels[4:8,4:8] = 255
    targets=[]
    def delivered(_camera, exposure, *, initial):
        targets.append(exposure)
        return frame(2,130,exposure)
    monkeypatch.setattr(optical_research,"verified_exposure",delivered)
    roi=(0,0,20,20)
    accepted=optical_research.filtered_exposure(None,initial,roi,regions=[(4,4,4,4)],evidence=tmp_path/"probes")
    assert targets == [4000] and accepted.metadata["exposure_us"]==4000
    assert len(json.loads((tmp_path/"probes/exposure.json").read_bytes())["probes"])==2
    with pytest.raises(RuntimeError,match="unclipped"):
        optical_research.filtered_exposure(None,initial,roi,regions=[(4,4,4,4)],fixed=True)


def test_matched_dark_rejects_wrong_iris_before_frame_read(tmp_path, monkeypatch):
    @contextmanager
    def instruments(mag, *, with_camera=False):
        assert mag==20 and with_camera
        yield None,SimpleNamespace(owner=None),lambda:{"stage_mm":[1,2]},None

    monkeypatch.setattr(color_test.socket,"gethostname",lambda:"BOLOTIN18")
    monkeypatch.setattr(optical_research,"instruments",instruments)
    monkeypatch.setattr("flakefinder.hardware.optics.imaging_optics",lambda _:{"aperture_mm":8.5})
    args = ["high-snr","--objective","20","--specimen","annotated-wse2","--duration","30",
            "--dark-reference","--expect-ms","16.25","--expect-aperture-mm","1.2","--output-root",str(tmp_path)]
    with pytest.raises(RuntimeError,match="Expected iris 1.2 mm, read 8.5 mm"):
        color_test.main(args)
    assert not list(tmp_path.rglob("frames.jsonl"))
