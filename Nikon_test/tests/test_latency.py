import json
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest

from Nikon_test.calibration.camera import Frame, NikonCamera
from Nikon_test.calibration.latency_trace import Trace
from Nikon_test.performance import lab
from Nikon_test.performance.statistics import trace_summary
from Nikon_test.tests.fixtures import FakeSDK, grid_image, profile


@pytest.mark.parametrize("sequence", ["commission", "motion", "frame-selection", "paired", "pipeline"])
def test_motion_plan_is_bounded_and_bound_to_approval(tmp_path, monkeypatch, sequence):
    path = tmp_path / "recipe.json"
    recipe = dict(start_z_um=600., z_bounds_um=[599.35, 600.65],
                  start_xy_mm=[15., 30.], xy_bounds_mm=[[14.99,15.01],[29.99,30.01]])
    path.write_text(json.dumps(recipe))
    plan = lab.motion_plan(path, sequence)
    route = [plan["start_z_um"]]
    for block in plan["blocks"]:
        route.extend(block["approach_um"] + block["measure_um"])
    route.extend(plan["success_return_um"])
    assert all(599.35 <= value <= 600.65 for value in route)
    assert max(abs(a-b) for a,b in zip(route, route[1:])) < .30000001
    assert route[-1] == route[0]
    args = SimpleNamespace(mode="motion", recipe=path, sequence=sequence,
                           confirm_exclusive_control=True, approve_motion=plan["approval_code"])
    monkeypatch.setattr(lab.socket, "gethostname", lambda: "HEMATITE")
    with pytest.raises(PermissionError, match="BOLOTIN18"):
        lab.require_host(args)
    monkeypatch.setattr(lab.socket, "gethostname", lambda: "BOLOTIN18")
    lab.require_host(args)
    recipe["start_xy_mm"] = [15.001,30.]
    path.write_text(json.dumps(recipe))
    with pytest.raises(PermissionError, match="approval"):
        lab.require_host(args)


def test_cycle_breakdown_does_not_add_background_and_nested_work():
    def event(name, start, end, thread=1, **fields):
        return dict(name=name, start_ns=start*1000000, end_ns=end*1000000, thread=thread, **fields)
    events = [
        event("cycle.height", 0, 100, phase="test", target_um=600.),
        event("cycle.pre_move_verification", 0, 20),
        event("com.getter", 1, 19, member="Position"),
        event("motion.relative_command", 20, 26),
        event("motion.poll_and_settle", 26, 52),
        event("motion.poll_read", 27, 33),
        event("com.getter", 28, 32, member="Position"),
        event("motion.poll_sleep", 34, 46),
        event("motion.poll_read", 46, 51),
        event("com.getter", 47, 50, member="Position"),
        event("cycle.frame_selection", 52, 85),
        event("preview.frame_wait", 53, 60),
        event("camera.explicit_guard", 60, 67),
        event("preview.frame_wait", 67, 75),
        event("camera.event_wait", 68, 72),
        event("camera.get_image", 15, 58, thread=2),
        event("camera.get_image", 75, 80),
        event("camera.raw_copy", 80, 84),
        event("cycle.post_frame_verification", 85, 90),
        event("cycle.height", 110, 120, phase="test", target_um=600.2, error="TimeoutError"),
        event("cycle.frame_selection", 110, 120),
        event("camera.event_wait", 112, 120),
    ]
    result = trace_summary(reversed(events))
    summary = result["cycles"]["test"]
    failed, row = summary["rows"]
    expected = dict(precheck_ms=2, com_getter_ms=25, command_ms=6, poll_ms=3, poll_read_ms=4,
                    poll_sleep_ms=12, frame_selection_ms=2, frame_wait_ms=15, guard_ms=7,
                    camera_transfer_ms=5, camera_processing_ms=4, postcheck_ms=5, other_ms=10)
    assert {key: row[key] for key in expected} == expected
    for sample in (row, failed):
        assert all(sample[key] >= 0 for key in summary["shares_pct"])
        assert sum(sample[key] for key in summary["shares_pct"]) == pytest.approx(sample["wall_ms"])
    assert failed["frame_wait_ms"] == 8
    assert failed["error"] == "TimeoutError"
    assert result["span_ms"]["camera.get_image"]["max"] == 43
    assert summary["timing_ms"]["wall_ms"]["n"] == 1
    assert sum(summary["shares_pct"].values()) == pytest.approx(100)


@pytest.mark.parametrize("connected,mounted,position,error", [
    (0, 1, 600., None), (-1, 1, 600., None), (1, 1, 600., None),
    (0, 0, 600., "not mounted"), (0, 1, float("nan"), "Unexpected starting Z"),
])
def test_stationary_com_checks_drive_and_records_connected(monkeypatch, connected, mounted, position, error):
    def unexpected_connect():
        pytest.fail("The stationary read benchmark should not call Connect")

    com = SimpleNamespace(COINIT_APARTMENTTHREADED=2, CoInitializeEx=lambda _: None,
                          CoUninitialize=lambda: None, PumpWaitingMessages=lambda: False,
                          com_error=RuntimeError)
    dispatch = SimpleNamespace(DumbDispatch=lambda drive, _: drive)
    monkeypatch.setitem(sys.modules, "pythoncom", com)
    monkeypatch.setitem(sys.modules, "win32com.client", SimpleNamespace(dynamic=dispatch))
    device = SimpleNamespace(IsSimulation=0, IsAvailable=1, Connected=connected, Connect=unexpected_connect)
    native = SimpleNamespace(InvokeTypes=lambda *_: position, GetIDsOfNames=lambda _: 202)
    drive = SimpleNamespace(IsMounted=mounted, Position=position, Unit="um", _oleobj_=native)
    native.Position = position
    owner = SimpleNamespace(IsLocked=0, Device=device, ZDrive=drive)
    monkeypatch.setattr(lab, "generated_module", lambda: SimpleNamespace(NikonLv=lambda: owner))

    if error:
        with pytest.raises(RuntimeError, match=error):
            lab.com_queries(4)
    else:
        result = lab.com_queries(4)
        assert result["initial_z_um"] == result["final_z_um"] == position
        assert result["connected_values"] == [connected] * 4
        assert result["times_ms"]["connected"]["n"] == 4


def test_camera_trace_preserves_frame_identity_and_native_call():
    trace = Trace()
    with trace.activate(), NikonCamera(sdk=FakeSDK()) as camera:
        model = camera.next_frame()
    callback = next(e for e in trace.events if e["name"] == "camera.callback")
    native = next(e for e in trace.events if e["name"] == "camera.get_image")
    metadata = next(e for e in trace.events if e["name"] == "camera.frame_metadata")
    assert callback["start_ns"] <= native["start_ns"] <= native["end_ns"] <= metadata["end_ns"]
    assert metadata["frame_number"] == model.metadata["frame_number"]
    assert native["newest_required"] is False


@pytest.mark.parametrize("fault", [False, True])
def test_commission_evidence_and_no_retry_on_unexpected_z(tmp_path, monkeypatch, fault):
    class Nikon:
        Position = 600.
        calls = 0
        aborted = False

        def MoveRelative(self, increments):
            self.calls += 1
            self.Position = 599.75 if fault else round(self.Position + increments/20, 2)

        def AbortZ(self):
            self.aborted = True

    class Camera:
        number = 0

        def checkpoint(self):
            pass

        def next_frame(self, timeout=10):
            self.number += 1
            image = grid_image((nikon.Position-600)*5, [(32, 32)], [0], shape=(64, 64))
            return Frame(np.repeat(image[..., None], 3, axis=2),
                         dict(lab.MATCH_SETTINGS, frame_number=self.number, sdk_end_time64=self.number,
                              sdk_image_info_hex=bytes(256).hex(), source="artificial"))

        fresh_frame = next_frame

    nikon = Nikon()
    preview = Camera()
    footprint = lab.example(50)
    monkeypatch.setattr(lab, "example", lambda _: dict(footprint, frame_wh=[64, 64]))
    monkeypatch.setattr(lab, "MATCH_SETTINGS", dict(lab.MATCH_SETTINGS, width=64, height=64))
    monkeypatch.setattr(lab, "objective_for",
                        lambda *_: profile(magnification=50, match_threshold=.15, pixel_to_stage_um=[[1,0],[0,1]]))

    @contextmanager
    def fixtures(cfg, *_):
        z = SimpleNamespace(drive=nikon, args=SimpleNamespace(z_min=599.35, z_max=600.65,
                            tolerance=.02, command_units_per_um=20, timeout=1., settle=.01))
        xy = SimpleNamespace(position_native=lambda: [15.,30.])
        yield preview, xy, z, lambda: None, 4

    monkeypatch.setattr(lab, "devices", fixtures)
    recipe = tmp_path/"recipe.json"
    recipe.write_text(json.dumps(dict(start_z_um=600., z_bounds_um=[599.35,600.65],
                                      start_xy_mm=[15.,30.], xy_bounds_mm=[[14.99,15.01],[29.99,30.01]])))
    args = SimpleNamespace(recipe=recipe, sequence="commission",
                           approve_motion=lab.motion_plan(recipe, "commission")["approval_code"])
    with Trace().activate() as trace:
        if fault:
            with pytest.raises(RuntimeError, match="Unexpected Nikon readback"):
                lab.run_motion(args, tmp_path)
            assert nikon.calls == 1 and nikon.aborted
        else:
            result = lab.run_motion(args, tmp_path)
            assert result["image_quality_pass"]
            assert result["final_z_um"] == 600. and nikon.calls == 6
            assert len(trace_summary(trace.events)["cycles"]["conservative_1"]["rows"]) == 6
            assert len(list(tmp_path.glob("*_late*.png"))) == 12
            assert len(preview.focus_plot[2]) == len(preview.focus_plot[3]) == 12
            assert (tmp_path/"focus_conservative_1.png").is_file()
