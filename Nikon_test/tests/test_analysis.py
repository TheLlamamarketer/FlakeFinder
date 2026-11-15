import json
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

from Nikon_test.calibration.analysis import StackAnalyzer, analyze_manifest, load_manifest
from Nikon_test.calibration.config import Objective, z_positions
from Nikon_test.calibration.crosses import CrossTracker, cross_template, detect_crosses
from Nikon_test.calibration.focus import METRICS, estimate_focus, register_metric, score
from Nikon_test.calibration.geometry import centering_move, fit_grid, fit_plane
from Nikon_test.calibration.images import read_image, write_json, write_tiff
from Nikon_test.tests.fixtures import grid_image, profile


class DetectionTests(unittest.TestCase):
    def test_all_centres_and_missing_cross(self):
        centres = [(48,48), (144,48), (48,144)]
        image = grid_image(centres=centres)
        # Small dirt speck, not a cross.
        image[139:145, 140:146] = 180
        crosses = detect_crosses(image, profile())
        self.assertEqual(len(crosses), 3)
        for cross, expected in zip(crosses, centres):
            np.testing.assert_allclose([cross.x,cross.y], expected, atol=1)

    def test_template_rotation(self):
        image = grid_image(angle=10)
        crosses = detect_crosses(image, profile(rotation_range_deg=15, rotation_step_deg=5))
        self.assertEqual(len(crosses), 4)
        self.assertTrue(all(abs(c.angle_deg-10) <= 5 for c in crosses))

    def test_single_high_magnification_cross(self):
        image = grid_image(centres=[(96,96)])
        crosses = detect_crosses(image, profile(magnification=100))
        self.assertEqual(len(crosses), 1)
        self.assertEqual(fit_grid([[96,96]])["status"], "insufficient_crosses")

    def test_blank_image_has_no_crosses(self):
        self.assertEqual(detect_crosses(np.full((192,192), 100, np.uint8), profile()), [])

    def test_damaged_cross_rejected_at_strict_threshold(self):
        image = grid_image(centres=[(96,96)])
        image[87:106, 97:111] = 30
        self.assertEqual(detect_crosses(image, profile(match_threshold=0.98)), [])

    def test_tracking_follows_small_drift_and_rejects_large_drift(self):
        image = grid_image()
        crosses = detect_crosses(image, profile())
        tracker = CrossTracker(image, crosses, radius=5)
        found = list(tracker.extract(grid_image(drift=(2,-2))))
        self.assertTrue(all(roi is not None for _, roi, _, _ in found))
        self.assertTrue(all(shift == (2,-2) for _, _, _, shift in found))
        lost = list(tracker.extract(grid_image(drift=(9,0))))
        self.assertTrue(all(roi is None for _, roi, _, _ in lost))

    def test_partial_and_oversized_templates_not_matched(self):
        image = grid_image(centres=[(96,96)])[:100, :100]
        self.assertEqual(detect_crosses(image, profile()), [])
        self.assertEqual(detect_crosses(np.zeros((10,10),np.uint8), profile()), [])


class FocusTests(unittest.TestCase):
    def test_metrics_rank_focused_cross_above_blurred_cross(self):
        for metric in list(METRICS):
            with self.subTest(metric=metric):
                self.assertGreater(score(grid_image(0),metric), score(grid_image(3),metric))

    def test_parabolic_focus_and_nonzero_uncertainty(self):
        z = np.arange(-3,4,0.5)
        values = 50-(z-0.3)**2
        focus = estimate_focus(z,values)
        self.assertTrue(focus["accepted"],focus)
        self.assertAlmostEqual(focus["z_um"],0.3)
        self.assertGreaterEqual(focus["sigma_um"],0.5/np.sqrt(12))
        self.assertLessEqual(focus["bracket_um"][0],focus["z_um"])
        self.assertGreaterEqual(focus["bracket_um"][1],focus["z_um"])

    def test_repeated_positions_and_unsorted_input(self):
        z = np.repeat(np.arange(-3,4),3)
        values = 100-8*(z-0.2)**2 + np.tile([-0.1,0,0.1],7)
        focus = estimate_focus(z[::-1],values[::-1])
        self.assertTrue(focus["accepted"])
        self.assertAlmostEqual(focus["z_um"],0.2)
        self.assertEqual(len(focus["scores"]),7)

    def test_readback_jitter_does_not_become_artificial_fine_sampling(self):
        requested = np.repeat(np.arange(-3,4),3)
        actual = requested + np.tile([-0.02,0,0.02],7)
        values = 100-8*(actual-0.2)**2
        focus = estimate_focus(actual,values,sample_groups=requested)
        self.assertTrue(focus["accepted"])
        self.assertEqual(focus["repeats"],[3]*7)
        self.assertEqual(len(focus["z_positions_um"]),7)
        self.assertGreaterEqual(focus["sigma_um"],1/np.sqrt(12))
        self.assertAlmostEqual(focus["z_um"],0.2,delta=0.01)

    def test_boundary_flat_and_ambiguous_peaks_are_rejected(self):
        cases = [([1,2,3,4,5,6,7], "peak_at_stack_boundary"),
                 ([5]*7, "flat_curve"), ([1,10,4,1,4,10,1], "multiple_focus_peaks")]
        for values, flag in cases:
            focus = estimate_focus(range(7),values)
            self.assertFalse(focus["accepted"])
            self.assertIn(flag,focus["flags"])

    def test_insufficient_and_invalid_curves(self):
        self.assertFalse(estimate_focus([],[])["accepted"])
        self.assertFalse(estimate_focus([0,1,2],[0,1,0])["accepted"])
        for z, values in [([0,1],[1]), ([0,float("nan")],[1,2]), ([0,1],[-1,2])]:
            with self.assertRaises(ValueError):
                estimate_focus(z,values)

    def test_pluggable_metric(self):
        register_metric("fixture", lambda image: 42)
        self.assertEqual(score(grid_image(),"fixture"),42)
        register_metric("fixture", lambda image: float("nan"))
        with self.assertRaises(ValueError):
            score(grid_image(),"fixture")
        del METRICS["fixture"]


class GeometryTests(unittest.TestCase):
    def test_rotated_grid_with_missing_site_and_outlier(self):
        angle = np.radians(12)
        axes = np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
        cells = np.array([(i,j) for i in range(4) for j in range(3) if (i,j) != (1,1)])
        points = 100+cells @ (axes*80).T
        points = np.vstack((points,[500,37]))
        grid = fit_grid(points)
        self.assertEqual(grid["status"],"estimated")
        self.assertAlmostEqual(grid["angle_deg"],12,places=5)
        np.testing.assert_allclose(grid["pitch_px"],[80,80])
        self.assertEqual(len(grid["missing_cells"]),1)
        self.assertFalse(grid["inliers"][-1])

    def test_plane_recovers_tilt_and_exposes_outlier(self):
        xy = np.array([(x,y) for x in range(4) for y in range(4)])*100.0
        z = 0.001*xy[:,0]-0.002*xy[:,1]+3
        z[-1] += 4
        plane = fit_plane(xy,z,np.full(len(z),0.02))
        self.assertEqual(plane["status"],"fit")
        np.testing.assert_allclose(plane["coefficients"][:2],[0.001,-0.002],atol=1e-9)
        self.assertFalse(plane["inliers"][-1])
        self.assertGreater(plane["all_points_rms_um"],0.9)
        self.assertGreater(plane["coefficient_sigma"][2],0)

    def test_collinear_points_and_insufficient_data(self):
        self.assertEqual(fit_plane([[0,0],[1,0],[0,1]],[0,0,0],[1]*3)["status"],"need_at_least_four_points")
        self.assertEqual(fit_plane([[i,i] for i in range(4)],[1]*4,[1]*4)["status"],"collinear_points")

    def test_centering_matrix_handles_rotation_and_sign(self):
        np.testing.assert_allclose(centering_move([10,20],[[0,0.5],[-0.5,0]]),[10,-5])
        with self.assertRaises(ValueError):
            centering_move([1,1],[[1,1],[1,1]])


class StackTests(unittest.TestCase):
    def test_offline_stack_pipeline_and_reports(self):
        centres = [(48,48),(144,48),(48,144),(144,144)]
        heights = [-0.3,0.2,0.0,0.5]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            frames = []
            for i,z in enumerate(np.arange(-3,3.01,0.5)):
                name = f"f{i}.tif"
                write_tiff(root/name, grid_image(z,centres,heights))
                frames.append({"path":name,"z_um":float(z)})
            write_json(root/"stack.json", {"objective":20,"z_units":"um","frames":frames})
            result = analyze_manifest(root/"stack.json",profile(um_per_pixel=0.5),root/"report")
            self.assertEqual(len(result["crosses"]),4)
            self.assertTrue(all(c["focus"]["accepted"] for c in result["crosses"]),result)
            np.testing.assert_allclose([c["focus"]["z_um"] for c in result["crosses"]],heights,atol=0.25)
            for name in ("heights.csv","focus_samples.csv","focus_report.png","detections.png","analysis.json"):
                self.assertTrue((root/"report"/name).is_file())
            self.assertEqual(len(list((root/"report").glob("cross_*_best.tif"))),4)

    def test_tracking_loss_rejects_focus_estimate(self):
        analyzer = StackAnalyzer(grid_image(),profile())
        for z in range(-4,5):
            analyzer.add(grid_image(z,drift=(9,0) if z < 0 else (0,0)),z)
        self.assertTrue(all(not c["focus"]["accepted"] for c in analyzer.results()["crosses"]))

    def test_manifest_requires_measured_units_and_complete_stack(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"stack.json"
            for data in ({"z_units":"nm"}, {"z_units":"um","status":"incomplete"},
                         {"z_units":"um","frames":[{"path":"missing.tif","z_um":0}]}):
                write_json(path,data)
                with self.assertRaises(ValueError):
                    load_manifest(path)

    def test_bit_depth_changes_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_tiff(root/"a.tif",grid_image())
            write_tiff(root/"b.tif",grid_image().astype(np.uint16))
            write_json(root/"stack.json",{"objective":20,"z_units":"um","frames":[
                {"path":"a.tif","z_um":0},{"path":"b.tif","z_um":1}]})
            with self.assertRaisesRegex(ValueError,"bit depth"):
                analyze_manifest(root/"stack.json",profile(),root/"report")

    def test_configuration_and_z_sampling_reject_unmeasured_values(self):
        with self.assertRaises(ValueError):
            Objective(20).validate(acquisition=True)
        for step in (0,-1,float("nan")):
            with self.assertRaises(ValueError):
                z_positions(0,1,step)
        with self.assertRaises(ValueError):
            z_positions(0,100,0.0001)
        positions = z_positions(0,1,0.3)
        self.assertEqual(positions[-1],1)
        self.assertTrue(np.allclose(np.diff(positions),np.diff(positions)[0]))
