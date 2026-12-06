"""Use artificial translated fields to check the automatic mosaic placement."""

import cv2
import numpy as np

from flakefinder.analysis.overlap_registration import refine_raster


def test_refine_raster_recovers_systematic_row_spacing():
    width, height = 1280, 960
    columns, rows = 5, 4
    origins = np.array([(820*x, 620*y) for y in range(rows) for x in range(columns)])
    texture = np.random.default_rng(108).integers(
        15, 235, (height + origins[:, 1].max(), width + origins[:, 0].max()), dtype=np.uint8
    )
    texture = cv2.GaussianBlur(texture, (0, 0), 1.4)
    matrix = np.diag([-.25, .25])
    image_row = np.repeat(np.arange(rows), columns)
    actual_pixels = origins + np.column_stack((6*(image_row % 2), 14*image_row))
    measured = actual_pixels @ matrix.T / 1000 + [42., 25.]
    commanded = origins @ matrix.T / 1000 + [42., 25.]
    raster = [dict(xy_mm=point.tolist(), row=int(row)) for point, row in zip(commanded, image_row)]
    run = dict(plan=dict(recipe=dict(objective=20), grid_axes="stage", overlap=.25), tiles=raster)

    def field(index):
        x, y = origins[index]
        return cv2.cvtColor(texture[y:y+height, x:x+width], cv2.COLOR_GRAY2RGB)

    centers, review, matches = refine_raster(field, measured, matrix, run)
    assert review["selected"] != "stage"
    assert review["locked_test_pairs"] == len(matches["locked_holdout"])
    assert review["models"][review["selected"]]["p90_um"] < .4
    projected = (centers - centers[0]) @ np.linalg.inv(matrix).T * 1000
    assert np.max(np.abs(projected - origins)) < 2
