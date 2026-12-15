import numpy as np
import pytest

from flakefinder.analysis.layer_profiles import classify_views, mark_duplicates, verify_monolayer
from flakefinder.imaging.images import write_json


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
