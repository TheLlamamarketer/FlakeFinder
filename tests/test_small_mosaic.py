"""Validate the December small-grid repair against original physical fields."""
import hashlib
from pathlib import Path

import numpy as np
import pytest

from flakefinder.analysis.small_mosaic import repair
from flakefinder.workspace import roots


def test_dec07_mosaic_holds_out_overlap_pairs(tmp_path):
    source = roots()["history"]/"2026-12-07"
    layout = source/"flake-0002-183320/50x-mosaic/layout.json"
    if not layout.is_file():
        pytest.skip("External physical 7 December mosaic unavailable")
    digest = hashlib.sha256(layout.read_bytes()).hexdigest()
    result = repair(layout,source/"focus/signed-defocus/neighbor-tests/5x-transform.json",
                    tmp_path/"mosaic",.1)
    assert result["corroborated_pairs"] == 12
    assert result["registration"]["median_before_px"] > 30
    assert result["registration"]["heldout_median_px"] < 5
    assert result["registration"]["heldout_p90_px"] < 8
    assert result["layout"]["resampling"] == "bilinear, feathered overlap"
    assert (tmp_path/"mosaic/mosaic.png").is_file()
    assert hashlib.sha256(layout.read_bytes()).hexdigest() == digest
