"""Local single-owner dispatcher. A request belongs to exactly one server lifetime."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid

import psutil
from . import ownership
from .runtime import connection
from .workspace import ROOT

from .cli import LIVE_WORKFLOWS

LIVE = {'capture', 'optics-status', 'aperture', 'illumination', 'tango-status', *LIVE_WORKFLOWS}


def job_arguments(argv):
    if not isinstance(argv,list):
        raise ValueError('Invalid workflow arguments')
    args = argv[2:] if len(argv) >= 3 and argv[0]=='--session' else argv
    if not args or args[0] not in LIVE:
        raise ValueError('Unknown live workflow')
    return args


def require_lab():
    if socket.gethostname().casefold()!='bolotin18':
        raise RuntimeError('Live workflows require BOLOTIN18')


def init(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS service(id INTEGER PRIMARY KEY CHECK(id=1), epoch TEXT, pid INTEGER,
        birth REAL, requested_stop INTEGER NOT NULL DEFAULT 0);
      CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, epoch TEXT NOT NULL, argv TEXT NOT NULL,
        cwd TEXT NOT NULL, status TEXT NOT NULL, result INTEGER, error TEXT);
    ''')


def live_server(db):
    row=db.execute('SELECT * FROM service WHERE id=1').fetchone()
    return row if row and ownership.alive(row['pid'],row['birth']) else None


def status():
    with connection() as db:
        init(db)
        row=live_server(db)
        if not row:
            return dict(service='offline')
        job=db.execute("SELECT id,argv,status FROM jobs WHERE epoch=? AND status IN ('pending','running')",
                       (row['epoch'],)).fetchone()
        return dict(service='online',pid=row['pid'],job=dict(job) if job else None)


def stop():
    with connection() as db:
        init(db)
        db.execute('BEGIN IMMEDIATE')
        server=live_server(db)
        if server and db.execute("SELECT 1 FROM jobs WHERE epoch=? AND status IN ('pending','running')",
                                 (server['epoch'],)).fetchone():
            raise RuntimeError('Finish or cancel the active experiment before stopping the service')
        db.execute('UPDATE service SET requested_stop=1 WHERE id=1')


def worker_command(uid):
    return [sys.executable,'-m','flakefinder.service',uid]


def execute_worker(uid):
    from .cli import main
    from . import runtime
    require_lab()
    with connection() as db:
        init(db)
        job=db.execute('SELECT * FROM jobs WHERE id=?',(uid,)).fetchone()
        server=live_server(db)
    if (server is None or server['pid']!=os.getppid() or job is None or job['epoch']!=server['epoch']
            or job['status']!='running'):
        raise RuntimeError('No matching reservation from the running instrument service')
    argv=json.loads(job['argv'])
    job_arguments(argv)
    ownership.join()
    try:
        runtime.supervisor=(server['pid'],server['birth'])
        os.environ['FLAKEFINDER_JOB_ID']=uid
        return main(argv,in_service=True) or 0
    finally:
        ownership.leave()


def supervise(job,log):
    argv=job_arguments(json.loads(job['argv']))
    if argv[0]=='capture':
        from .cli import parser
        timeout=parser().parse_args(argv).timeout
        from .hardware.camera import MAX_EXPOSURE_US, exposure_timeout, fresh_frame_timeout
        # One initial read, then up to three flushes for scene and exposure setup.
        watchdog = (exposure_timeout(timeout, MAX_EXPOSURE_US)
                    + 3 * fresh_frame_timeout(timeout, MAX_EXPOSURE_US) + 30.)
    else:
        watchdog=None
    with log.open('x',encoding='utf8') as stream:
        env={**os.environ,'PYTHONUNBUFFERED':'1',
             'PYTHONPATH':os.pathsep.join(filter(None,(str(ROOT),os.environ.get('PYTHONPATH'))))}
        worker=subprocess.Popen(worker_command(job['id']),cwd=job['cwd'],stdout=stream,
                                stderr=stream,stdin=subprocess.DEVNULL,env=env)
        last_activity=time.monotonic()
        previous=None
        while worker.poll() is None:
            time.sleep(.2)
            if watchdog is None:
                continue
            with connection() as db:
                row=db.execute('SELECT status,operation,revision FROM runs WHERE id=?',(job['id'],)).fetchone()
            observed=tuple(row) if row else None
            if observed!=previous or (row and row['status']=='paused'):
                previous=observed
                last_activity=time.monotonic()
            if time.monotonic()-last_activity>watchdog and worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=5)
                raise TimeoutError('Stationary capture stopped responding. Native cleanup is unconfirmed.')
        return worker.returncode


def serve():
    require_lab()
    ownership.join()
    epoch=uuid.uuid4().hex
    try:
        with connection() as db:
            init(db)
            db.execute('BEGIN IMMEDIATE')
            if live_server(db):
                raise RuntimeError('An instrument service is already running')
            db.execute("UPDATE jobs SET status='failed',result=2,error='previous service exited' "
                       "WHERE status IN ('pending','running')")
            db.execute('INSERT OR REPLACE INTO service VALUES(1,?,?,?,0)',
                       (epoch,os.getpid(),psutil.Process().create_time()))
        while True:
            with connection() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT requested_stop FROM service WHERE id=1').fetchone()[0]:
                    break
                job=db.execute("SELECT * FROM jobs WHERE epoch=? AND status='pending' ORDER BY rowid LIMIT 1",
                               (epoch,)).fetchone()
                if job:
                    db.execute("UPDATE jobs SET status='running' WHERE id=?",(job['id'],))
            if job is None:
                time.sleep(.2)
                continue
            code,error=2,None
            log=ownership.state_dir()/(job['id']+'.log')
            try:
                argv=json.loads(job['argv'])
                job_arguments(argv)
                code=supervise(job,log)
                if code:
                    error=f'Workflow worker exited with code {code}. Inspect the run journal.'
            except BaseException as exc:
                error=repr(exc)
                with log.open('a',encoding='utf8') as stream:
                    print(error,file=stream)
            with connection() as db:
                if code:
                    db.execute("UPDATE runs SET status='failed',operation=?,updated=? WHERE id=? AND status "
                               "NOT IN ('completed','cancelled','failed')",(error,time.time(),job['id']))
                db.execute('UPDATE jobs SET status=?,result=?,error=? WHERE id=?',
                           ('completed' if code==0 else 'failed',int(code),error,job['id']))
    finally:
        with connection() as db:
            init(db)
            db.execute('DELETE FROM service WHERE epoch=?',(epoch,))
        ownership.leave()


def submit(argv):
    require_lab()
    with connection() as db:
        init(db)
        row=live_server(db)
    if row is None:
        env=os.environ.copy()
        env.pop(ownership._TOKEN,None)
        env['PYTHONPATH']=os.pathsep.join(filter(None,(str(ROOT),env.get('PYTHONPATH'))))
        with (ownership.state_dir()/'service.log').open('a',encoding='utf8') as log:
            subprocess.Popen([sys.executable,'-m','flakefinder','serve'],cwd=ROOT,env=env,
                             stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        deadline=time.monotonic()+12
        while row is None:
            if time.monotonic()>=deadline:
                raise RuntimeError(f"Service startup failed. See {ownership.state_dir()/'service.log'}")
            time.sleep(.15)
            with connection() as db:
                row=live_server(db)
    uid=uuid.uuid4().hex
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row=live_server(db)
        if row is None or row['requested_stop']:
            raise RuntimeError('Instrument service stopped before accepting the request')
        epoch=row['epoch']
        if db.execute("SELECT 1 FROM jobs WHERE epoch=? AND status IN ('pending','running')",(epoch,)).fetchone():
            raise RuntimeError('An experiment owns the instrument; inspect the connected viewer')
        db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?)',
                   (uid,epoch,json.dumps(argv),str(Path.cwd()),'pending',None,None))
    print('Experiment log',ownership.state_dir()/(uid+'.log'),flush=True)
    offset=0
    while True:
        with connection() as db:
            job=db.execute('SELECT * FROM jobs WHERE id=?',(uid,)).fetchone()
            server=live_server(db)
        path=ownership.state_dir()/(uid+'.log')
        if path.exists():
            with path.open(encoding='utf8',errors='replace') as stream:
                stream.seek(offset)
                print(stream.read(),end='',flush=True)
                offset=stream.tell()
        if job['status'] in ('completed','failed'):
            return job['result']
        if server is None or server['epoch']!=epoch:
            raise RuntimeError('Instrument service exited. Inspect recorded state before another experiment.')
        time.sleep(.3)


if __name__=='__main__':
    raise SystemExit(execute_worker(sys.argv[1]))
