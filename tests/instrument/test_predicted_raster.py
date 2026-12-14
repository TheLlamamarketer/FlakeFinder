"""Mocked command execution for the Monday raster and its output consumers."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import cv2
import tifffile

from flakefinder.workflows import friday, predicted_raster as raster
from flakefinder.workflows import focus_experiment, recover_scan
from flakefinder.calibration.crosses import cross_template
from flakefinder.imaging.images import read_image, write_json, write_png
from tests.instrument.test_friday_workflow import SyntheticMicroscope
from flakefinder.analysis.monday_products import main as products
from flakefinder.workflows.monday_focus import main as focus
from flakefinder.workflows import monday_campaign as campaign
from flakefinder.hardware.camera import Frame


@pytest.mark.parametrize("level", [1, 5])
def test_scan_tile_storage_roundtrip_and_clipping_fallback(tmp_path, level):
    metadata = dict(exposure_mode=2, trigger_mode=0, exposure_us=14000, sdk_image_info_hex="00"*256)
    a = Frame(np.full((32, 32, 3), 80, np.uint8), dict(metadata, frame_number=1))
    b = Frame(a.pixels.copy(), dict(metadata, frame_number=2))
    b.pixels[12:20, 12:20] = 82
    storage = dict(zstd_level=level, average=True)
    names, _, report = raster.save_scan_tile(tmp_path, [a, b], storage)
    assert names == ["rgb_mean.tif"] and report["status"] == "averaged"
    expected = a.pixels.copy()
    expected[12:20, 12:20] = 81
    np.testing.assert_array_equal(read_image(tmp_path/names[0]), expected)
    with tifffile.TiffFile(tmp_path/names[0]) as tif:
        page = tif.pages[0]
        assert int(page.compression) == 50000 and int(page.predictor) == 2
        assert json.loads(page.description)["source_frames"] == [a.metadata, b.metadata]
    a.pixels[:1, :, 0] = 255
    b.pixels[:1, :, 0] = 255
    names, _, report = raster.save_scan_tile(tmp_path, [a, b], storage, stem="clipped")
    assert report["status"] == "originals_kept" and report["quality"]["stable"]
    for name, frame in zip(names, (a, b), strict=True):
        np.testing.assert_array_equal(read_image(tmp_path/name), frame.pixels)


@pytest.mark.parametrize("side_bias", [False, True])
def test_edge_review_targets_alternatives_and_preserves_replacements(tmp_path, monkeypatch, side_bias):
    start = dict(mounting_id="chip-a", stage_rotation_deg=59.7, stage_rotation_unit_code=2)
    positions = {
        "top": [(x, 0) for x in (2, 5, 8)],
        "right": [(10, y) for y in (2, 5, 8)],
        "bottom": [(x, 10) for x in (2, 5, 8)],
        "left": [(0, y) for y in (2, 5, 8)],
    }

    def tile(site, side, xy, error=0):
        x,y = xy
        z = 625 + .1*x - .2*y
        return dict(feature_id=site, candidate=dict(side=side), world_xy_mm=xy, z_um=z,
                    focus_check=dict(status="measured", fitted_um=z+error))

    primary = []
    alternatives = []
    for side,points in positions.items():
        bias = (.33 if side in ("top", "bottom") else -.33) if side_bias else 0
        for i,xy in enumerate(points, 1):
            name = f"{side}_{i}"
            error = 1 if not side_bias and name == "top_2" else bias
            primary.append(tile(name, side, xy, error))
            alternatives.append(dict(id=name+"_alt", side=side))
    runs = [tmp_path/"edges"]
    write_json(runs[0]/"run.json", dict(plan=dict(start=start), tiles=primary))
    if not side_bias:
        runs.append(tmp_path/"retry")
        write_json(runs[-1]/"run.json", dict(plan=dict(start=start), tiles=[tile("top_2_alt", "top", (5.3, 0))]))
    targets = tmp_path/"targets.json"
    write_json(targets, dict(mounting_id="chip-a", rotation=59.7, rotation_units=2,
                            edges=[{"id": r["feature_id"]} for r in primary], alternatives=alternatives))
    monkeypatch.setattr(campaign, "chart", lambda *args: None)
    out = tmp_path/"review"
    campaign.edge_run(runs, targets, out, False, None)
    review = json.loads((out/"edge-review.json").read_text())
    if side_bias:
        assert review["unresolved"] == []
        assert set(review["biased_sides"]) == set(positions)
        assert len(review["followup_ids"]) == 12
        assert not (out/"edge-plane.json").exists()
    else:
        assert review["replaced_by_matched_alternative"] == ["top_2"]
        rows = json.loads((out/"edge-plane.json").read_text())["models"]["log1"]["rows"]
        assert len(rows) == 12
        assert "top_2_alt" in {r["site"] for r in rows}


def test_stage_grid_covers_skewed_field_with_one_axis_transitions():
    matrix = np.array([[-.955,.029],[.029,.984]])
    wh = np.array([2880,2048])
    polygon = np.array([[37.,19.],[49.,19.],[49.,31.],[37.,31.]])
    stage = np.array([xy for _,xy in raster.grid(polygon,matrix,wh,.2)])
    camera = np.array([xy for _,xy in raster.grid(polygon,matrix,wh,.2,camera_axes=True)])
    assert not (np.abs(np.diff(stage,axis=0)) > .0005).all(axis=1).any()
    assert (np.abs(np.diff(camera,axis=0)) > .0005).all(axis=1).any()
    for x in np.linspace(37,49,101):
        offsets = np.array([np.column_stack((x-stage[:,0], y-stage[:,1])) for y in np.linspace(19,31,101)])
        sensor = 1000*offsets@np.linalg.inv(matrix).T
        assert (abs(sensor) <= (wh-1)/2).all(axis=2).any(axis=1).all()


def test_monday_plan_pilot_resume_products_and_validation(tmp_path, monkeypatch):
    scope = SyntheticMicroscope([SyntheticMicroscope.origin])
    monkeypatch.setattr(raster,"devices",scope.devices)
    monkeypatch.setattr(recover_scan,"jog_xy",scope.jog)
    monkeypatch.setattr(raster.shutil,"disk_usage",lambda _: SimpleNamespace(free=4*2**30))
    monkeypatch.setattr(focus_experiment,"MapPreview",SyntheticMicroscope)
    monkeypatch.setitem(recover_scan.CONTINUOUS_CAMERA,"width",scope.width)
    monkeypatch.setitem(recover_scan.CONTINUOUS_CAMERA,"height",scope.width)
    ref = dict(stage_mm=scope.origin.tolist(), z_um=600., mounting_id="synthetic", objective=50,slot=4,
               stage_rotation_deg=scope.rotation,stage_rotation_unit_code=2,frame_wh=[scope.width]*2,
               feature_id="test_cross",illumination="mock",metadata=scope.next_frame().metadata)
    point = tmp_path/"point"
    write_json(point/"observation.json",ref)
    optics = tmp_path/"optics.json"
    write_json(optics,dict(objectives={"50":dict(slot=4,ready=True,frame_wh=ref["frame_wh"],
        parcentric_vs_50_um=[0,0],parfocal_vs_50_um=0.,pixel_to_stage_um=[[.4,0],[0,.4]])}))
    env = tmp_path/"envelope.json"
    write_json(env,dict(**{k:ref[k] for k in ("mounting_id","stage_rotation_deg","stage_rotation_unit_code","objective","slot")},
                        approved_by="mock",scopes=dict(scan=dict(xy_mm=[2,4,2,4],z_um=[597,603]))))
    for n,(x,y) in enumerate(((2.8,2.8),(3.2,2.8),(2.8,3.2),(3.2,3.2))):
        write_json(tmp_path/f"manual{n}"/"observation.json",dict(ref,stage_mm=[x,y],feature_id=f"manual{n}"))
    plane = tmp_path/"plane.json"
    focus(["plane",str(optics),str(plane),*[str(tmp_path/f"manual{i}") for i in range(4)]])
    plan = tmp_path/"plan.json"
    out = tmp_path/"raster"
    def invoke(*args):
        return raster.main([str(arg) for arg in args])
    invoke("plan", point, optics, plane, plan, "--envelope", env, "--rect",2.78,3.22,2.88,3.12)
    code = raster.approval(raster.read_recipe(plan))
    assert invoke("run",plan,out,"--pilot",12)==0
    pilot = raster.read_recipe(out/"run.json")
    assert len(pilot["tiles"]) == 12
    assert pilot["pilot"]["subsecond"] and pilot["pilot"]["mean_cycle_s"] < 1
    pilot["pilot"]["mean_cycle_s"] = 3.
    pilot["pilot"]["subsecond"] = False
    write_json(out/"run.json",pilot)
    assert invoke("budget",out)==None
    with monkeypatch.context() as check:
        check.setattr(raster.shutil,"disk_usage",lambda _: SimpleNamespace(free=1024))
        with pytest.raises(RuntimeError,match="Insufficient disk space"):
            invoke("run",plan,out,"--approve",code,"--resume")
    assert raster.read_recipe(out/"run.json")["tiles"] == pilot["tiles"]
    capture = scope.fresh_frame
    def fault(*_):
        raise RuntimeError("synthetic camera error")
    scope.fresh_frame = fault
    with pytest.raises(RuntimeError,match="synthetic camera error"):
        invoke("run",plan,out,"--approve",code,"--resume")
    failed = raster.read_recipe(out/"run.json")
    assert failed["status"] == "failed" and failed["tiles"] == pilot["tiles"]
    scope.fresh_frame = capture
    with monkeypatch.context() as check:
        clock = SimpleNamespace(now=0.)
        def delayed_preflight(*args):
            clock.now = raster.LUNCH_SECONDS-30
            return capture(*args)
        check.setattr(raster,"monotonic",lambda:clock.now)
        check.setattr(scope,"fresh_frame",delayed_preflight)
        assert invoke("run",plan,out,"--resume","--lunch")==2
        stopped = raster.read_recipe(out/"run.json")
        assert stopped["status"] == "time_limit" and stopped["tiles"] == pilot["tiles"]
    assert invoke("run",plan,out,"--resume","--lunch")==0
    run = raster.read_recipe(out/"run.json")
    assert run["status"] == "complete"
    assert len(run["tiles"]) == len(run["plan"]["sites"])
    assert all(len(set(f["frame_number"] for f in row["frames"])) == 2 for row in run["tiles"])
    assert run["plan"]["tile_storage"] == {"zstd_level": 5, "average": True}
    assert all(len(row["images"]) == 1 and row["averaging"]["status"] == "averaged" for row in run["tiles"])
    figures = tmp_path/"figures"
    products(["raster",str(out),str(figures),"--full-png"])
    assert (figures/"registered/mosaic.png").is_file()
    assert not (figures/"original/mosaic.png").exists()
    full = cv2.imdecode(np.fromfile(figures/"mosaic-full.png",np.uint8),cv2.IMREAD_UNCHANGED)
    layout = raster.read_recipe(figures/"native/layout.json")
    assert full.shape == (layout["height_px"],layout["width_px"],4)
    for block in layout["files"]:
        pixels = cv2.imdecode(np.fromfile(figures/"native"/block["file"],np.uint8),cv2.IMREAD_UNCHANGED)
        x,y = block["left_px"],block["top_px"]
        assert np.array_equal(full[y:y+len(pixels),x:x+pixels.shape[1]],pixels)
    center = raster.read_recipe(figures/"source-tiles.json")["tiles"][0]["registered_center_mm"]
    crop = tmp_path/"crop"
    products(["source-crop",str(figures),str(crop),"--xy",*map(str,center),"--size","25","35"])
    crop_record = raster.read_recipe(crop/"source.json")
    x,y,w,h = crop_record["source_xywh"]
    original = read_image(out/crop_record["tile"]["image"])
    assert np.array_equal(read_image(crop/"rgb.png"),original[y:y+h,x:x+w])
    assert json.loads((figures/"raster-review.json").read_text())["tiles_per_minute"] > 0
    products(["nested",str(tmp_path/"nested.png"),str(out),"--xy","3","3"])
    assert (tmp_path/"nested.png").is_file()
    scope.place(50,scope.origin)
    variant = tmp_path/"variant-plan.json"
    rerun = tmp_path/"variant"
    baseline_fresh=scope.fresh_frame
    captured=[]
    def profile_capture(timeout=10,*,exposure_metadata=None):
        captured.append(exposure_metadata)
        return baseline_fresh(timeout)
    monkeypatch.setattr(scope,"fresh_frame",profile_capture)
    # Exercise an existing approved-plan format retained for reproducibility.
    variant_plan = raster.read_recipe(plan)
    variant_plan.pop("tile_storage")
    variant_plan.update(speed_baseline=run["approval"], sites=variant_plan["sites"][:12],
                        capture_guard="pinned", retry_unstable_pair=True)
    pair_checks = []
    def quality(first,second):
        measured = raster_pair_quality(first,second)
        pair_checks.append(1)
        return dict(measured,stable=len(pair_checks)>1)
    raster_pair_quality = raster.pair_quality
    monkeypatch.setattr(raster,"pair_quality",quality)
    write_json(variant,variant_plan)
    code = raster.approval(variant_plan)
    assert invoke("run",variant,rerun,"--approve",code,"--pilot",12,"--archive-png")==0
    overlapped = raster.read_recipe(rerun/"run.json")
    assert len(overlapped["tiles"]) == 12
    assert all((rerun/path).suffix == ".png" and (rerun/path).is_file()
               for row in overlapped["tiles"] for path in row["images"])
    assert not list(rerun.rglob("rgb_*.tif"))
    assert overlapped["attempts"][-1]["background_processing"]["verified_pngs"] == 24
    assert overlapped["tiles"][0]["pair_quality"]["discarded_frame_number"] is not None
    assert all(row["pair_quality"]["stable"] for row in overlapped["tiles"])
    assert len(pair_checks) == 13
    assert sum(item is not None for item in captured)==12
    pair_map = tmp_path/"pair-map"
    products(["raster",str(rerun),str(pair_map)])
    pair_entries = raster.read_recipe(pair_map/"source-tiles.json")["tiles"]
    assert all(t["rendered_from"] == t["originals"] for t in pair_entries)
    campaign.main(["speed",str(out),str(rerun),str(tmp_path/"speed.json")])
    assert len(raster.read_recipe(tmp_path/"speed.json")["fields"])==12

    scope.place(50,scope.origin)
    validation = tmp_path/"validation-plan.json"
    output = tmp_path/"validation"
    invoke("plan",point,optics,plane,validation,"--envelope",env,"--points",point,"--focus-half",.8,"--approach",.3)
    code = raster.approval(raster.read_recipe(validation))
    assert invoke("run",validation,output,"--approve",code)==0
    assert raster.read_recipe(output/"run.json")["tiles"][0]["focus_check"]["status"] == "measured"
    focus(["review",str(plane),str(tmp_path/"focus-review"),"--validation",str(output)])
    focus_review = raster.read_recipe(tmp_path/"focus-review"/"validation.json")
    fitted_path = Path(focus_review["validation"][0]["fitted_image"])
    assert fitted_path.suffix == ".png" and fitted_path.is_file()
    assert (tmp_path/"focus-review/focus-plane.pdf").is_file()
    assert (tmp_path/"focus-review/predicted-vs-refocused.pdf").is_file()

    scope.place(50,scope.origin)
    scope.features=np.array([[3,3],[3,3.15],[3,3.30],[3.15,3],[3.15,3.15],[3.15,3.30]])
    marks=tmp_path/"detected.json"
    write_json(marks,dict(mounting_id="synthetic",rotation=scope.rotation,rotation_units=2,
        crosses=[dict(id=f"cross_{i:02d}",world_xy_mm=xy.tolist()) for i,xy in enumerate(scope.features)]))
    template=tmp_path/"cross.png"
    write_png(template,cross_template(23))
    diagnostic=tmp_path/"direction-plan.json"
    direction=tmp_path/"direction"
    invoke("plan",point,optics,plane,diagnostic,"--envelope",env,"--candidates",marks,"--template",template,
           "--focus-half",.8,"--approach",.3,"--direction-diagnostic")
    code=raster.approval(raster.read_recipe(diagnostic))
    assert invoke("run",diagnostic,direction,"--approve",code)==0
    campaign.main(["direction",str(direction),str(tmp_path/"direction.json")])
    report=raster.read_recipe(tmp_path/"direction.json")
    assert len(report["validation"])==3
    first=raster.read_recipe(direction/"run.json")["tiles"][0]
    assert first["focus_check"]["feature"]["correlation"]>.9
    assert (direction/first["images"][0]).with_name("ordinary_1.png").is_file()
    monkeypatch.setattr(campaign,"view_pick",lambda *_:np.array([[100,90],[115,100]]))
    campaign.main(["flakes",str(output),str(tmp_path/"flake-review")])
    assert (tmp_path/"flake-review/contrast-and-cnr.csv").is_file()
    assert (tmp_path/"flake-review/rgb-focus/curves.json").is_file()
    campaign.main(["throughput",str(tmp_path),str(tmp_path/"throughput")])
    assert (tmp_path/"throughput/throughput.pdf").is_file()

    # The raster's automatic 50x landing consumes the proposed side targets;
    # the freeze step then consumes the real saved stack paths and ROI poses.
    edge_marks=[]
    for side,xy,tangent in (("top",[[3,3],[3.15,3]],[1,0]),("right",[[3.3,3.1],[3.3,3.2]],[0,1]),
                            ("bottom",[[3.15,3.3],[3,3.3]],[1,0]),("left",[[2.85,3.2],[2.85,3.1]],[0,1])):
        for index,pos in enumerate(xy,1):
            edge_marks.append(dict(id=f"{side}_{index}",side=side,world_xy_mm=pos,tangent_xy=tangent))
    edge_json=tmp_path/"edge-targets.json"
    write_json(edge_json,dict(mounting_id="synthetic",rotation=scope.rotation,rotation_units=2,
                              edges=edge_marks,alternatives=[]))
    original_frame=scope.next_frame
    def edge_image(timeout=10,**kwargs):
        frame=original_frame(timeout)
        near=min(edge_marks,key=lambda r:np.linalg.norm(scope.xy-r["world_xy_mm"]))
        step=np.full_like(frame.pixels,50)
        if near["tangent_xy"][0]:
            step[scope.width//2:]=[80,120,200]
        else:
            step[:,scope.width//2:]=[80,120,200]
        return Frame(cv2.GaussianBlur(step,(0,0),.4+4*abs(scope.height-600)),frame.metadata)
    edge_plan=tmp_path/"edge-plan.json"
    edge_output=tmp_path/"edge-runs"
    scope.place(50,scope.origin)
    with monkeypatch.context() as camera:
        camera.setattr(scope,"next_frame",edge_image)
        camera.setattr(scope,"fresh_frame",edge_image)
        invoke("plan",point,optics,plane,edge_plan,"--envelope",env,"--candidates",edge_json,"--kind","edges",
               "--focus-half",.8,"--approach",.3)
        code=raster.approval(raster.read_recipe(edge_plan))
        assert invoke("run",edge_plan,edge_output,"--approve",code)==0
    edge_review=tmp_path/"edge-review"
    campaign.main(["edges",str(edge_json),str(edge_review),str(edge_output)])
    frozen=raster.read_recipe(edge_review/"edge-plane.json")
    assert frozen["selected"]=="log1" and len(frozen["models"]["log1"]["rows"])==8
    scope.place(50,scope.origin)
    planned=tmp_path/"frozen-validation.json"
    verified=tmp_path/"verified"
    invoke("plan",point,optics,edge_review/"edge-plane.json",planned,"--envelope",env,"--candidates",marks,
           "--ids","cross_00","--template",template,"--focus-half",.8,"--approach",.3,
           "--focus-metric","opencv","--focus-sigma",.75,"--require-five")
    assert invoke("run",planned,verified,"--approve",raster.approval(raster.read_recipe(planned)))==0
    check = raster.read_recipe(verified/"run.json")["tiles"][0]["focus_check"]
    assert check["metric"]=="opencv" and check["sigma_px"]==.75
    focus(["review",str(edge_review/"edge-plane.json"),str(tmp_path/"frozen-review"),"--validation",str(verified)])
    assert raster.read_recipe(tmp_path/"frozen-review/validation.json")["metrics"]["log1"]["within_0_4"]==1

    scope.place(50,scope.origin)
    scope.features=np.array([[3+.12*x,3+.12*y] for y in range(4) for x in range(4)])
    lunch_marks=tmp_path/"lunch-crosses.json"
    write_json(lunch_marks,dict(mounting_id="synthetic",rotation=scope.rotation,rotation_units=2,
        crosses=[dict(id=f"lunch_{i:02d}",world_xy_mm=xy.tolist()) for i,xy in enumerate(scope.features)]))
    lunch_plan=tmp_path/"lunch-focus-plan.json"
    lunch_run=tmp_path/"lunch-focus"
    invoke("plan",point,optics,edge_review/"edge-plane.json",lunch_plan,"--envelope",env,"--candidates",lunch_marks,
           "--template",template,"--focus-half",.8,"--approach",.3)
    approval=raster.approval(raster.read_recipe(lunch_plan))
    assert invoke("run",lunch_plan,lunch_run,"--approve",approval,"--pilot",12)==0
    assert invoke("run",lunch_plan,lunch_run,"--approve",approval,"--resume","--lunch","--unattended-permitted","--limit",4)==0
    completed=raster.read_recipe(lunch_run/"run.json")
    assert completed["status"]=="complete" and all(t["stack_dir"] for t in completed["tiles"])


def test_monday_exposure_switch_and_transfer_review(tmp_path,monkeypatch):
    scope=SyntheticMicroscope([SyntheticMicroscope.origin])
    scope.scales={5:1.,10:.9,20:.8,50:.4}
    scope.heights={5:604.,10:603.,20:602.,50:600.}
    scope.slots={5:1,10:2,20:3,50:4}
    scope.offsets={i:np.array([0.,0.]) for i in scope.slots}
    scope.exposure=58600
    wb=bytearray(256)
    for start,value in zip((124,130,126),(322,100,79)):
        wb[start:start+2]=value.to_bytes(2,"little")
    original=scope.next_frame
    def frames(timeout=10):
        delivered=original(timeout)
        return Frame(delivered.pixels,dict(delivered.metadata,width=2880,height=2048,
                     exposure_us=scope.exposure,sdk_image_info_hex=wb.hex()))
    changes=[]
    def change_exposure(value):
        changes.append(value)
        scope.exposure=value
    scope.next_frame=frames
    scope.fresh_frame=frames
    scope.set_exposure=change_exposure
    monkeypatch.setattr(friday,"devices",scope.devices)
    monkeypatch.setattr(friday,"example",lambda mag:dict(raster.example(mag),frame_wh=[scope.width]*2))
    monkeypatch.setattr(raster,"devices",scope.devices)
    monkeypatch.setattr(recover_scan,"jog_xy",scope.jog)
    monkeypatch.setattr(raster.shutil,"disk_usage",lambda _:SimpleNamespace(free=4*2**30))
    monkeypatch.setattr(focus_experiment,"MapPreview",SyntheticMicroscope)
    monkeypatch.setattr(campaign,"view_pick",lambda *_:np.array([[112,107]]))
    root=tmp_path/"switches"
    optics=tmp_path/"optics.json"
    write_json(optics,dict(objectives={str(m):dict(slot=scope.slots[m],ready=True,frame_wh=[scope.width]*2,
        parcentric_vs_50_um=[0,0],parfocal_vs_50_um=scope.heights[m]-600,
        pixel_to_stage_um=[[scale,0],[0,scale]]) for m,scale in scope.scales.items()}))
    template=tmp_path/"template.png"
    write_png(template,cross_template(23))
    reference=root/"reference"
    args=["--mounting","mock-switch","--feature","fiducial","--exclusive","--illumination","fixed"]
    assert friday.main(["point","50",str(reference),*args,"--pixel","96","96"])==0
    fiducial=root/"fiducial.json"
    campaign.main(["fiducial",str(reference),str(optics),str(fiducial)])
    start=raster.read_recipe(reference/"observation.json")
    plane=tmp_path/"plane.json"
    write_json(plane,dict(mounting_id="mock-switch",stage_rotation_deg=scope.rotation,stage_rotation_unit_code=2,
                         plane=dict(origin_xy_mm=[3,3],coefficients=[0,0,600])))
    for mag in (20,10,5,50):
        scope.place(mag,scope.origin)
        start_visit=root/"pass-01"/str(mag)/"raw"
        assert friday.main(["point",str(mag),str(start_visit),*args,"--exposure-from",str(reference)])==0
        env=tmp_path/f"envelope-{mag}.json"
        write_json(env,dict(mounting_id="mock-switch",stage_rotation_deg=scope.rotation,stage_rotation_unit_code=2,
                            objective=mag,slot=scope.slots[mag],approved_by="mock",
                            scopes=dict(scan=dict(xy_mm=[2,4,2,4],z_um=[580,625]))))
        plan=start_visit.parent/"plan.json"
        half={5:12,10:4,20:2,50:1.2}[mag]
        raster.main([str(x) for x in ("plan",start_visit,optics,plane,plan,"--envelope",env,"--candidates",fiducial,
                                      "--kind","fiducials","--focus-half",half,"--template",template,"--approach",.3)])
        code=raster.approval(raster.read_recipe(plan))
        assert raster.main(["run",str(plan),str(start_visit.parent/"compensated"),"--approve",code])==0
    assert changes==[12500,39300,39600,58600]
    raised=root/"reference-130"
    assert friday.main(["point","50",str(raised),*args,"--exposure-from",str(reference),
                        "--exposure-scale","1.3","--max-clipping",".01"])==0
    for mag in (20,10,5,50):
        scope.place(mag,scope.origin)
        second=root/"pass-02"/str(mag)/"raw"
        assert friday.main(["point",str(mag),str(second),*args,"--exposure-from",str(raised),"--max-clipping",".01"])==0
    assert changes[-5:]==[76200,16300,51100,51500,76200]
    result=tmp_path/"switch-review"
    campaign.main(["transfer",str(root),str(optics),str(result)])
    comparison=raster.read_recipe(result/"transfer.json")
    assert {r["objective"] for r in comparison}==set(scope.scales)
    assert all("raw_optical_residual_um" in r and "neutral_rgb" in r and r["landing_error_um"]<.1 and
               abs(r["raw_readback_minus_independent_focus_um"])<.1 for r in comparison if r["pass_id"]=="pass-01")
    assert all(r["exposure_error_us"]==0 and abs(r["exposure_ratio_to_pass_01"]-1.3)<.01
               for r in comparison if r["pass_id"]=="pass-02")
    assert (result/"switch-errors.csv").is_file()
    assert (result/"objective-transfer.pdf").is_file()
    handoff=tmp_path/"handoff"
    for name,id in (("A-first","mock-switch"),("B","second"),("A-return","mock-switch")):
        write_json(handoff/name/"observation.json",dict(start,mounting_id=id))
    campaign.main(["handoff",str(handoff),str(handoff/"review.json")])
    assert raster.read_recipe(handoff/"review.json")["return_xy_delta_um"]==[0,0]

def test_coordinated_recipe_respects_measured_step_and_exposure_limits():
    sites = [
        dict(xy_mm=[43., 29.], z_um=626., approach_um=None),
        dict(xy_mm=[43.5, 29.38], z_um=625.55, approach_um=None),
    ]
    plan = dict(recipe={"objective": 20}, profile={"exposure_mode": 2, "exposure_us": 16000},
                sites=sites, image_format="tiff")
    assert raster.coordinated_plan_supported(plan)
    reviewed = dict(plan, capture_guard="standard")
    raster.apply_raster_policy(reviewed)
    assert reviewed["coordinated"] and reviewed["background_writes"] and reviewed["capture_guard"] == "next"
    unattended = dict(plan, capture_guard="standard")
    raster.apply_raster_policy(unattended, unattended=True)
    assert not unattended.get("coordinated") and unattended["background_writes"]
    assert unattended["capture_guard"] == "standard"
    assert not raster.coordinated_plan_supported(dict(plan, profile={"exposure_mode": 0, "exposure_us": 16000}))
    assert not raster.coordinated_plan_supported(dict(plan, profile={"exposure_mode": 2, "exposure_us": 40000}))
    assert not raster.coordinated_plan_supported(dict(plan, recipe={"objective": 50}))
    sites[1]["z_um"] = 625.50
    assert not raster.coordinated_plan_supported(plan)
    sites[1]["z_um"] = 625.55
    sites[1]["xy_mm"] = [43.56, 29.38]
    assert not raster.coordinated_plan_supported(plan)

def test_progress_manifest_retries_a_transient_windows_rename_lock(tmp_path, monkeypatch):
    destination = tmp_path / "run.json"
    real_replace = Path.replace
    calls = []

    def replace(src, target):
        calls.append(target)
        if len(calls) == 1:
            error = PermissionError("locked by progress reader")
            error.winerror = 5
            raise error
        return real_replace(src, target)

    monkeypatch.setattr(Path, "replace", replace)
    write_json(destination, {"tiles": 370})
    assert calls == [destination, destination]
    assert raster.read_recipe(destination) == {"tiles": 370}
    assert not destination.with_suffix(".json.tmp").exists()
