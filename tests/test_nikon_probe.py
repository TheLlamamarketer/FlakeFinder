"""Offline checks for Nikon SDK frame handling; no DLL or camera required."""

import ctypes as C
import unittest

from flakefinder.hardware import probing




class ProbeTests(unittest.TestCase):
    def test_windows_abi(self):
        self.assertEqual(C.sizeof(probing.Device), 232)
        self.assertEqual(C.sizeof(probing.Image), 48)
        self.assertEqual(C.sizeof(probing.Event), 552)
        self.assertEqual(C.sizeof(probing.ImageInfo), 256)
        self.assertEqual(probing.ImageInfo.width.offset, 84)
        self.assertEqual(probing.ImageInfo.gain.offset, 104)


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




if __name__ == "__main__":
    unittest.main()
