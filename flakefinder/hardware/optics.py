"""Read the installed Nikon automation interfaces enumerated on 4 December."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from .nikon_dispatch import open_nikon

ACCESSORIES = {
    'Nosepiece': ('Position','IsInterlockEnabled'),
    'ZDrive': ('Position','Unit','ValuePerUnit','SoftwareLowerLimit','SoftwareUpperLimit','IsSupportedAF'),
    'FilterBlockCassette': ('Position','IsInterlockEnabled'),
    'EpiLamp': ('IsOn','Voltage'),
    'DiaLamp': ('IsOn','Voltage'),
    'NDFilter': ('Position','Transmission'),
    'EpiApertureStop': ('ApertureStop',),
    'EpiShutter': ('IsOpened','IsSupportedOpenWithTimer'),
    'DICPrism': ('DICPosition','IsOutOfPosition','PhaseDifference'),
}


def snapshot(owner):
    from flakefinder.hardware.z_diagnostics import read_property
    def read(obj, prop):
        try:
            value=read_property(obj,prop)
            if value is not None and not isinstance(value,(int,float,str,bool)):
                raise TypeError('Expected a scalar readback')
            return {'value':value,'status':'read' if value is not None else 'unavailable'}
        except Exception as exc:
            return {'status':'unavailable','error':str(exc)}
    device=owner.Device
    connected,simulated=read(device,'Connected'),read(device,'IsSimulation')
    if connected.get('value')!=1 or simulated.get('value')!=0:
        raise RuntimeError('Connected physical Nikon device not confirmed')
    result={'utc':datetime.now(timezone.utc).isoformat(),'connected':connected,'simulation':simulated}
    result['automation_sdk_version']=read(owner,'VersionOfSDK')
    result['controller_locked']=read(owner,'IsLocked')
    for name,properties in ACCESSORIES.items():
        try:
            obj=getattr(owner,name)
            mounted=read(obj,'IsMounted')
            entry={'IsMounted':mounted}
            if mounted.get('value')==1:
                entry.update({prop:read(obj,prop) for prop in properties})
        except Exception as exc:
            entry={'status':'unavailable','error':str(exc)}
        result[name]=entry
    try:
        nose=owner.Nosepiece
        slot=result['Nosepiece'].get('Position', {}).get('value')
        objectives=[]
        if slot is not None:
            for objective in nose.Objectives:
                position=read(objective,'Position')
                if position.get('value')==slot:
                    objectives.append({field:read(objective,field) for field in
                                       ('Name','Code','Magnification','NumericalAperture','WorkingDistance')})
        if len(objectives)==1 and read(nose,'Position').get('value')==slot:
            result['active_objective']={'status':'controller_configured','slot':slot,**objectives[0]}
        else:
            result['active_objective']={'status':'unavailable'}
    except Exception as exc:
        result['active_objective']={'status':'unavailable','error':str(exc)}
    try:
        mode=read(owner.Presets,'ObservationMode')
    except Exception as exc:
        mode={'status':'unavailable','error':str(exc)}
    mode['declared_name']={1:'BrightField',2:'DarkField'}.get(mode.get('value'))
    result['preset_observation_mode']=mode
    result['physical_illumination']='unverified'
    return result


def survey(directory):
    from flakefinder.runtime import event
    output=directory/'optics.json'
    subprocess.run([sys.executable,'-m','flakefinder.hardware.optics',str(output)],timeout=30,check=True)
    data=json.loads(output.read_bytes())
    event('optics_readback',readback=data)
    print(json.dumps(data,indent=2))


if __name__=='__main__':
    import socket
    if socket.gethostname().casefold()!='bolotin18':
        raise SystemExit('Optics readback requires BOLOTIN18')
    import pythoncom
    pythoncom.CoInitialize()
    try:
        result=snapshot(open_nikon())
    finally:
        pythoncom.CoUninitialize()
    with Path(sys.argv[1]).open('x',encoding='utf8') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
