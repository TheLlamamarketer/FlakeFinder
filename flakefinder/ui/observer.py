"""Independent, reconnectable viewer for service-managed experiments."""
import io
import json
from pathlib import Path
from queue import Empty, SimpleQueue
import sqlite3
import subprocess
import sys
from threading import Event, Thread
import time

from flakefinder.runtime import CONTROL_STATES, connection, current, request


def follow(stop, controls, latest):
    """Keep control submission, heartbeat and SQLite polling off the GUI thread."""
    pending = None
    feedback = ""
    acknowledged = None
    while not stop.is_set():
        if pending is None:
            try:
                pending = controls.get_nowait()
            except Empty:
                pass
        try:
            with connection(timeout=.15) as db:
                if pending:
                    action, uid, value, ticket = pending
                    if action == "reply":
                        done = db.execute(
                            "UPDATE prompts SET reply=? WHERE id=? AND run=? AND reply IS NULL",
                            (value[1], value[0], uid)).rowcount
                    else:
                        done = request(db, uid, action)
                    feedback = "Request sent." if done else "Request no longer applies to the current run."
                db.execute("INSERT OR REPLACE INTO viewer VALUES(1,?)", (time.time(),))
                run = current(db)
                preview = activity = prompt = None
                if run:
                    key = (run["id"],)
                    preview = db.execute("SELECT * FROM preview WHERE run=?", key).fetchone()
                    activity = db.execute("SELECT * FROM activity WHERE run=?", key).fetchone()
                    if run["status"] == "running":
                        prompt = db.execute(
                            "SELECT id,question FROM prompts WHERE run=? AND reply IS NULL ORDER BY rowid DESC LIMIT 1",
                            key).fetchone()
            if pending:
                acknowledged = ticket
            pending = None
            latest[0] = (run, preview, activity, prompt, feedback, "", acknowledged)
        except sqlite3.Error:
            run, preview, activity, prompt, feedback, _, ack = latest[0]
            latest[0] = (run, preview, activity, prompt, feedback, "Waiting for the local service database.", ack)
        stop.wait(.15)


def state_text(run, restart):
    if run["request"] == "cancel":
        return "Stop requested. Waiting for the current operation to reach a checkpoint."
    if run["status"] == "pause_requested":
        return "Pause requested. Waiting for the current operation to reach a checkpoint."
    if run["status"] == "paused" and restart:
        return "Paused. Stop this run and verify a fresh start pose to continue."
    return {"cancelled": "Stopped"}.get(run["status"], run["status"].capitalize())


def show():
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image, ImageTk

    window = tk.Tk()
    window.title("FlakeFinder | Experiment viewer")
    window.geometry("900x730")
    window.minsize(630, 515)
    window.columnconfigure(0, weight=1)
    window.rowconfigure(2, weight=1)

    actions = ttk.Frame(window, padding=(12, 8))
    actions.grid(row=0, column=0, sticky="ew")
    toolbar = {}
    controls = SimpleQueue()
    stop = Event()
    latest = [(None, None, None, None, "", "", None)]
    target = run_folder = prompt_id = awaiting = None

    def send(action, value=None):
        nonlocal awaiting
        if target and (awaiting is None or action == "cancel"):
            awaiting = object()
            controls.put((action, target, value, awaiting))
            notice.set("Sending request...")

    for action, label in (("pause", "Pause"), ("resume", "Resume"), ("cancel", "Stop run")):
        button = ttk.Button(actions, text=label, command=lambda a=action: send(a), state="disabled")
        button.pack(side="left", padx=(0, 7))
        toolbar[action] = button

    def review():
        if run_folder:
            subprocess.Popen([sys.executable, "-m", "flakefinder", "view", "--saved", str(run_folder)])

    saved = ttk.Button(actions, text="Review saved files", command=review, state="disabled")
    saved.pack(side="right")

    heading = ttk.Frame(window, padding=(12, 0, 12, 8))
    heading.grid(row=1, column=0, sticky="ew")
    title = tk.StringVar(value="Waiting for an experiment")
    state = tk.StringVar()
    operation = tk.StringVar()
    ttk.Label(heading, textvariable=title, font=("Segoe UI", 13, "bold"), anchor="w").pack(fill="x")
    ttk.Label(heading, textvariable=state, anchor="w").pack(fill="x")
    ttk.Label(heading, textvariable=operation, anchor="w").pack(fill="x")

    canvas = tk.Canvas(window, background="#181c20", highlightthickness=0, width=1, height=1)
    canvas.grid(row=2, column=0, sticky="nsew", padx=12)
    blank = canvas.create_text(0, 0, text="Waiting for camera frames", fill="#d2dae0")
    item = canvas.create_image(0, 0)
    pixel_image = photo = last_frame = last_draw = None

    def redraw(_event=None):
        nonlocal photo, last_draw
        w, h = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
        for element in (item, blank):
            canvas.coords(element, w//2, h//2)
        key = (last_frame, w, h)
        if key == last_draw:
            return
        last_draw = key
        if pixel_image is None:
            canvas.itemconfigure(item, image="")
            canvas.itemconfigure(blank, state="normal")
            photo = None
        else:
            fitted = pixel_image.copy()
            fitted.thumbnail((w, h), Image.Resampling.BILINEAR)
            photo = ImageTk.PhotoImage(fitted)
            canvas.itemconfigure(item, image=photo)
            canvas.itemconfigure(blank, state="hidden")

    canvas.bind("<Configure>", redraw)

    footer = ttk.Frame(window, padding=(12, 7, 12, 8))
    footer.grid(row=3, column=0, sticky="ew")
    footer.columnconfigure(0, weight=1)
    camera, pose, destination, notice, answer = (tk.StringVar() for _ in range(5))
    for i, value in enumerate((camera, pose, destination, notice)):
        ttk.Label(footer, textvariable=value, anchor="w").grid(row=i, column=0, columnspan=2, sticky="ew")
    prompt_box = tk.Text(footer, height=2, width=1, wrap="word", state="disabled",
                         highlightthickness=0, borderwidth=0)
    prompt_box.grid(row=4, column=0, sticky="ew")
    scroll = ttk.Scrollbar(footer, orient="vertical", command=prompt_box.yview)
    scroll.grid(row=4, column=1, sticky="ns")
    prompt_box.configure(yscrollcommand=scroll.set)
    entry = ttk.Entry(footer, textvariable=answer, state="disabled")
    entry.grid(row=5, column=0, sticky="ew", padx=(0, 6))

    def reply(_event=None):
        if prompt_id:
            send("reply", (prompt_id, answer.get()))

    entry.bind("<Return>", reply)
    confirm = ttk.Button(footer, text="Send response", command=reply, state="disabled")
    confirm.grid(row=5, column=1)

    def poll():
        nonlocal target, run_folder, prompt_id, pixel_image, last_frame, awaiting
        snapshot = latest[0]
        run, preview, activity, prompt, feedback, error, ack = snapshot
        uid = run["id"] if run else None
        if uid != target:
            target = uid
            answer.set("")
        if awaiting is ack:
            awaiting = None
        readbacks = json.loads(activity["readbacks"]) if activity else {}
        restart = readbacks.get("pause_mode", {}).get("value") == "restart"
        title.set(f'{run["label"]} | Segment {run["revision"]+1}' if run else "Waiting for an experiment")
        state.set(state_text(run, restart) if run else "No active workflow")
        operation.set(" | ".join(x for x in (run["operation"] if run else "",
                                              readbacks.get("progress", {}).get("value", "")) if x))
        for action, control in toolbar.items():
            enabled = (run and run["status"] in CONTROL_STATES[action] and run["request"] != "cancel"
                       and (awaiting is None or action == "cancel") and not (action == "resume" and restart))
            control.configure(state="normal" if enabled else "disabled")
        run_folder = Path(run["evidence"]) if run else None
        destination.set(f"Saved files: {run_folder}" if run_folder else "")
        saved.configure(state="normal" if run_folder else "disabled")
        now = time.time()
        reading = []
        if "tango_native_position" in readbacks:
            xy = readbacks["tango_native_position"]
            reading.append("Stage " + ", ".join(f"{n:.4f}" for n in xy["value"])
                           + f' ({max(0., now-xy["read_unix"]):.1f} s old)')
        if "z_um" in readbacks:
            z = readbacks["z_um"]
            reading.append(f'Z {z["value"]:.3f} um ({max(0., now-z["read_unix"]):.1f} s old)')
        if "objective" in readbacks:
            reading.append(f'{readbacks["objective"]["value"]["magnification"]:g}x')
        prediction = readbacks.get("surface_prediction", {}).get("value")
        if prediction and prediction.get("predicted_z_um") is not None:
            reading.append(f'Predicted Z {prediction["predicted_z_um"]:.2f} um')
        optics = readbacks.get("optics", {}).get("value")
        if optics:
            mode = {1: "BF", 2: "DF"}.get(optics.get("observation_mode"), "Mode unknown")
            aperture = optics.get("aperture_mm")
            reading.append(f'{mode}  |  {aperture:g} mm iris' if aperture is not None else mode)
        pose.set(" | ".join(reading) or "No stage readback recorded")
        key = (uid, preview["stamp"]) if preview else None
        if key != last_frame:
            last_frame = key
            try:
                pixel_image = Image.open(io.BytesIO(preview["jpeg"])).copy() if preview else None
            except OSError:
                pixel_image = None
            redraw()
        if preview:
            info = json.loads(preview["metadata"])
            age = max(0., now-preview["stamp"])
            continuous = (info.get("stream") == "continuous" and
                          readbacks.get("camera_stream", {}).get("value") == "open" and age < 1.5)
            kind = ("Live preview" if continuous else "Latest acquired frame"
                    if info.get("stream") == "sampled" and age < 1.5 else "Last frame")
            fields = [f'{kind} {info.get("frame_number", "")} | {age:.1f} s old']
            if info.get("exposure_us") is not None:
                fields.append(f'{info["exposure_us"]/1000:g} ms')
            if info.get("gain") is not None:
                fields.append(f'Gain {info["gain"]}')
            if info.get("scene_code") is not None:
                fields.append(f'Scene {info["scene_code"]}')
            camera.set(" | ".join(fields))
        else:
            camera.set("No preview frame for this workflow")
        if awaiting is None or error:
            notice.set(error or readbacks.get("preview_error", {}).get("value") or feedback)
        new_prompt = prompt["id"] if prompt else None
        if new_prompt != prompt_id:
            answer.set("")
            prompt_box.configure(state="normal")
            prompt_box.delete("1.0", "end")
            if prompt:
                prompt_box.insert("1.0", prompt["question"])
            prompt_box.configure(state="disabled")
        prompt_id = new_prompt
        entry.configure(state="normal" if prompt else "disabled")
        confirm.configure(state="normal" if prompt and awaiting is None else "disabled")
        window.after(100, poll)

    worker = Thread(target=follow, args=(stop, controls, latest), name="observer-controls", daemon=True)
    worker.start()
    poll()
    try:
        window.mainloop()
    finally:
        stop.set()
        worker.join(timeout=.5)
