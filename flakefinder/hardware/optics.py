"""Read the installed Nikon automation interfaces enumerated on 4 December."""
from datetime import datetime, timezone
import json
import math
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
    'EpiApertureStop': ('ApertureStop','Value','Unit','LowerLimit','UpperLimit','ValuePerUnit','CompensationRatio'),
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


def imaging_optics(owner):
    """Read the three optical settings that identify the demonstrated epi profiles."""
    from flakefinder.hardware.z_diagnostics import read_property

    if owner is None:
        return None
    try:
        aperture = owner.EpiApertureStop
        cassette = owner.FilterBlockCassette
        mode = read_property(owner.Presets, 'ObservationMode')
        if read_property(aperture, 'IsMounted') != 1 or read_property(cassette, 'IsMounted') != 1:
            return None
        if read_property(aperture, 'Unit') != 'mm' or mode not in (1, 2):
            return None
        opening = float(read_property(aperture, 'ApertureStop'))
        position = int(read_property(cassette, 'Position'))
    except Exception:
        return None
    if not math.isfinite(opening) or opening <= 0 or position <= 0:
        return None
    return dict(observation_mode=int(mode), aperture_mm=round(opening, 4), cassette_position=position)


def compare(before_path, after_path, restored_path=None):
    """Compare reported values from an attended optical experiment offline."""
    paths = dict(before=before_path, after=after_path)
    if restored_path is not None:
        paths['restored'] = restored_path
    records = {}
    sources = {}
    for label, path in paths.items():
        path = Path(path)
        if path.is_dir():
            path /= 'optics.json'
        record = json.loads(path.read_bytes())
        if record['connected'].get('value') != 1 or record['simulation'].get('value') != 0:
            raise ValueError(f'Physical Nikon controller not confirmed in {path}')
        records[label] = record
        sources[label] = dict(path=str(path.resolve()), utc=record['utc'])

    fields = [('preset_observation_mode', None)]
    fields.extend((name, prop) for name, props in ACCESSORIES.items() for prop in ('IsMounted', *props))
    readings = {}
    for name, prop in fields:
        values = {label: row.get(name, {})
                  for label, row in records.items()}
        if prop is not None:
            values = {label: row.get(prop, {'status':'unavailable'}) for label, row in values.items()}
        values = {label: row or {'status':'unavailable'} for label, row in values.items()}
        before, after = (values[key] for key in ('before','after'))
        compared = before.get('status') == after.get('status') == 'read'
        change = ('changed' if before['value'] != after['value'] else 'unchanged') if compared else 'unavailable'
        item = dict(change=change, readings=values)
        if 'restored' in values and before.get('status') == values['restored'].get('status') == 'read':
            item['matches_baseline_after_return'] = before['value'] == values['restored']['value']
        readings[name + ('.' + prop if prop else '')] = item
    return dict(sources=sources, changed_fields=[key for key, row in readings.items() if row['change']=='changed'],
                readings=readings, physical_illumination='requires independent observation')


def aperture_limits(owner):
    """Read the installed aperture range and verify the millimetre conversion."""
    from flakefinder.hardware.z_diagnostics import read_property

    iris = owner.EpiApertureStop
    if read_property(iris, "IsMounted") != 1 or read_property(iris, "Unit") != "mm":
        raise RuntimeError("The Nikon epi aperture must report a mounted millimetre scale")
    lo, hi, raw, mm = (read_property(iris, key) for key in
                        ("LowerLimit", "UpperLimit", "Value", "ApertureStop"))
    if (not all(math.isfinite(value) for value in (lo, hi, raw, mm))
            or not 0 < lo <= raw <= hi or not all(value == round(value) for value in (lo, hi, raw))
            or not math.isclose(mm * 10, raw, rel_tol=0, abs_tol=.01)):
        raise RuntimeError("Aperture readback does not match the verified scale and limits")
    return lo / 10, hi / 10


def set_aperture(directory, target_mm, *, expected_pose=None, expected_objective=50, controllers=None, expected_slot=None):
    import pythoncom
    from types import SimpleNamespace
    from flakefinder.calibration.config import MotionSettings
    from flakefinder.hardware.motion import TangoXY, verify_tango_port, wait_at
    from flakefinder.hardware.z_diagnostics import read_property
    from flakefinder.imaging.images import write_json
    from flakefinder.runtime import checkpoint
    from flakefinder.workflows.focus_experiment import real_z, read_active_objective
    from flakefinder.workflows.friday import check_pose
    from flakefinder.workflows.recover_map import checked_rotation

    if expected_objective not in (20, 50) or (expected_objective == 20 and expected_pose is None):
        raise ValueError('The 20x iris check requires a verified starting pose')
    scaled = target_mm * 10
    if not math.isfinite(scaled) or not math.isclose(scaled, round(scaled), rel_tol=0, abs_tol=1e-8):
        raise ValueError('Enter an aperture in 0.1 mm increments')
    target_raw = round(scaled)
    verify_tango_port('COM7')
    journal_path = directory / 'aperture.json'
    journal = {'target_mm': target_mm, 'status': 'incomplete'}
    if expected_objective == 20:
        journal['qualification'] = {
            'unknown': 'Can the mounted 20x brightfield iris reach the requested value under software control?',
            'method': 'One iris command inside the controller limits at a fixed measured pose',
            'success': 'Target readback agrees and the pose and optical state remain fixed',
            'failure': 'Stop the sequence and inspect the saved readbacks',
        }
    from contextlib import ExitStack
    with ExitStack() as stack:
        if controllers is None:
            z=stack.enter_context(real_z(SimpleNamespace(),connect=True))
            xy=stack.enter_context(TangoXY(MotionSettings()))
        else:
            z,xy=controllers
        owner = z.owner
        aperture = owner.EpiApertureStop

        def read_state():
            rotation, units = checked_rotation(xy)
            return dict(
                stage_mm=xy.position_native(), z_um=z.position(), stage_rotation_deg=rotation,
                stage_rotation_unit_code=units, objective=read_active_objective(owner),
                interlock=read_property(owner.Nosepiece, 'IsInterlockEnabled'),
                mode=read_property(owner.Presets, 'ObservationMode'),
                mounted=read_property(aperture, 'IsMounted'),
                aperture_mm=read_property(aperture, 'ApertureStop'),
                raw_value=read_property(aperture, 'Value'),
                limits=[read_property(aperture, name) for name in ('LowerLimit', 'UpperLimit')],
                aperture_unit=read_property(aperture, 'Unit'),
                cassette_position=read_property(owner.FilterBlockCassette, 'Position'),
            )

        dispatch = None
        try:
            before = read_state()
            journal['before'] = before
            write_json(journal_path, journal)
            if expected_slot is not None and before['objective'][0]!=expected_slot:
                raise RuntimeError('Objective changed before iris command. Refresh optical feedback.')
            if expected_pose is not None:
                check_pose(before, expected_pose)
            if (before['mounted'] != 1 or before['mode'] != 1 or before['objective'][1] != expected_objective
                    or before['interlock'] != 1 or before['aperture_unit'] != 'mm'):
                raise RuntimeError(f'A mounted {expected_objective}x brightfield setup with the Nikon interlock enabled is required')
            start_mm = before['aperture_mm']
            lo, hi = before['limits']
            if (not lo <= before['raw_value'] <= hi
                    or not math.isclose(start_mm * 10, before['raw_value'], abs_tol=.01)):
                raise RuntimeError('Aperture position or limits differ from the verified setup')
            if not lo <= target_raw <= hi:
                raise ValueError(f'Target outside the Nikon aperture limits of {lo / 10:g} to {hi / 10:g} mm')

            if start_mm != target_mm:
                checkpoint('before aperture change')
                dispatch = aperture._oleobj_
                member_id = dispatch.GetIDsOfNames('ApertureStop')
                dispatch.Invoke(member_id, 0, pythoncom.DISPATCH_PROPERTYPUT, False, target_mm)
                wait_at(lambda: [read_property(aperture, 'ApertureStop')], [target_mm], .01, 3., .15)
            after = read_state()
            journal['after'] = after
            write_json(journal_path, journal)
            check_pose(after, before)
            for key in ('objective', 'interlock', 'mode', 'mounted', 'aperture_unit', 'limits', 'cassette_position'):
                if before[key] != after[key]:
                    raise RuntimeError(f'Unexpected Nikon change in {key}')
            if after['aperture_mm'] != target_mm or after['raw_value'] != target_raw:
                raise RuntimeError('Aperture did not reach the requested reading')
            journal['status'] = 'complete'
            write_json(journal_path, journal)
        finally:
            aperture = dispatch = owner = None
    print(f"Aperture {start_mm:g} to {target_mm:g} mm")


def apply_bd_preset(owner, target, verify_pose, baseline, bounds):
    """Apply the qualified 100x BD preset inside an attended fixed-XY envelope."""
    from flakefinder.hardware.motion import wait_at
    from flakefinder.hardware.z_diagnostics import read_property
    from flakefinder.runtime import atomic_operation
    from flakefinder.workflows.focus_experiment import read_active_objective
    from flakefinder.workflows.friday import check_pose

    cassette, aperture = {1:(1, 1.2), 2:(2, 8.5)}[target]

    def readback():
        current = verify_pose()
        check_pose(current, baseline)
        if (not bounds[0] <= current["z_um"] <= bounds[1]
                or read_active_objective(owner) != (5, 100)
                or read_property(owner.Nosepiece, "IsInterlockEnabled") != 1):
            raise RuntimeError("The qualified 100x BD preset and reviewed Z are required")
        optics = imaging_optics(owner)
        if optics is None:
            raise RuntimeError("Missing Nikon optical readback during preset transition")
        return [optics["observation_mode"], optics["cassette_position"], optics["aperture_mm"]]

    @atomic_operation("before attended Nikon preset change")
    def change():
        before = readback()
        if before[0] != target:
            owner.Presets.ApplyPresets(target)
        else:
            return dict(observation_mode=int(before[0]), cassette_position=int(before[1]), aperture_mm=before[2])
        wait_at(readback, [target, cassette, aperture], .001, 6., .25)
        if readback() != [target, cassette, aperture]:
            raise RuntimeError("Nikon preset changed after settling")
        return dict(observation_mode=target, cassette_position=cassette, aperture_mm=aperture)

    return change()


def set_observation_mode(directory, target, point_path, envelope_path):
    """Run the attended, demonstrated 100x BD preset transition."""
    from types import SimpleNamespace
    from flakefinder.calibration.config import MotionSettings
    from flakefinder.calibration.friday_envelope import resolve
    from flakefinder.calibration.objective_review import observation
    from flakefinder.hardware.motion import TangoXY, verify_tango_port, wait_at
    from flakefinder.hardware.z_diagnostics import read_property
    from flakefinder.imaging.images import write_json
    from flakefinder.runtime import atomic_operation
    from flakefinder.workflows.focus_experiment import real_z, read_active_objective
    from flakefinder.workflows.friday import check_pose
    from flakefinder.workflows.recover_map import checked_rotation

    point = observation(point_path)
    _, bounds, approval = resolve(SimpleNamespace(envelope=envelope_path, z_bounds=None),
                                  point, "local")
    if point["objective"] != 100 or point["slot"] != 5 or point.get("optics") is None:
        raise ValueError("Record a fresh mounted optical profile at the demonstrated 100x BD objective")
    expected = {1:(1,1.2), 2:(2,8.5)}
    verify_tango_port("COM7")
    journal = dict(status="incomplete", target_mode=target, motion_envelope=approval)
    path = directory/"illumination.json"
    with real_z(SimpleNamespace(), connect=True) as z, TangoXY(MotionSettings()) as xy:
        owner = z.owner

        def observe():
            rotation, units = checked_rotation(xy)
            pose = dict(stage_mm=xy.position_native(),z_um=z.position(),stage_rotation_deg=rotation,
                        stage_rotation_unit_code=units)
            if read_active_objective(owner) != (5,100) or read_property(owner.Nosepiece,"IsInterlockEnabled") != 1:
                raise RuntimeError("The verified 100x objective and Nikon interlock are required")
            state = imaging_optics(owner)
            if state is None or not bounds[0] <= pose["z_um"] <= bounds[1]:
                raise RuntimeError("Missing Nikon readback or Z left the approved interval")
            return pose,state

        before, state = observe()
        check_pose(before, point)
        if state != point["optics"]:
            raise RuntimeError("Optical settings changed after the starting observation")
        journal.update(before=before, before_optics=state)
        write_json(path,journal)

        @atomic_operation("before attended Nikon preset change")
        def change():
            # A preset change is one controller transaction. Never retry a write.
            pose, optics = observe()
            check_pose(pose,before)
            if optics != state:
                raise RuntimeError("Optical settings changed while waiting for the observer")
            slot, aperture = expected[target]
            if optics != dict(observation_mode=target, cassette_position=slot, aperture_mm=aperture):
                owner.Presets.ApplyPresets(target)
            def sample():
                current, actual = observe()
                check_pose(current, before)
                return [actual["observation_mode"],actual["cassette_position"],actual["aperture_mm"]]
            wait_at(sample,[target,slot,aperture],.001,6.,.25)

        try:
            change()
            after, optical_after = observe()
            check_pose(after,before)
            cassette, aperture = expected[target]
            if optical_after != dict(observation_mode=target, cassette_position=cassette, aperture_mm=aperture):
                raise RuntimeError("Nikon preset changed after settling")
            journal.update(status="complete", after=after, after_optics=optical_after)
        except BaseException as exc:
            journal.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            write_json(path,journal)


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
