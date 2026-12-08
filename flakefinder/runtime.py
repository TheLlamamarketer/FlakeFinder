"""Local attended workflow coordinator. The observer never opens a hardware handle."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
from functools import wraps
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

from . import ownership
from .workspace import ROOT

_active = None
supervisor = None
_gate = threading.Lock()
_TERMINAL = {'completed','cancelled','failed'}
CONTROL_STATES = {'pause':('running',), 'resume':('paused',), 'cancel':('starting','running','pause_requested','paused')}
_in_block = ContextVar('instrument_block',default=False)
_preview_source = ContextVar('preview_source', default='sampled')


def attended():
    return _active is not None


def run_directory():
    return _active['directory'] if _active else None


def atomic_operation(label):
    """Keep coordinated native operations together until both axes settle."""
    def decorate(function):
        @wraps(function)
        def guarded(*args,**kwargs):
            checkpoint(label)
            token=_in_block.set(True)
            try:
                return function(*args,**kwargs)
            finally:
                _in_block.reset(token)
        return guarded
    return decorate


@contextmanager
def connection(*, timeout=3):
    folder = ownership.state_dir()
    folder.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(folder/'viewer.sqlite3',timeout=timeout)) as db:
        db.row_factory = sqlite3.Row
        db.executescript('''
          CREATE TABLE IF NOT EXISTS viewer(id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL);
          CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, label TEXT, status TEXT, operation TEXT,
            request TEXT, revision INTEGER, evidence TEXT, updated REAL);
          CREATE TABLE IF NOT EXISTS prompts(id TEXT PRIMARY KEY, run TEXT, question TEXT, reply TEXT);
          CREATE TABLE IF NOT EXISTS preview(id INTEGER PRIMARY KEY CHECK(id=1), run TEXT, stamp REAL,
            metadata TEXT, jpeg BLOB);
          CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY CHECK(id=1), run TEXT,
            stamp REAL, readbacks TEXT);
        ''')
        with db:
            yield db


def current(db):
    return db.execute('SELECT * FROM runs ORDER BY rowid DESC LIMIT 1').fetchone()


def request(db, uid, action):
    if action not in CONTROL_STATES:
        raise ValueError('Unknown control')
    db.execute('BEGIN IMMEDIATE')
    row = current(db)
    if row is None or row['id'] != uid or row['status'] not in CONTROL_STATES[action] or row['request']=='cancel':
        return False
    state = 'pause_requested' if action=='pause' else row['status']
    db.execute('UPDATE runs SET request=?,status=?,updated=? WHERE id=?',(action,state,time.time(),uid))
    return True


def event(name, **detail):
    if _active:
        with _gate, (_active['directory']/'events.jsonl').open('a',encoding='utf8') as stream:
            stream.write(json.dumps(dict(schema_version=1,time_unix=time.time(),event=name,**detail),allow_nan=False)+'\n')


class Cancelled(RuntimeError):
    pass


def checkpoint(operation, *, segmented=False):
    """Call at command boundaries, before precondition readback and native commands."""
    if not _active or _in_block.get():
        return 0
    if _active.get('stopped'):
        raise Cancelled('Workflow stopped; inspect instrument state')
    uid = _active['id']
    paused = False
    while True:
        if supervisor and not ownership.alive(*supervisor):
            _active['stopped']=True
            raise Cancelled('Instrument service exited; inspect instrument state')
        with connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM runs WHERE id=?',(uid,)).fetchone()
            observer = db.execute('SELECT heartbeat FROM viewer WHERE id=1').fetchone()
            visible = observer is not None and 0 <= time.time()-observer[0] < 4.
            if row['request']=='cancel':
                _active['stopped']=True
                raise Cancelled('Operator stopped the workflow at '+operation)
            if paused and row['request']=='resume' and visible:
                if not segmented:
                    _active['stopped']=True
                    raise Cancelled('Motion workflow requires a new start and fresh pose verification after intervention')
                db.execute("UPDATE runs SET request=NULL,status='running',revision=revision+1 WHERE id=?",(uid,))
                event('resume_new_segment',operation=operation)
                return row['revision']+1
            if visible and not paused and row['request']!='pause':
                db.execute("UPDATE runs SET operation=?,updated=? WHERE id=?",(operation,time.time(),uid))
                return row['revision']
            if not paused:
                observed('pause_mode', 'resume' if segmented else 'restart')
                write_activity(db, uid, time.time(), latest_readbacks())
                db.execute("UPDATE runs SET status='paused',operation=?,request=NULL,updated=? WHERE id=?",
                           (operation,time.time(),uid))
                event('paused',operation=operation,reason='operator' if visible else 'viewer disconnected',
                      latest_delivered=_active.get('metadata'),readbacks=latest_readbacks())
                paused = True
        time.sleep(.15)


def operator_input(question):
    if not attended():
        return input(question)
    uid=uuid.uuid4().hex
    with connection() as db:
        db.execute('INSERT INTO prompts VALUES(?,?,?,NULL)',(uid,_active['id'],question))
    event('operator_prompt',question=question)
    while True:
        checkpoint('waiting for operator confirmation')
        with connection() as db:
            answer=db.execute('SELECT reply FROM prompts WHERE id=?',(uid,)).fetchone()[0]
        if answer is not None:
            event('operator_response',question=question,answer=answer)
            return answer
        time.sleep(.2)


def observed(field,value):
    """Timestamp an actual driver readback. Background threads replace individual entries."""
    if _active:
        with _gate:
            _active.setdefault('readbacks',{})[field]=dict(value=value,read_unix=time.time())


def latest_readbacks():
    with _gate:
        return dict(_active.get('readbacks',{})) if _active else {}


@contextmanager
def camera_preview_stream():
    """Identify frames delivered by the continuous, single-owner camera reader."""
    token = _preview_source.set("continuous")
    observed("camera_stream", "open")
    try:
        yield
    finally:
        _preview_source.reset(token)
        observed("camera_stream", "closed")


def progress(text):
    observed("progress", text)


def publish(frame):
    """Offer the most recent camera frame without doing display I/O on the reader."""
    active = _active
    if active is not None:
        active["preview_frame"] = (frame, time.time(), _preview_source.get())


def encode_preview(sample):
    frame, stamp, source = sample
    import cv2
    from flakefinder.hardware.camera import processing_codes, white_balance_codes
    from flakefinder.imaging.images import preview_pixels

    pixels = preview_pixels(frame.pixels)
    h, w = pixels.shape[:2]
    width = min(w, 768)
    preview = cv2.resize(pixels, (width, max(1, round(h*width/w))), interpolation=cv2.INTER_AREA)
    if preview.ndim == 3:
        preview = cv2.cvtColor(preview, cv2.COLOR_RGB2BGR)
    ok, encoded = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 78])
    if not ok:
        raise ValueError("Preview encoding failed")
    meta = {key: frame.metadata.get(key) for key in
            ("frame_number", "exposure_us", "gain", "color_format", "width", "height")}
    meta["stream"] = source
    meta["white_balance_rgb"] = white_balance_codes(frame.metadata)
    meta["scene_code"] = processing_codes(frame.metadata)["scene"]
    return stamp, meta, encoded.tobytes()


def write_activity(db, uid, stamp, readbacks):
    db.execute("""INSERT INTO activity VALUES(1,?,?,?)
                  ON CONFLICT(id) DO UPDATE SET run=excluded.run, stamp=excluded.stamp,
                      readbacks=excluded.readbacks
                  WHERE excluded.run != activity.run OR excluded.stamp >= activity.stamp""",
               (uid, stamp, json.dumps(readbacks)))


def preview_loop(active, stop):
    """Publish at display cadence. Dropping previews cannot stop camera delivery."""
    last = None
    readbacks = {}
    while True:
        offered = active.get("preview_frame")
        try:
            sampled = time.time()
            actual = latest_readbacks()
            prepared = encode_preview(offered) if offered is not None and offered is not last else None
            if prepared or actual != readbacks:
                with connection(timeout=.12) as db:
                    if prepared:
                        stamp, meta, jpeg = prepared
                        db.execute("INSERT OR REPLACE INTO preview VALUES(1,?,?,?,?)",
                                   (active["id"], stamp, json.dumps(meta), jpeg))
                    if actual != readbacks:
                        write_activity(db, active["id"], sampled, actual)
                if prepared:
                    active["metadata"] = prepared[1]
                    last = offered
                    if actual.get("preview_error", {}).get("value"):
                        observed("preview_error", "")
                readbacks = actual
        except sqlite3.Error:
            # Controls and hardware journals take priority over display frames.
            pass
        except Exception as exc:
            last = offered
            observed("preview_error", f"Preview problem: {exc}")
        if stop.is_set():
            break
        stop.wait(.12)


@contextmanager
def preview_worker(active):
    stop = threading.Event()
    thread = threading.Thread(target=preview_loop, args=(active, stop), name="observer-preview", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def ensure_viewer():
    with connection() as db:
        row = db.execute('SELECT heartbeat FROM viewer WHERE id=1').fetchone()
    if row and 0 <= time.time()-row[0] < 4.:
        return
    subprocess.Popen([sys.executable,'-m','flakefinder','view'],cwd=ROOT,
                     env={k:v for k,v in os.environ.items() if k != ownership._TOKEN})
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        with connection() as db:
            row=db.execute('SELECT heartbeat FROM viewer WHERE id=1').fetchone()
        if row and 0 <= time.time()-row[0]<2.:
            return
        time.sleep(.15)
    raise RuntimeError('Attended viewer did not connect before the startup deadline')


def run(label, directory, function, *, retain_owner=False, argv=None):
    global _active
    import socket
    if socket.gethostname().casefold()!='bolotin18':
        raise RuntimeError('Live workflows require the identified microscope computer BOLOTIN18')
    ownership.join()
    try:
        directory.mkdir(parents=True,exist_ok=False)
        uid=os.environ.get('FLAKEFINDER_JOB_ID') or uuid.uuid4().hex
        _active=dict(id=uid,directory=directory)
        with connection() as db:
            old=current(db)
            if old and old['status'] not in _TERMINAL:
                db.execute("UPDATE runs SET status='failed',operation='previous owner exited' WHERE id=?",(old['id'],))
            db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',
                       (uid,label,'starting','waiting for viewer',None,0,str(directory),time.time()))
        event('starting',workflow=label,argv=list(argv if argv is not None else sys.argv),
              host=socket.gethostname(),working_directory=str(Path.cwd()))
        status='failed'
        try:
            ensure_viewer()
            with connection() as db:
                db.execute("UPDATE runs SET status='running' WHERE id=?",(uid,))
            checkpoint('before hardware access',segmented=True)
            from .telemetry import observe
            with preview_worker(_active), observe(publish, observed):
                result=function(directory)
            if result not in (0,None):
                raise RuntimeError(f'Workflow returned {result}')
            status='completed'
        except Cancelled as exc:
            status='cancelled'
            event('cancelled',reason=str(exc))
            raise
        except BaseException as exc:
            event('failed',reason=repr(exc))
            raise
        finally:
            event(status)
            with connection() as db:
                db.execute('UPDATE runs SET status=?,updated=? WHERE id=?',(status,time.time(),uid))
        return directory
    finally:
        _active=None
        if not retain_owner:
            ownership.leave()
