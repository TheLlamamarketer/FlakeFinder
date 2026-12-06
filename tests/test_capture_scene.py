"""Exercise SDK scene selection with explicitly synthetic camera frames."""
from unittest.mock import Mock, call

import numpy as np
import pytest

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
    assert len(list(tmp_path.glob("*.tif"))) == saved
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
