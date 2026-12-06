"""Exclusive local instrument ownership. Spawned workers inherit the owner's token."""
import atexit
from contextlib import contextmanager, closing
import os
from pathlib import Path
import secrets
import sqlite3
import threading

import psutil

_guard = threading.RLock()
_joined = None
_TOKEN = 'FLAKEFINDER_WORKER_TOKEN'


def state_dir():
    # Keep arbitration independent of the selected acquisition drive and checkout.
    return Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local/state')/'FlakeFinder'


def alive(pid, birth):
    try:
        return abs(psutil.Process(pid).create_time()-birth) < .01
    except psutil.NoSuchProcess:
        return False


def join(directory=None):
    global _joined
    with _guard:
        pid = os.getpid()
        if _joined and _joined[1] == pid:
            return
        directory = Path(directory or state_dir())
        directory.mkdir(parents=True, exist_ok=True)
        path = directory/'instrument.sqlite3'
        with closing(sqlite3.connect(path, timeout=3)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS members(pid INTEGER PRIMARY KEY, birth REAL, token TEXT)')
            db.execute('BEGIN IMMEDIATE')
            active = set()
            for other, birth, token in db.execute('SELECT pid,birth,token FROM members').fetchall():
                if alive(other,birth):
                    active.add(token)
                else:
                    db.execute('DELETE FROM members WHERE pid=?',(other,))
            inherited = os.environ.get(_TOKEN)
            if active and active != {inherited}:
                raise RuntimeError('Another FlakeFinder process owns the microscope. Use the connected viewer.')
            token = inherited if active else secrets.token_hex(24)
            db.execute('INSERT INTO members VALUES(?,?,?)',(pid,psutil.Process(pid).create_time(),token))
        os.environ[_TOKEN] = token
        _joined = (path,pid,token)
        atexit.register(leave)


@contextmanager
def reservation():
    already_owned = _joined is not None and _joined[1] == os.getpid()
    join()
    try:
        yield
    finally:
        if not already_owned:
            leave()


def leave():
    global _joined
    with _guard:
        if _joined and _joined[1] == os.getpid():
            path,pid,token = _joined
            with closing(sqlite3.connect(path,timeout=3)) as db, db:
                db.execute('DELETE FROM members WHERE pid=? AND token=?',(pid,token))
            os.environ.pop(_TOKEN,None)
            _joined = None
