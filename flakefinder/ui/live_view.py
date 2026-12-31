"""Shared DS-Fi3 viewer acquisition and backend selection.

The camera and optional stage controls run in separate processes. Original
pixels are saved on request. Shared memory holds one RGB48-sized frame.
"""

from collections import deque
import json
from pathlib import Path
import queue
import time

import numpy as np

from flakefinder.hardware.camera import (
    MAX_EXPOSURE_US, Frame, NikonCamera, exposure_matches, exposure_timeout, request_exposure,
    white_balance_codes,
)
from flakefinder.imaging.images import preview_pixels, validate_pixels, write_json, write_png, write_tiff
from flakefinder.diagnostics.lab_support import Evidence, error_detail


def recent_fps(times, now):
    while times and now-times[0] > 2.:
        times.popleft()
    if len(times) < 2 or times[-1] <= times[0]:
        return 0.
    return (len(times)-1)/(times[-1]-times[0])


def exposure_label(metadata):
    # CAM_ImageInfo.ucExposureMode in DSCamImage.h.
    mode = metadata.get("exposure_mode")
    name = {0: "auto", 1: "one-push auto", 2: "manual", 3: "multi"}.get(mode, f"mode {mode}")
    return f"{metadata['exposure_us']/1000:.2f} ms ({name})"


def camera_wait(timeout, frame=None, pending=False):
    exposure = MAX_EXPOSURE_US if frame is None or pending else frame.metadata["exposure_us"]
    return exposure_timeout(timeout, exposure, periods=2 if pending else 1)


def camera_options(args):
    return {"dll":args.dll, "index":args.index, "timeout":args.timeout,
            "stability_seconds":getattr(args,"stability_seconds",0), "roi_size":args.roi_size}


def open_stage(context,args,evidence, *, default_z=False):
    from flakefinder.ui.viewer_stage import StageMonitor, options
    config = options(args, default_z=default_z)
    return StageMonitor(context,config,evidence) if config else None


def setting_readback(action, metadata, value):
    """Compare delivered settings against a manual viewer request."""
    if action == "exposure":
        return exposure_matches(metadata, value), exposure_label(metadata)
    if action == "gain":
        delivered = metadata["gain"]
        return delivered == value, f"gain code {delivered}"
    if action == "manual_white_balance":
        red, green, blue = white_balance_codes(metadata)
        return (red, blue) == tuple(value), f"white balance R/G/B {red}/{green}/{blue}"
    raise ValueError(f"Unknown delivered setting {action}")


MAX_PIXELS_BYTES = 2880 * 2048 * 6


class LatestFrame:
    """A single replaceable shared slot; slow UI frames never form a queue."""

    def __init__(self, context, capacity=MAX_PIXELS_BYTES):
        self.capacity = capacity
        self.pixels = context.RawArray("B",capacity)
        self.info = context.RawArray("B",16384)
        self.info_size = context.RawValue("I",0)
        self.sequence = context.RawValue("Q",0)
        self.heartbeat = context.RawValue("d",0)
        self.lock = context.Lock()

    def publish(self,frame,statistics):
        pixels = validate_pixels(frame.pixels)
        if pixels.nbytes > self.capacity:
            raise ValueError("Camera frame exceeds the viewer's bounded shared buffer")
        header = json.dumps({"shape":pixels.shape,"dtype":pixels.dtype.str,
                             "metadata":frame.metadata,"statistics":statistics},allow_nan=False).encode("utf-8")
        if len(header) > len(self.info):
            raise ValueError("Frame metadata exceeds shared-header capacity")
        flat = np.ascontiguousarray(pixels).view(np.uint8).ravel()
        with self.lock:
            np.frombuffer(self.pixels,dtype=np.uint8,count=pixels.nbytes)[:] = flat
            np.frombuffer(self.info,dtype=np.uint8,count=len(header))[:] = np.frombuffer(header,np.uint8)
            self.info_size.value = len(header)
            self.sequence.value += 1
            self.heartbeat.value = time.monotonic()

    def read(self,last_sequence):
        # A hung/killed worker can leave its lock held. Never block the UI.
        if not self.lock.acquire(False):
            return None
        try:
            sequence = self.sequence.value
            if sequence == 0 or sequence == last_sequence:
                return None
            header = json.loads(bytes(self.info[:self.info_size.value]))
            dtype = np.dtype(header["dtype"])
            size = int(np.prod(header["shape"])) * dtype.itemsize
            if not 0 < size <= self.capacity or dtype not in (np.dtype("uint8"),np.dtype("uint16")):
                raise RuntimeError("Invalid viewer shared-frame header")
            pixels = np.frombuffer(self.pixels,np.uint8,count=size).copy().view(dtype).reshape(header["shape"])
            return sequence,Frame(pixels,header["metadata"]),header["statistics"]
        finally:
            self.lock.release()


def acquire(slot,stop,options,directory,controls=None):
    """Child process owns all SDK calls and callback lifetime."""
    evidence = Evidence(directory)
    camera = None
    result = {"status":"failed"}
    stability = None
    if options.get("stability_seconds"):
        from flakefinder.hardware.camera_stability import StartupStability
        stability = StartupStability(options["stability_seconds"],min(options["roi_size"],512))
    stability_result = None
    stability_export_attempted = False
    try:
        evidence.log("Opening physical DS-Fi3; close NIS and other camera consumers")
        open_started = time.monotonic()
        with NikonCamera(options["dll"],options["index"],access_retries=3,
                         diagnostic_sink=evidence.log) as camera:
            last_progress = time.monotonic()
            frame_times = deque()
            count = skipped = 0
            previous = None
            control_result = None
            setting_pending = None
            while not stop.is_set():
                if controls is not None:
                    try:
                        request_id, action, value = controls.get_nowait()
                    except queue.Empty:
                        pass
                    else:
                        control_result = None
                        write_error = None
                        try:
                            if action == "exposure":
                                write_error = request_exposure(camera, value)
                            elif action == "gain":
                                camera.set_gain(value)
                            elif action == "manual_white_balance":
                                camera.set_white_balance(*value)
                            elif action == "white_balance":
                                camera.one_push_white_balance()
                                control_result = {"id": request_id, "message": "Camera accepted the white balance request."}
                            else:
                                raise ValueError("Unknown camera control")
                            current_us = (camera.last_frame or {}).get("exposure_us", 0)
                            requested_us = (MAX_EXPOSURE_US if value is None else value) if action == "exposure" else 0
                            settle = exposure_timeout(5, max(current_us, requested_us), periods=3)
                            setting_pending = ((request_id, action, value, time.monotonic() + settle, 0)
                                               if control_result is None else None)
                            frame_times.clear()
                        except Exception as exc:
                            setting_pending = None
                            control_result = {"id": request_id, "message": f"Camera setting failed: {exc}"}
                        evidence.log("Camera control requested", id=request_id, action_name=action, value=value,
                                     write_error_code=write_error.code if write_error else None,
                                     immediate_result=control_result)
                frame = camera.next_frame(options["timeout"])
                now = time.monotonic()
                if setting_pending is not None:
                    request_id, action, value, deadline, streak = setting_pending
                    matches, delivered = setting_readback(action, frame.metadata, value)
                    streak = streak + 1 if matches else 0
                    if streak >= 2:
                        control_result = dict(id=request_id, message=f"Verified on camera frames: {delivered}.")
                        if action == "exposure":
                            control_result["verified_exposure_us"] = value
                    elif now >= deadline:
                        control_result = dict(id=request_id, message=f"Requested {action.replace('_', ' ')} was not verified. Camera reports {delivered}.")
                    if control_result is not None:
                        evidence.log("Camera setting readback", action_name=action, requested=value,
                                     delivered=delivered, **control_result)
                        setting_pending = None
                    else:
                        setting_pending = (request_id, action, value, deadline, streak)
                count += 1
                number = frame.metadata["frame_number"]
                if previous is not None:
                    gap = (number-previous)%65536
                    if not 0 < gap <= 32768:
                        raise RuntimeError(f"Frame number discontinuity: {previous} -> {number}")
                    skipped += gap-1
                previous = number
                frame_times.append(now)
                statistics = {"acquired":count,"skipped":skipped,"fps":recent_fps(frame_times,now),
                              "recovered_errors":camera.recovered_access_errors,"published_monotonic_s":now}
                if control_result is not None:
                    statistics["control_result"] = control_result
                if stability and not stability_result and stability.add(now-open_started,frame):
                    stability_export_attempted = True
                    stability_result = stability.save(Path(directory),completed=True)
                    evidence.log("CAMERA STARTUP MEASUREMENT",**stability_result)
                if stability:
                    statistics["startup_stability"] = stability_result or {"status":"measuring"}
                slot.publish(frame,statistics)
                if count == 1:
                    evidence.log("First live frame",metadata=frame.metadata)
                if now-last_progress >= 5:
                    evidence.log("Live camera", exposure_us=frame.metadata["exposure_us"],
                                 exposure_mode=frame.metadata["exposure_mode"], **statistics)
                    last_progress = now
            result = {"status":"complete" if not camera.recovered_access_errors else "needs_review",
                      "frames":count,"skipped":skipped,"snapshot":camera.snapshot()}
    except BaseException as exc:
        result = {"status":"failed","error":error_detail(exc),
                  "snapshot":camera.snapshot() if camera is not None else None}
        evidence.log("LIVE ACQUISITION FAILED",**result)
    finally:
        if stability and not stability_export_attempted:
            try:
                stability_result = stability.save(Path(directory),completed=False)
            except OSError as exc:
                result['stability_export_error'] = str(exc)
        if stability_result:
            result["startup_stability"] = stability_result
        write_json(Path(directory)/"result.json",result)


def stability_text(statistics):
    data = statistics.get("startup_stability")
    if not data:
        return ""
    if data["status"] == "measuring":
        return " | Measuring startup: keep scene fixed"
    first = f"first frame {data['first_frame_s']:.2f}s"
    stable = data["stable_from_s"]
    return f" | {first}, stable from ~{stable:.1f}s" if stable is not None else f" | {first}, no plateau"


def preview_ready(statistics, exposure_us=0):
    return (time.monotonic()-statistics['published_monotonic_s'] < exposure_timeout(2., exposure_us)
            and statistics.get('startup_stability',{}).get('status') != 'measuring')


def roi_bounds(shape,center,size):
    h,w = shape[:2]
    width,height = min(size,w),min(size,h)
    cx,cy = center if center is not None else (w//2,h//2)
    x = max(0,min(w-width,int(cx-width//2)))
    y = max(0,min(h-height,int(cy-height//2)))
    return x,y,x+width,y+height


def save_snapshot(path,frame,context, *, display=None):
    # Drawings, display resize, 16-bit preview conversion and ROI crop never
    # modify the original array passed here.
    if display is not None:
        context = dict(context, preview_calibration=display.evidence())
    metadata = {**frame.metadata,"viewer_snapshot":context}
    start = time.perf_counter()
    writer = write_png if Path(path).suffix.lower() == ".png" else write_tiff
    writer(path, frame.pixels, metadata)
    derivative = {}
    if display is not None and display.digest:
        dest = Path(path).parent / "flatfield-display" / Path(path).with_suffix(".png").name
        try:
            dest.parent.mkdir(exist_ok=True)
            write_png(dest, display.pixels, dict(source="../"+Path(path).name, display_only=True,
                                                 **display.evidence()))
            derivative["display_path"] = str(dest)
        except (ValueError, OSError, RuntimeError) as exc:
            derivative["display_error"] = str(exc)
    return {**derivative, "path":str(path),"bytes":Path(path).stat().st_size,
            "write_s":time.perf_counter()-start,"metadata":metadata}


def run(args):
    from flakefinder.ui.viewer_stage import options
    options(args)
    if getattr(args,"output",None) is not None and getattr(args,"output_root",None) is not None:
        raise ValueError("Choose --output or --output-root")
    seconds = getattr(args,"stability_seconds",0)
    if seconds and not 6 <= seconds <= 60:
        raise ValueError("Startup measurement must be 6..60 seconds")
    if not 0 < args.timeout <= 120 or not np.isfinite(args.timeout):
        raise ValueError("Viewer timeout must be in (0,120] seconds")
    if not 16 <= args.roi_size <= 2048:
        raise ValueError("ROI size must be 16..2048 pixels")
    if args.backend == "opencv":
        from flakefinder.ui.live_cv_view import run as cv_run
        return cv_run(args)
    # Only fall back for GUI initialization errors, before any hardware starts.
    try:
        from flakefinder.ui.live_qt_view import create_application, run as qt_run
        app = create_application()
    except Exception as exc:
        if (args.backend != "auto" or getattr(args, "allow_objective_switch", False)
                or getattr(args, "rotation_bounds", None)):
            raise RuntimeError(
                "Could not start the PyQt6 viewer. Install docs/lab/requirements-calibration.txt "
                f"into this Python environment and check Qt's window support. Qt error: {exc}"
            ) from exc
        print(f"PyQt6 window unavailable ({exc}). Trying the OpenCV viewer.", flush=True)
        from flakefinder.ui.live_cv_view import run as cv_run
        return cv_run(args)
    return qt_run(args, app)
