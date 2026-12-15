import numpy as np
import pytest

from flakefinder.analysis.research_storage import CODECS, measure
from flakefinder.imaging.images import write_json, write_tiff
from flakefinder.workflows import optical_research, research_mosaic, research_mount


def test_apertures_and_wide_sampling():
    assert optical_research.aperture_sequence("full", (1.1, 2.1), return_reference=True) == [1.2, 1.6, 2., 2.1, 1.2]
    assert optical_research.aperture_sequence([1.2, 2., "max", 2.], (1., 2.)) == [1.2, 2.]
    with pytest.raises(ValueError, match="outside measured limits"):
        optical_research.aperture_sequence([2.4], (1., 2.))
    heights = optical_research.wide_positions(20., (9.5, 28.))
    assert heights[0] == 10. and heights[-1] == 28.
    assert 18.8 in heights and 18.7 not in heights and 18.5 in heights


def test_defocus_reserves_the_upward_approach():
    with pytest.raises(ValueError,match=r"1053.20"):
        optical_research.defocus_plan(1054.4,1.,.2,[1053.3,1058.2])
    plan = optical_research.defocus_plan(1054.4,1.,.2,[1053.3,1058.2],shorten=True)
    assert plan["actual_half_um"]==.8 and plan["upward_approach_um"]==1053.4
    assert plan["heights"]==9 and plan["shortened"]
    with pytest.raises(ValueError, match="Safe symmetric half-range"):
        optical_research.defocus_plan(1054.4,1.,.2,[1054.,1058.2],shorten=True)


def test_recovery_distinguishes_focus_and_science_roi(tmp_path):
    from types import SimpleNamespace

    frame = SimpleNamespace(metadata=dict(exposure_mode=2,trigger_mode=0,sdk_image_info_hex="00"*256))
    context = dict(stage_mm=[1,2],z_um=12.,stage_rotation_deg=1.,stage_rotation_unit_code=2,
                   optics={"aperture_mm":2.4},illumination="broadband",reference_metadata=frame.metadata)
    science = dict(context,roi_xywh=[0,0,2880,2048])
    focus = dict(context,roi_xywh=[928,512,1024,1024])
    accepted = {"accepted":True,"z_um":12.}
    bracket = dict(focus, status="complete", frames=[],selected_focus_curve="log_energy",
                   focus={"log_energy":dict(forward=accepted,reverse=accepted,direction_difference_um=0.)})
    write_json(tmp_path/"reference-fast/stack.json",bracket)
    assert len(list(optical_research.completed_products([tmp_path],"reference-fast","stack.json",frame,focus)))==1
    with pytest.raises(RuntimeError,match="ROI"):
        list(optical_research.completed_products([tmp_path],"reference-fast","stack.json",frame,science))


def test_operator_layers_command_retries_only_the_stopped_condition(tmp_path, monkeypatch):
    from contextlib import contextmanager, nullcontext
    from types import SimpleNamespace

    monkeypatch.setenv("FLAKEFINDER_DATA",str(tmp_path))
    monkeypatch.setattr(optical_research,"attended",lambda:True)
    args = ["layers","annotated-20x","--campaign","winter-2026","--objective","20",
            "--apertures","1.2,2.4,4,max","--burst-seconds","60","--burst-fps","2","--burst-post-focus"]
    resources = []

    @contextmanager
    def instruments(mag):
        resources.append(("readout",mag))
        yield None,SimpleNamespace(owner=None),lambda:None,None

    def camera():
        resources.append(("camera",20))
        return nullcontext(object())

    visits = []

    def measure(args, step, folder, manifest, attempts):
        visits.append(step[1])
        if step[1] == 2.4 and not attempts:
            write_json(folder/"partial.json",{"status":"fixture_interrupted"})
            raise RuntimeError("fixture interrupted")
        return dict(site_pose={"stage_mm":[1,2]},exposure_us=20000,camera_signature={})

    monkeypatch.setattr(optical_research,"instruments",instruments)
    monkeypatch.setattr(optical_research,"NikonCamera",camera)
    monkeypatch.setattr(optical_research,"aperture_limits",lambda _: (1.2,8.5))
    monkeypatch.setattr(optical_research,"acquire",measure)
    with pytest.raises(RuntimeError,match="fixture interrupted"):
        optical_research.main(args)
    root = tmp_path/"research/winter-2026/layers/annotated-20x"
    manifest = root/"manifest.json"
    interrupted = optical_research.read(manifest)["steps"]["02-aperture-2.4"]["attempt"]
    assert optical_research.main(args) == 0
    assert visits == [1.2,2.4,2.4,4.,8.5,1.2]
    assert (root/interrupted/"partial.json").is_file()
    before = manifest.read_bytes()
    resources.clear()
    assert optical_research.main(args) == 0
    assert resources == []
    assert manifest.read_bytes() == before


def test_mount_prediction_and_route_validation():
    mount = dict(rotation=4., rotation_unit=2, xy_bounds_mm=[[0., 10.], [0., 10.]],
                 coverage=[[-1.,0.,2.],[1.,0.,-8.],[0.,-1.,2.],[0.,1.,-8.]],
                 surface=dict(origin_xy=[5.,5.], coefficients=[.1,.2,600.],
                              covariance=(np.eye(3)*.0004).tolist()),
                 optical_focus={"50:1":dict(xy_offset_mm=[0.,0.], z_offset_um=0., sigma_um=.05,
                                            z_bounds_um=[590.,610.]),
                                "100:1":dict(xy_offset_mm=[.1,.2], z_offset_um=-3., sigma_um=.07,
                                            z_bounds_um=[590.,610.])})
    pose = dict(stage_mm=[5.1,5.2],stage_rotation_deg=4.,stage_rotation_unit_code=2)
    result = research_mount.prediction(mount, pose, 100, 1)
    assert result["predicted_z_um"] == pytest.approx(597.)
    assert result["prediction_sigma_um"] == pytest.approx(np.sqrt(.07**2+.02**2))
    assert research_mount.prediction(mount, pose, 100, 2)["status"] == "unmeasured_optical_offset"
    with pytest.raises(RuntimeError, match="Rotation"):
        research_mount.prediction(mount, dict(pose, stage_rotation_deg=5.), 50, 1)
    with pytest.raises(RuntimeError, match="outside"):
        research_mount.prediction(mount, dict(pose, stage_mm=[9., 9.]), 50, 1)
    args = np.array([4.,5.]), np.eye(2)*.1, np.array([2880,2048])
    route = research_mosaic.targets(*args, None, True)
    assert len(route) == 10
    assert np.array_equal(route[0][1], route[-1][1])
    assert len(research_mosaic.targets(*args, [500.,500.], False)) > 1


def test_normal_cli_registers_manual_surface_without_automatic_initialization(tmp_path, monkeypatch, capsys):
    from ast import literal_eval
    from types import SimpleNamespace
    from flakefinder.cli import main

    monkeypatch.setenv("FLAKEFINDER_DATA", str(tmp_path))
    survey = tmp_path/"manual-survey.json"
    points = [dict(side=side,xy_mm=xy,z_um=600+.1*xy[0]+.2*xy[1]) for side,xy in
              [("left",[1,5]),("right",[9,5]),("top",[5,9]),("bottom",[5,1])]]
    write_json(survey,dict(method="perimeter",points=points,z_bounds_um=[590,610],
                           stage_rotation_deg=4,stage_rotation_unit_code=2))
    assert main(["research-init", "cross-chip", "--manual-survey", str(survey)]) == 0
    record = research_mount.active_mount("2026-12-11","cross-chip")
    assert record["qualification"] == "provisional_edge_only"
    assert record["xy_bounds_mm"] == [[1,9],[1,9]]
    pose = dict(stage_mm=[5,5],stage_rotation_deg=4,stage_rotation_unit_code=2)
    assert research_mount.prediction(record,pose,50,1)["predicted_z_um"] == pytest.approx(601.5)
    assert main(["research-init", "cross-chip", "--manual-survey", str(survey), "--model-label", "comparison"]) == 0
    taught = tmp_path/"interior-grid.json"
    write_json(taught,dict(rotation=[4,2],z_bounds_um=[590,610],
                           origin=dict(xy_mm=[3.2,3.2],z_um=600.96),
                           column=dict(xy_mm=[6.8,3.2]),row=dict(xy_mm=[3.2,6.8])))
    calibration = tmp_path/"objectives.json"
    write_json(calibration,dict(objectives={"50":dict(ready=True,slot=4,frame_wh=[2880,2048],
                                                     pixel_to_stage_um=[[.1,0],[0,.1]])}))
    paths = [research_mount.record_path("2026-12-11","cross-chip"),
             research_mount.record_path("2026-12-11","cross-chip").parent/record["id"]/
             "surface-comparisons/comparison/surface.json"]
    before = [path.read_bytes() for path in paths]
    for size in (3,5):
        capsys.readouterr()
        assert main(["research-init","cross-chip","--interior-grid",str(taught),"--grid-size",str(size),
                     "--calibration",str(calibration),"--dry-run"]) == 0
        route = literal_eval(capsys.readouterr().out)["sites"]
        assert len({(site["x_um"],site["y_um"]) for site in route}) == size**2
        assert [route[0]["id"],route[-1]["id"]] == ["central_before","central_after"]
        assert route[0]["seed_z_um"] == pytest.approx(601.5)
    assert [path.read_bytes() for path in paths] == before
    args = SimpleNamespace(campaign="2026-12-11",mount="cross-chip",site="interior-cross")
    manifest = dict(steps={"check":dict(status="complete",attempt="holdout")})
    context = dict(**pose,objective=50,optics={"observation_mode":1},mounting_id=record["id"])
    result = tmp_path/"holdout/result.json"
    write_json(result,dict(context=context,reference_focus_um=601.6))
    verdict = research_mount.record_surface_holdout(args,tmp_path,manifest)
    assert verdict["status"] == "qualified"
    assert research_mount.active_mount(args.campaign,args.mount)["qualification"] == "interior_verified"
    comparison = research_mount.record_path(args.campaign,args.mount).parent/record["id"]/"surface-comparisons/comparison/surface.json"
    assert optical_research.read(comparison)["interior_checks"][args.site]["check"]["measured_minus_plane_um"] == pytest.approx(.1)
    model_before = research_mount.active_mount(args.campaign,args.mount)["surface"]
    args.site = "right-holdout"
    write_json(result,dict(context=dict(context,stage_mm=[8.5,5.]),reference_focus_um=602.557))
    verdict = research_mount.record_surface_holdout(args,tmp_path,manifest)
    assert verdict["status"] == "failed_holdout"
    assert verdict["site_max_error_um"] == pytest.approx(.707)
    assert research_mount.active_mount(args.campaign,args.mount)["surface"] == model_before
    with pytest.raises(RuntimeError,match="passing independent interior focus"):
        research_mosaic.acquire(SimpleNamespace(campaign=args.campaign,mount=args.mount,mode="bf",objective=20),"fixture")


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_storage_preserves_metadata_and_pixels(tmp_path, dtype):
    image = np.arange(32*32*3).astype(dtype).reshape((32,32,3))
    original = tmp_path / "source.tif"
    write_tiff(original, image, dict(exposure_us=2500, gain=200))
    rows = list(measure(original, tmp_path))
    expected = {name for name, compression, *_ in CODECS if dtype == np.uint8 or compression != "lzw"}
    assert expected <= {row["codec"] for row in rows}
    assert all(row["pixels_equal"] and row["metadata_equal"] for row in rows)
    assert original.is_file()


def test_chip_outline_from_overview_without_edge_coordinates():
    from flakefinder.workflows.monday_targets import chip_seed, outline

    image = np.full((300, 400, 4), (160, 140, 50, 255), dtype=np.uint8)
    image[45:255, 55:345, :3] = (85, 110, 100)
    origin, pitch = np.array([4., 9.]), .01
    corners = chip_seed(image, origin, pitch, [6., 7.5])
    corners, edges, _ = outline(image, corners, origin, pitch)
    assert np.min(corners, axis=0) == pytest.approx([4.55, 6.45], abs=.04)
    assert np.max(corners, axis=0) == pytest.approx([7.45, 8.55], abs=.04)
    assert {edge["side"] for edge in edges} == {"left", "right", "top", "bottom"}


@pytest.mark.parametrize("recover_side", [False, True])
def test_synthetic_initialization_resumes_after_overview(tmp_path, monkeypatch, recover_side):
    from contextlib import contextmanager
    import sqlite3
    from types import SimpleNamespace
    from flakefinder.imaging.images import write_json

    monkeypatch.setenv("FLAKEFINDER_DATA", str(tmp_path))
    state = dict(mag=5, z=20., stage_mm=[5., 5.], frame=0)
    frame_wh = np.array([256, 256])
    pixels = np.full((256,256,3), 90, dtype=np.uint8)

    def frame():
        state["frame"] += 1
        return SimpleNamespace(pixels=pixels, metadata=dict(exposure_mode=2, trigger_mode=0,
                              sdk_image_info_hex="00"*256, frame_number=state["frame"]))

    def pose():
        return dict(stage_mm=list(state["stage_mm"]), z_um=state["z"], stage_rotation_deg=1.,
                    stage_rotation_unit_code=2)

    lenses = {5:1, 50:4}
    owner = SimpleNamespace(Nosepiece=SimpleNamespace(Objectives=[SimpleNamespace(Position=slot, Magnification=mag)
                            for mag, slot in lenses.items()]), Presets=SimpleNamespace(ObservationMode=1))
    device = SimpleNamespace(owner=owner, args=SimpleNamespace())
    stage = SimpleNamespace(position_native=lambda: list(state["stage_mm"]))

    @contextmanager
    def instruments(*_, **__):
        yield SimpleNamespace(fresh_frame=frame), device, pose, lambda: None, stage

    def jog(_, axis, delta, bounds):
        state["stage_mm"][axis] += delta

    def switch(_nose, _z, slots, source, target, _height):
        state["mag"] = slots[target]
        state["z"] += -10. if target == 4 else 10.

    def outline(_db, _mount, _overview, out, **_):
        out.mkdir()
        points = ([3.,4.], [3.,6.], [4.,7.], [6.,7.], [7.,6.], [7.,4.], [6.,3.], [4.,3.])
        edges, slots = [], []
        for i, point in enumerate(points):
            label = f"edge-{i}"
            tangent = [0.,1.] if i in (0,1,4,5) else [1.,0.]
            edges.append(dict(id=label, tangent_xy=tangent))
            slots.append(dict(candidate=label, side=str(i//2), image_evidence=[
                dict(id=label, status="supported", refined_xy_mm=point)]))
        slots[0]["image_evidence"].insert(
            0, dict(id="outside", status="supported", refined_xy_mm=[1., 4.]))
        if recover_side:
            edges.append(dict(id="reserve", tangent_xy=[1.,0.]))
            slots[6]["image_evidence"].append(dict(id="reserve", status="supported", refined_xy_mm=[5.,3.2]))
        result = dict(approximate_xy_inside_outline=True, candidate_slots=slots)
        write_json(out/"targets.json", dict(corners_xy_mm=[[3,3],[7,3],[7,7],[3,7]], edges=edges, alternatives=[]))
        write_json(out/"initialization-plan.json", result)
        return result

    def bracket(_folder, *_args, **_kwargs):
        height = 10. + .1 * (state["stage_mm"][0] - 5)
        if recover_side and state["stage_mm"][1] == 3.:
            height += .85
        fit = dict(direction_difference_um=.04, forward=dict(sigma_um=.06), reverse=dict(sigma_um=.06))
        return dict(height=height, selected_focus_curve="mock", focus={"mock":fit})

    monkeypatch.setattr(research_mount, "FRAME_WH", frame_wh)
    monkeypatch.setattr(research_mount, "NAV_TO_FIFTY_MM", np.zeros(2))
    monkeypatch.setattr(research_mount, "attended", lambda: True)
    monkeypatch.setattr(research_mount, "read_property", getattr)
    monkeypatch.setattr(research_mount, "first_scene_frame", lambda *_: frame())
    monkeypatch.setattr(research_mount, "grid", lambda *_a, **_: [(0, np.array([5.,5.]))])
    monkeypatch.setattr(research_mount, "jog_xy", jog)
    monkeypatch.setattr(research_mount, "switch_objective", switch)
    monkeypatch.setattr(research_mount, "assess_edge", lambda *_a, **_: dict(status="supported", pixel=[128.,128.]))
    monkeypatch.setattr(research_mount, "imaging_optics", lambda _: dict(observation_mode=1))
    monkeypatch.setattr(research_mount.chip_initialization, "plan", outline)
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE mounts (id TEXT)")
    monkeypatch.setattr(research_mount.sessions, "database", lambda: db)
    monkeypatch.setattr(research_mount.sessions, "start", lambda *_: "test")
    monkeypatch.setattr(research_mount.sessions, "register", lambda *_: None)
    monkeypatch.setattr(optical_research, "instruments", instruments)
    monkeypatch.setattr(optical_research, "read_active_objective", lambda _: (lenses[state["mag"]], state["mag"]))
    monkeypatch.setattr(optical_research, "bounded_focus",
                        lambda *_a, **_: dict(status="complete", verified=dict(readback_z_um=10.)))
    monkeypatch.setattr(optical_research, "stack", bracket)
    monkeypatch.setattr(optical_research, "focus_height", lambda journal: journal["height"])
    answers = iter(([2,8,2,8],[15,25],[5,15],[-10]))
    monkeypatch.setattr(research_mount, "input_values", lambda *_: np.array(next(answers), float))

    def stop_after_overview(message):
        if message.startswith("Perimeter route checked"):
            raise RuntimeError("simulated stop")

    command = ["cross-chip", "--campaign", "init-fixture", "--automatic"]
    monkeypatch.setattr(research_mount, "progress", stop_after_overview)
    with pytest.raises(RuntimeError, match="simulated stop"):
        research_mount.main(command)
    monkeypatch.setattr(research_mount, "progress", lambda _: None)
    assert research_mount.main(command) == 0
    mount = research_mount.active_mount("init-fixture", "cross-chip")
    expected = 9 if recover_side else 8
    assert len(mount["surface_sites"]) == expected
    assert len(mount["attempts"]) == expected
    if recover_side:
        assert mount["attempts"][-1]["id"] == "reserve"
        assert mount["surface"]["inliers"][-3:] == [False, False, True]
    assert mount["perimeter_outside_xy_mm"] == {"outside": [1., 4.]}
    mount_dir = research_mount.record_path("init-fixture", "cross-chip").parent
    assert len(list(mount_dir.glob("*/overview/tile-*.tif"))) == 1
    assert research_mount.prediction(mount, pose(), 50, 1)["predicted_z_um"] == pytest.approx(10.)


def test_synthetic_native_mosaic_and_flatfield(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    import cv2
    from flakefinder.workflows import flatfield_review
    from flakefinder.imaging.images import write_json

    monkeypatch.setenv("FLAKEFINDER_DATA", str(tmp_path))
    root = tmp_path / "research/mosaic-fixture"
    mount = dict(id="fixture-mount", status="complete", qualification="interior_verified", rotation=4., rotation_unit=2,
                 xy_bounds_mm=[[0.,10.],[0.,10.]],
                 coverage=[[-1.,0.,0.],[1.,0.,-10.],[0.,-1.,0.],[0.,1.,-10.]],
                 surface=dict(origin_xy=[5.,5.], coefficients=[0.,0.,10.],
                              covariance=(np.eye(3)*.0004).tolist()),
                 optical_focus={"50:1":dict(xy_offset_mm=[0.,0.], z_offset_um=0., sigma_um=.05,
                                            z_bounds_um=[5.,15.])})
    mount["optical_focus"]["20:1"] = mount["optical_focus"]["50:1"]
    write_json(root / "mounts/flake-chip/mount.json", mount)
    write_json(root / "mounts/active.json", dict(id=mount["id"]))
    state = dict(z=10., xy=[5.,5.], index=0, motion=0)
    pixels = np.random.default_rng(42).integers(50, 180, size=(128,128,3), dtype=np.uint8)

    def frame():
        state["index"] += 1
        index = state["index"]
        image = cv2.GaussianBlur(pixels, (0,0), .3+abs(state["z"]-10.)*2)
        return SimpleNamespace(pixels=image, metadata=dict(exposure_mode=2, trigger_mode=0, roi_left=0,
                              roi_top=0, exposure_us=40000, gain=100, mode=1, color=1, width=128, height=128,
                              sdk_image_info_hex="00"*256, frame_number=index, sdk_end_time64=index*10))

    def pose():
        return dict(stage_mm=list(state["xy"]), z_um=state["z"], stage_rotation_deg=4.,
                    stage_rotation_unit_code=2)

    z = SimpleNamespace(args=SimpleNamespace(), owner=None)
    def move(goal, *, expected_z):
        assert z.args.z_min <= goal <= z.args.z_max
        assert state["z"] == expected_z
        state["z"] = goal
        return goal

    def jog(_xy, axis, delta, _bounds):
        state["xy"][axis] += delta
        state["motion"] += 1

    z.move = move
    xy = SimpleNamespace(position_native=lambda: list(state["xy"]))
    @contextmanager
    def instruments(mag, *, with_xy=False, **_):
        setup = (SimpleNamespace(fresh_frame=frame, next_frame=frame),z,pose,lambda:(4 if mag==50 else 3,mag))
        yield (*setup,xy) if with_xy else setup

    optics = dict(observation_mode=1, aperture_mm=2., cassette_position=1)
    monkeypatch.setattr(research_mosaic, "FRAME_WH", np.array([128,128]))
    monkeypatch.setattr(research_mosaic, "attended", lambda: True)
    monkeypatch.setattr(research_mosaic, "first_scene_frame", lambda *_: frame())
    monkeypatch.setattr(research_mosaic, "verified_exposure", lambda *_, initial: initial)
    monkeypatch.setattr(research_mosaic, "imaging_optics", lambda _: optics)
    monkeypatch.setattr(research_mosaic, "jog_xy", jog)
    monkeypatch.setattr(optical_research, "attended", lambda: True)
    monkeypatch.setattr(optical_research, "instruments", instruments)
    monkeypatch.setattr(optical_research, "wait_for_setup", lambda _: None)
    monkeypatch.setattr(research_mosaic, "input_values", lambda _prompt, size:
                        np.array([.5,0.,0.,.5] if size == 4 else [5.,15.]))
    command = ["test-mosaic", "--mount", "flake-chip", "--objective", "50", "--size-um", "30", "30",
               "--mode", "bf", "--campaign", "mosaic-fixture", "--frozen"]
    assert research_mosaic.main(command) == 0
    run = optical_research.read(root / "mosaics/test-mosaic/run.json")
    assert run["status"] == "complete"
    assert run["frozen_surface"]["tile_z_um"] == [run["tiles"][0]["predicted_z_um"]]
    assert run["tiles"][0]["focus_status"] == "frozen_surface"
    assert len(run["tiles"]) == 1
    assert len(run["tiles"][0]["images"]) == 1
    assert run["tiles"][0]["averaging"]["status"] == "averaged"
    assert (root / "mosaics/test-mosaic" / run["registration"]["image"]).is_file()
    old_index = state["index"]
    assert research_mosaic.main(command) == 0
    assert state["index"] == old_index

    calls = []
    def set_iris(_path,value,*,expected_pose,expected_objective):
        assert expected_pose == pose() and expected_objective == 20
        optics["aperture_mm"] = value
        calls.append(value)
    monkeypatch.setattr(research_mosaic,"aperture_limits",lambda _: (1.2,8.5))
    monkeypatch.setattr(research_mosaic,"set_aperture",set_iris)
    command20 = ["iris-wide","--mount","flake-chip","--objective","20","--size-um","30","30",
                 "--mode","bf","--campaign","mosaic-fixture","--frozen","--aperture","max",
                 "--expect-ms","40","--expect-gain","100","--expect-wb","0","0","0"]
    assert research_mosaic.main(command20)==0
    command20[0]="iris-mid"
    command20[command20.index("max")]="2.4"
    assert research_mosaic.main([*command20,"--match","iris-wide"])==0
    assert calls==[8.5,2.4]
    assert optical_research.read(root/"mosaics/iris-mid/run.json")["settings"]["optics"]["aperture_mm"]==2.4

    monkeypatch.setattr(flatfield_review, "evaluate", lambda *_: None)
    assert optical_research.main(["flatfield","test-flat","--objective","50","--mount","flake-chip",
                                  "--campaign","mosaic-fixture"]) == 0
    run = optical_research.read(root / "flatfield/test-flat/run.json")
    assert len(run["tiles"]) == 10 and state["motion"] > 0
    assert sum(len(row["images"]) for row in run["tiles"]) == 30


def test_z_clearance_is_reused_only_for_same_pose_and_mode(monkeypatch):
    from types import SimpleNamespace

    starts = []
    def bounds(prompt, count):
        starts.append((prompt, count))
        return np.array([6., 14.])

    monkeypatch.setattr(research_mount, "input_values", bounds)
    args = SimpleNamespace(verified_z_range=None, experiment="layers", clearance_reviews={})
    pose = dict(stage_mm=[4.,5.], z_um=10., stage_rotation_deg=4., stage_rotation_unit_code=2)
    no_offset = dict(status="unmeasured_optical_offset")
    for _ in range(2):
        assert optical_research.clearance_for_step(args, pose, 10., no_offset, 20, 1) == [6.,14.]
    assert len(starts) == 1
    assert optical_research.clearance_for_step(args, pose, 10., no_offset, 20, 2) == [6.,14.]
    other = dict(pose, stage_mm=[4.01,5.])
    assert optical_research.clearance_for_step(args, other, 10., no_offset, 20, 1) == [6.,14.]
    assert len(starts) == 3
    with pytest.raises(RuntimeError, match="outside the verified interval"):
        optical_research.clearance_for_step(args, dict(other, z_um=15.), 10., no_offset, 20, 1)
    args.experiment = "wide-defocus"
    known = dict(z_bounds_um=[5., 12.])
    for _ in range(2):
        assert optical_research.clearance_for_step(args, pose, 10., known, 50, 1) == [6.,12.]
    assert len(starts) == 4
    args.verified_z_range = [6., 14.]
    assert optical_research.clearance_for_step(args, pose, 10., known, 50, 1) == [6.,12.]
    assert len(starts) == 4
