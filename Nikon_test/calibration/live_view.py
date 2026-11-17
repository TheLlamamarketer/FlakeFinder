"""Direct DS-Fi3 viewer: Tk UI, isolated acquisition, one shared latest frame.

No camera settings or motion are changed. Original pixels are saved only on an
explicit snapshot request. Shared memory is bounded to one RGB48-sized frame.
"""

from collections import deque
from datetime import datetime
import json
import multiprocessing as mp
import os
from pathlib import Path
import queue
import tempfile
import threading
import time

import numpy as np

from .camera import Frame, NikonCamera
from .focus import METRICS, score
from .images import new_run_directory, validate_pixels, write_json, write_tiff
from .lab_support import Evidence, error_detail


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


def acquire(slot,stop,options,directory):
    """Child process owns all SDK calls and callback lifetime."""
    evidence = Evidence(directory)
    camera = None
    result = {"status":"failed"}
    try:
        evidence.log("Opening physical DS-Fi3; close NIS and other camera consumers")
        with NikonCamera(options["dll"],options["index"],access_retries=3,
                         diagnostic_sink=evidence.log) as camera:
            start = last_progress = time.monotonic()
            count = skipped = 0
            previous = None
            while not stop.is_set():
                frame = camera.next_frame(options["timeout"])
                now = time.monotonic()
                count += 1
                number = frame.metadata["frame_number"]
                if previous is not None:
                    gap = (number-previous)%65536
                    if not 0 < gap <= 32768:
                        raise RuntimeError(f"Frame number discontinuity: {previous} -> {number}")
                    skipped += gap-1
                previous = number
                statistics = {"acquired":count,"skipped":skipped,"fps":count/max(now-start,1e-9),
                              "recovered_errors":camera.recovered_access_errors,"published_monotonic_s":now}
                slot.publish(frame,statistics)
                if count == 1:
                    evidence.log("First live frame",metadata=frame.metadata)
                if now-last_progress >= 5:
                    evidence.log("Live camera",**statistics)
                    last_progress = now
            result = {"status":"complete" if not camera.recovered_access_errors else "needs_review",
                      "frames":count,"skipped":skipped,"snapshot":camera.snapshot()}
    except BaseException as exc:
        result = {"status":"failed","error":error_detail(exc),
                  "snapshot":camera.snapshot() if camera is not None else None}
        evidence.log("LIVE ACQUISITION FAILED",**result)
    finally:
        write_json(Path(directory)/"result.json",result)


def roi_bounds(shape,center,size):
    h,w = shape[:2]
    width,height = min(size,w),min(size,h)
    cx,cy = center if center is not None else (w//2,h//2)
    x = max(0,min(w-width,int(cx-width//2)))
    y = max(0,min(h-height,int(cy-height//2)))
    return x,y,x+width,y+height


def preview_pixels(pixels):
    """Fixed 0..65535 -> 0..255 for 16-bit display; no auto contrast stretch."""
    pixels = validate_pixels(pixels)
    return pixels if pixels.dtype == np.uint8 else (pixels >> 8).astype(np.uint8)


def save_snapshot(path,frame,context):
    # Drawings, display resize, 16-bit preview conversion and ROI crop never
    # modify the original array passed here.
    metadata = {**frame.metadata,"viewer_snapshot":context}
    write_tiff(path,frame.pixels,metadata)
    return {"path":str(path),"bytes":Path(path).stat().st_size,"metadata":metadata}


class Viewer:
    def __init__(self,root,args,directory):
        import tkinter as tk
        from tkinter import ttk
        self.tk,self.ttk,self.root,self.args = tk,ttk,root,args
        self.directory = directory
        self.evidence = Evidence(directory)
        self.context = mp.get_context("spawn")
        self.process = self.slot = self.stop = self.frame = None
        self.last_sequence = self.session = self.snapshot_number = self.saved_count = 0
        self.had_error = False
        self.paused = self.closing = self.error_seen = self.restarting = False
        self.center = None
        self.history = deque(maxlen=180)
        self.display_times = deque(maxlen=60)
        self.save_results = queue.Queue(maxsize=1)
        self.save_thread = None
        self.mapping = None
        self.image_ref = None
        self.metric = tk.StringVar(value=args.metric)
        self.zoom = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Opening camera...")
        self.information = tk.StringVar(value="Waiting for a real camera frame")
        self.focus_text = tk.StringVar(value="Focus score: --")
        self.message = tk.StringVar(value="Click the image to position the cyan focus region. S saves one original TIFF.")
        root.title("FlakeFinder | Nikon DS-Fi3 live view")
        root.geometry("1280x840")
        root.minsize(900,640)
        style = ttk.Style(root)
        style.theme_use("clam")
        outer = ttk.Frame(root,padding=12)
        outer.pack(fill="both",expand=True)
        ttk.Label(outer,text="Nikon DS-Fi3 · Live view",font=("Segoe UI",17,"bold")).pack(anchor="w")
        ttk.Label(outer,textvariable=self.status,font=("Segoe UI",11)).pack(anchor="w",pady=(4,8))
        self.canvas = tk.Canvas(outer,bg="#10171e",highlightthickness=0)
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Button-1>",self.select_roi)
        self.canvas.bind("<Configure>",lambda event:self.render())
        controls = ttk.Frame(outer)
        controls.pack(fill="x",pady=8)
        self.pause_button = ttk.Button(controls,text="Pause preview",command=self.toggle_pause)
        self.pause_button.pack(side="left")
        self.save_button = ttk.Button(controls,text="Save original TIFF (S)",command=self.snapshot,state="disabled")
        self.save_button.pack(side="left",padx=8)
        ttk.Button(controls,text="Reconnect",command=self.reconnect).pack(side="left")
        ttk.Checkbutton(controls,text="Focus region at 1:1",variable=self.zoom,command=self.render).pack(side="left",padx=10)
        ttk.Label(controls,text="Focus metric:").pack(side="left")
        combo = ttk.Combobox(controls,textvariable=self.metric,values=list(METRICS),state="readonly",width=12)
        combo.pack(side="left",padx=6)
        combo.bind("<<ComboboxSelected>>",lambda event:self.reset_focus())
        ttk.Button(controls,text="Reset graph",command=self.reset_focus).pack(side="right")
        ttk.Label(outer,textvariable=self.information).pack(anchor="w")
        ttk.Label(outer,textvariable=self.focus_text,font=("Segoe UI",11,"bold")).pack(anchor="w",pady=(6,0))
        self.graph = tk.Canvas(outer,height=90,bg="#17232e",highlightthickness=0)
        self.graph.pack(fill="x",pady=5)
        ttk.Label(outer,textvariable=self.message,wraplength=1200).pack(anchor="w")
        ttk.Label(outer,text="Snapshots and error logs: "+str(directory),wraplength=1200).pack(anchor="w",pady=(4,0))
        root.bind("<space>",self.space_key)
        root.bind("<Key-s>",lambda event:self.snapshot())
        root.bind("<Key-S>",lambda event:self.snapshot())
        root.bind("<Escape>",lambda event:self.close())
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.report_callback_exception = self.callback_error
        self.reconnect()
        root.after(40,self.tick)

    def reconnect(self):
        if self.process is not None and self.process.is_alive():
            self.restarting = True
            self.restart_started = time.monotonic()
            self.stop.set()
            self.message.set("Closing the camera session before reconnecting...")
            return
        if self.process is not None:
            self.process.join(0)
            self.process.close()
        self.session += 1
        self.session_dir = self.directory/f"camera_{self.session:02d}"
        self.slot = LatestFrame(self.context)
        self.stop = self.context.Event()
        self.last_sequence = 0
        self.error_seen = False
        self.paused = False
        self.restarting = False
        self.frame = None
        self.history.clear()
        self.display_times.clear()
        self.save_button.config(state="disabled")
        self.pause_button.config(text="Pause preview")
        self.status.set("Opening camera...")
        self.open_started = time.monotonic()
        options = {"dll":self.args.dll,"index":self.args.index,"timeout":self.args.timeout}
        self.process = self.context.Process(target=acquire,args=(self.slot,self.stop,options,self.session_dir))
        self.process.start()
        self.evidence.log("Live camera process started",session=self.session,pid=self.process.pid)

    def reset_focus(self):
        self.history.clear()
        if self.frame is not None:
            self.measure()
        self.draw_graph()

    def space_key(self,event):
        # Avoid also invoking a focused button/combobox via Tk's default binding.
        self.toggle_pause()
        return "break"

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_button.config(text="Resume preview" if self.paused else "Pause preview")
        self.message.set("Preview frozen; the camera continues. Saving preserves this displayed frame." if self.paused
                         else "Live preview resumed. Click the image to move the focus region.")
        self.display_times.clear()

    def measure(self):
        bounds = roi_bounds(self.frame.pixels.shape,self.center,self.args.roi_size)
        x0,y0,x1,y1 = bounds
        roi = self.frame.pixels[y0:y1,x0:x1]
        value = score(roi,self.metric.get())
        self.history.append(value)
        saturated = float(np.mean(roi==np.iinfo(roi.dtype).max))*100
        self.focus_text.set(f"{self.metric.get()}: {value:,.2f}   |   ROI {x1-x0} x {y1-y0} px   |   saturated channel samples {saturated:.2f}%")
        self.draw_graph()

    def draw_graph(self):
        self.graph.delete("all")
        if not self.history:
            return
        w,h = max(self.graph.winfo_width(),100),90
        lo,hi = min(self.history),max(self.history)
        span = max(hi-lo,abs(hi)*0.02,1e-9)
        points = []
        for i,value in enumerate(self.history):
            points.extend((8+i*(w-16)/max(1,len(self.history)-1),h-12-(value-lo)*(h-24)/span))
        if len(points)>=4:
            self.graph.create_line(*points,fill="#63d5c5",width=2)
        self.graph.create_text(8,6,anchor="nw",text=f"Recent displayed frames · min {lo:,.1f} / max {hi:,.1f}",fill="#dce7ef")

    def render(self):
        if self.frame is None:
            return
        from PIL import Image,ImageTk
        a = self.frame.pixels
        x0,y0,x1,y1 = roi_bounds(a.shape,self.center,self.args.roi_size)
        w,h = max(self.canvas.winfo_width(),1),max(self.canvas.winfo_height(),1)
        if self.zoom.get():
            # A genuine native-pixel crop around the ROI; no interpolation.
            cx,cy = (x0+x1)//2,(y0+y1)//2
            width,height = min(w,a.shape[1]),min(h,a.shape[0])
            vx0 = max(0,min(a.shape[1]-width,cx-width//2))
            vy0 = max(0,min(a.shape[0]-height,cy-height//2))
            vx1,vy1 = vx0+width,vy0+height
            image = Image.fromarray(preview_pixels(a[vy0:vy1,vx0:vx1]))
        else:
            vx0,vy0,vx1,vy1 = 0,0,a.shape[1],a.shape[0]
            image = Image.fromarray(preview_pixels(a))
            scale = min(w/image.width,h/image.height,1)
            image = image.resize((max(1,int(image.width*scale)),max(1,int(image.height*scale))),Image.Resampling.BILINEAR)
        dx,dy = (w-image.width)//2,(h-image.height)//2
        sx,sy = image.width/(vx1-vx0),image.height/(vy1-vy0)
        self.mapping = (dx,dy,image.width,image.height,vx0,vy0,sx,sy)
        self.image_ref = ImageTk.PhotoImage(image,master=self.root)
        self.canvas.delete("all")
        self.canvas.create_image(dx,dy,anchor="nw",image=self.image_ref)
        self.canvas.create_rectangle(dx+(x0-vx0)*sx,dy+(y0-vy0)*sy,
                                     dx+(x1-vx0)*sx,dy+(y1-vy0)*sy,outline="#4ce5f1",width=2)

    def select_roi(self,event):
        if self.mapping is None:
            return
        dx,dy,w,h,vx,vy,sx,sy = self.mapping
        if dx <= event.x < dx+w and dy <= event.y < dy+h:
            self.center = (int(vx+(event.x-dx)/sx),int(vy+(event.y-dy)/sy))
            self.reset_focus()
            self.render()

    def snapshot(self):
        if self.frame is None or self.closing or (self.save_thread is not None and self.save_thread.is_alive()):
            return
        self.snapshot_number += 1
        path = self.directory/f"snapshot_{self.snapshot_number:04d}.tif"
        frame = self.frame  # Immutable displayed array, retained until this write completes.
        context = {"paused":self.paused,"metric":self.metric.get(),
                   "roi_xyxy":roi_bounds(frame.pixels.shape,self.center,self.args.roi_size),
                   "saved_at":datetime.now().astimezone().isoformat()}
        self.save_button.config(state="disabled")
        self.message.set("Saving one full-resolution original TIFF...")
        def save():
            try:
                result = {"ok":True,**save_snapshot(path,frame,context)}
            except Exception as exc:
                result = {"ok":False,"error":error_detail(exc)}
            self.save_results.put(result)
        self.save_thread = threading.Thread(target=save,name="viewer-snapshot",daemon=False)
        self.save_thread.start()

    def tick(self):
        now = time.monotonic()
        if not self.paused and not self.closing and not self.restarting:
            update = self.slot.read(self.last_sequence)
            if update is not None:
                self.last_sequence,self.frame,self.statistics = update
                self.display_times.append(now)
                self.measure()
                self.render()
                self.save_button.config(state="normal" if self.save_thread is None or not self.save_thread.is_alive() else "disabled")
        try:
            saved = self.save_results.get_nowait()
            self.evidence.log("SNAPSHOT RESULT",**saved)
            self.saved_count += int(saved["ok"])
            self.had_error |= not saved["ok"]
            self.message.set("Saved "+saved["path"] if saved["ok"] else "Snapshot failed: "+saved["error"]["message"])
            self.save_button.config(state="normal" if self.frame is not None else "disabled")
        except queue.Empty:
            pass
        alive = self.process.is_alive()
        if self.frame is not None:
            m,s = self.frame.metadata,self.statistics
            age = max(0,now-s["published_monotonic_s"])
            displayed = (len(self.display_times)-1)/(self.display_times[-1]-self.display_times[0]) if len(self.display_times)>1 else 0
            state = "PAUSED" if self.paused else "STALE" if age>2 else "LIVE"
            self.status.set(f"{state}  |  frame {m['frame_number']}  |  displayed frame age {age:.2f} s")
            self.information.set(f"{m['width']} x {m['height']}  {m['color_format']}  |  exposure {m['exposure_us']/1000:.2f} ms (mode {m['exposure_mode']})  |  gain code {m['gain']}  |  camera delivery {s['fps']:.1f} fps / display {displayed:.1f} fps  |  skipped {s['skipped']}  |  recovered errors {s['recovered_errors']}")
        last_publish = self.slot.heartbeat.value or self.open_started
        if alive and now-last_publish>self.args.timeout+3:
            self.status.set("Camera stopped responding. Reconnect or close the viewer to stop this session.")
        if not alive and not self.error_seen:
            self.error_seen = True
            path = self.session_dir/"result.json"
            result = json.loads(path.read_text()) if path.exists() else {"status":"failed","error":{"message":f"Camera process ended with code {self.process.exitcode}"}}
            self.had_error |= result["status"] != "complete"
            self.evidence.log("CAMERA PROCESS ENDED",result=result)
            self.message.set("Camera stopped: "+str(result.get("error",{}).get("message",result["status"]))+". See camera log; Reconnect retries.")
        if not alive:
            self.status.set("CAMERA STOPPED — displayed frame is stale")
        if self.restarting and not self.closing:
            if alive and now-self.restart_started>2:
                self.evidence.log("Forced termination for reconnect; SDK cleanup could not finish")
                self.had_error = True
                self.process.terminate()
                self.process.join(0.1)
                alive = self.process.is_alive()
            if not alive:
                self.reconnect()
            else:
                self.status.set("Reconnecting: waiting for the previous camera session to close...")
        if self.closing:
            if alive and now-self.close_started>2:
                self.evidence.log("Forced camera process termination after close deadline; SDK cleanup could not finish")
                self.had_error = True
                self.process.terminate()
                self.process.join(0.1)
                alive = self.process.is_alive()
            saving = self.save_thread is not None and self.save_thread.is_alive()
            if not alive and not saving:
                self.root.destroy()
                return
            self.status.set("Closing camera..." if not saving else "Finishing the requested snapshot write...")
        self.root.after(40,self.tick)

    def close(self):
        if not self.closing:
            self.closing = True
            self.close_started = time.monotonic()
            self.stop.set()
            self.save_button.config(state="disabled")

    def callback_error(self,kind,exc,tb):
        import traceback
        detail = error_detail(exc)
        detail["traceback"] = "".join(traceback.format_exception(kind,exc,tb))
        self.evidence.log("VIEWER UI FAILED",error=detail)
        self.had_error = True
        self.close()
        self.root.after(2500,self.root.destroy)

    def shutdown(self):
        if self.stop is not None:
            self.stop.set()
        if self.process is not None:
            self.process.join(2)
            if self.process.is_alive():
                self.had_error = True
                self.process.terminate()
                self.process.join(1)
            self.process.close()
        if self.save_thread is not None:
            self.save_thread.join()
        try:
            saved = self.save_results.get_nowait()
            self.evidence.log("SNAPSHOT RESULT",**saved)
            self.saved_count += int(saved["ok"])
            self.had_error |= not saved["ok"]
        except queue.Empty:
            pass


def run(args):
    if not 0 < args.timeout <= 120 or not np.isfinite(args.timeout):
        raise ValueError("Viewer timeout must be in (0,120] seconds")
    if not 16 <= args.roi_size <= 2048:
        raise ValueError("ROI size must be 16..2048 pixels")
    if args.backend == "opencv":
        from .live_cv_view import run as cv_run
        return cv_run(args)
    # Check GUI availability before opening the camera or creating output.
    try:
        import tkinter as tk
        from PIL import ImageTk
        root = tk.Tk()
    except Exception as exc:
        if args.backend == "tk":
            raise RuntimeError("Tk could not create the viewer window. Check with 'python -m tkinter' "
                               f"or select --backend opencv. Camera was not opened. Original error: {exc}") from exc
        print(f"Tk window unavailable ({exc}); using the OpenCV viewer. Camera has not been opened yet.",flush=True)
        from .live_cv_view import run as cv_run
        return cv_run(args)
    root.withdraw()
    viewer = None
    try:
        output = args.output or Path(os.environ.get("LOCALAPPDATA",tempfile.gettempdir()))/"FlakeFinder"/datetime.now().strftime("viewer_%Y%m%d_%H%M%S")
        directory = new_run_directory(output).resolve()
        print(f"Live viewer output: {directory}\nClose NIS and other camera tests first. No images are saved automatically.",flush=True)
        viewer = Viewer(root,args,directory)
        root.deiconify()
        root.mainloop()
    finally:
        if viewer is not None:
            viewer.shutdown()
            write_json(directory/"viewer.json",{"status":"needs_review" if viewer.had_error else "complete",
                       "camera_sessions":viewer.session,"requested_snapshots":viewer.snapshot_number,
                       "completed_snapshots":viewer.saved_count,"automatic_image_saving":False})
        try:
            root.destroy()
        except tk.TclError:
            pass
    return 2 if viewer.had_error else 0
