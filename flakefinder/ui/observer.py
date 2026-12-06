"""A reconnectable local observer. Image conversion is display-only."""
import json
from pathlib import Path
import subprocess
import sys
import time

from flakefinder.runtime import connection, current, request


def show():
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image, ImageTk
    import io

    window=tk.Tk()
    window.title('FlakeFinder · Experiment viewer')
    window.minsize(660, 300)
    state=tk.StringVar(value='Waiting for a workflow')
    details=tk.StringVar()
    destination=tk.StringVar()
    ttl=ttk.Label(window,textvariable=state)
    ttl.pack(padx=10,pady=8)
    image=ttk.Label(window)
    image.pack()
    ttk.Label(window,textvariable=details,wraplength=650).pack(padx=8,pady=6)
    ttk.Label(window,textvariable=destination,wraplength=650).pack(padx=8,pady=4)
    buttons=ttk.Frame(window)
    buttons.pack(pady=8)
    question=ttk.Label(window,wraplength=620)
    question.pack()
    answer=tk.StringVar()
    entry=ttk.Entry(window,textvariable=answer,width=60)
    prompt_id=None
    def reply():
        if prompt_id:
            with connection() as db:
                db.execute('UPDATE prompts SET reply=? WHERE id=? AND run=? AND reply IS NULL',
                           (answer.get(),prompt_id,target))
            answer.set('')
    confirm=ttk.Button(window,text='Confirm operator response',command=reply)
    target=None
    last=None
    def send(action):
        if target:
            with connection() as db:
                request(db,target,action)
    controls={}
    for action in ('pause','resume','cancel'):
        controls[action]=ttk.Button(buttons,text=action.capitalize(),command=lambda a=action:send(a))
        controls[action].pack(side='left',padx=4)
    run_folder = None
    def review():
        if run_folder:
            subprocess.Popen([sys.executable, '-m', 'flakefinder', 'view', '--saved', str(run_folder)])
    saved = ttk.Button(buttons,text='Review saved files',command=review,state='disabled')
    saved.pack(side='left',padx=4)
    def tick():
        nonlocal target,last,prompt_id,run_folder
        now=time.time()
        with connection() as db:
            db.execute('INSERT OR REPLACE INTO viewer VALUES(1,?)',(now,))
            row=current(db)
            preview=db.execute('SELECT * FROM preview WHERE run=?',(row['id'],)).fetchone() if row else None
            prompt=db.execute('SELECT id,question FROM prompts WHERE run=? AND reply IS NULL ORDER BY rowid DESC LIMIT 1',
                              (row['id'],)).fetchone() if row and row['status']=='running' else None
        prompt_id=prompt['id'] if prompt else None
        if prompt:
            question.configure(text=prompt['question'])
            entry.pack()
            confirm.pack()
        else:
            question.configure(text='')
            entry.pack_forget()
            confirm.pack_forget()
        if row:
            target=row['id']
            state.set(f"{row['label']}    {row['status']}    {row['operation']}    Segment {row['revision']+1}")
            destination.set(f"Run directory: {row['evidence']}")
        run_folder = Path(row['evidence']) if row else None
        saved.configure(state='normal' if run_folder and run_folder.is_dir() else 'disabled')
        for action,button in controls.items():
            states={'pause':('running',),'resume':('paused',),'cancel':('running','starting','paused','pause_requested')}
            button.configure(state='normal' if row and row['status'] in states[action] else 'disabled')
        if preview:
            age=max(0.,now-preview['stamp'])
            info=json.loads(preview['metadata'])
            freshness = "Live frame" if age < 2 and row['status']=='running' else "Last frame"
            details.set(f"{freshness} {info['frame_number']} · {age:.1f} s old · "
                        f"{info['exposure_us']} µs · gain {info['gain']} · WB {info.get('white_balance_rgb')} · {info['color_format']}"
                        + (f" · scene {info['scene_code']}" if info.get('scene_code') is not None else '')
                        + ''.join(f"\n{k}: {v['value']} ({max(0.,now-v['read_unix']):.1f} s old)"
                                  for k,v in info.get('readbacks',{}).items()))
            if last!=preview['stamp']:
                picture=ImageTk.PhotoImage(Image.open(io.BytesIO(preview['jpeg'])))
                image.configure(image=picture)
                image.image=picture
                last=preview['stamp']
        else:
            image.configure(image='')
            details.set('Waiting for the first camera frame' if row and row['status']=='running' else 'No preview frames recorded')
            last=None
        window.after(300,tick)
    tick()
    window.mainloop()
