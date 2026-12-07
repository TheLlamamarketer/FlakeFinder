"""Offline checks for startup timing and jog boundaries."""

from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from flakefinder.hardware.camera import Frame
from flakefinder.hardware.camera_stability import StartupStability
from flakefinder.diagnostics.cli import parser
from flakefinder.hardware.nikon_dispatch import FocusDispatch
from flakefinder.ui.viewer_stage import StageMonitor, jog_xy, objective_route, options, switch_objective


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

    def test_viewer_jog_requires_bounds_and_rejects_a_custom_z_scale(self):
        command = parser()
        self.assertIsNone(options(command.parse_args(['view'])))
        read_only = options(command.parse_args(['view', '--xyz']))
        self.assertIsNone(read_only['xy_bounds'])
        self.assertIsNone(read_only['z_bounds'])
        with self.assertRaises(ValueError):
            options(command.parse_args(['view', '--allow-jog']))
        with self.assertRaises(SystemExit):
            command.parse_args(['view', '--z-command-units-per-um', '10'])

    def test_default_qt_z_controls_wait_for_bounds_and_launch_bounds_enable_z(self):
        command = parser()
        initial = options(command.parse_args(['view']), default_z=True)
        self.assertTrue(initial['default_z'])
        self.assertIsNone(initial['z_bounds'])
        self.assertTrue(initial['read_xy'])
        self.assertTrue(initial['read_rotation'])
        self.assertTrue(initial['objective_switch'])
        configured = options(command.parse_args([
            'view', '--z-bounds', '60', '120',
        ]))
        self.assertEqual(configured['z_bounds'], [60, 120])
        self.assertEqual(configured['scale'], 20)
        self.assertIsNone(configured['xy_bounds'])

    def test_objective_selection_opts_in_and_requires_qt(self):
        command = parser()
        self.assertTrue(options(command.parse_args(['view', '--allow-objective-switch']))['objective_switch'])
        with self.assertRaises(ValueError):
            options(command.parse_args(['view', '--backend', 'opencv', '--allow-objective-switch']))

    def test_objective_switch_checks_interlock_and_reads_final_z(self):
        heights = Mock(side_effect=[677.1, 667.1, 667.1])
        z = SimpleNamespace(position=heights, owner=SimpleNamespace(IsLocked=0))
        nose = SimpleNamespace(Position=1, IsMounted=1, IsInterlockEnabled=0,
                               IsNosepieceControlError=0, LowerLimit=1, UpperLimit=5,
                               _Device=SimpleNamespace(Connected=1))
        with self.assertRaisesRegex(RuntimeError, 'interlock'):
            switch_objective(nose, SimpleNamespace(position=lambda:677.1, owner=z.owner),
                             {1:5,2:10}, 1,2,677.1)
        self.assertEqual(nose.Position,1)
        nose.IsInterlockEnabled = 1
        with patch('flakefinder.ui.viewer_stage.time.monotonic', side_effect=[0,0,.1,.6,.7]), patch(
            'flakefinder.ui.viewer_stage.time.sleep'
        ):
            result = switch_objective(nose,z,{1:5,2:10},1,2,677.1)
        self.assertEqual(nose.Position,2)
        self.assertEqual((result['initial_z_um'],result['final_z_um']), (677.1,667.1))

    def test_objective_routes_skip_100x_unless_it_is_an_endpoint(self):
        slots = {1:5, 2:10, 3:20, 4:50, 5:100}
        self.assertEqual(objective_route(slots, 4, 1, 1, 5), [3, 2, 1])
        self.assertEqual(objective_route(slots, 1, 4, 1, 5), [2, 3, 4])
        self.assertEqual(objective_route(slots, 5, 1, 1, 5), [1])
        self.assertEqual(objective_route(slots, 1, 5, 1, 5), [5])
        with self.assertRaises(ValueError):
            objective_route({1:5, 2:10, 4:50, 5:100}, 4, 1, 1, 5)

    def test_z_controls_reject_a_start_outside_the_viewer_bounds(self):
        context = Mock()
        context.Pipe.return_value = (Mock(), Mock())
        monitor = StageMonitor(context, {'z_bounds': [60, 120]}, Mock())
        monitor.latest = {'z': 181.3, 'motion_fault': False,
                          'sampled_monotonic_s': time.monotonic()}
        self.assertFalse(monitor.ready('z'))
        self.assertIn('outside 60', monitor.z_bounds_notice())
        monitor.jog_to_z(75.4, camera_live=True)
        self.assertIsNone(monitor.queued_jog)

        monitor.latest['z'] = 80
        self.assertTrue(monitor.ready('z'))
        self.assertIsNone(monitor.z_bounds_notice())
        monitor.jog_to_z(75.4, camera_live=True)
        self.assertEqual(monitor.queued_jog, ('z_target', 75.4))

    def test_nikon_position_unwraps_the_scalar_com_property(self):
        drive = Mock()
        drive.Position.return_value = 641.2
        with patch.dict("sys.modules", pythoncom=SimpleNamespace(DISPATCH_METHOD=1)):
            focus = FocusDispatch(drive)
        self.assertEqual(focus.position(), 641.2)
        drive.Position.assert_called_once_with()
        drive._oleobj_.Invoke.assert_not_called()

    def test_rotation_readiness_explains_native_degrees_and_accepts_a_target_without_launch_bounds(self):
        context = Mock()
        context.Pipe.return_value = (Mock(), Mock())
        monitor = StageMonitor(context, {'rotation_bounds': None}, Mock())
        monitor.latest = dict(rotation_deg=None, rotation_native=71.5979,
                              rotary_dim_code=2, z=624., xy=[42., 28.], errors={},
                              motion_fault=False, sampled_monotonic_s=time.monotonic())
        self.assertFalse(monitor.ready('rotation'))
        self.assertIn('71.5979 native (dim 2)', monitor.rotation_notice())
        self.assertFalse(monitor.queue_move('rotation', (72., [42., 28., 71.5979], 624., 3), True))

        monitor.config['lab_native_rotation'] = True
        self.assertTrue(monitor.ready('rotation'))
        monitor.latest['rotation_native'] = 361.
        self.assertIn('outside', monitor.rotation_notice())
        monitor.latest.update(rotary_dim_code=3, rotation_deg=71.5979)
        self.assertTrue(monitor.queue_move('rotation', (72., [42., 28., 71.5979], 624., 3), True))

    def test_xy_jog_moves_one_axis_and_checks_both_bounds(self):
        position = [55., 27.]
        port = Mock()

        def write(data):
            command, x, y = data.decode().split()
            self.assertEqual(command, 'mor')
            position[0] += float(x)
            position[1] += float(y)
            return len(data)

        port.write.side_effect = write
        controller = SimpleNamespace(position_native=position.copy, serial=port)
        bounds = [54.99, 55.02, 26.99, 27.01]
        with self.assertRaises(ValueError):
            jog_xy(controller, 1, .02, bounds)
        port.write.assert_not_called()
        self.assertEqual(jog_xy(controller, 0, .01, bounds)[2], [55.01, 27.])
        port.write.assert_called_once_with(b'mor 0.010000000 0.000000000\r\n')
