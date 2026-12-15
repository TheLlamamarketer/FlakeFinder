import json

import numpy as np
import pytest

from flakefinder.analysis.campaign_quality import inspect_frames
from flakefinder.analysis.wse2_profiles import compare_wb, prepare_displays
from flakefinder.imaging.display_contrast import display_table, render_display
from flakefinder.imaging.images import read_image, write_json, write_tiff


def test_display_profiles_keep_native_and_exclude_detached_bulk(tmp_path):
    image = np.full((30,30,3),100,np.uint8)
    image[4:10,10:16] = [95,103,109]
    image[11:18,10:16] = [90,106,115]
    image[20:28,20:29] = [250,240,255]
    labels = np.zeros((30,30),np.uint8)
    labels[4:10,10:16] = 1
    labels[11:18,10:16] = 2
    labels[20:28,20:29] = 5
    write_tiff(tmp_path/"native.tif",image)
    np.save(tmp_path/"labels.npy",labels)
    params = dict(image="native.tif",substrate_roi=[0,0,5,5],labels="labels.npy",exclude_rois=[[20,20,9,8]],
                  classification=dict(classification_layers=[1,2],offsets=[5,0,-5]))
    profiles = prepare_displays(params,tmp_path,tmp_path/"display")
    np.testing.assert_array_equal(read_image(tmp_path/"native.tif"),image)
    assert profiles["discovery"]["layers"] == [0,1,2]
    assert profiles["classification"]["layers"] == [1,2]
    rendered = read_image(tmp_path/"display/classification-display.png")
    assert not np.array_equal(rendered,image)
    np.testing.assert_array_equal(display_table(profiles["classification"])[image,np.arange(3)],rendered)
    altered = dict(profiles["classification"],offset_rgb_dn=[0,0,0])
    assert not np.array_equal(render_display(image,altered),rendered)
    report = np.load(tmp_path/"display/range-and-clipping-masks.npz")
    assert report["native_clipped"][25,25,2] and report["excluded_from_stretch"][25,25]
    stats,issues = inspect_frames(tmp_path,[dict(path="native.tif",protected_ceiling_rgb_fraction=[0,0,0])],threshold=.002)
    assert not issues and stats["max_clipped_fraction"]>.002


def test_wb_native_review_measures_single_channel_response(tmp_path):
    rng = np.random.default_rng(42)
    settings = []
    meta = dict(exposure_us=20000,gain=200,mode=1,color=1,width=20,height=20,roi_left=1,roi_top=1)
    for k,wb in enumerate(([322,100,98],[380,100,98],[322,100,135])):
        frames = []
        for n in range(5):
            rgb = rng.integers(98,103,size=(20,20,3),dtype=np.uint8)
            rgb[:8,10:] += np.array([4,7,9],dtype=np.uint8)
            if k:
                rgb[...,0 if k==1 else 2] += 15
            name = f"wb-{k}-{n}.tif"
            write_tiff(tmp_path/name,rgb,meta)
            frames.append(dict(image=name,metadata=meta,white_balance_rgb=wb,processing={"scene":80}))
        settings.append(dict(frames=frames))
    write_json(tmp_path/"sweep.json",dict(settings=settings))
    out = tmp_path/"review"
    out.mkdir()
    compare_wb(dict(sweep="sweep.json",layer_rois={"0L":[0,0,5,5],"1L":[10,0,5,5]}),tmp_path,out)
    result = json.loads((out/"wb-response.json").read_bytes())
    response = result["runs"][1]["regions"]["0L"]["response_vs_first_profile_pct"]
    assert response == pytest.approx([15,0,0],abs=1)
    assert result["pairs"][1]["covariance_rgb_dn2"]
    assert (out/"wb-response.png").is_file()
