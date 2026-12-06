"""Local single-owner dispatcher. A request belongs to exactly one server lifetime."""
from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import traceback
import uuid

import psutil
from . import ownership
from .runtime import connection
from .workspace import ROOT

LIVE = {'capture','manual','point','stack','route','raster','optics-status','camera-series','spectra','flatfield'}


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


def serve():
    from .cli import main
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
            previous=Path.cwd()
            log=ownership.state_dir()/(job['id']+'.log')
            try:
                argv=json.loads(job['argv'])
                if not isinstance(argv,list) or not argv or argv[0] not in LIVE:
                    raise ValueError('Unknown live workflow')
                os.chdir(job['cwd'])
                with log.open('x',encoding='utf8',buffering=1) as stream, redirect_stdout(stream), redirect_stderr(stream):
                    code=main(argv,in_service=True) or 0
            except BaseException as exc:
                error=repr(exc)
                with log.open('a',encoding='utf8') as stream:
                    traceback.print_exc(file=stream)
            finally:
                os.chdir(previous)
            with connection() as db:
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
