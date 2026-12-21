"""Test separate optical rejection and recovery, including real December journals."""
import json

import pytest

from flakefinder.imaging.focus import estimate_focus
from flakefinder.workflows.focus_recovery import plan
from flakefinder.history import history_path
from flakefinder.workspace import roots


def synthetic_stack(forward, reverse):
    heights = [10., 10.2, 10.4, 10.6, 10.8, 11., 11.2]
    return dict(status="complete", frames=[dict(target_um=z) for z in heights],
                focus={"log_energy": {"forward": estimate_focus(heights, forward),
                                      "reverse": estimate_focus(heights, reverse)}})


def test_refinement_is_inside_the_verified_interval():
    scores = [1., 2., 4., 5., 4., 2., 1.]
    step = plan(synthetic_stack(scores, scores), (10., 11.2), .2, refine=True)
    assert step["action"] == "refine"
    assert 10. <= step["start_z_um"] < 10.6 < step["end_z_um"] <= 11.2
    assert step["step_um"] == pytest.approx(.1)


def test_flat_and_conflicting_curves_do_not_extend():
    rising = [1., 2., 3., 4., 5., 6., 7.]
    flat = [1.]*len(rising)
    rejected = plan(synthetic_stack(flat, rising), (9., 12.), .2)
    assert rejected["action"] == "stop"
    assert "flat_curve" in rejected["flags"]
    conflict = plan(synthetic_stack(rising, rising[::-1]), (9., 12.), .2)
    assert conflict["reason"] == "ambiguous_boundary_direction"


def test_recovery_replays_december_brackets_without_assuming_clearance():
    session = history_path(roots()["history"], "2026-12-04/flakefinder/dec04-candidate")
    if not session.is_dir():
        pytest.skip("External physical December corpus unavailable")
    remaining, = session.glob("remaining-*")
    for folder in ("BF-stack","edge-stack"):
        record = json.loads((remaining / folder / "stack.json").read_bytes())
        values = sorted({row["target_um"] for row in record["frames"]})
        step = round(values[1]-values[0],6)
        decision = plan(record, (values[0],values[-1]), step)
        if folder == "BF-stack":
            assert decision["reason"] == "extension_budget_or_envelope_exhausted"
            # Demonstrate the calculation only. This is not a physical approval.
            proposed = plan(record, (values[0]-step,values[-1]),step)
            assert proposed["action"] == "extend"
            assert proposed["start_z_um"] == pytest.approx(values[0]-step)
        else:
            assert decision["reason"] == "focus_accepted"
