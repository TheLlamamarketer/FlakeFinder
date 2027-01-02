'''Local focus travel configuration. Bind clearance to one physical setup.'''
from pathlib import Path
import socket
import math
import json

SETTINGS=Path.home()/'.flakefinder'/'manual-stage.json'


def context(config,slot,rotation,unit):
    if slot is None or unit is None or rotation is None or not math.isfinite(rotation):
        raise ValueError('Need objective and rotation feedback to use stored limits')
    from .positioning import BOOK
    marker=BOOK.with_name('mount.json')
    mount=json.loads(marker.read_bytes())['mount_id'] if marker.exists() else None
    return dict(mount=mount,host=socket.gethostname(),port=config['xy_port'].upper(),
                slot=slot,rotation=rotation,unit=unit)


def store(scope,limits,path=SETTINGS):
    low,high=limits
    if not all(map(math.isfinite,limits)) or low>=high:
        raise ValueError('Invalid focus interval')
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    profiles=[]
    if path.exists():
        doc=json.loads(path.read_bytes())
        profiles=[r for r in doc.get('profiles',[doc]) if r['context']!=scope]
    current=dict(context=scope,z_um=list(limits))
    tmp.write_text(json.dumps(dict(current,profiles=profiles+[current]),allow_nan=False))
    tmp.replace(path)


def load(scope,path=SETTINGS):
    if not path.is_file():
        return None
    doc=json.loads(path.read_bytes())
    doc=next((r for r in doc.get('profiles',[doc]) if r['context']==scope),None)
    if doc is None:
        return None
    lo,hi=doc['z_um']
    if not math.isfinite(lo) or not math.isfinite(hi) or lo>=hi:
        raise ValueError('Invalid stored focus range')
    return lo,hi


def instrument_key(objective,slot,frame_wh,optics):
    # No mounting or focus heights in an instrument profile.
    return json.dumps([socket.gethostname(),objective,slot,list(frame_wh),optics],
                      sort_keys=True,allow_nan=False,default=float)


def instrument_profile(key):
    path=SETTINGS.with_name('instrument.json')
    if not path.exists():
        return {}
    record=json.loads(path.read_bytes()).get(key,{})
    if record.get('calibration'):
        import hashlib
        matrix=Path(record['calibration'])
        if not matrix.is_file() or hashlib.sha256(matrix.read_bytes()).hexdigest()!=record['digest']:
            raise ValueError('Stored matrix missing or changed. Supply --calibration with the verified file again.')
    return record


def remember_instrument(key,reference,metadata):
    import hashlib
    from .positioning import write_local
    path=SETTINGS.with_name('instrument.json')
    records=json.loads(path.read_bytes()) if path.exists() else {}
    calibration=Path(reference).resolve()
    delivered={k:metadata.get(k) for k in ('serial','device_serial','mode','color','width','height',
               'scene','processing','white_balance_rgb','exposure_us','gain','roi_top','roi_left')}
    records[key]=dict(calibration=str(calibration),digest=hashlib.sha256(calibration.read_bytes()).hexdigest(),
                      camera=delivered)
    write_local(path,records)
