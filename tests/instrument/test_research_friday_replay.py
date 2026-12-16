"""Exercise the acquisition and export entry points on explicitly synthetic images."""
from contextlib import contextmanager, nullcontext
import json
from types import SimpleNamespace
from zipfile import ZipFile

import cv2
import numpy as np

from flakefinder.analysis import optical_research as analysis
from flakefinder.hardware.camera import Frame
from flakefinder.imaging.images import read_image
from flakefinder.workflows import focus_experiment
from flakefinder.workflows import optical_research as research


def test_friday_campaign_and_full_roi_export(tmp_path, monkeypatch):
    cfg = {"aperture_mm":2.,"observation_mode":1,"cassette_position":1}
    drive = SimpleNamespace(um=10.,args=SimpleNamespace(z_min=None,z_max=None,tolerance=.02,settle=.1,timeout=10.))
    scene = np.full((128,128,3),(36,38,34),np.uint8)
    scene[20:108,58:70]=[125,93,76]
    scene[58:70,20:108]=[125,93,76]
    labels = np.zeros(scene.shape[:2], np.uint8)
    labels[20:108,58:70]=1
    labels[58:70,20:108]=1
    labels[76:110,75:112]=2
    stage = [1.,2.]
    number = 0

    def frame(timeout=10.):
        nonlocal number
        number += 1
        pixels = cv2.GaussianBlur(scene,(0,0),.40+2.6*abs(drive.um-10.))
        return Frame(pixels,dict(frame_number=number,exposure_us=40000,exposure_mode=2,trigger_mode=0,
                                 gain=100,mode=1,color=1,width=128,height=128,sdk_image_info_hex="00"*256))
    camera = SimpleNamespace(next_frame=frame,fresh_frame=frame)
    def pose():
        return dict(stage_mm=list(stage),stage_rotation_deg=1.,stage_rotation_unit_code=2,z_um=drive.um)
    def check(value):
        assert drive.args.z_min <= value <= drive.args.z_max
    def move(value, **_):
        check(value)
        drive.um=value
        return value
    drive.check,drive.move,drive.position,drive.owner = check,move,lambda:drive.um,None
    drive.abort = lambda: None
    objective = 50
    @contextmanager
    def instruments(mag, *, with_camera=False):
        nonlocal objective
        objective=mag
        yield camera if with_camera else None,drive,pose,lambda:(4,mag)
    confirmations=[]
    def confirm(prompt):
        confirmations.append(prompt)
        if prompt.startswith("Select and verify "):
            cfg["observation_mode"] = 2 if "darkfield" in prompt else 1
    monkeypatch.setenv("FLAKEFINDER_DATA",str(tmp_path))
    monkeypatch.setattr(research,"attended",lambda:True)
    monkeypatch.setattr(research,"instruments",instruments)
    camera_opens = []
    def open_camera():
        camera_opens.append(1)
        return nullcontext(camera)
    monkeypatch.setattr(research,"NikonCamera",open_camera)
    monkeypatch.setattr(research,"wait_for_setup",confirm)
    monkeypatch.setattr(research,"set_aperture",lambda directory,v,**_:cfg.update(aperture_mm=v))
    monkeypatch.setattr(research,"imaging_optics",lambda _:dict(cfg))
    monkeypatch.setattr(research,"first_scene_frame",lambda *_:frame())
    monkeypatch.setattr(research,"verified_exposure",lambda *_,initial:initial)
    monkeypatch.setattr(research,"filtered_exposure",lambda _,f,roi,**kwargs:f)
    monkeypatch.setattr(research,"processing_codes",lambda _:{"scene":80})
    monkeypatch.setattr(research,"white_balance_codes",lambda _:(326,100,97))
    monkeypatch.setattr(focus_experiment,"read_active_objective",lambda _:(4,objective))
    monkeypatch.setattr(analysis,"register_flake",lambda pixels,mag:(labels,{"fixture":"synthetic"}))
    for experiment in research.PLANS:
        if experiment != "bf-df":
            cfg["observation_mode"]=1
        sites = ("synthetic-a","synthetic-b","synthetic-c") if experiment=="transfer" else ("synthetic",)
        for site in sites:
            stage[0] += .2
            args = [experiment,site,"--campaign","synthetic-friday"]
            if experiment != "bf-df":
                args.extend(["--verified-z-range","2","16"])
            if experiment == "layers":
                args.extend(["--burst-seconds","10","--burst-frames","2","--burst-fps","0","--burst-post-focus"])
            assert research.main(args) == 0
            assert drive.um == 10.
    # Six band changes and two mode changes require physical setup changes.
    assert len(confirmations)==8
    root=tmp_path/"research/synthetic-friday"
    assert camera_opens == [1]
    bursts = list(root.glob("layers/synthetic/*/high-snr/burst.json"))
    assert len(bursts) == 2 and all(json.loads(p.read_bytes())["saved"] == 2 for p in bursts)
    assert all("post_burst_focus" in json.loads((p.parent.parent/"result.json").read_bytes()) for p in bursts)
    cross=root/"filtered-cross/synthetic"
    manifest=json.loads((cross/"manifest.json").read_bytes())
    for item in manifest["steps"].values():
        preflight=json.loads((cross/item["attempt"]/"preflight.json").read_bytes())
        assert preflight["verified_z_range_um"]==[2,16]
        assert preflight["approved_z_um"]==[7.55,12.45]
        result=json.loads((cross/item["attempt"]/"result.json").read_bytes())
        science=cross/result["product_path"]
        stack=json.loads((science/"stack.json").read_bytes())
        assert len(stack["frames"])==50
        assert all((science/f["full_frame_path"]).is_file() for f in stack["frames"])
    assert analysis.main(["--campaign","synthetic-friday","--full-diffraction-rois","--temporal-roi","1","2","8","9"])==0
    delivered,=root.glob("exports/*/*.zip")
    with ZipFile(delivered) as archive:
        assert archive.testzip() is None
        files = archive.namelist()
        assert any(p.endswith("temporal-moments.npz") for p in files)
        assert any(p.endswith("temporal-roi-01.npy") for p in files)
        roi_names=[f for f in files if "/filtered-cross/synthetic/green-560/roi_" in f]
        assert len(roi_names)==50
        assert not any(f.endswith("/filtered-cross/synthetic/green-560/physical-overlays.npz") for f in files)
        assert any("/layers/" in f and f.endswith("/registration-candidate.png") for f in files)
        assert not any("/layers/" in f and f.endswith(("/layer-rgb.csv", "/layer-separation.csv")) for f in files)
        for f in files:
            if "/diffraction/" in f and f.endswith("/edges.json"):
                assert all(edge["name"].startswith("unassigned-") for edge in json.loads(archive.read(f)))
        ref=next(f for f in files if f.endswith("/filtered-cross/synthetic/green-560/images.json"))
        for item in json.loads(archive.read(ref)):
            exported=delivered.parent/"optical-research/filtered-cross/synthetic/green-560"/item["exported"]
            assert np.array_equal(read_image(exported),read_image(root/item["original"]))
        report = json.loads(archive.read("optical-research/analysis.json"))
        assert len(report)==19
        assert not any("analysis_error" in r for r in report),report
        assert all(r["measurement_status"]=="native_uncalibrated"
                   for r in report if r["experiment"] in ("layers","filtered-cross","diffraction","aperture-cross"))

    # Exercise the new, mount-scoped workflow with real stack collect and a
    # mock iris whose maximum differs from the historical qualification.
    campaign = "synthetic-mounted"
    root = tmp_path / "research" / campaign
    from flakefinder.imaging.images import write_json
    mount = dict(id="synthetic-mounted-chip", status="complete", rotation=1., rotation_unit=2,
                 xy_bounds_mm=[[0., 10.], [0., 10.]], coverage=[
                     [-1., 0., 0.], [1., 0., -10.], [0., -1., 0.], [0., 1., -10.]],
                 optical_focus={"50:1":dict(xy_offset_mm=[0.,0.], z_bounds_um=[2.,16.],
                                           z_offset_um=0., sigma_um=0.)},
                 surface=dict(origin_xy=[0.,0.], coefficients=[0.,0.,9.85], covariance=np.eye(3).tolist()))
    mount["surface"]["covariance"] = (np.eye(3) * .00001).tolist()
    write_json(root / "mounts/active.json", dict(id=mount["id"]))
    write_json(root / "mounts/cross-chip/mount.json", mount)
    monkeypatch.setattr(research, "aperture_limits", lambda _: (1.2, 2.7))
    cfg["observation_mode"] = 1
    previous_prompts = len(confirmations)
    args = ["surface-verify", "interior", "--mount", "cross-chip", "--campaign", campaign]
    assert research.main(args) == 0
    site = root / "surface-verify/interior"
    manifest = research.read(site / "manifest.json")
    attempt = site / next(iter(manifest["steps"].values()))["attempt"]
    first = research.read(attempt / "surface-first.json")
    assert first["measured_z_um"] == 9.85
    assert (attempt / "surface-first.tif").is_file()
    assert abs(research.read(attempt / "result.json")["context"]["surface_error_um"] + .15) < .04
    prior_count = number
    assert research.main(args) == 0
    assert number == prior_count
    args = ["diffraction", "with-max", "--mount", "cross-chip", "--campaign", campaign,
            "--apertures", "2.0,max,2.7"]
    assert research.main(args) == 0
    manifest = research.read(root / "diffraction/with-max/manifest.json")
    assert [row[1] for row in manifest["plan"]] == [2., 2.7]
    assert manifest["aperture_limits_mm"] == [1.2, 2.7]
    assert len(confirmations) == previous_prompts
    import pytest
    # Live aperture limits must still be checked when a condition remains.
    manifest_path = root / "diffraction/with-max/manifest.json"
    complete = manifest_path.read_bytes()
    next(iter(manifest["steps"].values()))["status"] = "stopped"
    write_json(manifest_path, manifest)
    monkeypatch.setattr(research, "aperture_limits", lambda _: (1.2, 2.8))
    with pytest.raises(RuntimeError, match="Aperture limits changed"):
        research.main(args)
    manifest_path.write_bytes(complete)
    monkeypatch.setattr(research, "aperture_limits", lambda _: (1.2, 2.7))
    write_json(root / "mounts/active.json", dict(id="different-mount"))
    with pytest.raises(RuntimeError, match="not the active"):
        research.main(args)


def test_gold_stack_limit_and_spectral_calibration():
    from flakefinder.optics.fresnel import gold_cross_pair
    from flakefinder.optics import research_calibration as calibration
    for wavelength in (.46,.54,.62):
        assert np.isclose(*gold_cross_pair(wavelength,0.,.09,transverse_na=.2,polarization="p"))
    normals = np.array([[1.,0.],[-1.,0.]])
    visit = calibration.legacy.Visit("synthetic", "holdout", 2., .54,"G",
                                    np.array([-.3,0.,.3]),np.arange(-5.,6.),normals,None,np.ones(2))
    spectrum = {"broadband":dict(wavelength_um=[.50,.54,.58],
        filter_transmission=[0,1,.6],lamp_spectrum=[1,1,1],rgb_response=[[1,1,1]]*3)}
    row, = calibration.spectral_terms([visit],calibration.BASELINE,np.eye(2)*.1,spectrum)
    assert [w for w,_,_ in row[1]]==[.54,.58]
    prediction=calibration.physical_prediction(row,.03,.12)
    assert prediction.shape==(3,2,11) and np.isfinite(prediction).all()
