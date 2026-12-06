from flakefinder.workflows.flatfield_review import apply_gain, exposure_response, fit, grid_plan, metric, native_gain, uniform_gain

import numpy as np


def test_native_shared_gain_preserves_rgb_ratios_without_clipping():
    image = np.array([[[70, 40, 100], [200, 190, 130]]], dtype=np.uint8)
    corrected = apply_gain(image, np.array([[1.1, 1.5]], dtype=np.float32))
    assert corrected.dtype == np.float32
    assert corrected.max() == 300
    np.testing.assert_allclose(corrected[..., 0] / corrected[..., 1], image[..., 0] / image[..., 1])


def test_non_radial_model_recovers_asymmetric_field_and_scores_held_out_pairs():
    rng = np.random.default_rng(42)
    coords = rng.uniform(-.98, .98, (800, 4))
    x, y, u, v = coords.T
    z = (.08*(x-u) + .17*(y*y-v*v) + .05*(x*y-u*v))[:, None]
    rgb = np.broadcast_to(z, (len(z), 3))
    train = [(0,1,coords[:600],rgb[:600])]
    test = [(2,3,coords[600:],rgb[600:])]
    c = fit(train,"freeform")
    assert metric(test,"freeform",c)["median_brightness_pct"] < 1e-8
    assert metric(test,"radial",fit(train,"radial"))["median_brightness_pct"] > 1
    gain = native_gain(c,(41,61),"freeform")
    assert gain.shape == (41,61)
    assert gain[20,30] == 1
    assert gain[20,0] > gain[20,-1]


def test_uniform_gain_and_exposure_response():
    yy,xx=np.indices((120,128), dtype=np.float32)
    light=(1-.002*xx-.001*yy)
    image=light[...,None]*np.array([100,90,80], dtype=np.float32)
    gain=uniform_gain(image)
    corrected=apply_gain(image,gain)
    assert corrected[60,64,0] == image[60,64,0]
    assert np.std(corrected[:,:,0]) < np.std(image[:,:,0])/10
    response=exposure_response(image,1.42*image,10,14.2)
    assert len(response["regions"]) == 16
    np.testing.assert_allclose(response["regions"][0]["percentiles_rgb"], 1, atol=1e-6)


def test_dither_plan_uses_calibration_and_revisits_center():
    matrix=np.array([[-.24,.02],[.01,.26]])
    manifest=grid_plan(20,matrix,[2880,2048],[40,31],5,.20)
    assert len(manifest["sites"]) == 26
    assert manifest["sites"][0]["stage_mm"] == manifest["sites"][-1]["stage_mm"]
    first = manifest["sites"][1]
    expected = [40,31]+matrix@np.array([-1152,-819.2])/1000
    np.testing.assert_allclose(first["stage_mm"],expected)

