import json
from types import SimpleNamespace

import numpy as np
import pytest

from flakefinder.analysis.campaign_quality import daily, matched_dark_plan, run_review
from flakefinder.analysis.flake_benchmark import score_detection, focus_requirements
from flakefinder.calibration.surface_models import audit_holdouts
from flakefinder.imaging.images import write_json, write_tiff


def test_native_benchmark_scores_small_flakes_contamination_and_defocus(tmp_path):
    labels = np.zeros((48,64),np.uint8)
    labels[6:16,6:16] = 1
    labels[30:38,30:38] = 2
    labels[8:14,39:46] = 254
    labels[:,60:] = 255
    pred = np.zeros_like(labels)
    pred[6:16,7:17] = 1
    pred[8:14,39:46] = 1
    pred[5:15,61:] = 1
    score = score_detection(labels,pred,.5)
    assert (score["precision"],score["recall"]) == (.5,.5)
    assert score["contamination_false_positive_pixels"] == 42
    assert score["size_bins_um"]["4-6"]["annotated"] == 2
    assert 0<score["objects"][0]["boundary_error_um"]<.5
    np.save(tmp_path/"labels.npy",labels)
    np.save(tmp_path/"pred.npy",pred)
    image = np.full((*labels.shape,3),100,np.uint8)
    image[labels==1] = [125,112,110]
    image[labels==2] = [140,132,120]
    write_tiff(tmp_path/"native.tif",image)
    base = dict(specimen="validation",objective=20,aperture_mm=1.2,exposure_ms=16,
                annotation_source="synthetic stipulated truth",coordinate_id="synthetic-grid",
                images=["native.tif"],labels="labels.npy",prediction="pred.npy",pixel_um=.5,reference="native.tif")
    spec = dict(training_specimens=["separate"],cases=[dict(base,id=str(z),defocus_um=z) for z in (-.5,0,.5)],
                focus_criteria=dict(min_recall=.5,min_precision=.5,max_false_positives_per_mm2=2e3,
                                    max_boundary_error_um=.5))
    write_json(tmp_path/"spec.json",spec)
    args = SimpleNamespace(benchmark=tmp_path/"spec.json",daily_review=False,historical_surfaces=None)
    out = tmp_path/"output"
    run_review(args,tmp_path,out)
    result = json.loads((out/"benchmark.json").read_bytes())
    assert result["focus_requirements"][0]["symmetric_tested_tolerance_um"] == .5
    assert result["cases"][0]["interior"][1]["contrast_rgb_pct"] == pytest.approx([25,12,10])
    assert result["cases"][0]["interior"][1]["contrast_delta_vs_reference_pp"] == [0,0,0]
    assert (out/"objects.csv").is_file()
    spec["training_specimens"].append("validation")
    write_json(args.benchmark,spec)
    with pytest.raises(ValueError,match="independent validation"):
        run_review(args,tmp_path,out)


def test_surface_complexity_uses_separate_spatial_holdouts_and_known_drift():
    def point(x,y,t,z):
        return dict(id=str((x,y)),xy_mm=[x,y],time_s=t,z_um=z)
    train = [point(x,y,5,20+.2*x*x+.1*y+.25) for x in range(3) for y in range(3)]
    held = [point(x,3,7,20+.2*x*x+.3+.35) for x in range(3)]
    refs = [point(0,0,0,20),point(0,0,10,20.5)]
    report = audit_holdouts(held,{"frozen":dict(origin_xy_mm=[0,0],coefficients=[0,.1,20])},
                            interior=train,references=refs)
    quad = report["models"]["quadratic_drift_corrected"]
    assert quad["drift_corrected_error_um"]["rms_um"] < 1e-10
    assert quad["within_training_hull"] == 0
    assert report["models"]["frozen"]["error_um"]["mae_um"] > 0
    with pytest.raises(ValueError,match="spatially distinct"):
        audit_holdouts(train[:1],{},interior=train)


def test_daily_review_preserves_partial_and_flags_missing_band(tmp_path):
    root = tmp_path/"campaign"
    write_json(root/"layers/annotated-20x/manifest.json",
               dict(plan=[["a",1.2,"broadband"],["b",4.,"broadband"]],
                    steps={"a":dict(status="stopped",error="fixture stop")}))
    write_json(root/"filter_reflectance_fixture/run.json",
               dict(specimen="test-gold",configuration={"wavelengths":[500,620]},
                    bands=[dict(label="500nm",status="complete",channels=[dict(quality="passes")])]))
    result = daily(root,tmp_path/"output",expected={"layers":["annotated-20x","independent-20x"]})
    assert any(r["condition"]=="a" and r["status"]=="partial" for r in result["reacquire"])
    assert any(r["condition"]=="620nm" and r["status"]=="missing" for r in result["reacquire"])
    assert result["reacquire"][0]["site"]=="annotated-20x"


def test_dark_plan_uses_delivered_light_metadata_and_skips_partial(tmp_path):
    profile = bytearray(256)
    profile[99] = 80
    for offset,value in ((124,322),(130,100),(126,98)):
        profile[offset:offset+2] = value.to_bytes(2,"little")
    light = tmp_path/"layers/annotated-20x/01-aperture-1.2-attempt/high-snr"
    context = dict(objective=20,optics=dict(aperture_mm=1.2,observation_mode=1),specimen="annotated-wse2",
                   reference_metadata={"exposure_us":10000})
    write_json(light/"burst.json",dict(status="complete",context=context,roi_xywh=[20,25,40,40]))
    (light/"frames.jsonl").write_text(json.dumps(dict(status="saved",metadata=dict(exposure_us=16250,
         exposure_mode=2,trigger_mode=0,gain=200,color=1,sdk_image_info_hex=profile.hex())))+"\n")
    partial = light.parent.with_name("02-aperture-8.5-attempt")/"high-snr"
    write_json(partial/"burst.json",dict(status="partial",context=context))
    result = matched_dark_plan(tmp_path,["annotated-20x","missing"])
    row, = result["rows"]
    assert row["exposure_ms"]==16.25 and row["wb_rgb"]==(322,100,98)
    assert "--expect-ms 16.25 --expect-aperture-mm 1.2 --expect-gain 200 --expect-wb 322 100 98" in row["command"]
    assert "--native-roi 20 25 40 40" in row["command"]
    assert result["unmatched_sites"]==["missing"]
