"""OpenCV fallback UI sharing the same isolated camera and bounded frame slot."""

from collections import deque
import json
import multiprocessing as mp
import time

import cv2
import numpy as np

from flakefinder.imaging.focus import METRICS,score
from flakefinder.imaging.images import new_run_directory,write_json
from flakefinder.diagnostics.lab_support import Evidence
from flakefinder.imaging.frame_display import FrameDisplay, viewer_display
from flakefinder.ui.live_view import (LatestFrame, acquire, camera_options, camera_wait, exposure_label, open_stage, preview_pixels, preview_ready,
                        roi_bounds, save_snapshot, stability_text)
from flakefinder.storage.local_output import local_run_path


def run(args):
    from flakefinder.ownership import reservation
    with reservation():
        return _run(args)


def _run(args):
    title = "FlakeFinder | Nikon DS-Fi3 live view (OpenCV)"
    # Prove a GUI can be created before opening hardware.
    cv2.namedWindow(title,cv2.WINDOW_AUTOSIZE)
    process = stop = None
    stage = None
    jog_buttons = []
    pressed = released = None
    evidence = None
    frame = display = None
    resolver = FrameDisplay()
    count = 0
    failed = paused = zoom = False
    center = None
    sequence = 0
    metric = args.metric
    history = deque(maxlen=180)
    mapping = None
    context = mp.get_context("spawn")
    try:
        output = args.output or local_run_path("viewer",getattr(args,"output_root",None))
        directory = new_run_directory(output).resolve()
        evidence = Evidence(directory)
        evidence.log("OpenCV live viewer",output=str(directory),automatic_image_saving=False)
        slot = LatestFrame(context)
        stop = context.Event()
        session_dir = directory/"camera_01"
        process = context.Process(target=acquire,args=(slot,stop,camera_options(args),session_dir))
        process.start()
        stage = open_stage(context,args,evidence)
        if getattr(args,"allow_jog",False) or getattr(args,"z_bounds",None):
            jog_buttons = [(axis,sign,12+i*68) for i,(axis,sign) in
                           enumerate((a,s) for a in 'xyz' for s in (-1,1))]
        started = time.monotonic()
        message = "Click image: move focus ROI. S: save original PNG. No automatic image saving."
        ended = False
        def mouse(event,x,y,flags,unused):
            nonlocal center,pressed,released
            hit = next(((axis,sign) for axis,sign,left in jog_buttons
                        if 842<=y<=873 and left<=x<=left+57),None)
            if event==cv2.EVENT_LBUTTONDOWN:
                pressed = hit
            elif event==cv2.EVENT_LBUTTONUP:
                released = hit if pressed == hit else None
                pressed = None
            if event==cv2.EVENT_LBUTTONDOWN and mapping is not None:
                dx,dy,width,height,vx,vy,sx,sy = mapping
                if dx<=x<dx+width and dy<=y<dy+height:
                    center = (int(vx+(x-dx)/sx),int(vy+(y-dy)/sy))
                    history.clear()
        cv2.setMouseCallback(title,mouse)
        while True:
            now = time.monotonic()
            update = slot.read(sequence) if not paused else None
            if update is not None:
                sequence,frame,statistics = update
                display = viewer_display(frame, stage, resolver, args)
                x0,y0,x1,y1 = roi_bounds(frame.pixels.shape,center,args.roi_size)
                history.append(score(frame.pixels[y0:y1,x0:x1],metric))
            panel = np.full((881 if jog_buttons else 840,1280,3),(30,23,16),np.uint8)
            def text(line,x,y,color=(230,230,230)):
                # Metadata/path strings may contain Unicode; keep full text in logs.
                cv2.putText(panel,line,(x,y),cv2.FONT_HERSHEY_SIMPLEX,0.5,color,1,cv2.LINE_AA)
            if frame is not None:
                a = display.pixels
                x0,y0,x1,y1 = roi_bounds(a.shape,center,args.roi_size)
                if zoom:
                    width,height = min(1280,a.shape[1]),min(620,a.shape[0])
                    cx,cy = (x0+x1)//2,(y0+y1)//2
                    vx = max(0,min(a.shape[1]-width,cx-width//2))
                    vy = max(0,min(a.shape[0]-height,cy-height//2))
                    image = preview_pixels(a[vy:vy+height,vx:vx+width])
                    sx=sy=1.0
                else:
                    vx=vy=0
                    sx=sy=min(1280/a.shape[1],620/a.shape[0],1)
                    image = cv2.resize(preview_pixels(a),(max(1,int(a.shape[1]*sx)),max(1,int(a.shape[0]*sy))))
                if image.ndim==2:
                    image = cv2.cvtColor(image,cv2.COLOR_GRAY2BGR)
                else:
                    image = cv2.cvtColor(image,cv2.COLOR_RGB2BGR)
                h,w = image.shape[:2]
                dx,dy = (1280-w)//2,64+(620-h)//2
                panel[dy:dy+h,dx:dx+w] = image
                mapping = (dx,dy,w,h,vx,vy,sx,sy)
                cv2.rectangle(panel,(int(dx+(x0-vx)*sx),int(dy+(y0-vy)*sy)),
                              (int(dx+(x1-vx)*sx),int(dy+(y1-vy)*sy)),(240,230,70),1)
                m,s = frame.metadata,statistics
                age = max(0,now-s["published_monotonic_s"])
                state = "CAMERA STOPPED" if not process.is_alive() else "PAUSED" if paused else "STALE" if age>camera_wait(2, frame) else "LIVE"
                text(f"{state} | Flat field: {display.status} | Frame {m['frame_number']} | Age {age:.2f}s | Camera delivery {s['fps']:.1f} fps | Skipped {s['skipped']} | Recovered errors {s['recovered_errors']}"+stability_text(s),12,22)
                text(f"{m['width']}x{m['height']} {m['color_format']} | Exposure {exposure_label(m)} | Gain code {m['gain']} | {metric}: {history[-1] if history else 0:.2f}",12,45)
            else:
                text("Opening physical DS-Fi3. Close NIS and other camera consumers.",12,30)
            if history:
                lo,hi = min(history),max(history)
                span = max(hi-lo,abs(hi)*0.02,1e-9)
                points = np.array([(12+int(i*1256/max(1,len(history)-1)),780-int((v-lo)*70/span))
                                   for i,v in enumerate(history)],np.int32)
                cv2.polylines(panel,[points],False,(180,220,80),1,cv2.LINE_AA)
            text(message[:155],12,702)
            text("Space: pause/resume | S: save PNG | M: change metric | Z: native pixels | C: clear graph | Q/Esc: close",12,806)
            text("Output: "+str(directory),12,829)
            alive = process.is_alive()
            if stage:
                live = bool(alive and not paused and frame is not None and preview_ready(statistics))
                if released:
                    stage.jog(*released,live)
                    released = None
                text(stage.tick(live),12,724)
                for axis,sign,left in jog_buttons:
                    enabled = live and stage.ready(axis) and not isinstance(stage.pending,tuple)
                    color = (180,220,80) if enabled else (100,100,100)
                    cv2.rectangle(panel,(left,842),(left+57,873),color,1)
                    text(axis.upper()+('+' if sign>0 else '-'),left+17,864,color)
            if not alive and not ended:
                ended = True
                path = session_dir/"result.json"
                result = json.loads(path.read_text()) if path.exists() else {"status":"failed","error":{"message":f"Process exited ({process.exitcode})"}}
                failed |= result["status"]!="complete"
                evidence.log("CAMERA PROCESS ENDED",result=result)
                message = "Camera stopped: "+str(result.get("error",{}).get("message",result["status"]))+". Close and reopen viewer to retry."
            if alive and now-(slot.heartbeat.value or started)>camera_wait(args.timeout, frame)+3:
                text("CAMERA NOT RESPONDING. Q closes and bounds camera shutdown.",12,670,(50,100,255))
            cv2.imshow(title,panel)
            key = cv2.waitKey(20)&0xff
            try:
                visible = cv2.getWindowProperty(title,cv2.WND_PROP_VISIBLE)>=1
            except cv2.error:
                visible = False
            if key in (27,ord("q")) or not visible:
                break
            if key==ord(" "):
                paused=not paused
            elif key==ord("z"):
                zoom=not zoom
            elif key==ord("c"):
                history.clear()
            elif key==ord("m"):
                names=list(METRICS)
                metric=names[(names.index(metric)+1)%len(names)]
                history.clear()
            elif key==ord("s") and frame is not None:
                count+=1
                try:
                    metadata = {"paused":paused,"metric":metric,"roi_xyxy":roi_bounds(frame.pixels.shape,center,args.roi_size)}
                    if stage:
                        metadata['stage_at_snapshot_request'] = stage.snapshot()
                    saved = save_snapshot(directory/f"snapshot_{count:04d}.png",frame,metadata,display=display)
                    evidence.log("SNAPSHOT SAVED",**saved)
                    message = ("Raw saved. Preview failed: "+saved["display_error"] if "display_error" in saved
                               else f"Saved in {saved['write_s']:.3f}s to {saved['path']}")
                except Exception as exc:
                    from flakefinder.diagnostics.lab_support import error_detail
                    evidence.log("SNAPSHOT FAILED",error=error_detail(exc))
                    message="Snapshot failed: "+str(exc)
                    failed=True
    except BaseException as exc:
        failed=True
        if evidence is not None:
            from flakefinder.diagnostics.lab_support import error_detail
            evidence.log("VIEWER FAILED",error=error_detail(exc))
        raise
    finally:
        if stop is not None:
            stop.set()
        if stage:
            stage.close()
        if process is not None:
            process.join(camera_wait(2, frame))
            if process.is_alive():
                failed=True
                evidence.log("Forced camera termination after shutdown deadline; SDK cleanup could not finish")
                process.terminate()
                process.join(1)
            process.close()
        try:
            cv2.destroyWindow(title)
        except cv2.error:
            pass
        if evidence is not None:
            write_json(directory/"viewer.json",{"status":"needs_review" if failed else "complete",
                       "requested_snapshots":count,"automatic_image_saving":False,"UI":"OpenCV"})
    return 2 if failed else 0
