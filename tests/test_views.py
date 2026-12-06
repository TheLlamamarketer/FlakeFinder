"""Controlled checks for scale registration and calibration-based discovery."""

import unittest

import cv2
import numpy as np

from flakefinder.detection.compare_views import (template_registration, image_stats,
                                      calibrated_candidates)


class ViewComparisonTests(unittest.TestCase):
    def test_scale_and_translation_recover_original_coordinates(self):
        rng = np.random.default_rng(5)
        reference = np.full((240, 280, 3), (80, 75, 110), np.uint8)
        texture = rng.integers(40, 180, (180, 200, 3), dtype=np.uint8)
        reference[30:210, 40:240] = cv2.GaussianBlur(texture, (5, 5), 1)
        mask = np.zeros(reference.shape[:2], np.uint8)
        mask[30:210, 40:240] = 255
        truth = np.float32([[.3, 0, 180], [0, .3, 130]])
        target = cv2.warpAffine(reference, truth, (500, 400),
                                borderValue=(80, 75, 110))
        result = template_registration(reference, target, mask, .3)
        found = np.asarray(result["matrix_reference_to_target"])
        self.assertLess(abs(found[0, 0]-.3), .015)
        self.assertLess(np.linalg.norm(found[:, 2]-truth[:, 2]), 3)

    def test_channel_clipping_counts_any_channel_once(self):
        image = np.zeros((2, 2, 3), np.uint8)
        image[0, 0] = (255, 255, 255)
        image[0, 1, 1] = 255
        result = image_stats(image)
        self.assertEqual(result["any_channel_clipped_fraction"], .5)
        self.assertEqual(result["clipped_fraction_rgb"], [.25, .5, .25])

    def test_calibration_can_discover_a_separate_unlabeled_object(self):
        rng = np.random.default_rng(6)
        background = np.broadcast_to(np.float32((150, 145, 190)), (200, 300, 3)).copy()
        image = background.copy()
        image[40:100, 30:100] = (120, 130, 190)
        image[110:175, 180:260] = (120, 130, 190)
        image += rng.normal(0, 1, image.shape)
        image = np.uint8(np.clip(image, 0, 255))
        core = np.zeros(image.shape[:2], bool)
        core[55:85, 45:85] = True  # Only the first object supplies labels.
        result, _, _, _ = calibrated_candidates(
            image, background, {"Monolayer": core}, .1)
        self.assertEqual(result[70, 65], 1)
        self.assertEqual(result[140, 210], 1)
        self.assertEqual(result[15, 150], 0)


if __name__ == "__main__":
    unittest.main()
