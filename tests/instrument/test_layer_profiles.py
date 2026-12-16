import numpy as np
import pytest

from flakefinder.analysis.layer_profiles import aperture_comparisons, classify_views, mark_duplicates, pick_interiors, verify_monolayer
from flakefinder.imaging.images import write_json
from tools.lab.dec16_terraces import patch_box


def test_native_region_scores_keep_substrate_and_unknown_explicit():
    inverse = (np.eye(3)*10000).tolist()
    models = {0:[[0,0,0],inverse,10],1:[[-.12,.03,0],inverse,10]}
    colors = np.array([[[0,0,0],[-.12,.03,0],[.5,.5,.5],[-.12,.03,0]]])
    valid = np.array([[True,True,True,False]])
    labels, margin = classify_views([(colors,valid,models),(colors,valid,models)])
    np.testing.assert_array_equal(labels,[[0,1,255,255]])
    assert (margin[0,:2]>0).all() and (margin[0,2:]==0).all()


def test_overlap_deduplication_does_not_merge_different_layers():
    box=[[0,0],[.01,0],[.01,.01],[0,.01]]
    rows=[dict(stage_mm=[.005,.005],box_stage_mm=box,area_um2=90,layer=layer,tile=tile,score_margin=score)
          for layer,tile,score in ((1,0,2),(1,1,1),(2,1,1))]
    mark_duplicates(rows)
    assert rows[1]["duplicate_of"]==1 and "duplicate_of" not in rows[2]


def test_holdout_rejects_the_training_field(tmp_path):
    write_json(tmp_path/"manifest.json",{"site":"annotated-20x","configuration":{"specimen":"wse2-chip"}})
    with pytest.raises(ValueError,match="separate verified"):
        verify_monolayer(tmp_path,tmp_path/"profiles.json",tmp_path/"labels.npy",tmp_path/"output")


def test_aperture_comparison_counts_invalid_views_on_common_holdout():
    inverse = (np.eye(3)*10000).tolist()
    models = {0:[[0,0,0],inverse,10],1:[[.1,0,0],inverse,10]}
    colors = np.array([[[0,0,0],[.1,0,0]]])
    complete = (colors,np.array([[True,True]]),models)
    clipped = (colors,np.array([[True,False]]),models)
    views = {1.6:{1:complete, 2:complete}, 2.8:{1:clipped}}
    truth = np.array([[0,1]],np.uint8)
    rows = aperture_comparisons(views, truth, np.ones_like(truth,bool),
                                {1.6:1000,2.8:2000}, {1.6:20,2.8:35})
    paired = [r for r in rows if r["irises_mm"]==[1.6,2.8]]
    assert len(paired)==2
    assert paired[1]["counts"]=={255:1}
    assert paired[1]["invalid_input_pixels"]==1
    assert paired[1]["precision"] is None
    assert paired[1]["estimated_sample_ms"]==55


def test_provisional_terrace_crop_uses_native_origin():
    image = np.arange(36).reshape(6,6)
    np.testing.assert_array_equal(patch_box(image,(101,201,2,2),(100,200),(1.2,-.8)),image[:2,2:4])
    with pytest.raises(ValueError,match="outside retained"):
        patch_box(image,(109,202,2,2),(100,200))


def test_pick_interiors_preserves_unknown_and_verified_layer_codes(tmp_path, monkeypatch):
    from flakefinder.analysis import layer_profiles
    from flakefinder.workflows import monday_campaign

    folder = tmp_path/"attempt"
    folder.mkdir()
    write_json(tmp_path/"manifest.json",{"steps":{"01":{"status":"complete","attempt":"attempt"}}})
    write_json(folder/"result.json",{"product_path":"attempt"})
    write_json(folder/"frames.json",{"frames":[{"path":"native.tif"}]})
    monkeypatch.setattr(layer_profiles,"read_image",lambda _: np.zeros((20,30,3),np.uint8))
    monkeypatch.setattr(monday_campaign,"view_pick",
                        lambda *_: np.array([[2,2],[5,7],[9,9],[15,15]]))
    output = tmp_path/"verified.npy"
    pick_interiors(tmp_path,output,[0,3])
    mask = np.load(output,allow_pickle=False)
    assert (mask==0).sum()==15
    assert (mask==3).sum()==36
    assert (mask==255).sum()==20*30-51
