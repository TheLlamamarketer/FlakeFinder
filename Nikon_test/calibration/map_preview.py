"""Continuous camera reader and independent operator controls for optical runs."""
from threading import Condition, Event, Thread
from time import monotonic

import cv2
import numpy as np

from .camera import NikonCamera


class OperatorStop(Exception):
    pass


class MapPreview:
    def __init__(self, dll=None):
        self.dll = dll
        self.condition = Condition()
        self.closed = Event()
        self.stopped = Event()
        self.paused = Event()
        self.ready = Event()
        self.latest = None
        self.sequence = 0
        self.error = None
        self.label = "Connecting camera"

    def worker(self, function):
        try:
            function()
        except BaseException as exc:
            self.error = exc
        finally:
            with self.condition:
                self.condition.notify_all()

    def capture(self):
        with NikonCamera(self.dll) as camera:
            while not self.closed.is_set() and not self.stopped.is_set():
                frame = camera.next_frame()
                with self.condition:
                    self.latest = frame
                    self.sequence += 1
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
            while not self.closed.is_set() and not self.stopped.is_set():
                with self.condition:
                    frame, seq = self.latest,self.sequence
                state = (seq,self.paused.is_set(),self.label)
                if state != last:
                    if frame is None:
                        view = np.zeros((455,640,3),np.uint8)
                    else:
                        h,w = frame.pixels.shape[:2]
                        view = cv2.cvtColor(cv2.resize(frame.pixels,(640,max(1,round(640*h/w))),
                                                       interpolation=cv2.INTER_AREA),cv2.COLOR_RGB2BGR)
                        cv2.drawMarker(view,(320,view.shape[0]//2),(0,200,0),cv2.MARKER_CROSS,12)
                    bar = np.zeros((36,640,3),np.uint8)
                    bar[:,:160] = (80,65,35)
                    bar[:,160:320] = (40,40,150)
                    for x,label in [(8,"Resume" if state[1] else "Pause"),(168,"Stop run"),(326,state[2])]:
                        cv2.putText(bar,label,(x,24),0,.52,(255,255,255),1,cv2.LINE_AA)
                    cv2.imshow(title,np.vstack((bar,view)))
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
        with self.condition:
            target = self.sequence + count
            while self.sequence < target:
                if self.error or self.stopped.is_set():
                    self.checkpoint()
                left = deadline-monotonic()
                if left <= 0:
                    raise TimeoutError("Timed out waiting for live camera frame")
                self.condition.wait(min(.05,left))
            return self.latest

    def next_frame(self, timeout=10):
        self.checkpoint()
        return self._wait(1,monotonic()+timeout)

    def fresh_frame(self, timeout=10):
        self.checkpoint()
        deadline = monotonic()+timeout
        m = self._wait(1,deadline).metadata
        delay = (2*m["exposure_us"]+m["shutter_delay_us"])/1e6
        if monotonic()+delay >= deadline:
            raise TimeoutError("Exposure exceeds fresh frame timeout")
        self.stopped.wait(delay)
        # One read may already be underway at the barrier. Discard it and two more.
        return self._wait(4,deadline)

    def __enter__(self):
        self.threads = [Thread(target=self.worker,args=(fn,)) for fn in (self.display,self.capture)]
        for thread in self.threads:
            thread.start()
        try:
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
