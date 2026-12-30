"""Synthetic fixtures for offline scoring, not microscope reference heights."""
import gzip
import json

import cv2
import numpy as np
import pytest

from flakefinder.imaging.focus_evaluation import measures, peaks
from flakefinder.analysis.focus_evaluation import evaluate, main


def test_repeated_readbacks_and_reverse():
    z = np.arange(7, dtype=float)
    y = 20 - (z - 3.2)**2
    for order in (slice(None), slice(None, None, -1)):
        rows = list(peaks(z[order], y[order]))
        assert rows[0]["z_um"] == 3
        assert rows[1]["z_um"] == pytest.approx(3.2)
        assert all(r["accepted"] and r["processing_s"] >= 0 for r in rows)
    repeated = list(peaks(np.r_[z, 3.01, 3.02], np.r_[y, 20, 200], targets=np.r_[z, 3, 3]))[0]
    assert repeated["positions"] == 7 and repeated["frames"] == 9
    assert repeated["z_um"] == 3.01


def test_reject_ambiguous_texture_and_sparse_support():
    assert "competing_peaks" in next(peaks(range(5), [1, 10, 2, 10, 1]))["reasons"]
    assert "boundary" in next(peaks(range(3), [1, 2, 3]))["reasons"]
    assert all(not r["accepted"] and r["z_um"] is None for r in peaks(range(5), [2]*5))
    for n in (1, 2):
        assert all(not row["accepted"] for row in peaks(range(n), range(n)))
    assert not list(peaks(range(3), [1, 3, 1]))[1]["accepted"]
    with pytest.raises(ValueError):
        list(peaks([1, 2], [1, np.nan]))


def test_localized_texture():
    rgb = np.zeros((96, 96, 3), np.uint8)
    rgb[8:24, 8:24, 0] = 200
    scores = dict(measures(rgb))
    assert scores["R"] > scores["G"] == scores["B"] == 0
    assert scores["region0"] > scores["regional_median"] == 0
    assert scores["fft"] > 0


def test_run_benchmark(tmp_path):
    frames = []
    rng = np.random.default_rng(42)
    texture = rng.integers(0, 256, (96, 96, 3), dtype=np.uint8)
    for i in range(7):
        name = f"roi{i}.png"
        cv2.imwrite(str(tmp_path / name), cv2.GaussianBlur(texture, (0, 0), .5 + abs(3-i)))
        frames.append(dict(path=name, z_um=i, direction="forward", full_frame_path="copy.png"))
    path = tmp_path / "stack.json"
    path.write_text(json.dumps(dict(status="complete", frames=frames, objective=20, readback_units="um, recorded")))
    selection = tmp_path / "selection.csv"
    selection.write_text("path,feature,operator_um\nstack.json,flake,3.2\n")
    rc = main([str(tmp_path), str(selection), str(tmp_path / "report")])
    assert rc == 0, (tmp_path / "report/inventory.csv").read_text()
    with gzip.open(tmp_path / "report/curves.jsonl.gz") as f:
        run = json.loads(f.readline())
    assert run["operator_um"] == 3.2
    assert run["frames"] == 7
    assert "forward" in (tmp_path / "report/operator.csv").read_text()
    assert "forward" in (tmp_path / "report/spatial.csv").read_text()
    assert run["results"][0]["z_um"] == 3
    assert {r["phase"] for r in run["results"] if r["stride"] == 3} == {0, 1, 2}
    assert (tmp_path / "report/curves.png").exists()
    path.write_text(json.dumps(dict(status="failed", frames=frames)))
    assert evaluate(path)["rejection"] == "incomplete_acquisition"
