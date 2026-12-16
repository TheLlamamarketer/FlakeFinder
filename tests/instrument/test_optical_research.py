"""Offline checks for the service-routed optical research campaign."""
import csv
import json
import numpy as np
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


def test_intermediate_apertures_plan_with_crop_and_sparse_focus(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FLAKEFINDER_DATA", str(tmp_path))
    args = ["layers", "annotated-intermediate", "--objective","20","--automatic-iris",
            "--apertures","2.4,1.6,2.0,2.8,3.2,6.0","--verified-z-range","1051","1058",
            "--focus-roi","928","512","1024","1024","--fast-focus","--dry-run"]
    assert main(["research-acquire", *args])==0
    data = json.loads(capsys.readouterr().out)
    expected = [2.4,1.6,2.,2.8,3.2,6.]
    assert data["resolve_aperture_on_hardware"]
    assert data["requested_apertures"]==expected
    plan = research.make_plan(research.parser().parse_args(args),(1.2,8.5))
    assert [iris for _,iris,_ in plan]==expected+[2.4]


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

def test_profile_compatibility_round_trips_json(monkeypatch):
    from flakefinder.optics import research_autofocus as autofocus
    monkeypatch.setattr(autofocus,"recorded_profile",lambda metadata: dict(
        sensor_mode_code=1,frame_wh=[2880,2048],roi_origin=[1,1],color_format="RGB24",
        exposure_mode=2,gain=100,white_balance_rgb=(326,100,97),processing={"scene":80},trigger_mode=0))
    metadata={"exposure_us":40000}
    calibration={"camera_signature":json.dumps(autofocus.signature(metadata))}
    context=dict(reference_metadata=metadata,objective=50,
                 optics=dict(observation_mode=1,aperture_mm=2.,cassette_position=1))
    assert autofocus.incompatibility(context,calibration) is None
    context["optics"]["aperture_mm"]=2.4
    assert autofocus.incompatibility(context,calibration)


def test_adaptive_supported_and_unsupported_corrections():
    from flakefinder.optics.research_autofocus import adaptive
    probes = []
    def observe(z,label):
        probes.append((z,label))
        return dict(accepted=True,z_um=.05)
    assert adaptive(dict(accepted=True,z_um=.4),observe,627.,lambda z:abs(z-627.)<=.5)["status"]=="verified"
    assert probes == [(626.6,"verification")]
    assert adaptive(dict(accepted=True,z_um=.6),observe,627.,lambda z:abs(z-627.)<=.5)["status"]=="conventional-fallback"
    assert len(probes)==1


def test_angle_abbe_terms_preserve_energy_and_polarity():
    import numpy as np
    from flakefinder.optics.directional_physics import shared_edge_basis,material_edge_from_angles
    from flakefinder.optics.fresnel import wse2_on_oxide
    geometry=(-.1,0.,0.,.1)
    args=(.560,(0.,),tuple(np.linspace(-28,28,61)),geometry,(1.,0.),.50,.24)
    A,B = shared_edge_basis(*args)
    mono = 1+2*np.real(A)+B  # the inside reflection amplitude is twice the substrate
    angle = shared_edge_basis(*args,angle_resolved=True)
    uniform,_ = material_edge_from_angles(angle,lambda a,p:(.2j,.2j))
    mixed,_ = material_edge_from_angles(angle,lambda a,p:(.2j,.4j))
    assert np.allclose(uniform,1)
    assert np.allclose(mono,mixed,atol=1e-10)
    assert abs(mixed[0,0,0]-4)<.05
    assert abs(mixed[0,0,-1]-1)<.05
    assert wse2_on_oxide(.560,1) != wse2_on_oxide(.560,2)

def test_resume_keeps_reference_across_multiple_interruptions(tmp_path, monkeypatch):
    from types import SimpleNamespace
    class FakeGuard:
        def check(self, frame):
            assert frame.metadata["exposure_us"] == 40000
    monkeypatch.setattr(research, "ConstantSettings", FakeGuard)
    context = dict(stage_mm=[1,2], z_um=10., stage_rotation_deg=0., stage_rotation_unit_code=2,
                   optics={"aperture_mm":2.}, roi_xywh=[0,0,50,50], illumination="broadband",
                   reference_metadata={"exposure_us":40000})
    accept = dict(accepted=True,z_um=10.)
    fit = dict(forward=accept,reverse=accept,direction_difference_um=0.)
    oldest,newest = tmp_path/"first",tmp_path/"interrupted-again"
    folder = oldest/"reference"
    folder.mkdir(parents=True)
    (folder/"image.png").touch()
    record = dict(context,status="complete",selected_focus_curve="log_energy",
                  focus={"log_energy":fit},frames=[{"path":"image.tif"}])
    research.write_json(folder/"stack.json",record)
    live_frame = SimpleNamespace(metadata=context["reference_metadata"])
    result = list(research.completed_products([newest,oldest],"reference","stack.json",live_frame,context))
    assert result == [(folder,record)]
    with pytest.raises(RuntimeError, match="ROI"):
        list(research.completed_products([newest,oldest],"reference","stack.json",live_frame,
                                         {**context,"roi_xywh":[1,1,50,50]}))


def test_unqualified_previous_bracket_allows_a_fresh_attempt(tmp_path):
    p = tmp_path/"stack.json"
    fit = dict(forward={"accepted":False},reverse={"accepted":False})
    research.write_json(p,dict(status="complete",selected_focus_curve="log_energy",focus={"log_energy":fit}))
    assert research.qualified_reference(p) is None

def test_spectral_response_is_used_for_exported_material_profiles(tmp_path, monkeypatch):
    from dataclasses import dataclass
    import numpy as np
    from flakefinder.optics import research_physical as optics
    @dataclass
    class Edge:
        name: str = "1L-to-0L"
        normal_xy: tuple = (1,0)
    responses = {"broadband":dict(wavelength_um=[.45,.54,.64],
        filter_transmission=[0,1,.75],lamp_spectrum=[1,2,1],rgb_response=[[1,1,1],[1,1,1],[1,1,1]])}
    received = []
    def predict(*args,wavelengths,weights):
        received.append(np.asarray(wavelengths).tolist())
        assert np.all(np.asarray(weights)>0)
        return np.ones((1,1,31,3))
    monkeypatch.setattr(optics,"flake_prediction",predict)
    profile = np.ones((1,1,31,3))
    context = {"optics":{"aperture_mm":2.},"illumination":"broadband"}
    optics.flake_profiles(profile,np.array([0]),np.arange(31),[Edge()],context,spectral_responses=responses)
    assert received == [[.54,.64]]

def test_verified_range_contains_entire_sweep(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FLAKEFINDER_DATA",str(tmp_path))
    assert research.acquisition_bounds(630., [620.,640.]) == [627.55,632.45]
    with pytest.raises(RuntimeError, match="falls outside"):
        research.acquisition_bounds(639., [620.,640.])
    assert main(["research-acquire","transfer","site-1","--verified-z-range","620","640","--dry-run"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["verified_z_range_um"] == [620,640]
    assert data["recovery"].endswith("--verified-z-range 620.0 640.0")
    assert not list(tmp_path.iterdir())
    with pytest.raises(SystemExit):
        main(["research-acquire","bf-df","site-1","--verified-z-range","620","640","--dry-run"])


def test_native_saturation_under_interpolation_and_comparison(tmp_path):
    from flakefinder.analysis.optical_research import DISTANCE, write_physical_comparison
    from flakefinder.optics.edge_profiles import Edge, sample

    image = np.full((16,16,3), 100, np.uint8)
    image[:,7,0] = 255
    edge = Edge("cross", (7.5, 7.5), (0., 1.), (1., 0.), 2.)
    measured, clipping, clipped_point = sample(image, edge, [0.], point_clipping=True)
    assert measured[0, 0] == 177.5
    assert clipping.tolist() == [1., 0., 0.]
    assert clipped_point.tolist() == [[True, False, False]]
    image[:,7,0] = 100
    image[6,7,0] = 255
    _, clipping, clipped_point = sample(image, edge, [0.], point_clipping=True)
    assert clipping[0] > 0
    assert not clipped_point.any()
    shape = (1, 1, len(DISTANCE), 3)
    raw = np.broadcast_to(np.linspace(45.,235.,len(DISTANCE))[None,None,:,None], shape)
    prediction = raw * 1.6
    flags = np.zeros(shape, dtype=bool)
    flags[0, 0, -4:, 0] = True
    write_physical_comparison(tmp_path, [edge], raw, flags, np.array([0.]),
                              prediction, [.62,.54,.46], np.eye(3), "test")
    with np.load(tmp_path/"physical-overlays.npz") as result:
        assert result["material_prior_dn"].max() == 255
        assert result["measured_point_clipped"].sum() == 4
        assert np.allclose(result["bounded_shape_fit_dn"], raw, atol=1e-4)
    with (tmp_path/"physical-residuals.csv").open(newline="") as stream:
        red_prior = next(csv.DictReader(stream))
    assert red_prior["points_excluded_clipping"] == "4"
    assert red_prior["compared_points"] == "57"
