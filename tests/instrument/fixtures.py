"""Explicit artificial test fixtures; never imported by acquisition code."""

import ctypes as C
from types import SimpleNamespace

import cv2
import numpy as np

from flakefinder.hardware import probing as abi
from flakefinder.hardware.camera import Frame
from flakefinder.calibration.config import MotionSettings, Objective
from flakefinder.calibration.crosses import cross_template


def profile(**changes):
    values = dict(magnification=20, cross_length_px=21, rotation_range_deg=0,
                  scales=[1.0], tracking_radius_px=5, tracking_threshold=0.1,
                  coarse_half_range_um=4, coarse_step_um=1,
                  fine_half_range_um=1, fine_step_um=0.25)
    values.update(changes)
    return Objective(**values).validate()


def settings(**changes):
    values = dict(z_units_per_um=20, z_min_um=-20, z_max_um=20,
                  z_tolerance_um=0.04, settle_s=0, timeout_s=0.05,
                  xy_units_per_um=0.001, xy_limits_um=[[-1000,1000],[-1000,1000]])
    values.update(changes)
    return MotionSettings(**values)


def grid_image(z=0, centres=None, heights=None, shape=(192, 192), drift=(0, 0), angle=0):
    if centres is None:
        centres = [(48, 48), (144, 48), (48, 144), (144, 144)]
    if heights is None:
        heights = [0]*len(centres)
    image = np.full(shape, 30.0, np.float32)
    template = cross_template(21).astype(np.float32)
    if angle:
        h, w = template.shape
        template = cv2.warpAffine(template, cv2.getRotationMatrix2D(((w-1)/2, (h-1)/2), angle, 1), (w,h))
    for (x, y), height in zip(centres, heights):
        x, y = int(x+drift[0]), int(y+drift[1])
        sigma = 0.45+abs(z-height)*0.9
        patch = cv2.GaussianBlur(template, (0, 0), sigma)
        h, w = patch.shape
        image[y-h//2:y+h//2+1, x-w//2:x+w//2+1] += patch*0.7
    return np.clip(image, 0, 255).astype(np.uint8)


def raw_frame(width=2, height=1, color=1, frame_no=1, serial=123):
    channels = {1: 3, 2: 3, 3: 2, 4: 6, 5: 2, 6: 2}[color]
    count = width*height*channels
    pixels = bytes(range(count))
    info = abi.ImageInfo()
    info.camera_type, info.serial = 3, serial
    info.width, info.height, info.color = width, height, color
    info.frame_size = count+256
    info.frame_number, info.exposure_us, info.gain = frame_no, 1000, 100
    info.exposure_mode = 2
    return pixels+bytes(info), count


class FakeSDK:
    def __init__(self, send_frames=True, device_types=(5, 6), fail=None):
        self.devices = (abi.Device*len(device_types))()
        for i, kind in enumerate(device_types):
            self.devices[i].type, self.devices[i].serial = kind, 123
            self.devices[i].name = "Fixture only"
        self.send_frames, self.fail = send_frames, fail or {}
        self.calls, self.callback, self.number = [], None, 0
        self.corrupt = None

    def event(self, kind=0):
        event = abi.Event()
        event.type = kind
        if self.callback:
            self.callback(42, C.pointer(event), None)

    def CAM_OpenDevices(self, count, devices):
        self.calls.append("open_devices")
        C.cast(count, C.POINTER(C.c_uint32)).contents.value = len(self.devices)
        C.cast(devices, C.POINTER(C.POINTER(abi.Device)))[0] = C.cast(self.devices, C.POINTER(abi.Device))
        return self.fail.get("open_devices", 0)

    def CAM_Open(self, index, handle, size, error):
        self.calls.append("open")
        C.cast(handle, C.POINTER(C.c_uint32)).contents.value = 42
        return self.fail.get("open", 0)

    def CAM_SetEventCallback(self, handle, callback, unused):
        self.calls.append("callback")
        self.callback = callback
        return self.fail.get("callback", 0)

    def CAM_Command(self, handle, command, parameter):
        name = command.value
        self.calls.append(name)
        if name == "CAM_CMD_GET_FRAMESIZE":
            C.cast(parameter, C.POINTER(abi.FrameSize)).contents.size = 262
        if name == "CAM_CMD_START_FRAMETRANSFER" and self.send_frames:
            self.event()
        return self.fail.get(name, 0)

    def CAM_GetImage(self, handle, newest, image_ptr, remaining_ptr):
        self.calls.append("get")
        image = C.cast(image_ptr, C.POINTER(abi.Image)).contents
        self.number += 1
        raw, count = raw_frame(frame_no=self.number)
        if self.corrupt:
            raw = self.corrupt(raw)
        C.memmove(image.buffer, raw, len(raw))
        image.size, image.end_time64 = count, self.number
        if self.send_frames:
            self.event()
        return self.fail.get("get", 0)

    def CAM_Close(self, handle):
        self.calls.append("close")
        return self.fail.get("close", 0)

    def CAM_CloseDevices(self):
        self.calls.append("close_devices")
        return self.fail.get("close_devices", 0)


class FakeZ:
    def __init__(self, initial=0, config=None):
        self.value = initial
        self.settings = config or settings()
        self.moves, self.aborted = [], False

    def position_um(self):
        return self.value

    def check_target(self, z):
        from flakefinder.hardware.motion import NikonZ
        return NikonZ(self.settings).check_target(z)

    def move_um(self, z):
        _, value = self.check_target(z)
        self.value = value
        self.moves.append(value)
        return value

    def abort(self):
        self.aborted = True


class FakeCamera:
    def __init__(self, z, fail_at=None, empty=False):
        self.z, self.fail_at, self.empty = z, fail_at, empty
        self.count = 0

    def next_frame(self, timeout=10):
        self.count += 1
        if self.count == self.fail_at:
            raise TimeoutError("Test camera timeout")
        image = grid_image(self.z.value, centres=[(96,96)], heights=[0.3])
        if self.empty:
            image[:] = 30
        metadata = dict(exposure_mode=2, trigger_mode=0, exposure_us=1000, gain=100,
                        width=192, height=192, color=3, roi_left=0, roi_top=0, mode=1,
                        frame_number=self.count, sdk_end_time64=self.count,
                        sdk_image_info_hex=bytes(256).hex())
        return Frame(image, metadata)

    fresh_frame = next_frame
