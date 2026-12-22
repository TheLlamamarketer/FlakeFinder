import numpy as np

from tools.lab.mosaic_regions import Region, Settings, fuse, prepare, propose
from tools.lab.offline_mosaic_replay import match_region
from tools.lab.offline_optical_discriminants import nominal_envelope


def rectangle(x, y, w, h, *, edge=False):
    return Region(x, y, np.ones((h, w), bool), np.zeros(3), .05, .01, edge)


def test_rgb_directions_recovers_positive_red_green_terrace():
    image = np.full((1024, 1280, 3), 100, np.uint8)
    image[180:245, 240:305] = (101, 109, 105)
    data = prepare(image, .24, 2)
    assert not propose(data, .48, Settings(signal="red"))
    candidates = propose(data, .48, Settings(signal="RGB directions"))
    assert len(candidates) == 1
    np.testing.assert_allclose(candidates[0].center, (135.75,105.75), atol=1)
    assert candidates[0].color[0] > 0


def test_edge_pieces_merge_before_size_filter_and_overlaps_are_not_double_counted():
    left = rectangle(16, 5, 4, 4, edge=True)
    right = rectangle(0, 5, 4, 4, edge=True)
    near_but_distinct = rectangle(1, 11, 6, 6)
    origins = np.array([[0,0],[18,0]])
    fragments = [[left],[right,near_but_distinct]]
    spec = Settings(minimum_extent_um=5, minimum_area_um2=20)
    assert len(fuse(fragments, origins, [], 1., spec)) == 1
    fused = fuse(fragments, origins, [(0,1,(18,0))], 1., spec)
    merged, = [region for region, sightings in fused if len(sightings)==2]
    assert merged.bbox == (16,5,22,9)
    assert merged.mask.sum() == 24


def test_revisit_reports_field_coverage_separately_from_failed_association():
    region = rectangle(18,18,8,8)
    transform = np.float32([[1,0,0],[0,1,0]])
    result = match_region(region,[rectangle(18,18,8,8)],transform,(40,40),(30,30))
    assert result == ("associated",0,1.)
    assert match_region(region,[],transform,(40,40),(30,30))[0] == "covered without match"
    assert match_region(region,[],transform,(40,40),(10,10))[0] == "outside revisit"


def test_nominal_visible_leak_bound_is_negative_across_sampled_rays():
    lower, upper = nominal_envelope(np.arange(400,751))
    assert np.all(lower <= upper)
    assert np.all(upper < 0)
