import numpy as np
from tools.lab.chip20_reference import apply, compose, inverse, assess_components


def test_mapping_back_to_sensor():
    zoom = np.array([[.4, 0, 100.], [0, .4, 80.]])
    offset = np.array([[1., 0, -20.], [0, 1., 4.]])
    transform = compose(offset, zoom)
    assert np.allclose(apply(transform, [50, 25]), [100, 94])
    assert np.allclose(apply(inverse(transform), [100, 94]), [50, 25])


def test_long_narrow_region_requires_coherent_color():
    labels = np.zeros((60, 110), np.uint8)
    labels[10:17, 15:75] = 2
    centers = np.float32([[0, 0, 0], [-7, 4, 4], [-1, 9, 2]])
    for color, expected in [(2, True), (0, False)]:
        rgb = np.broadcast_to(centers[color], (*labels.shape, 3))
        rows = assess_components(labels, rgb, centers, .48, 0, 'test')
        assert len(rows) == 2
        assert all(r['thin_alternative'] and bool(r['supported']) == expected for r in rows)
