"""Offline checks for the service-routed optical research campaign."""
import json
from types import SimpleNamespace
import pytest
from flakefinder.cli import main
from flakefinder.workflows import optical_research as research


@pytest.mark.parametrize("experiment", list(research.PLANS))
def test_offline_plan(experiment, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FLAKEFINDER_DATA", str(tmp_path))
    assert main(["research-acquire", experiment, "site-1", "--dry-run"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["requested"]) == len(data["pending"])
    assert data["clearance_half_range_um"] == 2.45
    assert not list(tmp_path.iterdir())


def test_independent_condition_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("FLAKEFINDER_DATA", str(tmp_path))
    monkeypatch.setattr(research, "attended", lambda: True)
    events = []
    def acquire(args, plan, folder, manifest, previous):
        events.append(plan[0])
        if len(events) == 2:
            raise RuntimeError("artificial failure")
        result = dict(status="complete", site_pose={"stage_mm":[1,2]},
                      exposure_us=40000, camera_signature={})
        research.write_json(folder/"result.json", result)
        return result
    monkeypatch.setattr(research, "acquire", acquire)
    with pytest.raises(RuntimeError, match="artificial"):
        research.main(["layers","site-1"])
    path = tmp_path/"research"/"2026-12-09"/"layers"/"site-1"/"manifest.json"
    assert research.read(path)["steps"][events[0]]["status"] == "complete"
    assert research.main(["layers","site-1"]) == 0
    assert events.count(events[0]) == 1
    assert events.count(events[1]) == 2
    assert len(research.read(path)["steps"][events[1]]["attempts"]) == 2


def test_rejected_unbracketed_focus():
    focus = dict(forward=dict(accepted=True,z_um=7.),reverse=dict(accepted=False,z_um=None),
                 direction_difference_um=None)
    with pytest.raises(RuntimeError, match="bracket rejected"):
        research.focus_height(dict(status="complete", selected_focus_curve="log_energy",
                                   focus={"log_energy":focus}))
