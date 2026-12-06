"""Check real Tk widget updates using a hidden window and a synthetic journal."""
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
    try:
        with runtime.connection() as db:
            db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',
                       ('synthetic','fixture','running','reading fixture',None,0,str(tmp_path),time.time()))
        monkeypatch.setattr(tk,'Tk',lambda:window)
        def inspect():
            buttons=[button for frame in window.winfo_children() for button in frame.winfo_children()
                     if button.winfo_class()=='TButton' and button.cget('text')=='Pause']
            assert len(buttons)==1
            buttons[0].invoke()
        monkeypatch.setattr(window,'mainloop',inspect)
        observer.show()
        with runtime.connection() as db:
            assert runtime.current(db)['status']=='pause_requested'
            assert db.execute('SELECT heartbeat FROM viewer').fetchone()[0]>0
    finally:
        window.destroy()
