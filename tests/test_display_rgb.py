"""Synthetic export controls. No camera, optics or archive required."""
import cv2
import numpy as np
import pytest

from flakefinder.analysis.map_products import mosaic
from flakefinder.imaging.display_rgb import QUANTIZATION, quantize_rgb
from flakefinder.imaging.flatfield import apply_gain


def test_camera_space_rings_do_not_reappear_on_a_fractional_gain():
    y,x = np.mgrid[-128:128,-128:128]
    gain = (1 + .11*(x*x+y*y)/(128**2)).astype(np.float32)
    for dn in [14, 96, 182]:
        raw = np.full((256,256,3), dn, np.uint8)
        corrected = apply_gain(raw,gain)
        display = quantize_rgb(corrected)
        assert np.all(raw==dn)
        assert np.all(display==display[...,0,None])
        assert np.max(abs(display-corrected)) < 1
        assert abs(display.mean()-corrected.mean()) < .01
        # The spatially coherent error of ordinary rounding is close to 1.
        old = np.rint(corrected)-corrected
        assert abs(np.corrcoef(old.ravel(),(display-corrected).ravel())[0,1]) < .03


def test_rgb_thresholds_are_anchored_and_lossless_at_integer_codes():
    data = np.full((301,240,3), [0,42.375,300], np.float32)
    full = quantize_rgb(data)
    np.testing.assert_array_equal(full[95:211,71:159],
                                  quantize_rgb(data[95:211,71:159],origin=(71,95)))
    assert not full[...,0].any() and full[...,2].min()==255
    assert abs(full[...,1].mean()-42.375)<.01
    native = np.arange(256,dtype=np.uint8).reshape(16,16,1).repeat(3,axis=2)
    np.testing.assert_array_equal(quantize_rgb(native.astype(np.float32)),native)
    with pytest.raises(ValueError):
        quantize_rgb(native)


@pytest.mark.parametrize("feather",[False,True])
def test_mosaic_rounds_after_warp_and_blend(tmp_path,feather):
    size=64
    recipe=dict(pixel_to_stage_um=[[1,0],[0,-1]],frame_wh=[size,size])
    sites=[dict(stage_xy_um=[0,0],cross_xy_um=[0,0],image=i) for i in range(2)]
    def load(i):
        level = [60.125,60.625][i] if feather else 60.375
        return np.full((size,size,3),level,np.float32)
    layout=mosaic(tmp_path,tmp_path,sites,recipe,load_image=load,feather=feather)
    assert layout['display_quantization']==QUANTIZATION
    png=cv2.imread(str(tmp_path/'mosaic.png'),cv2.IMREAD_UNCHANGED)
    np.testing.assert_array_equal(png[...,:3],quantize_rgb(np.full((size,size,3),60.375,np.float32)))
    assert (png[...,3]==255).all()


def test_archive_writes_only_a_corrected_derivative(tmp_path):
    from flakefinder.imaging.flatfield import FlatField, MeasurementCalibration
    from flakefinder.imaging.images import read_image, write_tiff
    from flakefinder.storage.capture_archive import CaptureArchive

    raw = np.full((32, 60, 3), 101, dtype=np.uint8)
    path = tmp_path / "input.tif"
    write_tiff(path, raw)
    original = path.read_bytes()
    roi = [4, 17, 60, 32]
    gain = np.full((80, 90), 1.005, np.float32)
    profile = MeasurementCalibration(FlatField(gain, "synthetic"), "applied")
    writer = CaptureArchive(tmp_path)
    writer.calibration = profile
    writer.measurement_context = {}
    writer.fields.measurement = lambda *_: profile
    writer.submit(path, roi=roi, metadata={"exposure_us": 12000})
    status = writer.finish(complete=True)
    assert status["status"] == "complete", status
    assert path.read_bytes() == original
    png = read_image(tmp_path/"flatfield-display"/"input.png")
    np.testing.assert_array_equal(png, quantize_rgb(profile.saved_pixels(raw, roi), origin=(4, 17)))
