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
_last_preview = 0.
_TERMINAL = {'completed','cancelled','failed'}
_in_block = ContextVar('instrument_block',default=False)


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
def connection():
    folder = ownership.state_dir()
    folder.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(folder/'viewer.sqlite3',timeout=3)) as db:
        db.row_factory = sqlite3.Row
        db.executescript('''
          CREATE TABLE IF NOT EXISTS viewer(id INTEGER PRIMARY KEY CHECK(id=1), heartbeat REAL);
          CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, label TEXT, status TEXT, operation TEXT,
            request TEXT, revision INTEGER, evidence TEXT, updated REAL);
          CREATE TABLE IF NOT EXISTS prompts(id TEXT PRIMARY KEY, run TEXT, question TEXT, reply TEXT);
          CREATE TABLE IF NOT EXISTS preview(id INTEGER PRIMARY KEY CHECK(id=1), run TEXT, stamp REAL,
            metadata TEXT, jpeg BLOB);
        ''')
        with db:
            yield db


def current(db):
    return db.execute('SELECT * FROM runs ORDER BY rowid DESC LIMIT 1').fetchone()


def request(db, uid, action):
    allowed = {'pause':('running',), 'resume':('paused',), 'cancel':('starting','running','pause_requested','paused')}
    if action not in allowed:
        raise ValueError('Unknown control')
    db.execute('BEGIN IMMEDIATE')
    row = current(db)
    if row is None or row['id'] != uid or row['status'] not in allowed[action] or row['request']=='cancel':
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


def publish(frame):
    global _last_preview
    if not _active:
        return
    now = time.monotonic()
    if now-_last_preview < .4:
        return
    _last_preview = now
    import cv2
    from flakefinder.imaging.images import preview_pixels
    pixels = preview_pixels(frame.pixels)
    h,w = pixels.shape[:2]
    preview = cv2.resize(pixels,(min(w,640),max(1,round(h*min(w,640)/w))),interpolation=cv2.INTER_AREA)
    if preview.ndim == 3:
        preview = cv2.cvtColor(preview,cv2.COLOR_RGB2BGR)
    ok,encoded = cv2.imencode('.jpg',preview,[cv2.IMWRITE_JPEG_QUALITY,75])
    if not ok:
        raise RuntimeError('Preview encoding failed')
    meta = {k:frame.metadata.get(k) for k in ('frame_number','exposure_us','gain','color_format','width','height')}
    from flakefinder.hardware.camera import processing_codes, white_balance_codes
    meta['white_balance_rgb']=white_balance_codes(frame.metadata)
    meta['scene_code']=processing_codes(frame.metadata)['scene']
    meta['readbacks']=latest_readbacks()
    _active['metadata'] = meta
    with connection() as db:
        db.execute('INSERT OR REPLACE INTO preview VALUES(1,?,?,?,?)',
                   (_active['id'],time.time(),json.dumps(meta),encoded.tobytes()))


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
    global _active, _last_preview
    import socket
    if socket.gethostname().casefold()!='bolotin18':
        raise RuntimeError('Live workflows require the identified microscope computer BOLOTIN18')
    ownership.join()
    try:
        directory.mkdir(parents=True,exist_ok=False)
        uid=os.environ.get('FLAKEFINDER_JOB_ID') or uuid.uuid4().hex
        _active=dict(id=uid,directory=directory)
        _last_preview=0.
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
            with observe(publish,observed):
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
