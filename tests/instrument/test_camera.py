import ctypes as C
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import tifffile

from flakefinder.hardware import probing as abi
from flakefinder.hardware.camera import ConstantSettings, NikonCamera, decode, manual_exposure_us
from flakefinder.imaging.images import read_image, write_tiff
from tests.instrument.fixtures import FakeSDK, raw_frame


class CameraTests(unittest.TestCase):
    def tearDown(self):
        abi.ACTIVE_CALLBACKS.clear()

    def test_stream_sequence_and_distinct_frames(self):
        sdk = FakeSDK()
        with NikonCamera(sdk=sdk) as camera:
            a, b = camera.next_frame(), camera.next_frame()
            self.assertEqual((a.metadata["frame_number"], b.metadata["frame_number"]), (1,2))
            self.assertEqual(a.pixels.tolist(), [[[2,1,0],[5,4,3]]])
            self.assertIn(42, abi.ACTIVE_CALLBACKS)
        self.assertEqual(sdk.calls[-3:], ["CAM_CMD_STOP_FRAMETRANSFER", "close", "close_devices"])
        self.assertNotIn(42, abi.ACTIVE_CALLBACKS)

    def test_no_simulator_fallback(self):
        for sdk, index in [(FakeSDK(device_types=(6,)), None), (FakeSDK(), 1),
                           (FakeSDK(device_types=(5,5)), None), (FakeSDK(device_types=()), None)]:
            with self.subTest(index=index), self.assertRaisesRegex(RuntimeError, "physical"):
                with NikonCamera(sdk=sdk, index=index):
                    pass
            self.assertEqual(sdk.calls[-1], "close_devices")
            self.assertNotIn("open", sdk.calls)

    def test_timeout_and_transfer_error_cleanup(self):
        for error in (None, 8, 9):
            sdk = FakeSDK(send_frames=False)
            with self.subTest(error=error), self.assertRaises((TimeoutError, RuntimeError)):
                with NikonCamera(sdk=sdk) as camera:
                    camera.last_frame = {"exposure_us": 40_000}
                    if error is not None:
                        sdk.event(error)
                    camera.next_frame(0.01)
            self.assertEqual(sdk.calls[-1], "close_devices")

    def test_partial_start_get_and_registration_failures_close(self):
        for failure in ("CAM_CMD_START_FRAMETRANSFER", "get", "callback", "open", "CAM_CMD_GET_FRAMESIZE"):
            sdk = FakeSDK(fail={failure: -9})
            with self.subTest(failure=failure), self.assertRaises(RuntimeError):
                with NikonCamera(sdk=sdk) as camera:
                    camera.next_frame()
            self.assertIn("close", sdk.calls)
            self.assertEqual(sdk.calls[-1], "close_devices")
            if failure == "CAM_CMD_START_FRAMETRANSFER":
                self.assertIn("CAM_CMD_STOP_FRAMETRANSFER", sdk.calls)

    def test_cleanup_failure_still_releases_device_list(self):
        sdk = FakeSDK(fail={"CAM_CMD_STOP_FRAMETRANSFER": -9})
        with self.assertRaisesRegex(RuntimeError, "cleanup"):
            with NikonCamera(sdk=sdk):
                pass
        self.assertEqual(sdk.calls[-2:], ["close", "close_devices"])

    def test_close_failure_keeps_callback_pinned(self):
        sdk = FakeSDK(fail={"close": -9})
        with self.assertRaises(RuntimeError):
            with NikonCamera(sdk=sdk):
                pass
        self.assertIn(42, abi.ACTIVE_CALLBACKS)

    def test_keyboard_interrupt_closes_stream(self):
        sdk = FakeSDK()
        with self.assertRaises(KeyboardInterrupt):
            with NikonCamera(sdk=sdk):
                raise KeyboardInterrupt
        self.assertEqual(sdk.calls[-1], "close_devices")

    def test_invalid_metadata_is_rejected(self):
        device = abi.Device()
        device.serial = 123
        raw, count = raw_frame()
        for offset, replacement in [(count+64, 1), (count+84, 0), (count+66, 99), (count+92, 0)]:
            damaged = bytearray(raw)
            damaged[offset] = replacement
            with self.subTest(offset=offset), self.assertRaises(RuntimeError):
                decode(damaged, count, len(raw), device)
        with self.assertRaises(RuntimeError):
            decode(raw[:-1], count, len(raw), device)

    def test_16bit_and_rgb_tiff_preserve_every_value(self):
        device = abi.Device()
        device.serial = 123
        with tempfile.TemporaryDirectory() as folder:
            for color in (1,3,4,5):
                raw, count = raw_frame(color=color)
                frame = decode(raw, count, len(raw), device)
                path = Path(folder)/f"{color}.tif"
                write_tiff(path, frame.pixels)
                np.testing.assert_array_equal(read_image(path), frame.pixels)
                with tifffile.TiffFile(path) as tif:
                    self.assertEqual(tif.pages[0].compression, 1)
                with self.assertRaises(FileExistsError):
                    write_tiff(path, frame.pixels)
        for color in (2,6):
            raw, count = raw_frame(color=color)
            with self.assertRaisesRegex(RuntimeError, "Unsupported"):
                decode(raw, count, len(raw), device)

    def test_settings_guard_rejects_auto_exposure_and_changes(self):
        device = abi.Device()
        device.serial = 123
        raw, count = raw_frame()
        frame = decode(raw, count, len(raw), device)
        guard = ConstantSettings()
        guard.check(frame)
        frame.metadata["gain"] += 1
        with self.assertRaisesRegex(RuntimeError, "changed"):
            guard.check(frame)
        frame.metadata["exposure_mode"] = 0
        with self.assertRaisesRegex(RuntimeError, "manual exposure"):
            ConstantSettings().check(frame)

    def test_invalid_timeout_and_buffer_count(self):
        for value in (0,129):
            with self.assertRaises(ValueError):
                NikonCamera(buffers=value)
        with NikonCamera(sdk=FakeSDK()) as camera:
            for timeout in (0, -1, float("nan")):
                with self.assertRaises(ValueError):
                    camera.next_frame(timeout)

    def test_discovery_failure_releases_partial_device_list(self):
        sdk = FakeSDK(fail={"open_devices": -9})
        with self.assertRaises(RuntimeError):
            with NikonCamera(sdk=sdk):
                pass
        self.assertEqual(sdk.calls, ["open_devices", "close_devices"])

    def test_duplicate_frames_timeout_instead_of_becoming_measurements(self):
        class FrozenSDK(FakeSDK):
            def CAM_GetImage(self, *args):
                self.number = 0
                return super().CAM_GetImage(*args)
        with NikonCamera(sdk=FrozenSDK()) as camera:
            camera.next_frame()
            with self.assertRaises(TimeoutError):
                camera.next_frame(0.01)

    def test_transfer_error_during_get_does_not_return_corrupt_frame(self):
        class LateErrorSDK(FakeSDK):
            def CAM_GetImage(self, *args):
                code = super().CAM_GetImage(*args)
                self.event(8)
                return code
        with NikonCamera(sdk=LateErrorSDK()) as camera:
            with self.assertRaisesRegex(RuntimeError, "transfer error"):
                camera.next_frame()

    def test_frame_number_wrap_is_a_distinct_frame(self):
        class WrappingSDK(FakeSDK):
            def CAM_GetImage(self, *args):
                if self.number == 65535:
                    self.number = -1
                return super().CAM_GetImage(*args)
        sdk = WrappingSDK()
        sdk.number = 65534
        with NikonCamera(sdk=sdk) as camera:
            self.assertEqual(camera.next_frame().metadata["frame_number"], 65535)
            self.assertEqual(camera.next_frame().metadata["frame_number"], 0)

    def test_fresh_frame_uses_three_new_completions_after_guard(self):
        from tests.instrument.fixtures import FakeCamera, FakeZ
        camera = NikonCamera()
        camera.last_frame = {"exposure_us": 1000, "shutter_delay_us": 200}
        dummy = FakeCamera(FakeZ()).next_frame()
        with patch.object(camera, "_read_frame", return_value=dummy) as get, patch("time.sleep") as sleep:
            camera.fresh_frame(2)
            self.assertEqual(get.call_count, 3)
            sleep.assert_called_once_with(0.0022)

    def test_long_exposure_budget_covers_startup_and_both_transition_directions(self):
        camera = NikonCamera()
        self.assertEqual(manual_exposure_us(30_000), 30_000_000)
        with self.assertRaises(ValueError):
            manual_exposure_us(30_001)
        with patch.object(camera, "_set_integer_features"), patch("time.monotonic", return_value=100):
            with patch.object(camera, "_read_frame") as read:
                camera.next_frame(10)
                read.assert_called_once_with(132)
            for previous, requested in ((40_000, 30_000_000), (30_000_000, 40_000)):
                with self.subTest(previous=previous, requested=requested):
                    camera.pending_exposure = ()
                    camera.last_frame = {"exposure_us": previous, "shutter_delay_us": 25_000}
                    camera.set_exposure(requested)
                    with patch.object(camera, "_read_frame") as read, patch("time.sleep") as sleep:
                        camera.fresh_frame(10)
                        sleep.assert_called_once_with(60.025)
                        self.assertEqual(read.call_count, 3)
                        self.assertAlmostEqual(read.call_args.args[0], 252.025)

    def test_threaded_preview_uses_same_guard_and_budgets_for_in_flight_frame(self):
        from types import SimpleNamespace

        from flakefinder.ui.map_preview import MapPreview

        preview = MapPreview(show=False)
        preview.latest = SimpleNamespace(metadata={"exposure_us": 30_000_000, "shutter_delay_us": 25_000})
        with (patch("time.monotonic", return_value=100), patch("flakefinder.ui.map_preview.monotonic", return_value=100),
              patch.object(preview, "_wait", return_value=preview.latest) as read,
              patch.object(preview.stopped, "wait") as guard):
            self.assertIs(preview.fresh_frame(10), preview.latest)
            self.assertEqual([call.args[0] for call in read.call_args_list], [1, 4])
            self.assertAlmostEqual(read.call_args_list[0].args[1], 132.025)
            self.assertAlmostEqual(read.call_args_list[1].args[1], 282.025)
            guard.assert_called_once_with(60.025)
