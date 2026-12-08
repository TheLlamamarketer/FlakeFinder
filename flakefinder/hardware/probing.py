"""Native DSCam declarations and frame validation shared by the camera driver.

See KsCamExample/SDK/include/DSCam*.h for the SDK declarations.
"""

import ctypes as C
import os
from pathlib import Path
import struct
import sys


class Device(C.Structure):
    _fields_ = [
        ("type", C.c_int32), ("serial", C.c_uint32),
        *[(name, C.c_wchar * 16) for name in
          ("firmware", "fpga", "usb_dc", "usb", "driver")],
        ("name", C.c_wchar * 32),
    ]


class FrameSize(C.Structure):
    _fields_ = [("size", C.c_uint32), ("interval", C.c_uint32),
                ("shutter_delay", C.c_uint32)]


class Image(C.Structure):
    _fields_ = [("buffer", C.c_void_p), ("capacity", C.c_uint32),
                ("size", C.c_uint32), ("end_time", C.c_uint32),
                ("end_time64", C.c_uint64), ("frame_count", C.c_uint64),
                ("ref_count", C.c_uint32)]


class ImageEvent(C.Structure):
    _fields_ = [("tick", C.c_uint32), ("tick64", C.c_uint64),
                ("frame_number", C.c_uint32), ("remaining", C.c_uint32)]


class TransferError(C.Structure):
    _fields_ = [("tick", C.c_uint32), ("tick64", C.c_uint64),
                ("usb", C.c_uint32), ("driver", C.c_uint32),
                ("received", C.c_uint32), ("expected", C.c_uint32)]


class VariantData(C.Union):
    # Largest native member is wchar_t[256]; uint64 enforces native alignment.
    # Opaque: no feature API reads or writes these values.
    _fields_ = [("text", C.c_wchar * 256), ("alignment", C.c_uint64), ("uint32", C.c_uint32)]


class Variant(C.Structure):
    _fields_ = [("type", C.c_int32), ("data", VariantData)]


class FeatureValue(C.Structure):
    _fields_ = [("id", C.c_uint32), ("variant", Variant), ("transfer_size", C.c_uint8)]


class FeatureVector(C.Structure):
    _fields_ = [("count", C.c_uint32), ("capacity", C.c_uint32),
                ("pause_transfer", C.c_uint32), ("values", C.POINTER(FeatureValue))]


class FeatureEvent(C.Structure):
    _fields_ = [("tick", C.c_uint32), ("tick64", C.c_uint64),
                ("feature_id", C.c_uint32), ("variant", Variant)]


class SignalEvent(C.Structure):
    _fields_ = [("tick", C.c_uint32), ("tick64", C.c_uint64),
                ("type", C.c_int32)]


class BusResetEvent(C.Structure):
    _fields_ = [("tick", C.c_uint32), ("tick64", C.c_uint64),
                ("code", C.c_int32), ("image_cleared", C.c_bool)]


class EventData(C.Union):
    _fields_ = [("image", ImageEvent), ("error", TransferError),
                ("feature", FeatureEvent), ("signal", SignalEvent),
                ("bus_reset", BusResetEvent)]


class Event(C.Structure):
    _fields_ = [("type", C.c_int32), ("data", EventData)]


class ImageInfo(C.LittleEndianStructure):
    """CAM_ImageInfo: packed fields through gain; unused tail preserved."""
    _pack_ = 1
    _fields_ = [
        ("frame_number", C.c_uint16), ("trigger_option", C.c_uint16),
        ("multi_exposure", C.c_uint16), ("reserved006", C.c_ubyte * 2),
        ("exposure_us", C.c_uint32), ("focus", C.c_uint32 * 4),
        ("reserved028", C.c_ubyte * 36),
        ("camera_type", C.c_uint8), ("mode", C.c_uint8),
        ("color", C.c_uint8), ("trigger_mode", C.c_uint8),
        ("serial", C.c_uint32), ("firmware", C.c_uint32),
        ("fpga", C.c_uint32), ("usb_dc", C.c_uint16),
        ("reserved082", C.c_ubyte * 2),
        ("width", C.c_uint16), ("height", C.c_uint16),
        ("roi_left", C.c_uint16), ("roi_top", C.c_uint16),
        ("frame_size", C.c_uint32),
        ("exposure_mode", C.c_uint8), ("exposure_bias", C.c_int8),
        ("tone", C.c_uint8), ("scene", C.c_uint8),
        ("reserved100", C.c_ubyte * 4), ("gain", C.c_uint16),
        ("unused106", C.c_ubyte * 150),
    ]


CALLBACK = C.CFUNCTYPE(None, C.c_uint32, C.POINTER(Event), C.c_void_p)
TYPES = {0: "Unknown", 1: "DS-Ri2", 2: "DS-Ri2 simulator",
         3: "DS-Qi2", 4: "DS-Qi2 simulator", 5: "DS-Fi3",
         6: "DS-Fi3 simulator", 7: "Digital Sight 10",
         8: "Digital Sight 10 simulator"}
COLORS = {1: "RGB24", 2: "YUV444", 3: "Mono16", 4: "RGB48",
          5: "Y16", 6: "Raw16"}
INFO_SIZE = C.sizeof(ImageInfo)
MAX_FRAME = 143460000  # CAM_FEA_FRAME_SIZE_MAX
DLL_DIR_HANDLES = []
ACTIVE_CALLBACKS = {}


class SDKError(RuntimeError):
    def __init__(self, action, code):
        self.action, self.code = action, code
        super().__init__(f"{action}: SDK error {code}")


def ok(code, action):
    if code != 0:
        raise SDKError(action, code)


def load_sdk(path):
    if __package__ in ('', None):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from flakefinder.ownership import join
    if (C.sizeof(C.c_void_p), C.sizeof(C.c_wchar), C.sizeof(Device),
        C.sizeof(Image), C.sizeof(Event), C.sizeof(ImageInfo)) != (8, 2, 232, 48, 552, 256):
        raise RuntimeError("Unexpected ABI layout; use 64-bit Windows Python")
    if not path.is_file():
        raise RuntimeError(f"SDK DLL missing: {path}")
    join()
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) < 64 or header[:2] != b"MZ":
            raise RuntimeError("SDK file is not a Windows DLL")
        stream.seek(struct.unpack_from("<I", header, 60)[0] + 4)
        machine = struct.unpack("<H", stream.read(2))[0]
    bits = {0x14c: 32, 0x8664: 64}.get(machine)
    if bits != C.sizeof(C.c_void_p) * 8:
        raise RuntimeError(f"DLL is {bits or 'unknown'}-bit; Python is "
                           f"{C.sizeof(C.c_void_p) * 8}-bit")
    if hasattr(os, "add_dll_directory"):
        DLL_DIR_HANDLES.append(os.add_dll_directory(str(path.parent)))
    sdk = C.CDLL(str(path))
    signatures = {
        "CAM_OpenDevices": ([C.POINTER(C.c_uint32), C.POINTER(C.POINTER(Device))]),
        "CAM_CloseDevices": [],
        "CAM_Open": [C.c_uint32, C.POINTER(C.c_uint32),
                     C.c_uint32, C.POINTER(C.c_wchar)],
        "CAM_Close": [C.c_uint32],
        "CAM_Command": [C.c_uint32, C.c_wchar_p, C.c_void_p],
        "CAM_SetEventCallback": [C.c_uint32, CALLBACK, C.c_void_p],
        "CAM_GetImage": [C.c_uint32, C.c_bool, C.POINTER(Image),
                         C.POINTER(C.c_uint32)],
    }
    for name, args in signatures.items():
        fn = getattr(sdk, name)
        fn.argtypes = args
        fn.restype = C.c_int32
    return sdk




def validate_frame(raw, image_size, frame_size, device):
    if not 0 < image_size <= frame_size - INFO_SIZE:
        raise RuntimeError(f"Invalid image size: {image_size}")
    if len(raw) < image_size + INFO_SIZE:
        raise RuntimeError("Truncated image information")
    info = ImageInfo.from_buffer_copy(raw[image_size:image_size + INFO_SIZE])
    # Physical device enumeration and image headers use different type codes.
    # Lab Fi3 frames report serial 0; serial equality rejected valid images.
    # Preserve both serials in diagnostics, without using equality as a gate.
    if info.camera_type != 3:
        raise RuntimeError(f"Frame identity is not DS-Fi3: image camera_type={info.camera_type} (expected 3), "
                           f"image_serial={info.serial}, device_serial={device.serial}")
    if not (0 < info.width <= 2880 and 0 < info.height <= 2048):
        raise RuntimeError(f"Invalid DS-Fi3 dimensions: {info.width}x{info.height}")
    bytes_per_pixel = {1: 3, 2: 3, 3: 2, 4: 6, 5: 2, 6: 2}.get(info.color)
    if bytes_per_pixel is None or image_size != info.width * info.height * bytes_per_pixel:
        raise RuntimeError("Pixel format/dimensions do not match image byte count")
    if info.frame_size != frame_size:
        raise RuntimeError("Metadata frame size differs from queried buffer size")
    return info


        # Keep callback alive until CAM_Close in main.
