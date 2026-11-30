from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from Nikon_test.calibration.acquisition import capture_stack, calibrate_site, validate_sweep, calibrate_plan
from Nikon_test.calibration.camera import ConstantSettings
from Nikon_test.calibration.cli import main
from Nikon_test.calibration.motion import NikonZ, TangoXY, make_plan, wait_at
from Nikon_test.tests.fixtures import FakeCamera, FakeZ, profile, settings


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
        with patch("Nikon_test.calibration.motion.TangoXY", return_value=stage), patch(
            "Nikon_test.calibration.viewer_stage.verify_tango_port"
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

    def test_sweep_rejects_limits_resolution_and_backlash_overrun(self):
        z = FakeZ()
        for positions in ([-21,0,1],[0,0.01,0.02],[1,0,-1]):
            with self.assertRaises(ValueError):
                validate_sweep(z,positions)
        z.settings.backlash_um = 1
        with self.assertRaises(ValueError):
            validate_sweep(z,[-20,-19,-18])
        self.assertEqual(z.moves,[])

    def test_measured_plan_preserves_rotation_and_serpentine_order(self):
        plan = make_plan([10,20],[200,10],[-10,200],2,3,1)
        self.assertEqual([s["column"] for s in plan["sites"]],[0,1,2,2,1,0])
        self.assertEqual([plan["sites"][3][k] for k in ("x_um","y_um")],[400,240])
        with self.assertRaises(ValueError):
            make_plan([0,0],[1,0],[2,0],2,2,1)


class AcquisitionTests(unittest.TestCase):
    def test_fine_resolution_failure_is_detected_before_coarse_motion(self):
        z = FakeZ()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                calibrate_site(FakeCamera(z),z,profile(fine_step_um=0.01),Path(folder)/"site")
        self.assertEqual(z.moves,[])

    def test_disk_failure_aborts_without_more_motion(self):
        z = FakeZ()
        with tempfile.TemporaryDirectory() as folder:
            with patch("Nikon_test.calibration.acquisition.write_tiff",side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError,"disk full"):
                    capture_stack(FakeCamera(z),z,profile(),[-1,0,1],1,1,folder)
            self.assertTrue(z.aborted)
            self.assertEqual(z.moves,[-1])
            self.assertTrue((Path(folder)/"failure.json").exists())

    def test_debug_stack_records_readback_and_lossless_images(self):
        z = FakeZ()
        with tempfile.TemporaryDirectory() as folder:
            result = capture_stack(FakeCamera(z),z,profile(),[-1,0,1],2,1,folder)
            self.assertEqual(result["status"],"complete")
            self.assertEqual([f["z_um"] for f in result["frames"]],[-1,-1,0,0,1,1])
            self.assertEqual(len(list(Path(folder).glob("*.tif"))),6)
            self.assertEqual(z.moves,[-1,0,1])

    def test_stack_failure_keeps_partial_manifest_and_aborts_without_return_move(self):
        z = FakeZ()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(TimeoutError):
                capture_stack(FakeCamera(z,fail_at=3),z,profile(),[-1,0,1],1,1,folder)
            manifest = json.loads((Path(folder)/"stack.json").read_text())
            self.assertEqual(manifest["status"],"incomplete")
            self.assertEqual(len(manifest["frames"]),1)
            self.assertTrue(z.aborted)
            self.assertEqual(z.moves,[-1,0])

    def test_coarse_fine_verification_saves_only_selected_images_by_default(self):
        z = FakeZ()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"site"
            result = calibrate_site(FakeCamera(z),z,profile(),path,repeats=2)
            self.assertEqual(result["status"],"accepted",result)
            self.assertAlmostEqual(result["focus"]["z_um"],0.3,delta=0.2)
            self.assertTrue((path/"focused.tif").is_file())
            self.assertFalse(list(path.glob("fine_*.tif")))
            self.assertEqual(len(list(path.glob("*.tif"))),2)
            self.assertGreaterEqual(result["verification_ratio"],0.8)

    def test_missing_cross_does_not_move_z(self):
        z = FakeZ()
        with tempfile.TemporaryDirectory() as folder:
            result = calibrate_site(FakeCamera(z,empty=True),z,profile(),Path(folder)/"site")
            self.assertEqual(result["status"],"skipped")
            self.assertEqual(z.moves,[])

    def test_automatic_exposure_fails_before_movement(self):
        z, camera = FakeZ(), FakeCamera(FakeZ())
        get = camera.next_frame
        def automatic(timeout):
            frame = get(timeout)
            frame.metadata["exposure_mode"] = 0
            return frame
        camera.next_frame = automatic
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(RuntimeError,"manual exposure"):
                capture_stack(camera,z,profile(),[-1,0,1],1,1,folder)
        self.assertEqual(z.moves,[])

    def test_multi_site_run_skips_missing_crosses(self):
        z = FakeZ()
        class XY:
            def __init__(self):
                self.value = [0,0]
            def check_target(self,xy):
                pass
            def move_um(self,xy):
                self.value = xy
            def position_um(self):
                return self.value
        xy = XY()
        objective = profile(pixel_to_stage_um=[[0.1,0],[0,0.1]])
        plan = make_plan([0,0],[200,0],[0,200],1,2,0)
        with tempfile.TemporaryDirectory() as folder:
            result = calibrate_plan(FakeCamera(z,empty=True),z,xy,objective,plan,folder,repeats=1)
            self.assertEqual(result["status"],"complete")
            self.assertEqual([s["status"] for s in result["sites"]],["skipped","skipped"])
            self.assertTrue((Path(folder)/"height_map.png").is_file())

    def test_cli_motion_gate_before_hardware_import(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder)/"config.json"
            main(["init-config",str(config)])
            with patch("Nikon_test.calibration.camera.NikonCamera", side_effect=AssertionError("hardware opened")):
                args = ["focus","--config",str(config),"--objective","20","--output",str(Path(folder)/"out")]
                with self.assertRaises(PermissionError):
                    main(args)
                with self.assertRaisesRegex(ValueError, "Nikon_test.friday stack"):
                    main([*args, "--allow-motion"])
            self.assertFalse((Path(folder)/"out").exists())
