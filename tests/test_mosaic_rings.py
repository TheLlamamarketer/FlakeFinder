"""Small sensor-coordinate controls; no archive or physical camera required."""
import numpy as np

from tools.lab.mosaic_rings import correction
from tools.lab.mosaic_review_copy import estimate


def test_repeated_sensor_positions_match_across_tiles():
    xy = np.array([[8., 8.], [24., 8.]])
    field = np.zeros((8, 8, 3), np.float32)
    field[..., 0] = np.arange(8)
    result = correction((4, 8), xy, field, 4)
    np.testing.assert_allclose(result[:, :4], result[:, 4:])
    assert result[1, 0, 0] < result[1, 3, 0]
    assert not result[..., 1:].any()


def test_bright_feature_excluded_from_background():
    image = np.full((300, 400, 3), [100, 95, 85], np.float32)
    image[100:120, 110:130] = [230, 195, 50]
    gain, selected = estimate(image)
    assert not selected[110, 120]
    np.testing.assert_allclose(gain, 1, atol=.0001)

