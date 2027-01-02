'''Local focus travel configuration. Bind clearance to one physical setup.'''
from pathlib import Path
import socket
import math
import json

SETTINGS=Path.home()/'.flakefinder'/'manual-stage.json'


def context(config,slot,rotation,unit):
    if slot is None or unit is None or rotation is None or not math.isfinite(rotation):
        raise ValueError('Need objective and rotation feedback to use stored limits')
    return dict(host=socket.gethostname(),port=config['xy_port'].upper(),
                slot=slot,rotation=rotation,unit=unit)


def store(scope,limits,path=SETTINGS):
    low,high=limits
    if not all(map(math.isfinite,limits)) or low>=high:
        raise ValueError('Invalid focus interval')
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(context=scope,z_um=list(limits)),allow_nan=False))
    tmp.replace(path)


def load(scope,path=SETTINGS):
    if not path.is_file():
        return None
    doc=json.loads(path.read_bytes())
    if doc['context']!=scope:
        return None
    lo,hi=doc['z_um']
    if not math.isfinite(lo) or not math.isfinite(hi) or lo>=hi:
        raise ValueError('Invalid stored focus range')
    return lo,hi
