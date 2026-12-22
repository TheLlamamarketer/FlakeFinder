import numpy as np

from flakefinder.optics.fresnel import reflection
from tools.lab.offline_color_ablation import regions
from tools.lab.offline_optical_transfer import reflectance, slab_matrix


def test_characteristic_matrix_passive_film_at_oblique_incidence():
    media = [1., 2.4+.2j, 1.47, 3.8+.06j]
    widths = [.0007, .090]
    wave = .56
    for pol in ("s", "p"):
        expected = reflection(wave, media, widths, transverse_na=.53, polarization=pol)
        actual = slab_matrix(wave, media, widths, .53, pol)
        np.testing.assert_allclose(actual, expected, atol=1e-12, rtol=0)


def test_zero_residue_thickness_reduces_to_nominal():
    wave = [440, 520, 600]
    expected = reflectance(wave, .35, {}, "Nominal")
    for name in ("Shared residue", "Flake-only residue", "Buried gap"):
        np.testing.assert_allclose(reflectance(wave,.35,{"cover":0., "gap":0.},name), expected)


def test_region_classifier_uses_physical_size_and_rejects_bright_regions():
    colors = np.zeros((120, 120, 3), dtype=np.float32)
    colors[20:53, 20:53, 0] = -.08
    colors[70:80, 20:30, 0] = -.08
    colors[20:55, 70:105, 0] = .08
    models = {0: ([0.,0.,0.], np.eye(3)*10000, 1.),
              1: ([-.08,0.,0.], np.eye(3)*10000, 1.)}
    _, detected = regions(colors, np.ones(colors.shape[:2], bool), models, .25, "region class")
    assert len(detected) == 1
    assert detected[0]["label"] == 1
    assert detected[0]["extent_um"] > 5
