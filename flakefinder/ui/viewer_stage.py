"""Readback and opt-in single-axis jogs for both live viewer backends."""

from contextlib import ExitStack
import math
import socket
from types import SimpleNamespace
import time

from flakefinder.calibration.config import NIKON_Z_UNITS_PER_UM, MotionSettings
from flakefinder.workflows.focus_experiment import real_z
from flakefinder.hardware.motion import TangoXY, jog_xy, verify_tango_port
from flakefinder.hardware.z_diagnostics import read_property
from flakefinder.hardware.optics import imaging_optics


# Default BOLOTIN18 viewer limits in native Tango rotary units.
LAB_ROTARY_NATIVE_BOUNDS = (0.0, 360.0)


def rotation_bounds_for(config, unit_code):
    if unit_code == 2 and config.get("lab_native_rotation"):
        return config.get("rotation_bounds") or LAB_ROTARY_NATIVE_BOUNDS
    return config.get("rotation_bounds")


def options(args, *, default_z=False):
    jog = getattr(args, 'allow_jog', False)
    backend = getattr(args, 'backend', 'auto')
    objective_switch = default_z or getattr(args, 'allow_objective_switch', False)
    r_bounds = getattr(args, 'rotation_bounds', None)
    if r_bounds and backend == 'opencv':
        raise ValueError('Stage rotation requires the PyQt6 viewer')
    if r_bounds and (not all(map(math.isfinite, r_bounds)) or not r_bounds[0] < r_bounds[1]):
        raise ValueError('Rotation bounds must be finite RMIN RMAX in the displayed rotary units')
    if objective_switch and backend == 'opencv':
        raise ValueError('Objective selection requires the PyQt6 viewer')
    xyz = getattr(args, 'xyz', False)
    xy_bounds = args.xy_bounds if jog else None
    z_bounds = getattr(args, 'z_bounds', None)
    auto_limits=default_z and not z_bounds
    if not (default_z or jog or objective_switch or xyz or z_bounds or r_bounds):
        return None
    if jog and not (xy_bounds or z_bounds or default_z):
        raise ValueError('--allow-jog requires approved --xy-bounds or --z-bounds')
    if jog and xy_bounds and (not all(map(math.isfinite, xy_bounds)) or
                              not (xy_bounds[0] < xy_bounds[1] and xy_bounds[2] < xy_bounds[3])):
        raise ValueError('XY bounds must be finite XMIN XMAX YMIN YMAX in verified mm')
    if z_bounds and (not all(map(math.isfinite, z_bounds)) or
                             not z_bounds[0] < z_bounds[1]):
        raise ValueError('Z bounds must be finite ZMIN ZMAX in um')
    if jog and not 0.001 < args.xy_step_mm <= 0.05:
        raise ValueError('XY jog step must be >0.001 and <=0.05 mm')
    if z_bounds:
        scale = NIKON_Z_UNITS_PER_UM
        if not .05 <= args.z_step_um <= 1 or abs(round(args.z_step_um*scale)/scale-args.z_step_um) > .02:
            raise ValueError('Z jog must be 0.05..1 um and representable at the verified command scale')
    return {'auto_limits':auto_limits,'stored_scope':None,'manual_xy':bool(default_z and jog), 'xy_port': args.xy_port, 'xy_baud': args.xy_baud,
            'xy_bounds': xy_bounds, 'z_bounds': z_bounds,
            'xy_step': args.xy_step_mm, 'z_step': args.z_step_um,
            'scale': NIKON_Z_UNITS_PER_UM, 'objective_switch': objective_switch,
            'rotation_bounds': r_bounds, 'read_rotation': default_z or bool(r_bounds),
            'lab_native_rotation': (socket.gethostname().casefold() == 'bolotin18'
                                    and args.xy_port.casefold() == 'com7'),
            'read_xy': xyz or jog or objective_switch or bool(r_bounds),
            'default_z': default_z,
            'record_optics': default_z and socket.gethostname().casefold() == 'bolotin18'}


def objective_route(slots, source, target, lower, upper):
    if target not in slots or source not in slots or target == source:
        raise ValueError('Select a different configured objective')
    ring = list(range(lower, upper+1))
    if source not in ring or target not in ring:
        raise ValueError('Objective is outside the Nikon slot limits')
    routes = []
    for direction in (-1, 1):
        route = []
        index = ring.index(source)
        while ring[index] != target:
            index = (index+direction) % len(ring)
            route.append(ring[index])
        if all(slot in slots and (slot == target or slots[slot] < 100) for slot in route):
            routes.append(route)
    if not routes:
        raise ValueError('No route through configured objectives avoids the 100× slot')
    return min(routes, key=len)


def check_nosepiece(nose, z):
    if (read_property(nose, 'IsMounted') != 1 or read_property(nose, 'IsInterlockEnabled') != 1
            or read_property(nose, 'IsNosepieceControlError') != 0
            or read_property(nose._Device, 'Connected') != 1
            or read_property(z.owner, 'IsLocked') != 0):
        raise RuntimeError('Nosepiece connection, interlock or lock failed the switch check')


def step_objective(nose, z, target):
    nose.Position = target
    deadline = time.monotonic()+10.
    stable_since = None
    reference_z = None
    while time.monotonic() < deadline:
        actual_slot = read_property(nose, 'Position')
        actual_z = z.position()
        check_nosepiece(nose, z)
        now = time.monotonic()
        if actual_slot != target:
            stable_since = reference_z = None
        elif reference_z is None or abs(actual_z-reference_z) > .02:
            stable_since, reference_z = now, actual_z
        elif now-stable_since >= .5:
            return actual_z
        time.sleep(.05)
    raise TimeoutError('Objective slot and Z did not settle. Check the instrument before moving again.')


def switch_objective(nose, z, slots, source, target, confirmed_z):
    if read_property(nose, 'Position') != source or abs(z.position()-confirmed_z) > .02:
        raise RuntimeError('Objective or Z changed since selection')
    check_nosepiece(nose, z)
    route = objective_route(slots, source, target, read_property(nose, 'LowerLimit'),
                            read_property(nose, 'UpperLimit'))
    height = confirmed_z
    for slot in route:
        height = step_objective(nose, z, slot)
    return {'start':source, 'target':target, 'actual':route[-1], 'route':route,
            'initial_z_um':confirmed_z, 'final_z_um':height}


def worker(connection, config):
    if config.get('direct_cli'):
        import signal
        signal.signal(signal.SIGINT,signal.SIG_IGN)
    errors = {}
    with connection, ExitStack() as stack:
        xy = z = nose = None
        slots = {}
        try:
            if config['xy_bounds'] or config.get('read_rotation'):
                verify_tango_port(config['xy_port'])
            if config.get('read_xy', True):
                xy = stack.enter_context(TangoXY(MotionSettings(xy_port=config['xy_port'], xy_baud=config['xy_baud'])))
                xy.allow_motion = config.get('read_rotation', False)
        except Exception as exc:
            errors['xy'] = str(exc)
        try:
            lo, hi = config['z_bounds'] or (None, None)
            args = SimpleNamespace(z_min=lo, z_max=hi, tolerance=.02,
                                   settle=.25, timeout=4., command_units_per_um=config['scale'])
            connect = config.get('objective_switch') or config.get('default_z') or config['z_bounds'] is not None
            z = stack.enter_context(real_z(args, connect=True) if connect else real_z(args))
        except Exception as exc:
            info = getattr(exc, 'excepinfo', None)
            errors['z'] = (info[2] if info and info[2] else str(exc))
        if z is not None and config.get('objective_switch'):
            try:
                nose = z.owner.Nosepiece
                slots = {read_property(lens,'Position'): read_property(lens,'Magnification')
                         for lens in nose.Objectives}
            except Exception as exc:
                errors['objective'] = str(exc)
                nose = None
        motion_fault = False
        while True:
            try:
                action = connection.recv()
            except EOFError:
                break
            if action is None:
                break
            result = {'xy': None, 'z': None, 'objective_slot': None, 'objective_slots': slots,
                      'rotation_deg': None, 'rotation_native': None, 'rotary_dim_code': None,
                      'errors': dict(errors), 'move': None}
            if action != 'read':
                axis, value = action
                try:
                    if motion_fault or axis not in ('x','y','z','z_target','objective','rotation','direct','iris'):
                        raise RuntimeError('Jog disabled after a fault or invalid request')
                    if axis not in ('z_target','objective','rotation','direct','iris') and value not in (-1, 1):
                        raise RuntimeError('Jog disabled after a fault or invalid request')
                    if config.get('stored_scope') and axis in ('z','z_target','direct'):
                        uses_z=axis!='direct' or 'z_um' in value.get('axes',{}) or (value.get('return_name') and value.get('only')!='xy')
                        if uses_z:
                            from flakefinder.stage_settings import context,load
                            code=xy.rotation_unit_code()
                            slot=read_property(nose,'Position')
                            actual_scope=context(config,slot,xy.axes_native(3)[2],code)
                            if actual_scope!=config['stored_scope'] or load(actual_scope)!=config['z_bounds']:
                                raise RuntimeError('Objective, rotation or stored clearance changed. Reopen controls.')
                    if axis == 'direct':
                        from flakefinder.positioning import execute
                        result['move'] = dict(axis=axis, **execute(xy,z,config,value))
                    elif axis == 'iris':
                        from flakefinder.hardware.optics import set_aperture
                        mm,pose,slot,folder=value
                        if (not config.get('record_optics') or xy is None or z is None
                                or config['xy_port'].upper()!='COM7' or config['xy_baud']!=9600
                                or slots.get(slot) not in (20,50)):
                            raise RuntimeError('Restore standard controllers and 20x/50x brightfield feedback')
                        folder.mkdir()
                        set_aperture(folder,mm,expected_pose=pose,expected_objective=slots[slot],
                                     controllers=(z,xy),expected_slot=slot)
                        result['move']=dict(axis='iris',target=mm,actual=mm)
                    elif axis == 'objective':
                        if nose is None:
                            raise RuntimeError('Objective selection unavailable')
                        result['move'] = {'axis':axis, **switch_objective(nose,z,slots,*value)}
                    elif axis == 'rotation':
                        if xy is None or z is None:
                            raise RuntimeError('Rotation requires Tango and Nikon Z readback')
                        target, expected, initial_z, expected_code = value
                        verify_tango_port(config['xy_port'])
                        code = xy.rotation_unit_code()
                        if code != expected_code or (code != 3 and not (code == 2 and config.get('lab_native_rotation'))):
                            raise RuntimeError('Tango rotary units changed or are unavailable for moves')
                        bounds = sorted((expected[2], target))
                        limits = rotation_bounds_for(config, code)
                        if limits and (bounds[0] < limits[0] or bounds[1] > limits[1]):
                            raise RuntimeError('Rotary path is outside the configured limits')
                        if abs(z.position()-initial_z) > .02:
                            raise RuntimeError('Nikon Z changed since the rotary target was entered')
                        rotate = xy.rotate_deg if code == 3 else xy.rotate_native
                        start, actual = rotate(target, bounds, expected=expected)
                        start, actual = start[2], actual[2]
                    elif axis in ('z', 'z_target'):
                        if z is None or not config['z_bounds']:
                            raise RuntimeError('Z jog unavailable')
                        if read_property(z.drive,'IsMounted') != 1:
                            raise RuntimeError('Nikon Z drive is no longer confirmed mounted')
                        start = z.position()
                        target = float(value) if axis == 'z_target' else start + value*config['z_step']
                        if axis == 'z_target':
                            z.check(target)
                            scale = config['scale']
                            target = start + round((target-start)*scale)/scale
                        z.check(start)
                        z.check(target)
                        try:
                            actual = z.move(target)
                            z.check(actual)
                        except Exception:
                            try:
                                z.abort()
                            except Exception as exc:
                                result['errors']['abort'] = str(exc)
                            raise
                    else:
                        if config.get('manual_xy') and not config['xy_bounds']:
                            from flakefinder.positioning import execute
                            report=execute(xy,z,config,dict(axes={axis+'_mm':value*config['xy_step']},relative=True))
                            result['move']=dict(axis=axis,**report)
                            start,target,actual=report['start'],report['target'],report['actual']
                        elif xy is None or not config['xy_bounds']:
                            raise RuntimeError('XY jog unavailable')
                        else:
                            start, target, actual = jog_xy(xy, 'xy'.index(axis), value*config['xy_step'], config['xy_bounds'])
                    if axis not in ('objective','direct','iris'):
                        result['move'] = {'axis': axis, 'start': start, 'target': target, 'actual': actual}
                except Exception as exc:
                    motion_fault = True
                    result['move'] = {'axis': axis, 'error': str(exc)}
            for name, read in [('xy', xy.position_native if xy else None), ('z', z.position if z else None)]:
                if read is not None:
                    try:
                        result[name] = read()
                    except Exception as exc:
                        result['errors'][name] = str(exc)
                        if config[f'{name}_bounds']:
                            motion_fault = True
            if xy is not None and config.get('read_rotation'):
                try:
                    code = xy.rotation_unit_code()
                    x, y, value = xy.axes_native(3)
                    result.update(xy=[x,y], rotation_native=value, rotary_dim_code=code)
                    if code == 3:
                        result['rotation_deg'] = value
                except Exception as exc:
                    result['errors']['rotation'] = str(exc)
            if nose is not None:
                try:
                    result['objective_slot'] = read_property(nose,'Position')
                except Exception as exc:
                    result['errors']['objective'] = str(exc)
                    motion_fault = True
            if config.get('record_optics') and result['objective_slot'] is not None and result['z'] is not None:
                result['optics'] = imaging_optics(z.owner)
                try:
                    from flakefinder.hardware.optics import aperture_limits
                    result['iris_limits']=aperture_limits(z.owner)
                except Exception as exc:
                    result['errors']['iris']=str(exc)
            if config.get('auto_limits') and z is not None:
                from flakefinder.stage_settings import context,load
                scope=None
                if None not in (result['objective_slot'],result['rotation_native'],result['rotary_dim_code']):
                    scope=context(config,result['objective_slot'],result['rotation_native'],result['rotary_dim_code'])
                bounds=load(scope) if scope else None
                config.update(stored_scope=scope,z_bounds=bounds)
                z.args.z_min,z.args.z_max=bounds or (None,None)
                result['active_bounds']=bounds
            result['sampled_monotonic_s'] = time.monotonic()
            result['motion_fault'] = motion_fault
            try:
                connection.send(result)
            except (BrokenPipeError, EOFError, OSError):
                break
        nose = None  # Release the COM proxy before real_z uninitializes COM.


class StageMonitor:
    """One outstanding request with all serial and COM calls off the UI thread."""

    def __init__(self, context, config, evidence):
        self.config, self.evidence = config, evidence
        self.evidence.log('Stage settings', **config)
        self.connection, child = context.Pipe()
        config = dict(config, cancel=context.Event())
        self.cancel = config['cancel']
        self.process = context.Process(target=worker, args=(child, config))
        self.process.start()
        child.close()
        self.latest = None
        self.pending = None
        self.pending_since = self.next_poll = 0.
        self.queued_jog = None
        self.queued_at = 0.
        self.last_errors = None

    def jog(self, axis, sign, camera_live):
        self.queue_move(axis, sign, camera_live)

    def jog_to_z(self, target, camera_live):
        self.queue_move('z_target', target, camera_live)

    def select_objective(self, source, target, confirmed_z, camera_live):
        self.queue_move('objective', (source, target, confirmed_z), camera_live)

    def queue_move(self, axis, value, camera_live):
        if not camera_live or self.queued_jog or isinstance(self.pending, tuple):
            return False
        if not self.ready(axis):
            return False
        if axis == 'direct':
            self.cancel.clear()
        self.queued_jog = (axis, value)
        self.queued_at = time.monotonic()
        return True

    def z_bounds_notice(self):
        bounds = self.config['z_bounds']
        z = self.latest['z'] if self.latest else None
        if bounds and z is not None and not bounds[0] <= z <= bounds[1]:
            return f'Z controls disabled: current Z is outside {bounds[0]:g}?{bounds[1]:g} um'
        return None

    def rotation_notice(self):
        if not self.process.is_alive():
            return 'Stage worker stopped.'
        if self.latest is None or time.monotonic()-self.latest['sampled_monotonic_s'] >= 2.:
            return 'Waiting for a current stage readback.'
        reading = self.latest
        if reading['motion_fault']:
            return 'Stage controls locked after a motion fault.'
        code = reading.get('rotary_dim_code')
        if code is None:
            return reading['errors'].get('rotation', 'Tango rotary readback unavailable.')
        if code == 3:
            position = reading.get('rotation_deg')
            unit = 'degrees'
        elif code == 2 and self.config.get('lab_native_rotation'):
            position = reading.get('rotation_native')
            unit = 'native units'
        else:
            return (f"Tango R {reading['rotation_native']:.4f} native (dim {code}). "
                    "Rotary moves are unavailable in this mode.")
        if position is None or reading['z'] is None or reading['xy'] is None:
            return 'Rotation requires current Tango R, XY and Nikon Z readback.'
        bounds = self.rotation_bounds()
        if bounds and not bounds[0] <= position <= bounds[1]:
            return f'Current rotary position is outside {bounds[0]:g} to {bounds[1]:g} {unit}.'
        return None

    def rotation_bounds(self):
        code = self.latest.get('rotary_dim_code') if self.latest else None
        return rotation_bounds_for(self.config, code)

    def ready(self, axis):
        if axis == 'iris':
            r=self.latest
            return bool(self.ready('direct') and r.get('iris_limits') and r.get('xy') is not None
                        and r.get('z') is not None and r.get('rotation_native') is not None
                        and r.get('rotary_dim_code') in (2,3)
                        and r.get('objective_slots',{}).get(r.get('objective_slot')) in (20,50)
                        and (r.get('optics') or {}).get('observation_mode')==1
                        and self.config['xy_port'].upper()=='COM7' and self.config['xy_baud']==9600)
        if axis == 'direct':
            return bool(self.latest and not self.latest['motion_fault'] and self.process.is_alive()
                        and time.monotonic()-self.latest['sampled_monotonic_s'] < 2.)
        if axis == 'rotation':
            return self.rotation_notice() is None
        if axis == 'objective':
            return bool(self.config.get('objective_switch') and self.latest and self.latest['z'] is not None
                        and self.latest.get('objective_slot') in self.latest.get('objective_slots', {})
                        and not self.latest['motion_fault'] and self.process.is_alive()
                        and time.monotonic()-self.latest['sampled_monotonic_s'] < 2.)
        name = 'z' if axis in ('z', 'z_target') else 'xy'
        return bool(self.latest and (self.config[f'{name}_bounds'] or (name=='xy' and self.config.get('manual_xy'))) and self.latest[name] is not None
                    and not self.latest['motion_fault'] and self.process.is_alive()
                    and time.monotonic()-self.latest['sampled_monotonic_s'] < 2.
                    and (name != 'z' or self.z_bounds_notice() is None))

    def tick(self, camera_live, *, show_position=True):
        if not self.process.is_alive():
            return 'Stage worker stopped. Reopen the viewer after checking the controller.'
        now = time.monotonic()
        if self.pending is not None and self.connection.poll():
            try:
                self.latest = self.connection.recv()
            except (EOFError, OSError):
                return 'Stage connection ended. Check the controller before further motion.'
            self.pending = None
            if self.latest['errors'] != self.last_errors or self.latest['move']:
                self.evidence.log('Stage readback', **self.latest)
                self.last_errors = self.latest['errors']
        if self.pending is None:
            action = self.queued_jog
            self.queued_jog = None
            if action and camera_live and now-self.queued_at < 1. and self.ready(action[0]):
                self.send(action, now)
            elif action and action[0]=='direct':
                return f"Target {action[1]} expired. Check current position {self.latest} and restore live feedback."
            elif now >= self.next_poll:
                self.send('read', now)
                self.next_poll = now+.5
        rotating = isinstance(self.pending, tuple) and self.pending[0] == 'rotation'
        if rotating:
            return 'Rotating sample. Waiting for controller readback.'
        if isinstance(self.pending, tuple) and self.pending[0] == 'objective':
            return 'Changing objective. Waiting for stable turret and Z readback.'
        if self.pending and now-self.pending_since > 3.:
            return 'Stage request pending. Check controller if the readback does not return.'
        if self.latest is None:
            return 'Reading XYZ ...'
        xy, z = self.latest['xy'], self.latest['z']
        xy_text = f'X {xy[0]:.4f}  Y {xy[1]:.4f} (Tango native)' if xy is not None else 'XY unavailable'
        z_text = f'Z {z:.4f} um' if z is not None else 'Z unavailable'
        if z is None and (error := self.latest['errors'].get('z')):
            z_text += f' ({error})'
        if self.config.get('default_z') and not self.config['z_bounds'] and z is not None:
            z_text += ' (set Z bounds to adjust)'
        state = ('Jog locked after fault' if self.latest['motion_fault'] else
                 'Jog in progress' if isinstance(self.pending, tuple) else
                 'Jog armed' if self.ready('x') or self.ready('z') else
                 'Objective control enabled' if self.ready('objective') else
                 'Jog unavailable' if self.config['xy_bounds'] or self.config['z_bounds'] else 'Read only')
        steps = []
        if self.config.get('read_rotation'):
            angle = self.latest.get('rotation_deg')
            if angle is not None:
                steps.append(f"R {angle:.3f} deg")
            elif self.latest.get('rotation_native') is not None:
                steps.append(f"R {self.latest['rotation_native']:.3f} native")
            notice = self.rotation_notice()
            if notice:
                steps.append(notice)
        if self.config['xy_bounds'] or self.config.get('manual_xy'):
            steps.append(f"XY step {self.config['xy_step']:g} mm")
        if self.config['z_bounds']:
            steps.append(self.z_bounds_notice() or f"Z step {self.config['z_step']:g} um")
        position = [xy_text, z_text] if show_position else []
        if not show_position and z is None and self.latest['errors'].get('z'):
            position.append(z_text)
        if self.latest['move'] and 'error' in self.latest['move']:
            return '  |  '.join([*position, f"Jog stopped: {self.latest['move']['error']}"])
        high_power=self.latest.get('objective_slots',{}).get(self.latest.get('objective_slot'))==100
        if high_power and isinstance(self.pending,tuple) and self.pending[0] in ('z','z_target'):
            steps.append('100x Z: check focus clearance')
        if self.latest['move'] and self.latest['move'].get('axis')=='direct':
            action=self.latest['move']
            warning='100x Z: check focus clearance. ' if high_power and action['start']['z_um']!=action['target']['z_um'] else ''
            return f"{warning}Requested {action['target']} landed {action['actual']}"
        if not show_position:
            steps = [step for step in (self.z_bounds_notice(),) if step]
        return '  |  '.join([*position, state, *steps])

    def send(self, action, now):
        if isinstance(action,tuple):
            axis, value = action
            if axis=='iris':
                details=dict(opening_mm=value[0],slot=value[2],directory=str(value[3]))
            elif axis == 'objective':
                details = dict(zip(('source_slot','target_slot','confirmed_z_um'),value))
            elif axis == 'rotation':
                details = dict(zip(('rotary_target','initial_xyr','initial_z_um','rotary_dim_code'),value))
            else:
                details = {'target_um': value} if axis == 'z_target' else {'direction': value}
            self.evidence.log('Stage jog requested', axis=axis, prior_readback=self.latest, **details)
        try:
            self.connection.send(action)
        except (BrokenPipeError, EOFError, OSError):
            return
        self.pending, self.pending_since = action, now

    def snapshot(self):
        if self.latest and self.process.is_alive() and self.pending in (None, 'read'):
            age = time.monotonic()-self.latest['sampled_monotonic_s']
            if age < 2.:
                slot = self.latest.get('objective_slot')
                slots = self.latest.get('objective_slots', {})
                objective = {'objective_slot':slot,'objective_magnification':slots[slot]} if slot in slots else {}
                if self.latest.get('rotary_dim_code') is not None:
                    objective.update(rotation_native=self.latest['rotation_native'],
                                     rotary_dim_code=self.latest['rotary_dim_code'])
                if self.latest.get('optics') is not None:
                    objective['optics'] = self.latest['optics']
                angle = self.latest.get('rotation_deg')
                if angle is not None:
                    objective['rotation_deg'] = angle
                return {'xy_native': self.latest['xy'], 'z_um': self.latest['z'], 'age_s': age, **objective,
                        'sampled_monotonic_s': self.latest['sampled_monotonic_s'],
                        'association': 'separate readback at snapshot request'}
        return None

    def close(self):
        self.cancel.set()
        self.queued_jog = None
        if isinstance(self.pending, tuple):
            try:
                limit = 46. if self.pending[0] in ('rotation', 'objective') else 7.
                if self.connection.poll(max(0., limit-(time.monotonic()-self.pending_since))):
                    self.evidence.log('Final stage readback', **self.connection.recv())
                else:
                    self.evidence.log('Jog position unverified at shutdown. Check the physical position.')
            except (EOFError, OSError):
                self.evidence.log('Jog worker disconnected. Check the physical position.')
        self.send(None, time.monotonic())
        self.connection.close()
        self.process.join(2)
        if self.process.is_alive():
            self.evidence.log('Stage worker did not close. Check the physical position before another jog.')
            self.process.terminate()
            self.process.join(1)
        self.process.close()
