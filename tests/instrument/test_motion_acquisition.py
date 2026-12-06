from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from flakefinder.diagnostics.cli import main
from unittest.mock import Mock, patch

import numpy as np

from flakefinder.hardware.camera import ConstantSettings
from flakefinder.hardware.motion import NikonZ, TangoXY, make_plan, wait_at
from tests.instrument.fixtures import FakeCamera, FakeZ, profile, settings


class MotionTests(unittest.TestCase):
    def test_unknown_mount_status_refused(self):
        for value in (-1,0,None):
            with self.subTest(status=value), self.assertRaisesRegex(RuntimeError,"confirmed mounted"):
                with NikonZ(settings(),drive=SimpleNamespace(IsMounted=value)):
                    pass

    def test_z_property_units_and_quantization(self):
        drive = SimpleNamespace(IsMounted=True,Unit="um",Position=10.,AbortZ=lambda: None)
        calls = []
        def move(raw):
            calls.append(raw)
            drive.Position += raw/20
        drive.MoveRelative = move
        with NikonZ(settings(),True,drive) as z:
            self.assertEqual(z.position_um(),10)
            self.assertEqual(z.move_um(1.23),1.25)
        self.assertEqual(calls,[-175])

    def test_no_motion_without_opt_in_and_no_motion_outside_limits(self):
        drive = SimpleNamespace(Position=0,IsMounted=True,MoveRelative=lambda _: self.fail("Unexpected movement"))
        z = NikonZ(settings(),drive=drive)
        with self.assertRaises(PermissionError):
            z.move_um(1)
        z.allow_motion = True
        for value in (100,float("nan")):
            with self.assertRaises(ValueError):
                z.move_um(value)

    def test_z_timeout_aborts(self):
        aborted = []
        drive = SimpleNamespace(Position=0,IsMounted=True,MoveRelative=lambda _: None,
                                AbortZ=lambda: aborted.append(True))
        with self.assertRaises(TimeoutError):
            NikonZ(settings(),True,drive).move_um(1)
        self.assertEqual(aborted,[True])

    def test_readback_nan_and_unsettled_motion_rejected(self):
        with self.assertRaises(RuntimeError):
            wait_at(lambda: float("nan"),1,0.1,1,0)
        with self.assertRaises(TimeoutError):
            wait_at(lambda: 0,1,0.1,0.01,0)

    def test_tango_native_units_and_exact_command(self):
        class Serial:
            def __init__(self):
                self.commands = []
            def reset_input_buffer(self):
                pass
            def write(self,cmd):
                self.commands.append(cmd)
                return len(cmd)
            def read_until(self,ending):
                return b"0.100000 0.200000 0\r"
            def close(self):
                pass
        serial = Serial()
        with TangoXY(settings(),True,serial) as xy:
            self.assertEqual(xy.position_um(),[100,200])
            self.assertEqual(xy.move_um([100,200]),[100,200])
        self.assertIn(b"moa 0.100000000 0.200000000\r\n",serial.commands)
        self.assertTrue(all(b"!pos" not in c for c in serial.commands))

    def test_tango_position_consumes_successful_move_completion(self):
        serial = Mock()
        serial.read_until.side_effect = [b"@@@-.\r", b"42.7968 29.5811 190.5\r"]
        tango = TangoXY(settings(), True, serial)
        self.assertEqual(tango.axes_native(3), [42.7968, 29.5811, 190.5])
        serial.write.assert_called_once_with(b"?pos\r\n")

    def test_tango_survey_issues_only_documented_queries(self):
        serial = Mock()
        serial.read_until.side_effect = [
            b"TANGO-DT-S, Version 1.57, Apr 17 2012, 12:12:02\r",
            b"2 9 2\r", b"@@@-.-\r", b"43.5 22.1 74.3251\r",
        ]
        result = TangoXY(settings(),serial_port=serial).status_snapshot()
        self.assertEqual(result["axis_unit_codes"],[2,9,2])
        self.assertEqual(result["rotary_interpretation"],"controller native")
        self.assertEqual(result["xyz_native"],[43.5,22.1,74.3251])
        self.assertEqual([call.args[0] for call in serial.write.call_args_list],
                         [b"?version\r\n",b"?dim\r\n",b"?statusaxis\r\n",b"?pos\r\n"])

    def test_tango_position_stops_on_fault_or_missing_position(self):
        for replies in ([b"E@@-.\r"], [b"@@@-.\r", b""], [b"42.7968 29.5811"]):
            with self.subTest(replies=replies):
                serial = Mock()
                serial.read_until.side_effect = replies
                with self.assertRaisesRegex(RuntimeError, "Invalid Tango position response"):
                    TangoXY(settings(), True, serial).position_native()
                self.assertEqual(serial.read_until.call_count, len(replies))
                serial.write.assert_called_once_with(b"?pos\r\n")

    def test_tango_rotation_uses_only_rotary_axis(self):
        serial = Mock()
        serial.write.side_effect = len
        serial.read_until.side_effect = [
            b"2 2 3\r", b"43.5 22.1 10\r", b"@@@-.-\r",
            b"@@M-.-\r", b"43.5 22.1 11\r", b"@@@-.-\r", b"43.5 22.1 12\r",
        ]
        xy = TangoXY(settings(), True, serial)
        self.assertEqual(xy.rotate_deg(12, (9, 13)), ([43.5, 22.1, 10.], [43.5, 22.1, 12.]))
        moves = [cmd.args[0] for cmd in serial.write.call_args_list if not cmd.args[0].startswith(b"?")]
        self.assertEqual(moves, [b"moa z 12.000000000\r\n"])

    def test_tango_native_rotation_uses_existing_third_axis_command(self):
        serial = Mock()
        serial.write.side_effect = len
        serial.read_until.side_effect = [
            b"2 2 2\r", b"43.5 22.1 74.3251\r", b"JJJ-.-\r",
            b"JJJ-.-\r", b"43.5 22.1 75\r",
        ]
        xy = TangoXY(settings(), True, serial)
        expected = [43.5, 22.1, 74.3251]
        self.assertEqual(xy.rotate_native(75, (74.3251, 75), expected=expected),
                         (expected, [43.5, 22.1, 75.]))
        self.assertIn(b"moa z 75.000000000\r\n", [cmd.args[0] for cmd in serial.write.call_args_list])

    def test_tango_rotation_requires_degree_mode_and_approval(self):
        serial = Mock()
        xy = TangoXY(settings(), False, serial)
        with self.assertRaises(PermissionError):
            xy.rotate_deg(12, (9, 13))
        serial.write.assert_not_called()
        xy.allow_motion = True
        with self.assertRaises(ValueError):
            xy.rotate_deg(14, (9, 13))
        serial.write.assert_not_called()
        serial.read_until.return_value = b"2 2 2\r"
        with self.assertRaisesRegex(RuntimeError, "degree units"):
            xy.rotate_deg(12, (9, 13))
        serial.write.assert_called_once_with(b"?dim\r\n")
        with self.assertRaisesRegex(ValueError, "confirm-clearance"):
            main(["rotate-stage", "--target-deg", "12", "--rotation-bounds", "9", "13"])

    def test_rotary_readback_reports_native_mode_without_sending_a_move(self):
        serial = Mock()
        serial.read_until.side_effect = [b"2 2 2\r", b"43.5 22.1 71.5979\r"]
        stage = TangoXY(settings(), False, serial)
        output = StringIO()
        with patch("flakefinder.hardware.motion.TangoXY", return_value=stage), patch(
            "flakefinder.ui.viewer_stage.verify_tango_port"
        ), redirect_stdout(output):
            self.assertEqual(main(["rotate-stage", "--xy-port", "COM7"]), 0)
        row = json.loads(output.getvalue())
        self.assertEqual(row["rotary_dim_code"], 2)
        self.assertEqual(row["initial_rotation_native"], 71.5979)
        self.assertNotIn("initial_rotation_deg", row)
        self.assertEqual([call.args[0] for call in serial.write.call_args_list], [b"?dim\r\n", b"?pos\r\n"])

    def test_tango_rotation_aborts_on_unexpected_motion(self):
        serial = Mock()
        serial.write.side_effect = len
        serial.read_until.side_effect = [
            b"2 2 3\r", b"43.5 22.1 10\r", b"@@@-.-\r", b"M@M-.-\r",
        ]
        with self.assertRaisesRegex(RuntimeError, "XY is not confirmed stationary"):
            TangoXY(settings(), True, serial).rotate_deg(12, (9, 13))
        self.assertEqual(serial.write.call_args.args[0], b"a z\r\n")


    def test_measured_plan_preserves_rotation_and_serpentine_order(self):
        plan = make_plan([10,20],[200,10],[-10,200],2,3,1)
        self.assertEqual([s["column"] for s in plan["sites"]],[0,1,2,2,1,0])
        self.assertEqual([plan["sites"][3][k] for k in ("x_um","y_um")],[400,240])
        with self.assertRaises(ValueError):
            make_plan([0,0],[1,0],[2,0],2,2,1)
