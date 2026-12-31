"""Offline checks for continuous profile selection, without camera or motion."""
import hashlib
from types import SimpleNamespace

import numpy as np

from flakefinder.calibration.objective_review import profile
from flakefinder.hardware.camera import Frame
from flakefinder.imaging.frame_display import FrameDisplay, viewer_display
from flakefinder.imaging.images import read_image, write_json
from flakefinder.ui.live_view import save_snapshot


def setup_profile(root, objective=20, gain=1.5):
    info = bytearray(132)
    info[99] = 80
    for offset, code in zip((124, 130, 126), (246, 100, 195)):
        info[offset:offset+2] = code.to_bytes(2, 'little')
    metadata = dict(exposure_us=12000, gain=200, mode=1, color=1, width=48, height=48,
                    roi_left=1, roi_top=1, exposure_mode=2, trigger_mode=0, sdk_image_info_hex=info.hex())
    optics = dict(aperture_mm=2.4, observation_mode=1, cassette_position=1)
    directory = root / f"{objective}x"
    directory.mkdir()
    dest = directory / "gain.npy"
    np.save(dest, np.full((48,48), gain, np.float32))
    camera = profile(dict(metadata=metadata, illumination="broadband"))
    write_json(directory/"profile.json", dict(
        objective=objective, frame_wh=[48,48], camera=camera, optics=optics, band="broadband",
        gain_file=dest.name, independent_validation="repeat scan", exposure_range_us=[8000,16000],
        sha256=hashlib.sha256(dest.read_bytes()).hexdigest()))
    return Frame(np.full((48,48,3), 80, np.uint8), metadata), optics


def test_new_frame_follows_exposure_and_objective_without_stale_gain(tmp_path, monkeypatch):
    monkeypatch.setenv("FLAKEFINDER_FLATFIELDS", str(tmp_path))
    monkeypatch.setenv("FLAKEFINDER_VIEW_BAND", "broadband")
    frame, optics = setup_profile(tmp_path)
    setup_profile(tmp_path, 50, 1.25)
    readback = dict(objective_magnification=20, optics=optics, age_s=.1)
    stage = SimpleNamespace(snapshot=lambda: readback)
    resolver = FrameDisplay()

    def view():
        return viewer_display(frame, stage, resolver, SimpleNamespace())

    first = view()
    assert first.status == "applied" and np.all(first.pixels == 120)
    frame.metadata["exposure_us"] = 17000
    assert view().pixels is frame.pixels
    frame.metadata["exposure_us"] = 8000
    readback["objective_magnification"] = 50
    assert np.all(view().pixels == 100) and first.digest != view().digest
    readback["optics"] = dict(optics, aperture_mm=8.5)
    assert view().pixels is frame.pixels
    readback["optics"] = optics
    readback["age_s"] = 5
    assert view().status == "no_fresh_optics"
    readback["age_s"] = .2
    monkeypatch.delenv("FLAKEFINDER_VIEW_BAND")
    assert view().status == "unconfirmed_band"
    assert np.all(frame.pixels == 80)
    saved = save_snapshot(tmp_path/'example.png', frame, {}, display=first)
    assert np.all(read_image(saved["path"]) == 80)
    assert np.all(read_image(saved["display_path"]) == 120)
    assert saved["metadata"]["viewer_snapshot"]["preview_calibration"]["gain_sha256"] == first.digest


def test_calibration_corruption_and_missing_context(tmp_path, monkeypatch):
    monkeypatch.setenv("FLAKEFINDER_FLATFIELDS", str(tmp_path))
    frame, optics = setup_profile(tmp_path)
    (tmp_path/"20x"/"gain.npy").write_bytes(b"damaged")
    resolver = FrameDisplay()
    assert resolver.render(frame, {}).pixels is frame.pixels
    assert resolver.render(frame, dict(objective=20, optics=optics, band="broadband")).status == "invalid_profile"
    assert not list(tmp_path.rglob("*.png"))


def test_preview_preserves_sensor_scaling_and_channel_ratios():
    from flakefinder.imaging.flatfield import FlatField, MeasurementCalibration

    gain = np.ones((24, 32, 3), np.float32)
    gain[:, :, 0] = 2
    field = MeasurementCalibration(FlatField(gain, "synthetic"), "applied")
    resolver = FrameDisplay(SimpleNamespace(records=[1], measurement=lambda *_: field))
    image = np.full((24,32,3), [170, 100, 40], np.uint8)
    view = resolver.render(Frame(image, {}), {})
    assert np.all(view.pixels == [255, 75, 30])
    source16 = image.astype(np.uint16)*257
    np.testing.assert_array_equal(resolver.render(Frame(source16, {}), {}).pixels, view.pixels)
    np.testing.assert_array_equal(source16, image.astype(np.uint16)*257)
    assert resolver.render(Frame(image[:8], {}), {}).digest is None


def test_empty_registry_returns_the_identical_sensor_buffer(tmp_path):
    from flakefinder.imaging.flatfield import FlatFields
    resolver = FrameDisplay(FlatFields(tmp_path))
    frame = Frame(np.ones((48,48,3), np.uint8), {})
    preview = viewer_display(frame, None, resolver, SimpleNamespace())
    assert preview.status == "no_profiles"
    assert preview.pixels is frame.pixels
