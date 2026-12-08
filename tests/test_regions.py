"""Check the spatial rules on shapes whose intended regions are known."""

import unittest

import cv2
import numpy as np

from flakefinder.detection.region_layer_map import (estimate_background, extract_regions,
                                         boundary_evidence, measure_regions)


class RegionRules(unittest.TestCase):
    def test_thin_bridge_does_not_merge_regions(self):
        labels = np.zeros((140, 220), np.uint8)
        labels[25:115, 15:105] = 1
        labels[25:115, 108:198] = 1
        labels[67:71, 105:108] = 1
        regions, ids, rows = extract_regions(labels, 500, 12, 30)
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(ids[70, 60], ids[70, 150])
        self.assertEqual(regions[70, 60], 1)
        self.assertEqual(regions[70, 150], 1)

    def test_fill_small_hole_but_preserve_other_layer_and_crack(self):
        labels = np.zeros((150, 150), np.uint8)
        labels[20:130, 20:130] = 2
        labels[50:53, 50:53] = 0
        labels[70:73, 70:73] = 1
        labels[20:60, 95:100] = 0
        labels[5:8, 5:8] = 2
        regions, _, _ = extract_regions(labels, 500, 10, 30)
        self.assertEqual(regions[51, 51], 2)
        self.assertEqual(regions[71, 71], 0)
        self.assertEqual(regions[40, 97], 0)
        self.assertEqual(regions[6, 6], 0)

    def test_cropped_region_is_not_reported_as_enclosed(self):
        labels = np.zeros((120, 120), np.uint8)
        labels[:100, 20:100] = 1
        _, _, rows = extract_regions(labels, 500, 10, 20)
        self.assertEqual(rows, [])

    def test_background_fit_ignores_minority_flake(self):
        y, x = np.mgrid[-1:1:320j, -1:1:420j]
        background = np.stack((85+4*x+2*y, 90+3*x*x+y, 110+3*y*y), axis=-1)
        image = np.rint(background).astype(np.uint8)
        image[130:230, 170:280] -= np.array((25, 20, 5), np.uint8)
        estimated, _ = estimate_background(image)
        self.assertLess(np.mean(np.abs(estimated-background)), 1.0)

    def test_blurred_boundary_cannot_supply_a_spurious_layer_region(self):
        background = np.full((160, 180, 3), 150, np.float32)
        image = background.copy()
        image[30:130, 40:140] = (80, 100, 130)
        image[60:95, 60:115] = (110, 120, 140)
        image = np.uint8(cv2.GaussianBlur(image, (0, 0), 1.2))
        substrate = np.zeros(image.shape[:2], bool)
        substrate[:20] = True
        _, uncertain, _ = boundary_evidence(image, background, substrate)
        labels = np.zeros(image.shape[:2], np.uint8)
        labels[30:130, 40:140] = 2
        labels[30:34, 50:130] = 1  # Intermediate edge colors misclassified as 1L.
        labels[60:95, 60:115] = 1  # A real interior terrace with sufficient width.
        original, _, _ = extract_regions(labels, 80, 2, 20)
        guarded, _, _ = extract_regions(labels, 80, 2, 20, forbidden=uncertain)
        self.assertEqual(original[31, 80], 1)
        self.assertEqual(guarded[31, 80], 0)
        self.assertEqual(guarded[75, 80], 1)
        self.assertEqual(guarded[110, 90], 2)

    def test_color_edge_is_detected_even_with_equal_grayscale_brightness(self):
        image = np.full((100, 140, 3), 100, np.uint8)
        image[:, 70:] = (140, 80, 100)  # Approximately unchanged RGB luminance.
        background = np.full(image.shape, 100, np.float32)
        substrate = np.zeros(image.shape[:2], bool)
        substrate[:, :30] = True
        strength, uncertain, _ = boundary_evidence(image, background, substrate)
        self.assertTrue(uncertain[50, 69])
        self.assertGreater(strength[50, 69], .01)
        self.assertFalse(uncertain[50, 20])

    def test_uncertain_hole_is_not_filled_and_flat_clipping_is_flagged(self):
        labels = np.zeros((100, 100), np.uint8)
        labels[10:90, 10:90] = 2
        forbidden = np.zeros(labels.shape, bool)
        forbidden[45:48, 45:48] = True
        regions, _, _ = extract_regions(labels, 80, 4, 40, forbidden=forbidden)
        self.assertEqual(regions[46, 46], 0)
        image = np.full((40, 40, 3), 255, np.uint8)
        _, uncertain, _ = boundary_evidence(image, image.astype(np.float32),
                                            np.zeros((40, 40), bool))
        self.assertTrue(uncertain.all())

    def test_region_color_statistics_ignore_uncertain_boundary(self):
        image = np.full((100, 100, 3), 100, np.uint8)
        background = image.astype(np.float32)
        instances = np.zeros((100, 100), np.int32)
        instances[20:80, 20:80] = 1
        image[20:80, 20:80] = (80, 90, 100)
        image[20:25, 20:80] = (200, 40, 200)
        uncertain = np.zeros((100, 100), bool)
        uncertain[20:25, 20:80] = True
        rows = [{"region_id": 1, "area_px": 3600}]
        measure_regions(image, background, instances, rows, uncertain, .1)
        self.assertAlmostEqual(rows[0]["interior_median_contrast_r"], -.2, places=5)
        self.assertAlmostEqual(rows[0]["interior_mean_contrast_r"], -.2, places=5)
        self.assertEqual(rows[0]["interior_uniformity"], 0)
        self.assertGreater(rows[0]["interior_pixels"], 0)
        self.assertGreater(rows[0]["edge_fraction"], 0)

    def test_interior_color_checks_proposal_under_matched_optics(self):
        image = np.full((32, 32, 3), 100, np.uint8)
        background = image.astype(np.float32)
        image[4:28, 4:28] = (80, 90, 100)
        instances = np.zeros((32, 32), np.int32)
        instances[4:28, 4:28] = 1
        uncertainty = np.zeros((32, 32), bool)
        models = [(np.array([-.2, -.1, 0.]), np.eye(3)*100, 1.),
                  (np.array([.2, .1, 0.]), np.eye(3)*100, 1.)]
        for matched, status in ((True, "profile_supported"), (False, "candidate_only")):
            rows = [{"region_id": 1, "area_px": 576, "layer": 1}]
            measure_regions(image, background, instances, rows, uncertainty, .1,
                            interior_margin=5, models=models, matched_profile=matched)
            self.assertEqual(rows[0]["interior_supported_layer"], 1)
            self.assertEqual(rows[0]["interior_classification"], status)


if __name__ == "__main__":
    unittest.main()
