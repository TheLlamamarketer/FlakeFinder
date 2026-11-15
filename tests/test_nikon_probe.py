"""Offline checks for Nikon SDK frame handling; no DLL or camera required."""

import ctypes as C
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from Nikon_test import probing


class FakeSDK:
    def __init__(self, send_frame=True):
        self.send_frame = send_frame
        self.commands = []
        self.callback = None

    def CAM_SetEventCallback(self, handle, callback, unused):
        self.callback = callback
        return 0

    def CAM_Command(self, handle, command, parameter):
        self.commands.append(command)
        if command == "CAM_CMD_GET_FRAMESIZE":
            size = C.cast(parameter, C.POINTER(probing.FrameSize)).contents
            size.size = 262
            size.interval = 100
        elif command == "CAM_CMD_START_FRAMETRANSFER" and self.send_frame:
            event = probing.Event()
            event.type = 0
            self.callback(handle, C.pointer(event), None)
        return 0

    def CAM_GetImage(self, handle, newest, image_ptr, remaining_ptr):
        image = C.cast(image_ptr, C.POINTER(probing.Image)).contents
        pixels = bytes((0, 0, 255, 0, 255, 0))
        info = bytearray(256)
        struct.pack_into("<H", info, 0, 7)
        struct.pack_into("<I", info, 8, 1000)
        info[66] = 1
        info[64] = 3
        struct.pack_into("<I", info, 68, 123)
        struct.pack_into("<I", info, 92, 262)
        struct.pack_into("<HH", info, 84, 2, 1)
        struct.pack_into("<H", info, 104, 120)
        C.memmove(image.buffer, pixels + info, 262)
        image.size = len(pixels)
        C.cast(remaining_ptr, C.POINTER(C.c_uint32)).contents.value = 0
        return 0


class ProbeTests(unittest.TestCase):
    def test_windows_abi(self):
        self.assertEqual(C.sizeof(probing.Device), 232)
        self.assertEqual(C.sizeof(probing.Image), 48)
        self.assertEqual(C.sizeof(probing.Event), 552)
        self.assertEqual(C.sizeof(probing.ImageInfo), 256)
        self.assertEqual(probing.ImageInfo.width.offset, 84)
        self.assertEqual(probing.ImageInfo.gain.offset, 104)

    def test_png_preserves_rgb_without_resizing(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "frame"
            probing.save_preview(bytes((0, 0, 255, 0, 255, 0)),
                                 {"width": 2, "height": 1, "color_code": 1}, output)
            with Image.open(output.with_suffix(".png")) as image:
                self.assertEqual(image.size, (2, 1))
                self.assertEqual(list(image.getdata()), [(255, 0, 0), (0, 255, 0)])

    def test_metadata_rejects_wrong_camera_and_sizes(self):
        device = probing.Device()
        device.serial = 123
        info = probing.ImageInfo()
        info.camera_type, info.serial = 3, 123
        info.width, info.height, info.color, info.frame_size = 2, 1, 1, 262
        probing.validate_frame(b"123456" + bytes(info), 6, 262, device)
        info.frame_size = 999
        with self.assertRaisesRegex(RuntimeError, "frame size"):
            probing.validate_frame(b"123456" + bytes(info), 6, 262, device)
        info.frame_size, info.camera_type = 262, 1
        with self.assertRaisesRegex(RuntimeError, "identity"):
            probing.validate_frame(b"123456" + bytes(info), 6, 262, device)

    def test_capture_preserves_pixels_and_metadata(self):
        sdk = FakeSDK()
        device = probing.Device()
        device.name = "Test camera"
        device.serial = 123
        device.type = 5
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "frame"
            with patch.object(probing, "save_preview"):
                probing.acquire(sdk, 42, device, 0, output, 0.1)
            self.assertEqual(output.with_suffix(".bin").read_bytes()[:6],
                             bytes((0, 0, 255, 0, 255, 0)))
            metadata = json.loads(output.with_suffix(".json").read_text())
            self.assertEqual((metadata["width"], metadata["height"]), (2, 1))
            self.assertEqual(metadata["color_format"], "RGB24")
            self.assertEqual(metadata["exposure_us"], 1000)
            self.assertEqual(metadata["gain"], 120)
        self.assertEqual(sdk.commands[-1], "CAM_CMD_STOP_FRAMETRANSFER")

    def test_timeout_stops_transfer(self):
        sdk = FakeSDK(send_frame=False)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "No image received"):
                probing.acquire(sdk, 42, probing.Device(), 0,
                                Path(directory) / "frame", 0.01)
        self.assertEqual(sdk.commands[-1], "CAM_CMD_STOP_FRAMETRANSFER")


if __name__ == "__main__":
    unittest.main()
