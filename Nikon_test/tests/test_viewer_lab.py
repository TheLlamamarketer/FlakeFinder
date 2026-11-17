"""Offline checks for startup timing and jog boundaries."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from Nikon_test.calibration.camera import Frame
from Nikon_test.calibration.camera_stability import StartupStability
from Nikon_test.calibration.cli import parser
from Nikon_test.calibration.viewer_stage import jog_xy, options


class ViewerLabTests(unittest.TestCase):
    def test_startup_timing_identifies_sustained_plateau(self):
        for unstable in (False, True):
            with self.subTest(unstable=unstable), tempfile.TemporaryDirectory() as directory:
                measurement = StartupStability(6, 16)
                for second in range(6):
                    for index in range(5):
                        value = 80 if second < 2 or unstable and second == 4 else 100
                        pixels = np.full((16, 16), value, dtype=np.uint8)
                        pixels[:, :8] += 40
                        frame = Frame(pixels, dict(exposure_us=40000, gain=200, exposure_mode=2, color_format='Mono8'))
                        self.assertFalse(measurement.add(.5+second+.1*index, frame))
                self.assertTrue(measurement.add(6.5, frame))
                result = measurement.save(Path(directory), completed=True)
                self.assertEqual(result['first_frame_s'], .5)
                self.assertEqual(result['stable_from_s'], None if unstable else 2.5)

    def test_viewer_jog_requires_bounds_and_z_command_scale(self):
        command = parser()
        self.assertIsNone(options(command.parse_args(['view'])))
        read_only = options(command.parse_args(['view', '--xyz']))
        self.assertIsNone(read_only['xy_bounds'])
        self.assertIsNone(read_only['z_bounds'])
        for args in (['--allow-jog'], ['--allow-jog', '--z-bounds', '77', '80']):
            with self.assertRaises(ValueError):
                options(command.parse_args(['view', *args]))

    def test_xy_jog_moves_one_axis_and_checks_both_bounds(self):
        position = [55., 27.]
        port = Mock()

        def write(data):
            command, x, y = data.decode().split()
            self.assertEqual(command, 'mor')
            position[0] += float(x)
            position[1] += float(y)

        port.write.side_effect = write
        controller = SimpleNamespace(position_native=position.copy, serial=port)
        bounds = [54.99, 55.02, 26.99, 27.01]
        with self.assertRaises(ValueError):
            jog_xy(controller, 1, .02, bounds)
        port.write.assert_not_called()
        self.assertEqual(jog_xy(controller, 0, .01, bounds)[2], [55.01, 27.])
        port.write.assert_called_once_with(b'mor 0.010000000 0.000000000\r\n')
