"""Subprocess exercise of the service protocol with an explicitly synthetic camera job."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from flakefinder import service, sessions
from flakefinder.workspace import ROOT


def test_cli_dispatch_and_recovery_without_hardware(tmp_path,monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'state'))
    monkeypatch.setenv('FLAKEFINDER_DATA',str(tmp_path/'data'))
    monkeypatch.setattr(service,'require_lab',lambda:None)
    program=tmp_path/'service_fixture.py'
    program.write_text("""
import socket
from pathlib import Path
from flakefinder import cli, runtime, service
import sys
socket.gethostname=lambda:'bolotin18'
def synthetic_frame_job(directory,count,timeout,**options):
    assert count==2
    runtime.event('synthetic_protocol_test',frames=count)
    (directory/'synthetic.txt').write_text('Synthetic protocol fixture; no acquisition performed.')
def observer_fixture():
    import time
    with runtime.connection() as db:
        db.execute('INSERT OR REPLACE INTO viewer VALUES(1,?)',(time.time(),))
runtime.ensure_viewer=observer_fixture
cli.capture=synthetic_frame_job
if len(sys.argv)>1:
    raise SystemExit(service.execute_worker(sys.argv[1]))
service.worker_command=lambda uid:[sys.executable,__file__,uid]
service.serve()
""",encoding='utf8')
    env={**os.environ,'PYTHONPATH':str(ROOT)}
    worker=subprocess.Popen([sys.executable,str(program)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+12
        while not service.status().get('pid'):
            if worker.poll() is not None:
                raise RuntimeError(worker.communicate()[1].decode(errors='replace'))
            assert time.monotonic()<deadline
            time.sleep(.05)
        assert service.submit(['capture','--frames','2'])==0
        journals=list((tmp_path/'data').glob('capture_*/events.jsonl'))
        assert len(journals)==1
        events=[json.loads(line) for line in journals[0].read_text().splitlines()]
        assert events[0]['argv']==['capture','--frames','2']
        assert events[-1]['event']=='completed'
        assert (journals[0].parent/'synthetic.txt').is_file()
        with sessions.database() as db:
            session = sessions.start(db,'synthetic session fixture')
        assert service.submit(['--session',session,'capture','--frames','2'])==0
        with sessions.database() as db:
            record=sessions.describe(db,session)
        run, = record['workflows']
        assert run['argv']==['--session',session,'capture','--frames','2']
        assert run['status']=='completed'
        assert record['last_update']>record['created']
        service.stop()
        assert worker.wait(timeout=8)==0
        assert service.status()=={'service':'offline'}
    finally:
        if worker.poll() is None:
            worker.terminate()
            worker.wait(timeout=5)
