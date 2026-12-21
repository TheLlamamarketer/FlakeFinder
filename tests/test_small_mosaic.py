"""Validate default small-grid rendering with the December physical tiles."""
import hashlib
import json

import numpy as np
import pytest

from flakefinder.analysis.map_products import mosaic
from flakefinder.history import history_path
from flakefinder.workspace import roots


def test_standard_mosaic_validates_held_out_overlaps(tmp_path):
    source = roots()["history"]
    layout = history_path(source, "2026-12-07/flake-0002-183320/50x-mosaic/layout.json")
    if not layout.is_file():
        pytest.skip("External physical 7 December mosaic unavailable")
    original = layout.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    seed = json.loads(history_path(source, "2026-12-07/focus/signed-defocus/neighbor-tests/5x-transform.json").read_bytes())
    nominal = np.asarray(seed["pixel_to_stage_um"])*.1
    result = mosaic(layout.parent,tmp_path,json.loads(original)["sites"],
                    dict(pixel_to_stage_um=nominal.tolist(),frame_wh=[2880,2048]))
    registration = result["registration"]
    assert registration["corroborated_pairs"] == 12
    assert registration["median_before_px"] > 30
    assert registration["heldout_median_px"] < 5
    assert registration["heldout_p90_px"] < 8
    assert result["resampling"] == "bilinear, feathered overlap"
    assert (tmp_path/"mosaic.png").is_file()
    assert hashlib.sha256(layout.read_bytes()).hexdigest() == digest
