"""DS-Fi3 streaming using the reviewed ABI in flakefinder/hardware/probing.py.

SDK sequence follows DlgCamera.cpp: open, callback, size query, start transfer,
image event, CAM_GetImage, stop, close, close device list.
Feature access uses the reviewed typed vector. Acquisition selects a physical DS-Fi3.
"""

import ctypes as C
from collections import deque
from dataclasses import dataclass
from pathlib import Path
import threading
import time
import warnings

import cv2
import numpy as np

from flakefinder.hardware import probing as abi
from flakefinder.trace import active_trace, span
from flakefinder.telemetry import frame_received


@dataclass
class Frame:
    pixels: np.ndarray
    metadata: dict
    raw: bytes | None = None


def decode(raw, image_size, frame_size, device):
    with span("camera.frame_validation"):
        info = abi.validate_frame(raw, image_size, frame_size, device)
    with span("camera.pixel_conversion"):
        shape = (info.height, info.width)
        if info.color == 1:
            # DlgCamera.cpp uses a top-down BGR DIB (negative biHeight).
            bgr = np.frombuffer(raw, np.uint8, count=image_size).reshape(*shape, 3)
            pixels = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        elif info.color == 4:
            # Its RGB48 display path reads B,G,R uint16 words in this order.
            pixels = np.frombuffer(raw, "<u2", count=image_size//2).reshape(*shape, 3)[..., ::-1].copy()
        elif info.color in (3, 5):
            pixels = np.frombuffer(raw, "<u2", count=image_size//2).reshape(shape).copy()
        else:
            raise RuntimeError(f"Unsupported calibration pixel format {abi.COLORS.get(info.color)}")
    with span("camera.decode_metadata"):
        metadata = {name: int(getattr(info, name)) for name in (
            "width", "height", "serial", "frame_number", "exposure_us", "gain",
            "exposure_mode", "trigger_mode", "roi_left", "roi_top", "mode", "color")}
        metadata.update(color_format=abi.COLORS[info.color], image_bytes=image_size,
                        frame_buffer_bytes=frame_size, source="physical Nikon DS-Fi3",
                        channel_order="RGB" if pixels.ndim == 3 else "gray",
                        orientation="top-left", sdk_image_info_hex=raw[image_size:image_size+256].hex())
        metadata["recorded_camera_profile"] = recorded_profile(metadata)
    return Frame(pixels, metadata, raw if isinstance(raw, bytes) else None)


def white_balance_codes(metadata):
    """Return the packed CAM_ImageInfo red, green and blue codes."""
    info = bytes.fromhex(metadata["sdk_image_info_hex"])
    return tuple(int.from_bytes(info[i:i+2], "little") for i in (124, 130, 126))


MIN_EXPOSURE_US = 100
MAX_EXPOSURE_US = 30_000_000  # Nikon DS-Fi3 specified manual maximum.
EXPOSURE_RANGE_MS = f"{MIN_EXPOSURE_US / 1000:g} to {MAX_EXPOSURE_US / 1000:g} ms"
FRESH_GUARD_PERIODS = 2
FRESH_DISCARD_FRAMES = 2


def exposure_timeout(timeout, exposure_us, periods=1, *, shutter_delay_us=0):
    """Preserve short-frame timeouts and allow full long integrations."""
    if not np.isfinite(timeout) or timeout <= 0:
        raise ValueError("Frame timeout must be positive and finite")
    if exposure_us <= 1_000_000:
        return timeout
    return max(timeout, (periods * exposure_us + shutter_delay_us) / 1e6 + 2)


def valid_manual_exposure(exposure_us):
    return type(exposure_us) is int and MIN_EXPOSURE_US <= exposure_us <= MAX_EXPOSURE_US


def manual_exposure_us(milliseconds):
    if not MIN_EXPOSURE_US / 1000 <= milliseconds <= MAX_EXPOSURE_US / 1000:
        raise ValueError(f"Manual exposure must be {EXPOSURE_RANGE_MS}")
    return round(milliseconds * 1000)


def exposure_matches(metadata, exposure_us):
    if exposure_us is None:
        return metadata.get("exposure_mode") == 0
    return metadata.get("exposure_mode") == 2 and metadata.get("exposure_us") == exposure_us


def request_exposure(camera, exposure_us):
    """Return the SDK write error when frame readback can still confirm the request."""
    try:
        camera.set_exposure(exposure_us)
    except abi.SDKError as exc:
        if exc.action != "set camera exposure" or exc.code != -4:
            raise
        return exc
    return None


def fresh_frame_timeout(timeout, exposure_us, *, shutter_delay_us=0, in_flight_frames=0):
    periods = FRESH_GUARD_PERIODS + FRESH_DISCARD_FRAMES + 1 + in_flight_frames
    return exposure_timeout(timeout, exposure_us, periods, shutter_delay_us=shutter_delay_us)


def flush_frames(metadata, timeout, wait_guard, read_frames, *, in_flight_frames=0):
    """Wait for integrations begun before the acquisition barrier to clear."""
    exposure_us, shutter_delay_us = metadata["exposure_us"], metadata["shutter_delay_us"]
    guard = (FRESH_GUARD_PERIODS * exposure_us + shutter_delay_us) / 1e6
    budget = fresh_frame_timeout(timeout, exposure_us, shutter_delay_us=shutter_delay_us,
                                 in_flight_frames=in_flight_frames)
    if guard >= budget:
        raise TimeoutError("Exposure needs a longer fresh-frame timeout")
    deadline = time.monotonic() + budget
    with span("camera.explicit_guard", requested_s=guard):
        wait_guard(guard)
    return read_frames(FRESH_DISCARD_FRAMES + 1 + in_flight_frames, deadline)


# DSCamFeature.h, ECamPresetsId. These are delivered CAM_ImageInfo codes.
SCENE_PRESETS = {"default": 0, "wafer-ic": 16, "linear": 80}
LINEAR_SCENE = SCENE_PRESETS["linear"]


def processing_codes(metadata):
    """Decode documented DS-Fi3 frame fields from DSCamImage.h."""
    info = bytes.fromhex(metadata["sdk_image_info_hex"])
    fields = {"exposure_bias": (97, 1, True), "scene": (99, 1, False),
              "brightness": (106, 2, True), "sharpness": (108, 1, True),
              "hue": (120, 2, True), "saturation": (122, 2, True)}
    return {name: int.from_bytes(info[offset:offset+size], "little", signed=signed)
            for name, (offset, size, signed) in fields.items()}


def require_scene(metadata, expected):
    """Check the preset in original DS-Fi3 frame metadata."""
    actual = recorded_profile(metadata)["processing"]["scene"]
    if actual != expected:
        names = {code: name for name, code in SCENE_PRESETS.items()}
        label = names.get(expected, "requested")
        raise RuntimeError(f"Expected {label} scene code {expected}, received {actual}")
    return actual


def check_frame_order(metadata, *, require_sdk_time=True):
    """Verify frame order across 16-bit ID wraparound and the delivered SDK clock."""
    for before, after in zip(metadata, metadata[1:]):
        advance = (after["frame_number"] - before["frame_number"]) % 65536
        if require_sdk_time or ("sdk_end_time64" in before and "sdk_end_time64" in after):
            time_reversed = after["sdk_end_time64"] <= before["sdk_end_time64"]
        else:
            time_reversed = False
        if not 0 < advance < 32768 or time_reversed:
            raise RuntimeError("Repeated or reversed camera frames")


def acquire_frames(camera, count, *, mode="stationary", first=None, timeout=None,
                   interval=0., require_sdk_time=True):
    """Yield one ordered group using the requested delivery policy.

    Stationary groups flush once before taking consecutive frames. Continuous
    groups read the next delivered frame. Fresh groups flush before each read.
    Pass an already verified first frame when setup selected its settings.
    """
    if mode not in ("stationary", "continuous", "fresh") or count < 1:
        raise ValueError("Choose a frame delivery mode and a positive frame count")
    previous = None
    for i in range(count):
        if i == 0 and first is not None:
            frame = first
        else:
            if i and interval:
                time.sleep(interval)
            flush = mode == "fresh" or (mode == "stationary" and i == 0)
            receive = camera.fresh_frame if flush else camera.next_frame
            frame = receive() if timeout is None else receive(timeout)
        if previous is not None:
            check_frame_order([previous, frame.metadata], require_sdk_time=require_sdk_time)
        previous = frame.metadata
        yield frame


def first_scene_frame(camera, expected, timeout=10.0):
    """Select the SDK preset if needed, then verify a fresh delivered frame."""
    frame = camera.fresh_frame(timeout)
    if expected is None:
        return frame
    before = recorded_profile(frame.metadata)
    if before["processing"]["scene"] == expected:
        return frame

    camera.set_scene(expected)
    selected = camera.fresh_frame(timeout)
    require_scene(selected.metadata, expected)
    after = recorded_profile(selected.metadata)
    from flakefinder.runtime import event
    event("camera_scene_selected", expected_scene_code=expected, before=before, delivered=after)

    # A preset write can affect other controls. Require the operator to review
    # those settings instead of silently adopting a different measurement profile.
    changed = [key for key in before if key != "processing" and before[key] != after[key]]
    if changed:
        raise RuntimeError(
            f"Nikon scene selection changed {', '.join(changed)}. "
            "Review the delivered settings in FlakeFinder manual before repeating."
        )
    return selected


def recorded_profile(metadata):
    """Decode fields documented for DS-Fi3 from an original CAM_ImageInfo line."""
    data = bytes.fromhex(metadata["sdk_image_info_hex"])
    if len(data) != abi.INFO_SIZE or data[64] != 3:
        raise ValueError("Expected a complete DS-Fi3 CAM_ImageInfo line")
    packed = abi.ImageInfo.from_buffer_copy(data)
    modes = {1: "full", 2: "roi", 3: "half_average", 4: "debug_raw_full", 5: "debug_half_average"}
    return dict(sensor_mode_code=packed.mode, sensor_mode=modes.get(packed.mode),
                frame_wh=[packed.width, packed.height], roi_origin=[packed.roi_left, packed.roi_top],
                color_format=abi.COLORS.get(packed.color), exposure_us=packed.exposure_us,
                exposure_mode=packed.exposure_mode, gain=packed.gain, trigger_mode=packed.trigger_mode,
                capture_mode_code=data[109], metering_mode_code=data[111],
                metering_area=[int.from_bytes(data[i:i+2], "little") for i in (112,114,116,118)],
                white_balance_rgb=white_balance_codes(metadata), processing=processing_codes(metadata))


def verified_exposure(camera, exposure_us, *, initial=None, timeout=15.0):
    """Apply one exposure request, then trust only a matching delivered frame."""
    from flakefinder.runtime import event

    if not valid_manual_exposure(exposure_us):
        raise ValueError(f"Manual exposure must be {EXPOSURE_RANGE_MS}")
    frame = initial if initial is not None else camera.next_frame(timeout)
    if exposure_matches(frame.metadata, exposure_us):
        return frame
    error = request_exposure(camera, exposure_us)
    delivered = camera.fresh_frame(timeout)
    event("exposure_request", requested_exposure_us=exposure_us,
          delivered_exposure_us=delivered.metadata.get("exposure_us"),
          delivered_exposure_mode=delivered.metadata.get("exposure_mode"),
          write_error_code=error.code if error else None)
    if not exposure_matches(delivered.metadata, exposure_us):
        raise RuntimeError(f"Requested {exposure_us} us, delivered {delivered.metadata.get('exposure_us')} us "
                           f"in mode {delivered.metadata.get('exposure_mode')}") from error
    return delivered


def wait_for_manual_profile(camera, exposure_us, rgb, gain):
    """Require three consecutive readbacks before measuring a changed profile."""
    deadline = time.monotonic() + exposure_timeout(8, exposure_us, periods=5)
    matches = 0
    while (remaining := deadline - time.monotonic()) > 0:
        frame = camera.next_frame(remaining)
        metadata = frame.metadata
        stable = (exposure_matches(metadata, exposure_us) and metadata["gain"] == gain
                  and white_balance_codes(metadata) == rgb)
        matches = matches + 1 if stable else 0
        if matches == 3:
            return frame
    raise RuntimeError(f"Frames did not confirm {exposure_us} us, gain {gain} and WB {rgb}")


class NikonCamera:
    """Single consumer; callback only signals availability. SDK calls may block.

    Event timeouts cannot interrupt a hung native SDK call. Test unplug recovery
    on the lab PC. The callback is pinned until a successful camera close.
    """

    def __init__(self, dll=None, index=None, buffers=3, sdk=None, access_retries=0,
                 diagnostic_sink=None, *, newest_required=False, retain_raw=False):
        if not isinstance(buffers, int) or not 1 <= buffers <= 128:
            raise ValueError("Driver buffers must be in [1,128]")
        if index is not None and (not isinstance(index, int) or index < 0):
            raise ValueError("Camera index must be a nonnegative integer")
        self.dll = Path(dll or Path(abi.__file__).with_name("DSCam.dll"))
        self.sdk, self.index, self.buffers = sdk, index, buffers
        self.newest_required = newest_required
        self.retain_raw = retain_raw
        self.handle = 0
        self.devices_open = self.start_attempted = False
        self.condition = threading.Condition()
        self.generation = self.consumed = 0
        self.error = None
        self.last_identity = None
        self.last_frame = None
        self.pending_exposure = ()
        self.callback = None
        if not isinstance(access_retries,int) or not 0 <= access_retries <= 10:
            raise ValueError("access_retries must be 0..10")
        self.access_retries = access_retries
        self.diagnostic_sink = diagnostic_sink
        self.events = deque(maxlen=64)
        self.sdk_failures = deque(maxlen=32)
        self.recovered_access_errors = 0

    def snapshot(self):
        with self.condition:
            events = list(self.events)
        return {"dll":str(self.dll.resolve()),"device_index":self.index,"handle":self.handle,
                "callback_generation":self.generation,"consumed_generation":self.consumed,
                "callback_error":self.error,"recent_events":events,"last_frame":self.last_frame,
                "recent_sdk_failures":list(self.sdk_failures),
                "recovered_access_errors":self.recovered_access_errors}

    def command(self, name, parameter=None):
        abi.ok(self.sdk.CAM_Command(self.handle, C.c_wchar_p(name), parameter), name)

    def set_exposure(self, exposure_us=None):
        """Select auto exposure or apply a manual exposure in microseconds."""
        if exposure_us is not None and not valid_manual_exposure(exposure_us):
            raise ValueError(f"Manual exposure must be {EXPOSURE_RANGE_MS}")
        settings = [(1, 0)] if exposure_us is None else [(1, 2), (3, exposure_us)]
        # A write can be reflected in delivered frames even when DSCam reports -4.
        pending = self.pending_exposure
        self.pending_exposure = (exposure_us, self._timing_exposure_us())
        try:
            self._set_integer_features(settings, "exposure")
        except Exception as exc:
            if not (isinstance(exc, abi.SDKError) and exc.action == "set camera exposure" and exc.code == -4):
                self.pending_exposure = pending
            raise

    def set_white_balance(self, red, blue):
        """Request only the public R/B features. Verify on delivered frames."""
        if any(type(code) is not int or not 0 <= code <= 799 for code in (red, blue)):
            raise ValueError("Nikon white-balance codes must be integers in 0..799")
        self._set_integer_features([(18, red), (19, blue)], "white balance")

    def set_gain(self, code):
        if type(code) is not int or not 100 <= code <= 6400:
            raise ValueError("Use a Nikon gain code in 100..6400")
        self._set_integer_features([(4, code)], "gain")

    def set_scene(self, code):
        """Request a public DS-Fi3 preset via ePresets (DSCamFeature.h)."""
        if type(code) is not int or code not in SCENE_PRESETS.values():
            raise ValueError(f"Unsupported scene code: {code}")
        self._set_integer_features([(26, code)], "scene preset")

    def one_push_white_balance(self):
        self.command("CAM_CMD_ONEPUSH_WHITEBALANCE")

    def _set_integer_features(self, settings, label):
        if (C.sizeof(abi.Variant), C.sizeof(abi.FeatureValue),
                abi.FeatureValue.variant.offset, abi.FeatureValue.transfer_size.offset,
                C.sizeof(abi.FeatureVector), abi.FeatureVector.values.offset) != (520, 536, 8, 528, 24, 16):
            raise RuntimeError("Nikon feature binding requires the Windows x64 SDK layout")
        values = (abi.FeatureValue * len(settings))()
        for feature, (feature_id, _) in zip(values, settings):
            feature.id = feature_id
        vector = abi.FeatureVector(len(values), len(values), 0, values)
        get_features = self.sdk.CAM_GetFeatures
        set_features = self.sdk.CAM_SetFeatures
        for function in (get_features, set_features):
            function.argtypes = [C.c_uint32, C.POINTER(abi.FeatureVector)]
            function.restype = C.c_int32
        abi.ok(get_features(self.handle, C.byref(vector)), f"read {label} features")
        if (vector.count, vector.capacity, C.cast(vector.values, C.c_void_p).value) != (
                len(values), len(values), C.addressof(values)):
            raise RuntimeError(f"SDK returned an unexpected {label} feature vector")
        for feature, (feature_id, value) in zip(values, settings):
            if feature.id != feature_id or feature.variant.type not in (1, 2):
                raise RuntimeError(f"Unexpected {label} feature representation: {feature_id}")
            feature.variant.data.uint32 = value
        abi.ok(set_features(self.handle, C.byref(vector)), f"set camera {label}")

    def __enter__(self):
        try:
            if self.sdk is None:
                self.sdk = abi.load_sdk(self.dll.resolve())
            count, devices = C.c_uint32(), C.POINTER(abi.Device)()
            self.devices_open = True
            abi.ok(self.sdk.CAM_OpenDevices(C.byref(count), C.byref(devices)), "discover devices")
            if count.value > 32 or (count.value and not devices):
                raise RuntimeError("Invalid device list from SDK")
            physical = [i for i in range(count.value) if devices[i].type == 5]
            if self.index is None:
                if len(physical) != 1:
                    raise RuntimeError("Expected one physical DS-Fi3; select --index explicitly")
                self.index = physical[0]
            if self.index not in physical:
                raise RuntimeError("Selected camera is not a physical DS-Fi3 (simulators are refused)")
            self.device = abi.Device.from_buffer_copy(devices[self.index])
            handle, message = C.c_uint32(), C.create_unicode_buffer(256)
            code = self.sdk.CAM_Open(self.index, C.byref(handle), 256, message)
            # Retain a returned handle even on partial failure for cleanup.
            self.handle = handle.value
            if code or not self.handle:
                raise RuntimeError(f"CAM_Open failed ({code}): {message.value}")

            trace = active_trace.get()

            @abi.CALLBACK
            def callback(camera, event_ptr, unused):
                if camera != self.handle or not event_ptr:
                    return
                try:
                    entered_ns = time.perf_counter_ns() if trace else None
                    event = event_ptr.contents
                    with self.condition:
                        detail = {"host_monotonic_s":time.monotonic(),"type":int(event.type)}
                        if event.type == 0:
                            detail.update(frame_number=int(event.data.image.frame_number),
                                          remaining=int(event.data.image.remaining))
                        elif event.type == 8:
                            e = event.data.error
                            detail.update(usb=int(e.usb),driver=int(e.driver),received=int(e.received),expected=int(e.expected))
                        elif event.type == 9:
                            detail["code"] = int(event.data.bus_reset.code)
                        self.events.append(detail)
                        if event.type == 0:
                            self.generation += 1
                        elif event.type == 8:
                            e = event.data.error
                            self.error = f"USB transfer error: usb={e.usb}, driver={e.driver}, bytes={e.received}/{e.expected}"
                        elif event.type == 9:
                            self.error = f"Camera bus reset: code={event.data.bus_reset.code}"
                        self.condition.notify_all()
                    if trace:
                        fields = dict(event_type=detail["type"])
                        if event.type == 0:
                            fields.update(frame_number=detail["frame_number"], remaining=detail["remaining"],
                                          sdk_tick64=int(event.data.image.tick64))
                        elif event.type in (2, 3):
                            fields["sdk_tick64"] = int(event.data.signal.tick64)
                        trace.mark("camera.callback", at_ns=entered_ns, **fields)
                except Exception as exc:
                    with self.condition:
                        self.error = f"Callback failure: {exc}"
                        self.condition.notify_all()

            self.callback = callback
            # Pin before registration, including partially failed registration.
            abi.ACTIVE_CALLBACKS[self.handle] = (self.sdk, callback, self)
            abi.ok(self.sdk.CAM_SetEventCallback(self.handle, callback, None), "register callback")
            self.frame_size = abi.FrameSize()
            self.command("CAM_CMD_GET_FRAMESIZE", C.byref(self.frame_size))
            if not abi.INFO_SIZE < self.frame_size.size <= abi.MAX_FRAME:
                raise RuntimeError(f"Invalid frame buffer size {self.frame_size.size}")
            self.storage = C.create_string_buffer(self.frame_size.size)
            buffers = C.c_uint32(self.buffers)
            self.start_attempted = True
            self.command("CAM_CMD_START_FRAMETRANSFER", C.byref(buffers))
            return self
        except BaseException:
            self.close(suppress=True)
            raise

    def _timing_exposure_us(self):
        delivered = (self.last_frame or {}).get("exposure_us", MAX_EXPOSURE_US)
        if self.pending_exposure:
            requested, previous = self.pending_exposure
            return max(delivered, previous, MAX_EXPOSURE_US if requested is None else requested)
        return delivered

    def next_frame(self, timeout=10.0):
        shutter_delay_us = (self.last_frame or {}).get("shutter_delay_us", 0)
        budget = exposure_timeout(timeout, self._timing_exposure_us(), shutter_delay_us=shutter_delay_us)
        return self._read_frame(time.monotonic() + budget)

    def _read_frame(self, deadline):
        if not self.handle or not self.start_attempted:
            raise RuntimeError("Camera stream is not open")
        access_errors = 0
        while True:
            with span("camera.event_wait"), self.condition:
                while self.generation <= self.consumed and self.error is None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("No fresh camera frame; check NIS ownership, trigger mode and USB")
                    self.condition.wait(remaining)
                if self.error:
                    raise RuntimeError(self.error)
                self.consumed = self.generation
            image = abi.Image()
            image.buffer = C.addressof(self.storage)
            image.capacity = self.frame_size.size
            remaining = C.c_uint32()
            with span("camera.get_image", newest_required=self.newest_required) as timing:
                code = self.sdk.CAM_GetImage(self.handle, self.newest_required, C.byref(image), C.byref(remaining))
                timing.update(code=int(code), remaining=int(remaining.value))
            if code:
                detail = {"code":int(code),"name":"LX_ERR_ACCESSDENIED" if code == -10 else "SDK_ERROR",
                          "host_monotonic_s":time.monotonic(),"attempt":access_errors+1}
                self.sdk_failures.append(detail)
                if self.diagnostic_sink:
                    self.diagnostic_sink("CAM_GetImage FAILED", **detail, camera=self.snapshot())
                if code == -10 and access_errors < self.access_retries and time.monotonic() < deadline:
                    access_errors += 1
                    # Wait for another callback; never re-use the failed buffer.
                    continue
                raise RuntimeError(f"CAM_GetImage: SDK error {code} ({detail['name']}); "
                                   f"access retries={access_errors}; device={self.index}, "
                                   f"callbacks={self.generation}, callback_error={self.error!r}. "
                                   "See events.jsonl / camera failure snapshot for SDK events and last metadata.")
            with self.condition:
                if self.error:
                    raise RuntimeError(self.error)
            if image.buffer != C.addressof(self.storage) or image.capacity != self.frame_size.size:
                raise RuntimeError("SDK changed the supplied image buffer/capacity")
            if self.retain_raw:
                with span("camera.raw_copy"):
                    raw = self.storage.raw
            else:
                # Decode synchronously from the reusable SDK buffer. The Frame
                # owns its pixels and metadata before the next retrieval.
                raw = memoryview(self.storage).cast("B")
            frame = decode(raw, image.size, self.frame_size.size, self.device)
            identity = (frame.metadata["frame_number"], int(image.end_time64))
            if identity == self.last_identity:
                trace = active_trace.get()
                if trace:
                    trace.mark("camera.duplicate", frame_number=identity[0], sdk_end_time64=identity[1])
                if time.monotonic() >= deadline:
                    raise TimeoutError("SDK repeatedly returned the same frame")
                continue
            with span("camera.frame_metadata", frame_number=identity[0], sdk_end_time64=identity[1]):
                self.last_identity = identity
                self.recovered_access_errors += access_errors
                frame.metadata.update(device_index=self.index, device_name=self.device.name,
                                      sdk_end_time64=identity[1],
                                      received_monotonic_s=time.monotonic(),
                                      frame_interval_unverified_units=int(self.frame_size.interval),
                                      shutter_delay_us=int(self.frame_size.shutter_delay),
                                      remaining_frames=remaining.value)
                frame.metadata.update(device_serial=int(self.device.serial),
                                      serial_match=frame.metadata["serial"] == self.device.serial,
                                      access_errors_recovered_this_call=access_errors)
                # Retain metadata only, not a full frame history.
                self.last_frame = dict(frame.metadata)
                if self.pending_exposure and exposure_matches(self.last_frame, self.pending_exposure[0]):
                    self.pending_exposure = ()
            frame_received(frame)
            return frame

    def fresh_frame(self, timeout=10.0):
        """Conservative flush after a settled move, without stopping the stream.

        Wait two exposure periods plus the documented rolling shutter delay,
        then discard two unique completed frames. This must be checked for
        motion contamination on hardware; host receipt is not exposure start.
        """
        metadata = self.last_frame or self.next_frame(timeout).metadata
        timing = dict(metadata, exposure_us=self._timing_exposure_us())
        return flush_frames(timing, timeout, time.sleep, self._read_after_guard)

    def _read_after_guard(self, count, deadline):
        with self.condition:
            self.consumed = self.generation
        for index in range(count):
            if time.monotonic() >= deadline:
                raise TimeoutError("Timed out flushing frames after movement")
            with span("camera.flush_frame", discard=index < count - 1):
                frame = self._read_frame(deadline)
        return frame

    def close(self, suppress=False):
        errors = []
        if self.handle:
            if self.start_attempted:
                try:
                    self.command("CAM_CMD_STOP_FRAMETRANSFER")
                except Exception as exc:
                    errors.append(str(exc))
                self.start_attempted = False
            try:
                abi.ok(self.sdk.CAM_Close(self.handle), "CAM_Close")
                abi.ACTIVE_CALLBACKS.pop(self.handle, None)
                self.handle = 0
                self.callback = None
            except Exception as exc:
                errors.append(str(exc))
        if self.devices_open:
            try:
                abi.ok(self.sdk.CAM_CloseDevices(), "CAM_CloseDevices")
                self.devices_open = False
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            message = "Camera cleanup: " + "; ".join(errors)
            if suppress:
                warnings.warn(message, RuntimeWarning)
            else:
                raise RuntimeError(message)

    def __exit__(self, exc_type, exc, traceback):
        self.close(suppress=exc_type is not None)


class ConstantSettings:
    """Reject automatic exposure and changes that invalidate focus comparisons."""

    def __init__(self):
        self.reference = None

    def check(self, frame):
        m = frame.metadata
        if m.get("exposure_mode") != 2 or m.get("trigger_mode") != 0:
            raise RuntimeError("Calibration requires manual exposure and trigger OFF; configure camera before starting")
        keys = ("exposure_us", "gain", "width", "height", "color", "roi_left", "roi_top", "mode")
        signature = tuple(m.get(k) for k in keys)
        # Tone, scene, brightness, sharpness, hue/saturation and white balance.
        info = bytes.fromhex(m["sdk_image_info_hex"])
        signature += (info[97:100], info[106:110], info[120:132], info[140:152])
        if self.reference is not None and signature != self.reference:
            raise RuntimeError("Camera settings changed within calibration; measurements aborted")
        self.reference = signature
