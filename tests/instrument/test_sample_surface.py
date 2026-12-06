"""Offline checks for the supervised surface protocol and its evidence."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from flakefinder.workflows.focus_experiment import save_png
from flakefinder.imaging.images import write_json
from flakefinder.analysis.autofocus_benchmark import read_map_crops
from flakefinder.workflows import sample_surface as surface


def checked_plan(root):
    plan = surface.draft()
    plan.update(mounting_id="synthetic", starting_xy_mm=[4., 4.], starting_z_um=5.)
    plan["recipe"].update(template="cross.png", pixel_to_stage_um=[[.1, 0.], [0., .1]],
                          origin_mm=[4., 4.], column_neighbor_mm=[4.2, 4.],
                          row_neighbor_mm=[4., 4.2], xy_bounds_mm=[[-1., 9.], [-1., 9.]],
                          z_bounds_um=[1., 10.])
    corners = dict(top_left=[0., 0.], top_right=[8., 0.], bottom_right=[8., 8.], bottom_left=[0., 8.])
    for name, xy in dict(corners, center=[4., 4.], top_mid=[4., .6],
                         right_interior=[6., 4.], bottom_mid=[4., 7.4]).items():
        plan["landmarks"][name].update(xy_mm=xy, seed_z_um=5., observation=f"fixture:{name}")
    pixels = np.zeros((32, 32, 3), np.uint8)
    pixels[12:20, 4:28] = 160
    save_png(root/"cross.png", pixels)
    return plan


class SurfaceTest(unittest.TestCase):
    def test_fresh_envelope_and_full_bottom_left_window(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            plan = checked_plan(root)
            path = root/"plan.json"
            write_json(path, plan)
            _, _, radius, taught = surface.load_plan(path)
            self.assertAlmostEqual(radius, 80.)
            self.assertEqual(len(surface.ROUTE), 10)
            self.assertEqual(taught["bottom_left"][2][::10], [2., 8.])
            plan["recipe"]["z_bounds_um"] = [3., 10.]
            write_json(path, plan)
            with self.assertRaisesRegex(ValueError, "bottom_left.*clipped"):
                surface.load_plan(path)

    def test_no_capture_without_approval_or_on_another_host(self):
        with patch.object(surface, "devices") as hardware, patch("sys.stderr"):
            with self.assertRaises(SystemExit):
                surface.main(["capture", "missing.json"])
            hardware.assert_not_called()
        with TemporaryDirectory() as folder:
            path = Path(folder)/"plan.json"
            write_json(path, checked_plan(path.parent))
            with patch.object(surface, "devices") as hardware, patch("sys.stderr"), \
                    patch.object(surface.socket, "gethostname", return_value="HOME"), patch("builtins.print"):
                with self.assertRaises(SystemExit):
                    surface.main(["capture", str(path), "--approve-motion"])
                hardware.assert_not_called()

    def test_heldout_prediction_remains_independent_of_its_observed_height(self):
        labels = dict(top_left=(0, 0), top_right=(8, 0), bottom_right=(8, 8), bottom_left=(0, 8))
        visits = {}
        for label, (x, y) in labels.items():
            z = 5 + .2*x + .3*y + (1 if label == "bottom_left" else 0)
            visits[label] = dict(status="accepted", cross_xy_um=[1000*x, 1000*y], height_um=z,
                                 direction_gap_um=.07)
        first = surface.fit_plane(visits, surface.TRAIN3)
        second = surface.fit_plane(visits, surface.TRAIN4)
        self.assertAlmostEqual(surface.predict(first, [0, 8]), 7.4)
        self.assertAlmostEqual(surface.predict(second, [4, 4]), 7.25)
        visits["bottom_left"]["direction_gap_um"] = .21
        self.assertIsNone(surface.fit_plane(visits, surface.TRAIN4))

    def test_prediction_approaches_upwards_and_skips_outside_bounds(self):
        point = dict(status="accepted", direction_gap_um=.07, image_z_um=4.5, predictions={
            "plane3": {"z_um": 4.01}, "plane4": {"z_um": 4.02}, "outside": {"z_um": 1.05},
        })
        moves = []
        scan = SimpleNamespace(site=point, move_z=moves.append)
        pair = [{"log": 1., "tenengrad": 2.}]
        with patch.object(surface, "optical_pair", return_value=pair) as capture:
            surface.predicted_pairs(scan, [1., 10.])
        self.assertEqual(moves, [4.3, 4.5, 3.8, 4.])
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(point["predictions"]["plane4"]["log_ratio"], 1.)
        self.assertEqual(point["predictions"]["outside"]["quality_status"], "outside_approved_z_or_approach")

    def test_rgb_export_can_be_replayed_with_per_frame_z_and_exposure(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            write_json(out/"run.json", {"initial_camera": {"exposure_us": 60_000}})
            row = dict(site="synthetic", phase="forward", target_um=5., z_um=5., frame_number=1, log_energy=2.,
                       roi_x=1184, roi_y=768, roi_w=512, roi_h=512, metadata={"exposure_us": 60_000, "gain": 200})
            surface.export_crops(out, [(row, np.zeros((512, 512, 3), np.uint8))])
            frame, = read_map_crops(out/"cross_crops.json", "fixture")
            self.assertEqual((frame.z, frame.exposure, frame.exposure_source), (5., 60_000, "frame"))


if __name__ == "__main__":
    unittest.main()
