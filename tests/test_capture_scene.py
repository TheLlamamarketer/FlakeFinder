"""Exercise SDK scene selection with explicitly synthetic camera frames."""
from unittest.mock import Mock, call

import numpy as np
import pytest
import tifffile

from flakefinder import cli
from flakefinder.hardware import camera, probing


def synthetic_frame(scene, gain=200):
    info = probing.ImageInfo()
    info.camera_type, info.gain = 3, gain
    header = bytearray(bytes(info))
    header[99] = scene
    return camera.Frame(np.zeros((2, 2, 3), dtype=np.uint8),
                        dict(sdk_image_info_hex=header.hex(), exposure_mode=2, trigger_mode=0))


@pytest.mark.parametrize(("scenes", "count", "options", "saved", "requested", "error"), [
    ([80], 1, {}, 1, [], None),
    ([80], 1, {"archive_png": True}, 1, [], None),
    ([16, 80], 1, {}, 1, [80], None),
    ([16, 16], 1, {}, 0, [80], "Expected linear scene code 80, received 16"),
    ([80, 16], 2, {}, 1, [], "Expected linear scene code 80, received 16"),
    ([80, 16], 1, {"expect_scene": "wafer-ic"}, 1, [16], None),
    ([16], 1, {"expect_scene": "current"}, 1, [], None),
])
def test_capture_checks_delivered_scene_before_saving(
        tmp_path, monkeypatch, scenes, count, options, saved, requested, error):
    device = Mock()
    device.fresh_frame.side_effect = [synthetic_frame(scene) for scene in scenes]

    from contextlib import nullcontext
    monkeypatch.setattr(camera, "NikonCamera", lambda *args, **kwargs: nullcontext(device))
    if error:
        with pytest.raises(RuntimeError, match=error):
            cli.capture(tmp_path, count, 1, **options)
    else:
        cli.capture(tmp_path, count, 1, **options)
    assert device.set_scene.call_args_list == [call(code) for code in requested]
    suffix = "png" if not error and options.get("archive_png") else "tif"
    assert len(list(tmp_path.glob(f"*.{suffix}"))) == saved
    if suffix == "png":
        assert not list(tmp_path.glob("*.tif"))
    elif not options.get("archive_png"):
        assert not list(tmp_path.glob("*.png"))
        for path in tmp_path.glob("*.tif"):
            with tifffile.TiffFile(path) as tif:
                assert int(tif.pages[0].compression) == 50000
                assert int(tif.pages[0].predictor) == 2
    else:
        assert not (tmp_path/"PNG_CONVERSION/images.json").exists()
    assert len(list(tmp_path.glob("*.json"))) == saved


def test_scene_write_uses_public_feature_and_checks_profile(monkeypatch):
    camera_device = camera.NikonCamera()
    set_features = Mock()
    monkeypatch.setattr(camera_device, "_set_integer_features", set_features)
    camera_device.set_scene(80)
    set_features.assert_called_once_with([(26, 80)], "scene preset")

    device = Mock()
    device.fresh_frame.side_effect = [synthetic_frame(16, 200), synthetic_frame(80, 300)]
    with pytest.raises(RuntimeError, match="scene selection changed gain"):
        camera.first_scene_frame(device, 80)
    device.set_scene.assert_called_once_with(80)

@pytest.mark.parametrize(("requested", "actual", "sdk_code"), [
    (40_000, 40_000, -4), (40_000, 125_000, -4), (40_000, 40_000, -9),
    (40_000, 40_000, None), (30_000_000, 30_000_000, None), (30_000_000, 40_000, -4),
])
def test_requested_exposure_must_match_fresh_delivered_frame(requested, actual, sdk_code):
    device = Mock()
    first = synthetic_frame(80)
    first.metadata["exposure_us"] = 125000
    delivered = synthetic_frame(80)
    delivered.metadata["exposure_us"] = actual
    device.fresh_frame.return_value = delivered
    if sdk_code is not None:
        device.set_exposure.side_effect = probing.SDKError("set camera exposure", sdk_code)
    if sdk_code == -9:
        with pytest.raises(probing.SDKError):
            camera.verified_exposure(device, requested, initial=first)
        device.fresh_frame.assert_not_called()
    elif actual != requested:
        with pytest.raises(RuntimeError, match=f"Requested {requested} us, delivered {actual} us"):
            camera.verified_exposure(device, requested, initial=first)
    else:
        assert camera.verified_exposure(device, requested, initial=first) is delivered
    device.set_exposure.assert_called_once_with(requested)

def test_capture_preserves_tiff_if_background_verification_fails(tmp_path, monkeypatch, capsys):
    from contextlib import nullcontext

    from flakefinder.imaging.images import read_image
    from flakefinder.storage import capture_archive

    frame = synthetic_frame(80)
    device = Mock()
    device.fresh_frame.return_value = frame
    monkeypatch.setattr(camera, "NikonCamera", lambda *args, **kwargs: nullcontext(device))
    monkeypatch.setattr(capture_archive, "convert_frame", Mock(side_effect=OSError("cannot verify PNG")))
    cli.capture(tmp_path, 1, 1, archive_png=True)
    np.testing.assert_array_equal(read_image(tmp_path/"frame_0001.tif"), frame.pixels)
    assert not list(tmp_path.glob("*.png"))
    assert "cannot verify PNG" in capsys.readouterr().out

def test_capture_encodes_first_frame_while_next_frame_is_being_acquired(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from threading import Event

    from flakefinder.storage import capture_archive

    encoding = Event()
    next_capture = Event()
    original = capture_archive.convert_frame

    def convert(root, path, *args, **kwargs):
        if path.name == "frame_0001.tif":
            encoding.set()
            assert next_capture.wait(5)
        return original(root, path, *args, **kwargs)

    def second():
        assert encoding.wait(5)
        assert (tmp_path/"frame_0001.tif").is_file()
        next_capture.set()
        return synthetic_frame(80)

    device = Mock()
    frames = iter((lambda: synthetic_frame(80), second))
    device.fresh_frame.side_effect = lambda *args: next(frames)()
    monkeypatch.setattr(camera, "NikonCamera", lambda *args, **kwargs: nullcontext(device))
    monkeypatch.setattr(capture_archive, "convert_frame", convert)

    cli.capture(tmp_path, 2, 1, archive_png=True)
    assert len(list(tmp_path.glob("*.png"))) == 2
    assert not list(tmp_path.glob("*.tif"))
