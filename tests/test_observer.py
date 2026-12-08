"""Check real Tk widget updates using a hidden window and a synthetic journal."""
import json
import sys
from threading import Event
import time
import tkinter as tk

import pytest

from flakefinder import ownership, runtime
from flakefinder.ui import observer


def test_attached_observer_submits_pause_without_a_camera(tmp_path,monkeypatch):
    monkeypatch.setattr(ownership,'state_dir',lambda:tmp_path)
    try:
        window=tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk display unavailable: {exc}')
    window.withdraw()
    launched=[]
    monkeypatch.setattr(observer.subprocess,'Popen',launched.append)
    try:
        with runtime.connection() as db:
            db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',
                       ('synthetic','fixture','running','reading fixture',None,0,str(tmp_path),time.time()))
        monkeypatch.setattr(tk,'Tk',lambda:window)
        def spin(condition):
            deadline = time.monotonic()+3
            while not condition():
                window.update()
                assert time.monotonic() < deadline
                time.sleep(.015)

        def run_state():
            with runtime.connection() as db:
                return dict(runtime.current(db))

        def inspect():
            buttons = {button.cget('text'):button for frame in window.winfo_children()
                       for button in frame.winfo_children() if button.winfo_class() == 'TButton'}
            spin(lambda: buttons['Pause'].instate(['!disabled']))
            from io import BytesIO
            from PIL import Image

            def preview(shape, frame):
                buf = BytesIO()
                Image.new("RGB", shape, "white").save(buf, "JPEG")
                with runtime.connection() as db:
                    db.execute("INSERT OR REPLACE INTO preview VALUES(1,?,?,?,?)", ("synthetic", time.time(),
                               json.dumps({"frame_number": frame, "stream": "sampled"}), buf.getvalue()))

            def has_label(text):
                return any(text in window.getvar(label.cget("textvariable"))
                           for parent in window.winfo_children() for label in parent.winfo_children()
                           if label.winfo_class() == "TLabel" and label.cget("textvariable"))

            original_y = buttons["Pause"].winfo_rooty()
            preview((640, 210), 8)
            spin(lambda: has_label("Latest acquired frame 8"))
            preview((192, 480), 9)
            spin(lambda: has_label("Latest acquired frame 9"))
            assert buttons["Pause"].winfo_rooty() == original_y
            with runtime.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                start = time.monotonic()
                buttons['Pause'].invoke()
                window.update()
                assert time.monotonic() - start < 1
            spin(lambda: run_state()['status'] == 'pause_requested')
            with runtime.connection() as db:
                db.execute("UPDATE runs SET status='paused',request=NULL WHERE id='synthetic'")
            spin(lambda: buttons['Resume'].instate(['!disabled']))
            buttons['Resume'].invoke()
            spin(lambda: run_state()['request'] == 'resume')
            spin(lambda: buttons['Stop run'].instate(['!disabled']))
            buttons['Stop run'].invoke()
            spin(lambda: run_state()['request'] == 'cancel')
            buttons['Review saved files'].invoke()
        monkeypatch.setattr(window,'mainloop',inspect)
        observer.show()
        assert launched==[[sys.executable,'-m','flakefinder','view','--saved',str(tmp_path)]]
        with runtime.connection() as db:
            assert runtime.current(db)['request']=='cancel'
            assert db.execute('SELECT heartbeat FROM viewer').fetchone()[0]>0
    finally:
        window.destroy()

def test_preview_drops_old_frames_and_publishes_pose_without_camera_frames(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import numpy as np
    from flakefinder.hardware import probing

    monkeypatch.setattr(ownership, "state_dir", lambda: tmp_path)
    active = {"id": "test", "directory": tmp_path}
    monkeypatch.setattr(runtime, "_active", active)
    started, release = Event(), Event()
    encoded = []
    encode = runtime.encode_preview

    def slow_encode(offered):
        index = offered[0].metadata["frame_number"]
        encoded.append(index)
        if index == 1:
            started.set()
            assert release.wait(5)
        return encode(offered)

    def offer(index):
        info = probing.ImageInfo()
        header = bytearray(bytes(info))
        header[99] = 80
        runtime.publish(SimpleNamespace(pixels=np.zeros((12, 16, 3), np.uint8),
                        metadata={"sdk_image_info_hex": header.hex(), "frame_number": index}))

    def wait_for(query, predicate):
        deadline = time.monotonic()+4
        while True:
            with runtime.connection() as db:
                row = db.execute(query).fetchone()
            if row and predicate(row):
                return row
            assert time.monotonic() < deadline
            time.sleep(.025)

    monkeypatch.setattr(runtime, "encode_preview", slow_encode)
    with runtime.preview_worker(active), runtime.camera_preview_stream():
        offer(1)
        assert started.wait(4)
        for index in range(2, 15):
            offer(index)
        release.set()
        wait_for("SELECT metadata FROM preview", lambda r: json.loads(r[0])["frame_number"] == 14)
        runtime.observed("z_um", 626.35)
        wait_for("SELECT readbacks FROM activity", lambda r: json.loads(r[0]).get("z_um", {}).get("value") == 626.35)
    assert encoded == [1, 14]
