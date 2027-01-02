"""Attended stage positioning. Bounds describe the cleared volume for the current objective."""
import argparse
import json
import math
from pathlib import Path


from flakefinder.hardware.motion import jog_xy, verify_tango_port
from flakefinder.hardware.z_diagnostics import read_property

BOOK = Path.home()/'.flakefinder'/'positions.json'


def write_local(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_bytes(json.dumps(data,indent=2,allow_nan=False).encode())
    tmp.replace(path)


def mounting(sample=None):
    from uuid import uuid4
    path=BOOK.with_name('mount.json')
    if sample is None and path.exists():
        return json.loads(path.read_bytes())
    if sample is not None and not sample.strip():
        raise ValueError('Enter a nonempty sample name')
    record=dict(sample=sample,mount_id=uuid4().hex if sample else None)
    write_local(path,record)
    return record


def catalogue():
    return json.loads(BOOK.read_bytes()) if BOOK.exists() else {}


def named(name, pose=None, book=None, *, action=None, new=None):
    book=BOOK if book is None else book
    entries=json.loads(book.read_bytes()) if book.exists() else {}
    if action=='update' and pose is None:
        raise ValueError('Update requires measured coordinates')
    if pose is None or action=='update':
        if name not in entries:
            raise ValueError(f'No position {name!r}. Save it first.')
        if action is None:
            return entries[name]
        if action=='rename':
            if not new or not new.strip() or new in entries:
                raise ValueError('Choose a new nonempty position name')
            entries[new]=entries.pop(name)
        elif action=='delete':
            del entries[name]
        elif action=='update':
            entries[name]=pose
        else:
            raise ValueError('Choose rename, delete or update')
    else:
        if not name.strip() or name in entries:
            raise ValueError('Choose a new nonempty position name')
        entries[name]=pose
    write_local(book,entries)


def snapshot(r):
    from datetime import datetime, timezone
    slot=r['objective_slot']
    mag=r['objective_slots'].get(slot)
    if mag is None or None in (r['z'],r['rotation_native'],r['rotary_dim_code'],slot) or r['xy'] is None:
        raise ValueError('Restore XYZ, rotation and objective readback before saving')
    return dict(x_mm=r['xy'][0],y_mm=r['xy'][1],z_um=r['z'],rotation=r['rotation_native'],
                rotation_unit=r['rotary_dim_code'],slot=slot,objective=mag,
                timestamp=datetime.now(timezone.utc).isoformat(),**mounting())


def saved_axes(saved,current,slot,lens,which):
    if any(saved[k]!=current[k] for k in ('rotation','rotation_unit')):
        raise ValueError('Restore saved rotation before returning')
    if which not in ('xy','z','xyz'):
        raise ValueError('Choose xy, z or xyz')
    if 'z' in which and (saved.get('slot')!=slot or saved.get('objective')!=lens or
                         'mount_id' not in saved or saved['mount_id']!=mounting()['mount_id']):
        raise ValueError('Objective or mounting differs. Return with --only xy and refocus.')
    return {k:saved[k] for k in ('x_mm','y_mm','z_um') if k[0] in which}


def manage(argv):
    p=argparse.ArgumentParser(prog='ff positions')
    sub=p.add_subparsers(dest='operation',required=True)
    sub.add_parser('list')
    for action in ('rename','delete','mount'):
        cmd=sub.add_parser(action)
        cmd.add_argument('name')
        if action=='rename':
            cmd.add_argument('new')
    args=p.parse_args(argv)
    if args.operation=='mount':
        print(json.dumps(mounting(args.name)))
    elif args.operation=='list':
        print(json.dumps(catalogue(),indent=2))
    else:
        named(args.name,action=args.operation,new=getattr(args,'new',None))


def position(xy,z):
    code=xy.rotation_unit_code()
    x,y,r=xy.axes_native(3)
    height=z.position()
    if not all(map(math.isfinite,(x,y,r,height))):
        raise RuntimeError('Invalid controller feedback. Check both controllers.')
    return dict(x_mm=x,y_mm=y,z_um=height,rotation=r,rotation_unit=code)


def move(xy,z,config,axes,relative=False,cancelled=lambda:False):
    start=position(xy,z)
    target=dict(start)
    try:
        if not axes or not axes.keys() <= {'x_mm','y_mm','z_um'}:
            raise ValueError('Supply X, Y or Z')
        for key,value in axes.items():
            target[key]=start[key]+value if relative else value
        planar=bool({'x_mm','y_mm'} & axes.keys())
        for key,limits in [('x_mm',(config['xy_bounds'] or [])[:2]),
                           ('y_mm',(config['xy_bounds'] or [])[2:]),('z_um',config['z_bounds'])]:
            if key in axes or (planar and key!='z_um'):
                if key!='z_um' and not limits and config.get('manual_lens'):
                    if not math.isfinite(target[key]):
                        raise ValueError('Check finite mm targets')
                    continue
                if not limits or not all(limits[0]<=v<=limits[1] for v in (target[key],start[key])):
                    raise ValueError(f'{key} outside {limits}. Check the configured travel bounds')
        if 'z_um' in axes:
            z.check(target['z_um'])
            raw=(target['z_um']-start['z_um'])*config['scale']
            if abs(raw-round(raw))>1e-6:
                raise ValueError(f"Use Z increments of {1/config['scale']} um from readback")
        expected=dict(start)
        # Translate at the lower of the two supplied heights within the approved volume.
        order=['x_mm','y_mm']
        order.insert(0 if target['z_um']<start['z_um'] else 2,'z_um')
        for key in order:
            while abs(target[key]-expected[key])>1e-9:
                if cancelled():
                    raise InterruptedError('Cancelled. Inspect readback before resuming')
                if config.get('check_interlock'):
                    config['check_interlock']()
                now=position(xy,z)
                if any(abs(now[k]-expected[k])>tol for k,tol in
                       [('x_mm',.0005),('y_mm',.0005),('z_um',.02)]) or now['rotation']!=start['rotation']:
                    raise RuntimeError('Unexpected movement. Inspect controller readbacks')
                dz=key=='z_um'
                step=config['z_step' if dz else 'xy_step']
                delta=target[key]-now[key]
                if abs(delta)<1e-9:
                    break
                if not math.isfinite(step) or step<=0 or step>(1. if dz else .05):
                    raise ValueError('Check approved jog increments')
                inc=math.copysign(min(step,abs(delta)),delta)
                if dz:
                    try:
                        z.move(now[key]+inc,expected_z=now[key])
                    except Exception:
                        z.abort()
                        raise
                else:
                    jog_xy(xy,'xy'.index(key[0]),inc,config['xy_bounds'],start=[now['x_mm'],now['y_mm']],**({} if config['xy_bounds'] else {'verified_manual':True}))
                if abs(target[key]-now[key])>step and abs(target[key]-position(xy,z)[key])>=abs(delta):
                    raise RuntimeError('No forward progress. Check controller, do not retry')
                expected[key]=now[key]+inc
        actual=position(xy,z)
        if actual['rotation']!=start['rotation'] or actual['rotation_unit']!=start['rotation_unit']:
            raise RuntimeError("Stage rotation changed. Stop and inspect position")
        if any(abs(actual[k]-target[k])>(.02 if k=='z_um' else .0005) for k in ('x_mm','y_mm','z_um')):
            raise RuntimeError('Landing mismatch. Inspect the stage')
        return dict(start=start,target=target,actual=actual)
    except Exception as exc:
        try:
            last=position(xy,z)
        except Exception:
            last='unavailable; inspect controller'
        raise RuntimeError(f'{exc}. Last feedback {last}. Start {start}, requested {target}') from exc


def execute(xy,z,config,request):
    if xy is None or z is None:
        raise RuntimeError("Restore Tango and Nikon readback before positioning")
    verify_tango_port(config['xy_port'])
    if config.get('read_xy') is not True:
        raise RuntimeError("Enable stage feedback before direct positioning")
    if read_property(z.drive,'IsMounted')!=1:
        raise RuntimeError("Check Nikon Z mounting")
    if config.get('objective_switch'):
        from flakefinder.ui.viewer_stage import check_nosepiece
        check_nosepiece(z.owner.Nosepiece,z)
        slot=read_property(z.owner.Nosepiece,'Position')
        def check_locked():
            check_nosepiece(z.owner.Nosepiece,z)
            if read_property(z.owner.Nosepiece,'Position')!=slot:
                raise RuntimeError('Objective changed. Recheck clearance')
        lenses={read_property(lens,'Position'):read_property(lens,'Magnification')
                for lens in z.owner.Nosepiece.Objectives}
        lens=lenses.get(slot)
        if lens is None or not math.isfinite(lens) or lens<=0:
            raise RuntimeError("Restore objective readback before movement")
        config=dict(config,check_interlock=check_locked,manual_lens=True)
    else:
        raise RuntimeError("Enable objective feedback for interlock checks")
    if request.get('revisit'):
        path,candidate,mount=request['revisit']
        from flakefinder.ui.flake_results import Results
        data=Results(path)
        matches=[row for row in data.rows if row['id']==candidate]
        if len(matches)!=1:
            raise ValueError('Select an existing catalogue ID')
        current=position(xy,z)
        objective=read_property(z.owner.Nosepiece,'Position')
        request['axes']=data.target(matches[0],mount,current,objective)
    if not request.get('axes') and not request.get('return_name'):
        raise ValueError('Enter an absolute or relative target')
    if request.get('return_name'):
        saved=named(request['return_name'])
        current=position(xy,z)
        request['axes']=saved_axes(saved,current,slot,lens,request.get('only','xyz'))
    if 'z_um' in request['axes'] and not config['z_bounds']:
        from .stage_settings import context,load
        pose=position(xy,z)
        limits=load(context(config,slot,pose['rotation'],pose['rotation_unit']))
        if not limits:
            raise ValueError("Set the current objective's interval once using position --remember-z --z-bounds MIN MAX")
        config=dict(config,z_bounds=limits)

    if lens==100 and 'z_um' in request['axes']:
        requested=request['axes']['z_um']
        if requested!=(0 if request.get('relative') else z.position()):
            import warnings
            warnings.warn('100x Z: check objective clearance before focus travel',RuntimeWarning)
    return move(xy,z,config,request['axes'],request.get('relative',False),config['cancel'].is_set)


def main(argv):
    if argv and argv[0]=='positions':
        return manage(argv[1:])
    from .ui.viewer_stage import options, worker
    from multiprocessing import get_context
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['position','move','move-relative'])
    for k in ('x-mm','y-mm','z-um','dx-um','dy-um','dz-um'):
        p.add_argument('--'+k,type=float)
    p.add_argument('--remember-z',action='store_true')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--save')
    group.add_argument('--update')
    p.add_argument('--only',choices=['xy','z','xyz'])
    p.add_argument('--autofocus',action='store_true')
    p.add_argument('--return-name')
    p.add_argument('--revisit',nargs=3,metavar=('FOLDER','ID','CURRENT_MOUNT'))
    p.add_argument('--xy-bounds',type=float,nargs=4)
    p.add_argument('--z-bounds',type=float,nargs=2)
    p.add_argument('--xy-port',default='COM7')
    p.add_argument('--xy-baud',type=int,default=9600)
    args=p.parse_args(argv)
    if args.only and not args.return_name:
        p.error('Use --only with --return-name')
    if (args.save or args.update) and args.action!='position':
        p.error('Use position --save or position --update after arrival')
    import socket
    if socket.gethostname().casefold()!='bolotin18':
        raise RuntimeError("Live positioning is disabled outside BOLOTIN18")
    relative=args.action=='move-relative'
    if args.remember_z and (args.action!='position' or not args.z_bounds):
        p.error('Use position --remember-z with --z-bounds LOW HIGH')
    axes={}
    for k in 'xyz':
        a=getattr(args,k+('_um' if k=='z' else '_mm'))
        d=getattr(args,'d'+k+'_um')
        if (a if relative else d) is not None:
            p.error('Use the units for the selected command')
        if (d if relative else a) is not None:
            axes[k+('_um' if k=='z' else '_mm')]=d/(1 if k=='z' else 1000) if relative else a
    if args.revisit:
        if axes or args.return_name or args.action!='move':
            p.error('Use move --revisit alone')
        args.revisit[1]=int(args.revisit[1])
    if args.action=='position' and (axes or args.return_name):
        p.error('Use move for targets')
    if args.return_name and (axes or relative):
        p.error('Use move --return-name alone with Z limits')
    if args.action!='position' and not axes and not args.return_name and not args.revisit:
        p.error("Supply at least one target or a saved name")
    args.xyz=True
    args.allow_jog=bool(args.xy_bounds or args.z_bounds)
    args.xy_step_mm=.05
    args.z_step_um=1.
    cfg=options(args,default_z=True)
    cfg.update(direct_cli=True,read_xy=True,read_rotation=True,objective_switch=True)
    ctx=get_context('spawn')
    cfg['cancel']=ctx.Event()
    parent,child=ctx.Pipe()
    proc=ctx.Process(target=worker,args=(child,cfg))
    proc.start()
    child.close()
    try:
        parent.send('read')
        result=parent.recv()
        print(json.dumps(result,default=str))
        if args.remember_z:
            from .stage_settings import context,store
            if result['motion_fault'] or result['z'] is None or not args.z_bounds[0]<=result['z']<=args.z_bounds[1]:
                raise RuntimeError('Check initial feedback and focus range')
            store(context(cfg,result['objective_slot'],result['rotation_native'],result['rotary_dim_code']),args.z_bounds)
        if args.action!='position':
            if result['motion_fault']:
                raise RuntimeError(result['errors'])
            parent.send(('direct',dict(axes=axes,relative=relative,return_name=args.return_name,only=args.only or 'xyz',revisit=args.revisit)))
            result=parent.recv()
            print(json.dumps(result['move']))
            if 'error' in result['move']:
                raise RuntimeError(result['move']['error'])
        if args.save or args.update:
            named(args.save or args.update,snapshot(result),action='update' if args.update else None)
    except KeyboardInterrupt:
        cfg['cancel'].set()
        print('Cancel pending after active step. Use physical controller stop for immediate halt.')
        raise
    finally:
        try:
            parent.send(None)
        except (BrokenPipeError,OSError):
            pass
        proc.join(10)
        parent.close()

    if args.autofocus:
        if proc.is_alive() or proc.exitcode:
            raise RuntimeError('Stage worker did not exit cleanly. Inspect stage before autofocus.')
        if args.xy_port.upper()!='COM7' or args.xy_baud!=9600:
            raise ValueError('Use the standard microscope port for autofocus')
        from .workflows.autofocus import main as focus
        return focus(['--z-bounds',*map(str,args.z_bounds)] if args.z_bounds else [])
