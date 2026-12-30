"""Artificial journal fixtures, independent of the microscope and local archive."""
import json

import numpy as np
import tifffile

from flakefinder.replay import Recording, main


def test_repeated_stack(tmp_path, capsys):
    rows = []
    for i, z in enumerate([4, 5, 4]):
        tifffile.imwrite(tmp_path / f"{i}.tif", np.full((8, 8, 3), [i, 123, 4095], dtype=np.uint16))
        rows.append(dict(path=f"{i}.tif", x_mm=1, y_mm=2, z_um=z, captured_s=i / 2,
                         target_um=z + 0.1, metadata={"exposure_us": 123 + i}))
    journal = tmp_path / "stack.json"
    journal.write_text(json.dumps(dict(objective=50, frames=rows, status="complete")))
    run = Recording(journal)
    assert run.capture(z_um=4).unavailable == "ambiguous"
    assert run.capture(z_um=4.1).unavailable == "unrecorded"
    assert run.capture(-1).unavailable == "unrecorded"
    assert run.capture(0, objective=20).unavailable == "pose_mismatch"
    assert run.capture(xy_mm=(2, 1)).unavailable == "unrecorded"
    for _ in range(2):
        assert [c.pixels[0, 0].tolist() for c in run.replay(z_um=4)] == [[0, 123, 4095], [2, 123, 4095]]
    assert run.frames[1].metadata["exposure_us"] == 124
    assert main([str(journal), "--frame", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["capture"]["timing"]["captured_s"] == 0.5


def test_partial_raster(tmp_path):
    tile = dict(id="A", xy_mm=[1, 2], z_um=3, actual=dict(stage_mm=[1.1, 2], z_um=3.1),
                images=["a.tif", "b.tif"], frames=[dict(frame_number=5), dict(frame_number=6)],
                timings_s=dict(xy=0.25))
    path = tmp_path / "run.json"
    path.write_text(json.dumps(dict(plan=dict(recipe=dict(objective=20), sites=[{}, {}, {}]),
                                    tiles=[tile, dict(id="B", xy_mm=[0, 0], z_um=0)], status="failed",
                                    error="interrupted")))
    (tmp_path / "events.jsonl").write_text('{"kind":"frame","elapsed_s":0.2}\n')
    tifffile.imwrite(tmp_path / "a.tif", np.zeros((8, 8), dtype=np.uint8))
    run = Recording(path)
    assert run.status == "failed" and run.error == "interrupted"
    assert run.events[0]["elapsed_s"] == 0.2
    assert not run.select(xy_mm=(1, 2)) and not run.select(z_um=0)
    assert [r.metadata["frame_number"] for r in run.select(tile="A", z_um=3.1, objective=20)] == [5, 6]
    assert [c.unavailable for c in run.replay()] == [None, "missing", "unsaved"]
    assert run.capture(tile="C").unavailable == "unrecorded"


def test_failed_before_capture_and_unreadable(tmp_path):
    path = tmp_path / "stack.json"
    path.write_text(json.dumps(dict(status="failed", frames=[], error="no stream")))
    assert Recording(path).capture(0).unavailable == "unrecorded"
    path.write_text(json.dumps(dict(frames=[{"path": "../bad.tif"}, {"path": "bad.tif"}, {}])))
    (tmp_path / "bad.tif").write_bytes(b"bad")
    run = Recording(path)
    assert run.capture(0).unavailable == "unresolved"
    assert run.capture(1).unavailable.startswith("unreadable")
    assert run.capture(2).unavailable == "unsaved"

