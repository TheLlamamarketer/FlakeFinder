"""Discover a Nikon DSCam camera and optionally save one original camera frame.

See KsCamExample/SDK/include/DSCam*.h for the SDK declarations.
"""

import argparse
import ctypes as C
import json
import math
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


def ok(code, action):
    if code != 0:
        raise RuntimeError(f"{action}: SDK error {code}")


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


def save_preview(raw, metadata, basename):
    """Export lossless PNG for unambiguous SDK formats; preserve raw for all."""
    width, height = metadata["width"], metadata["height"]
    color = metadata["color_code"]
    channels = {1: 3, 3: 2, 5: 2}.get(color)
    if channels is None or len(raw) != width * height * channels:
        raise RuntimeError("Unsupported pixel layout; original frame retained in .bin")
    try:
        from PIL import Image as PillowImage
    except ImportError:
        raise RuntimeError("Install Pillow for lossless PNG export") from None
    if color == 1:
        # The C++ sample passes RGB24 directly to a Windows BGR DIB.
        preview = PillowImage.frombytes("RGB", (width, height), raw,
                                        "raw", "BGR")
    else:
        preview = PillowImage.frombytes("I;16", (width, height), raw)
    path = basename.with_suffix(".png")
    preview.save(path)
    print(f"Saved {path}")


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
        elif event.type == 9:
            errors.append({"bus_reset": event.data.bus_reset.code})

    ok(sdk.CAM_SetEventCallback(handle, on_event, None), "set event callback")
    ACTIVE_CALLBACKS[handle] = on_event
    started = False
    try:
        buffers = C.c_uint32(3)  # CAM_CMD_StartFrameTransfer
        started = True  # Attempt STOP even if START fails after partial initialization.
        ok(sdk.CAM_Command(handle, "CAM_CMD_START_FRAMETRANSFER",
                           C.byref(buffers)), "start frame transfer")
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
        raw = storage.raw  # Preserve the entire SDK buffer, including its info line.
        info = validate_frame(raw, image.size, frame.size, device)
        width, height, color = info.width, info.height, info.color
        metadata = {
            "device_index": index, "device_name": device.name,
            "device_type": TYPES.get(device.type, f"unknown ({device.type})"),
            "serial": device.serial, "width": width, "height": height,
            "color_code": color, "color_format": COLORS.get(color, "unknown"),
            "frame_number": info.frame_number,
            "exposure_us": info.exposure_us, "gain": info.gain,
            "trigger_mode": info.trigger_mode,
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
                if sys.exc_info()[0] is None:
                    raise RuntimeError(f"stop frame transfer: SDK error {code}")
        # Keep callback alive until CAM_Close in main.


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", type=Path,
                        default=Path(__file__).with_name("DSCam.dll"))
    parser.add_argument("--open", action="store_true",
                        help="Open and close a selected camera")
    parser.add_argument("--capture", type=Path, metavar="BASENAME",
                        help="Save one frame as BASENAME.bin and BASENAME.json")
    parser.add_argument("--index", type=int, default=None,
                        help="Physical DS-Fi3 index; defaults to the unique physical DS-Fi3")
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args(argv)
    if (args.index is not None and args.index < 0) or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--index must be nonnegative and --timeout positive")
    if sys.platform != "win32":
        parser.error("Nikon DSCam requires Windows")
    if C.sizeof(C.c_void_p) != 8 or C.sizeof(C.c_wchar) != 2:
        parser.error("Use 64-bit Windows Python")
    if args.capture:
        try:
            import PIL.Image  # Fail before opening the camera if PNG export is unavailable.
        except ImportError:
            parser.error("Install Pillow: python -m pip install Pillow")
    print(f"Python: {C.sizeof(C.c_void_p) * 8}-bit; DLL: {args.dll.resolve()}")
    sdk = load_sdk(args.dll.resolve())
    count = C.c_uint32()
    devices = C.POINTER(Device)()
    ok(sdk.CAM_OpenDevices(C.byref(count), C.byref(devices)),
       "discover devices")
    try:
        if count.value > 32:
            raise RuntimeError(f"Implausible device count: {count.value}")
        if count.value and not devices:
            raise RuntimeError("SDK returned a null device list")
        print(f"Cameras found: {count.value}")
        for i in range(count.value):
            d = devices[i]
            print(f"[{i}] {d.name} ({TYPES.get(d.type, d.type)}), "
                  f"serial {d.serial}; firmware {d.firmware}; driver {d.driver}")
        if args.open or args.capture:
            if args.index is None:
                physical = [i for i in range(count.value) if devices[i].type == 5]
                if len(physical) != 1:
                    raise RuntimeError("Expected one physical DS-Fi3; specify --index")
                args.index = physical[0]
            if args.index >= count.value:
                raise RuntimeError(f"Camera index {args.index} unavailable")
            device = devices[args.index]
            if device.type != 5:
                raise RuntimeError("Selected device is not a physical DS-Fi3")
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
                # On close failure retain callback: SDK may still invoke it.
                ok(sdk.CAM_Close(handle.value), "close camera")
                ACTIVE_CALLBACKS.pop(handle.value, None)
                print("Camera closed")
    finally:
        ok(sdk.CAM_CloseDevices(), "close device list")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
