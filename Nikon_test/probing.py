"""Discover a Nikon DSCam camera and optionally save one original camera frame.

See KsCamExample/SDK/include/DSCam*.h for the SDK declarations.
"""

import argparse
import ctypes as C
import json
import os
from pathlib import Path
import struct
import sys
import threading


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


class EventData(C.Union):
    _fields_ = [("image", ImageEvent), ("error", TransferError)]


class Event(C.Structure):
    _fields_ = [("type", C.c_int32), ("data", EventData)]


CALLBACK = C.CFUNCTYPE(None, C.c_uint32, C.POINTER(Event), C.c_void_p)
TYPES = {0: "Unknown", 1: "DS-Ri2", 2: "DS-Ri2 simulator",
         3: "DS-Qi2", 4: "DS-Qi2 simulator", 5: "DS-Fi3",
         6: "DS-Fi3 simulator", 7: "Digital Sight 10",
         8: "Digital Sight 10 simulator"}
COLORS = {1: "RGB24", 2: "YUV444", 3: "Mono16", 4: "RGB48",
          5: "Y16", 6: "Raw16"}
INFO_SIZE = 256  # Packed CAM_ImageInfo
MAX_FRAME = 143460000  # CAM_FEA_FRAME_SIZE_MAX
DLL_DIR_HANDLES = []
ACTIVE_CALLBACKS = {}


def ok(code, action):
    if code != 0:
        raise RuntimeError(f"{action}: SDK error {code}")


def load_sdk(path):
    if not path.is_file():
        raise RuntimeError(f"SDK DLL missing: {path}")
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


def save_preview(raw, metadata, basename):
    """Export lossless PNG for unambiguous SDK formats; preserve raw for all."""
    width, height = metadata["width"], metadata["height"]
    color = metadata["color_code"]
    channels = {1: 3, 3: 2, 5: 2}.get(color)
    if channels is None or len(raw) != width * height * channels:
        print("Preview skipped: pixel layout needs camera validation")
        return
    try:
        from PIL import Image as PillowImage
    except ImportError:
        print("Preview skipped: install Pillow for PNG export")
        return
    if color == 1:
        # The C++ sample passes RGB24 directly to a Windows BGR DIB.
        preview = PillowImage.frombytes("RGB", (width, height), raw,
                                        "raw", "BGR")
    else:
        preview = PillowImage.frombytes("I;16", (width, height), raw)
    path = basename.with_suffix(".png")
    preview.save(path)
    print(f"Saved {path}")


def acquire(sdk, handle, device, index, basename, timeout):
    frame = FrameSize()
    ok(sdk.CAM_Command(handle, "CAM_CMD_GET_FRAMESIZE", C.byref(frame)),
       "get frame size")
    print(f"Frame buffer: {frame.size} bytes; interval: {frame.interval}")
    if not INFO_SIZE < frame.size <= MAX_FRAME:
        raise RuntimeError(f"Invalid frame size: {frame.size}")

    ready = threading.Event()
    errors = []

    @CALLBACK
    def on_event(camera, event_ptr, unused):
        if camera != handle or not event_ptr:
            return
        event = event_ptr.contents
        if event.type == 0:
            ready.set()
        elif event.type == 8:
            error = event.data.error
            errors.append({"usb": error.usb, "driver": error.driver,
                           "received": error.received,
                           "expected": error.expected})

    ok(sdk.CAM_SetEventCallback(handle, on_event, None), "set event callback")
    ACTIVE_CALLBACKS[handle] = on_event
    started = False
    try:
        buffers = C.c_uint32(3)  # CAM_CMD_StartFrameTransfer
        ok(sdk.CAM_Command(handle, "CAM_CMD_START_FRAMETRANSFER",
                           C.byref(buffers)), "start frame transfer")
        started = True
        print(f"Waiting up to {timeout:g} seconds for image...")
        if not ready.wait(timeout):
            raise RuntimeError(f"No image received; transfer errors: {errors}")
        storage = C.create_string_buffer(frame.size)
        image = Image()
        image.buffer = C.cast(storage, C.c_void_p)
        image.capacity = frame.size
        remaining = C.c_uint32()
        ok(sdk.CAM_GetImage(handle, True, C.byref(image), C.byref(remaining)),
           "get image")
        if not 0 < image.size <= frame.size - INFO_SIZE:
            raise RuntimeError(f"Invalid image size: {image.size}")
        raw = storage.raw[:image.size + INFO_SIZE]
        info = raw[image.size:]
        width, height = struct.unpack_from("<HH", info, 84)
        if not width or not height:
            raise RuntimeError("Frame metadata reports zero width or height")
        color = info[66]
        metadata = {
            "device_index": index, "device_name": device.name,
            "device_type": TYPES.get(device.type, f"unknown ({device.type})"),
            "serial": device.serial, "width": width, "height": height,
            "color_code": color, "color_format": COLORS.get(color, "unknown"),
            "frame_number": struct.unpack_from("<H", info)[0],
            "exposure_us": struct.unpack_from("<I", info, 8)[0],
            "gain": struct.unpack_from("<H", info, 104)[0],
            "image_bytes": image.size, "info_bytes": INFO_SIZE,
            "frame_buffer_bytes": frame.size,
            "frame_interval": frame.interval,
            "remaining_frames": remaining.value, "transfer_errors": errors,
        }
        basename.parent.mkdir(parents=True, exist_ok=True)
        raw_path = basename.with_suffix(".bin")
        json_path = basename.with_suffix(".json")
        raw_path.write_bytes(raw)
        json_path.write_text(json.dumps(metadata, indent=2) + "\n",
                             encoding="utf-8")
        print(f"Saved {raw_path} and {json_path}")
        print(f"Image: {width}x{height} {metadata['color_format']}; "
              f"exposure: {metadata['exposure_us']} us")
        save_preview(raw[:image.size], metadata, basename)
    finally:
        if started:
            code = sdk.CAM_Command(handle, "CAM_CMD_STOP_FRAMETRANSFER", None)
            if code:
                print(f"Warning: stop transfer returned {code}", file=sys.stderr)
        # Keep callback alive until CAM_Close in main.


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", type=Path,
                        default=Path(__file__).with_name("DSCam.dll"))
    parser.add_argument("--open", action="store_true",
                        help="Open and close a selected camera")
    parser.add_argument("--capture", type=Path, metavar="BASENAME",
                        help="Save one frame as BASENAME.bin and BASENAME.json")
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args(argv)
    if args.index < 0 or args.timeout <= 0:
        parser.error("--index must be nonnegative and --timeout positive")
    if sys.platform != "win32":
        parser.error("Nikon DSCam requires Windows")
    print(f"Python: {C.sizeof(C.c_void_p) * 8}-bit; DLL: {args.dll.resolve()}")
    sdk = load_sdk(args.dll.resolve())
    count = C.c_uint32()
    devices = C.POINTER(Device)()
    ok(sdk.CAM_OpenDevices(C.byref(count), C.byref(devices)),
       "discover devices")
    try:
        if count.value > 32:
            raise RuntimeError(f"Implausible device count: {count.value}")
        print(f"Cameras found: {count.value}")
        for i in range(count.value):
            d = devices[i]
            print(f"[{i}] {d.name} ({TYPES.get(d.type, d.type)}), "
                  f"serial {d.serial}; firmware {d.firmware}; driver {d.driver}")
        if args.open or args.capture:
            if args.index >= count.value:
                raise RuntimeError(f"Camera index {args.index} unavailable")
            device = devices[args.index]
            handle = C.c_uint32()
            error = C.create_unicode_buffer(256)
            code = sdk.CAM_Open(args.index, C.byref(handle), 256, error)
            if code:
                raise RuntimeError(f"open camera: SDK error {code}; {error.value}")
            print(f"Camera opened: handle {handle.value}")
            try:
                if args.capture:
                    acquire(sdk, handle.value, device, args.index,
                            args.capture, args.timeout)
            finally:
                try:
                    ok(sdk.CAM_Close(handle.value), "close camera")
                    print("Camera closed")
                finally:
                    ACTIVE_CALLBACKS.pop(handle.value, None)
    finally:
        ok(sdk.CAM_CloseDevices(), "close device list")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
