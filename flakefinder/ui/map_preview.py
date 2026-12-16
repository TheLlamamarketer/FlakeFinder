"""Continuous camera reader and independent operator controls for optical runs."""
from threading import Condition, Event, Thread
from contextvars import copy_context
from time import monotonic

import cv2
import numpy as np

from flakefinder.hardware.camera import MAX_EXPOSURE_US, NikonCamera, exposure_timeout, flush_frames
from flakefinder.ui.focus_plot import draw
from flakefinder.trace import active_trace, span
from flakefinder import runtime


class OperatorStop(Exception):
    pass


class MapPreview:
    def __init__(self, dll=None, *, show=True):
        self.dll = dll
        self.show = show and not runtime.attended()
        self.condition = Condition()
        self.closed = Event()
        self.stopped = Event()
        self.paused = Event()
        self.ready = Event()
        self.latest = None
        self.sequence = 0
        self.error = None
        self.label = "Connecting camera"
        self.focus_plot = None

    def worker(self, function):
        try:
            function()
        except BaseException as exc:
            self.error = exc
        finally:
            with self.condition:
                self.condition.notify_all()

    def capture(self):
        with runtime.camera_preview_stream(), NikonCamera(self.dll) as camera:
            while not self.closed.is_set() and not self.stopped.is_set():
                frame = camera.next_frame()
                with self.condition:
                    self.latest = frame
                    self.sequence += 1
                    trace = active_trace.get()
                    if trace:
                        trace.mark("preview.publish", sequence=self.sequence,
                                   frame_number=frame.metadata["frame_number"],
                                   sdk_end_time64=frame.metadata["sdk_end_time64"])
                    self.condition.notify_all()

    def toggle(self):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()

    def display(self):
        title = "Cross acquisition"
        cv2.namedWindow(title, cv2.WINDOW_AUTOSIZE)
        def click(event,x,y,flags,data):
            if event == cv2.EVENT_LBUTTONDOWN and 0 <= y < 36:
                if x < 160:
                    self.toggle()
                elif x < 320:
                    self.stopped.set()
        try:
            cv2.setMouseCallback(title,click)
            last = None
            last_plot = plot_panel = None
            while not self.closed.is_set() and not self.stopped.is_set():
                with self.condition:
                    frame, seq = self.latest,self.sequence
                plot = self.focus_plot
                state = (seq,self.paused.is_set(),self.label, id(plot))
                if state != last:
                    if frame is None:
                        view = np.zeros((455,640,3),np.uint8)
                    else:
                        h,w = frame.pixels.shape[:2]
                        height = max(1, round(640*h/w))
                        if plot is not None:
                            height = min(height, 350)
                        width = min(640, max(1, round(height*w/h)))
                        picture = cv2.resize(frame.pixels, (width, height), interpolation=cv2.INTER_AREA)
                        view = np.zeros((height, 640, 3), np.uint8)
                        x = (640-width)//2
                        view[:, x:x+width] = cv2.cvtColor(picture, cv2.COLOR_RGB2BGR)
                        cv2.drawMarker(view,(320,view.shape[0]//2),(0,200,0),cv2.MARKER_CROSS,12)
                    bar = np.zeros((36,640,3),np.uint8)
                    bar[:,:160] = (80,65,35)
                    bar[:,160:320] = (40,40,150)
                    for x,label in [(8,"Resume" if state[1] else "Pause"),(168,"Stop run"),(326,state[2])]:
                        cv2.putText(bar,label,(x,24),0,.52,(255,255,255),1,cv2.LINE_AA)
                    if plot is not last_plot:
                        if plot is None:
                            plot_panel = None
                        else:
                            plot_panel = draw(plot)
                        last_plot = plot
                    sections = (bar, view) if plot_panel is None else (bar, view, plot_panel)
                    cv2.imshow(title, np.vstack(sections))
                    last = state
                key = cv2.waitKey(5) & 255
                if key == 32:
                    self.toggle()
                if key == 27 or cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)<1:
                    self.stopped.set()
                self.ready.set()
        finally:
            cv2.destroyWindow(title)

    def checkpoint(self):
        while True:
            if self.error is not None:
                raise RuntimeError(f"Live acquisition failed: {self.error}") from self.error
            if self.stopped.is_set():
                raise OperatorStop()
            if not self.paused.is_set():
                return
            self.stopped.wait(.025)

    def _wait(self, count, deadline):
        with span("preview.frame_wait", publications=count) as timing, self.condition:
            target = self.sequence + count
            while self.sequence < target:
                if self.error or self.stopped.is_set():
                    self.checkpoint()
                left = deadline-monotonic()
                if left <= 0:
                    raise TimeoutError("Timed out waiting for live camera frame")
                self.condition.wait(min(.05,left))
            timing["sequence"] = self.sequence
            return self.latest

    def next_frame(self, timeout=10):
        self.checkpoint()
        with self.condition:
            metadata = self.latest.metadata if self.latest is not None else {}
        budget = exposure_timeout(timeout, metadata.get("exposure_us", MAX_EXPOSURE_US),
                                  shutter_delay_us=metadata.get("shutter_delay_us", 0))
        return self._wait(1, monotonic() + budget)

    def fresh_frame(self, timeout=10, *, exposure_metadata=None):
        self.checkpoint()
        metadata = self.next_frame(timeout).metadata if exposure_metadata is None else exposure_metadata
        # A separate reader can already be in CAM_GetImage at the barrier.
        return flush_frames(metadata, timeout, self.stopped.wait, self._wait, in_flight_frames=1)

    def __enter__(self):
        workers = (self.display, self.capture) if self.show else (self.capture,)
        self.threads = [Thread(target=copy_context().run, args=(self.worker, fn))
                        for fn in workers]
        for thread in self.threads:
            thread.start()
        try:
            if self.show:
                while not self.ready.wait(.05):
                    self.checkpoint()
            self.checkpoint()
        except BaseException:
            self.__exit__(None,None,None)
            raise
        return self

    def __exit__(self,*exc):
        self.closed.set()
        for thread in self.threads:
            thread.join()
