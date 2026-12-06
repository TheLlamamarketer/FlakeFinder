"""Exercise the capture scene invariant using explicitly synthetic camera frames."""
from types import SimpleNamespace

import numpy as np
import pytest

from flakefinder import cli
from flakefinder.hardware import camera


@pytest.mark.parametrize(("scenes", "options", "saved"), [
    ([80], {}, 1),
    ([16], {}, 0),
    ([80, 16], {}, 1),
    ([16], {"expect_scene": "wafer-ic"}, 1),
    ([16], {"expect_scene": "current"}, 1),
])
def test_capture_checks_delivered_scene_before_saving(tmp_path, monkeypatch, scenes, options, saved):
    frames = []
    for scene in scenes:
        header = bytearray(256)
        header[64] = 3
        header[99] = scene
        frames.append(camera.Frame(np.zeros((2, 2, 3), dtype=np.uint8),
                                  dict(sdk_image_info_hex=header.hex(), exposure_mode=2, trigger_mode=0)))

    class SyntheticCamera:
        def __enter__(self):
            return SimpleNamespace(fresh_frame=lambda timeout: next(captured))

        def __exit__(self, *exc):
            pass

    captured = iter(frames)
    monkeypatch.setattr(camera, "NikonCamera", lambda *args, **kwargs: SyntheticCamera())
    if saved < len(scenes):
        with pytest.raises(RuntimeError, match="Expected linear scene code 80, received 16"):
            cli.capture(tmp_path, len(scenes), 1, **options)
    else:
        cli.capture(tmp_path, len(scenes), 1, **options)
    assert len(list(tmp_path.glob("*.tif"))) == saved
    assert len(list(tmp_path.glob("*.json"))) == saved
