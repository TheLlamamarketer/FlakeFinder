'''Attended live raster. Only the live service invokes the hardware context.'''
import argparse
import hashlib
import json
from pathlib import Path
from contextlib import ExitStack
import socket
import time
from types import SimpleNamespace

import cv2
import numpy as np

from flakefinder.runtime import attended,run_directory,checkpoint,observed
from flakefinder.calibration import map_recipe as recipe
from flakefinder.calibration.objective_review import profile,verify_profile
from flakefinder.hardware.camera import check_frame_order
from . import research_mosaic as mosaic
from . import predicted_raster as raster
from .single_scan import instrument,scan,persist,rectangle


class Delivery:
    def __init__(self,camera,objective,illumination,optics,first,window,log,count,*,guard=None):
        self.camera,self.objective,self.illumination=camera,objective,illumination
        self.optics,self.window,self.log,self.count=optics,window,log,count
        self.guard=guard or mosaic.ConstantSettings()
        self.previous=None
        self.settings=profile(dict(metadata=first.metadata,illumination=illumination,optics=optics))
        self.expected=self.normalize(first.metadata)
        self.accept(first,'initial',None)
        self.trace=[]

    def normalize(self,metadata):
        current=profile(dict(metadata=metadata,illumination=self.illumination,optics=self.optics))
        delivered={**metadata,**current}
        scene=current.get('processing',{}).get('scene',metadata.get('scene'))
        if metadata.get('scene',scene)!=scene:
            raise RuntimeError('Top-level scene disagrees with delivered camera bytes')
        delivered['scene']=scene
        return json.loads(json.dumps(dict(delivered,objective=self.objective,
                                          aperture_mm=self.optics.get('aperture_mm')),allow_nan=False))

    def accept(self,frame,kind,pose):
        event=dict(kind=kind,pose=pose,metadata=frame.metadata,valid=False)
        try:
            data=self.normalize(frame.metadata)
            event['metadata']=data
            if self.previous is not None:
                check_frame_order([self.previous,data])
            self.guard.check(frame)
            verify_profile(frame.metadata,self.settings,optics=self.optics)
            if frame.pixels.shape!=(data['height'],data['width'],3) or frame.pixels.dtype!=np.uint8:
                raise RuntimeError('Frame layout changed or camera did not deliver native RGB8')
            for k in ('serial','device_serial','mode','color','width','height','scene','processing',
                      'white_balance_rgb','exposure_us','gain','roi_top','roi_left'):
                if data.get(k)!=self.expected.get(k):
                    raise RuntimeError(f'Delivered {k} changed')
            self.previous=data
            event['valid']=True
        except Exception as exc:
            event['error']=str(exc)
            raise
        finally:
            self.log.write(json.dumps(event,allow_nan=False)+'\n')
            self.log.flush()
        return SimpleNamespace(metadata=data,pixels=frame.pixels.copy())

    def burst(self,pose,kind,check):
        frames=[]
        for frame in mosaic.acquire_frames(self.camera,self.count):
            check()
            frames.append(self.accept(frame,kind,dict(pose)))
        if len(frames)!=self.count:
            raise RuntimeError('Incomplete burst')
        self.frames=frames
        self.trace.append(dict(kind=kind,pose=dict(pose),metadata=[v.metadata for v in frames]))
        image=frames[0].pixels
        if len(frames)==2:
            image=cv2.addWeighted(image,.5,frames[1].pixels,.5,0)
        elif len(frames)>2:
            summed=np.zeros_like(image,dtype=np.float32)
            for frame in frames:
                summed+=frame.pixels
            image=np.rint(summed/len(frames)).astype(image.dtype)
        return image,frames


def bind(camera,z,pose,verify,stage,*,window,seed,objective,illumination,area,overlap,
         expected_mount,folder,calibration,count,level,stack,scene=80):
    '''Use only the controllers yielded by the existing optical research context.'''
    if not 1<=count<=8 or level not in (1,5):
        raise ValueError('Check burst size and TIFF compression')
    start=pose()
    expected_mount=dict(expected_mount)
    expected_mount.setdefault('rotation_unit',start['stage_rotation_unit_code'])
    expected_mount.setdefault('rotation',start['stage_rotation_deg'])
    slot=verify()[0]
    optics=mosaic.imaging_optics(z.owner)
    if not optics or optics['observation_mode']!=1:
        raise RuntimeError('Set brightfield on the microscope')
    if not np.isfinite([*window,seed,start['z_um']]).all() or not window[0]<=start['z_um']<=window[1] or abs(start['z_um']-seed)>.02:
        raise ValueError('Manually focus at the starting height within the configured interval')
    z.args.z_min,z.args.z_max=window
    z.check(start['z_um'])
    measured,reference=mosaic.verified_matrix(objective,slot,mosaic.FRAME_WH,calibration)
    if measured is None:
        raise ValueError('Missing matching objective calibration')
    measured=np.asarray(measured,float)
    if measured.shape!=(2,2) or not np.isfinite(measured).all() or abs(np.linalg.det(measured))<1e-10:
        raise ValueError('Inspect camera calibration')
    sites=rectangle(area,measured,mosaic.FRAME_WH,overlap)
    if not 1<=len(sites)<=400:
        raise ValueError('Choose an attended region with 1 to 400 fields')
    envelope=np.asarray(expected_mount['xy_bounds_mm'],float)
    for xy in [start['stage_mm'],*area,*sites]:
        recipe.check_xy(xy,expected_mount)
    if (start['stage_rotation_unit_code']!=expected_mount['rotation_unit'] or
            abs(start['stage_rotation_deg']-expected_mount['rotation'])>.02):
        raise RuntimeError('Current rotation differs from the mounting')
    initial=mosaic.first_scene_frame(camera,scene)
    initial=mosaic.verified_exposure(camera,initial.metadata['exposure_us'],initial=initial)
    if list(initial.pixels.shape[1::-1])!=list(mosaic.FRAME_WH):
        raise RuntimeError('Choose the calibrated full frame')
    raster.disk_check(folder,len(sites)*((count+1)//2),dict(recipe=dict(frame_wh=list(mosaic.FRAME_WH)),focus_half_um=0))
    log=folder/'deliveries.jsonl'
    current=start.copy()
    # Record the operation before each write so a lost controller reply stays diagnosable.
    def intent(operation,**target):
        persist(folder,'pending-motion',dict(operation=operation,previous=current,**target))
    def locked(expected=None):
        checkpoint('single specimen scan')
        if verify()[0]!=slot or mosaic.imaging_optics(z.owner)!=optics:
            raise RuntimeError('Optics or objective changed')
        now=pose()
        mosaic.research.check_pose(now,current if expected is None else expected)
        return now
    def translate(point):
        for k,goal in enumerate(point):
            origin=locked()
            delta=goal-origin['stage_mm'][k]
            if abs(delta)>.0005:
                intent('xy',axis=k,target_mm=goal)
                mosaic.jog_xy(stage,k,delta,envelope.ravel())
            expected=list(origin['stage_mm'])
            expected[k]=goal
            here=pose()
            mosaic.research.check_pose(here,dict(origin,stage_mm=expected))
            current.update(here)
            locked()
    def camera_frame(ctx,kind):
        locked()
        image,frames=delivery.burst(ctx,kind,locked)
        locked()
        return image,frames
    first=dict(start=start,window=window,calibration=str(reference),objective=objective,slot=slot,
               frames=count,tiff_level=level,overlap=overlap,
               mounting=expected_mount['id'],optics=optics,area=area,sites=sites,seed=seed,
               initial=initial.metadata,matrix=measured.tolist())
    persist(folder,'initial',first)
    observed('attended_scan',first)
    delivery=Delivery(camera,objective,illumination,optics,initial,window,
                      stack.enter_context(log.open('x',encoding='utf8')),count)
    metadata=dict(delivery.settings,objective=objective,aperture_mm=optics.get('aperture_mm'),zstd_level=level,
                  delivered_count=count,
                  mounting=dict(id=expected_mount['id'],objective_slot=slot,
                                angle_deg=start['stage_rotation_deg']))
    identity=hashlib.sha256(json.dumps(first,sort_keys=True).encode()).hexdigest()
    def trigger(ctx):
        current.update(ctx)
        return camera_frame(ctx,delivery.kind)
    source=instrument(sites,measured,stage=stage,focus=z,camera=trigger,verify=locked,
                      translate=translate,metadata=metadata,identity=identity,window=window)
    source.calibration=reference
    source.delivery=delivery
    source.before_focus=lambda goal:intent('z',target_um=goal)
    source.checkpoint=locked
    return source


def run_owned(folder,args,mount,area,window,camera,z,pose,verify,stage):
    from flakefinder.detection.catalogue import load_profile
    from .single_scan import settings
    cfg=load_profile(args.profile)
    from flakefinder.stage_settings import instrument_key,instrument_profile,remember_instrument
    key=instrument_key(args.objective,verify()[0],mosaic.FRAME_WH,mosaic.imaging_optics(z.owner))
    previous=instrument_profile(key) if args.calibration is None else {}
    path=args.calibration or (Path(previous['calibration']) if previous else None)
    desired=cfg.acquisition.get('scene')
    selected=args.scene if args.scene is not None else (desired if desired is not None else previous.get('camera',{}).get('scene',80))
    if type(selected)!=int or not 0<=selected<=255 or (desired is not None and desired!=selected):
        raise ValueError('Select the calibrated detector scene')
    with ExitStack() as stack:
        source=bind(camera,z,pose,verify,stage,window=window,seed=args.seed,objective=args.objective,
                    illumination='bf',area=area,overlap=args.overlap,expected_mount=mount,folder=folder,
                    calibration=path,count=args.frames,level=args.tiff_level,stack=stack,scene=selected)
        if source.delivery.expected.get('scene')!=selected:
            raise RuntimeError('Camera delivered a different scene')
        if (cfg.references or cfg.flat) and (cfg.aperture_mm is None or
                not cfg.compatible(source.delivery.expected)):
            raise ValueError('Selected detector profile is incompatible with delivered settings')
        if key!=instrument_key(args.objective,verify()[0],mosaic.FRAME_WH,mosaic.imaging_optics(z.owner)):
            raise RuntimeError('Objective or optics changed during setup. Restore the selected objective.')
        current=source.delivery.expected
        if previous and any(previous['camera'].get(k)!=current.get(k) for k in
                            ('serial','device_serial','mode','color','width','height','roi_top','roi_left')):
            raise ValueError('Camera identity or geometry changed. Select --calibration for this camera.')
        if (current.get('serial') or current.get('device_serial')) and Path(source.calibration).is_file():
            remember_instrument(key,source.calibration,current)
        def interrupted():
            checkpoint('before scan increment')
            return (folder/'CANCEL').exists()
        try:
            scan(source,folder,profile=args.profile,seed=args.seed,window=window,attended=True,
                 stop=interrupted,paused=(folder/'PAUSE').exists,**settings(args))
        except BaseException as exc:
            persist(folder,'fault',dict(reason=str(exc),kind=type(exc).__name__))
            raise
        else:
            persist(folder,'last-readback',pose())
            (folder/'pending-motion.json').unlink(missing_ok=True)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign')
    p.add_argument('--travel',type=float,nargs=4,metavar=('XMIN','XMAX','YMIN','YMAX'))
    p.add_argument('--scene',type=int,choices=range(256),metavar='CODE')
    p.add_argument('--mount',required=True,help='Fresh sample label or existing campaign mounting name')
    p.add_argument('--objective',choices=(20,50,100),type=int,required=True)
    region=p.add_mutually_exclusive_group(required=True)
    region.add_argument('--area',type=json.loads,help='Absolute stage XY mm corners or polygon')
    region.add_argument('--corners',nargs=2,metavar=('FIRST','SECOND'),help='Two named stage positions on this mounting')
    p.add_argument('--seed',type=float,required=True)
    p.add_argument('--window',type=float,nargs=2,required=True)
    p.add_argument('--profile',default='generic')
    p.add_argument('--calibration',type=Path)
    p.add_argument('--overlap',default=.2,type=float)
    p.add_argument('--frames',type=int,choices=range(1,9),default=1)
    p.add_argument('--tiff-level',type=int,choices=(1,5),default=5)
    from .single_scan import controls
    controls(p)
    args=p.parse_args(argv)
    if not attended() or socket.gethostname().casefold()!='bolotin18':
        raise PermissionError('Use the microscope service for attended acquisition')
    if args.travel:
        if args.campaign:
            p.error('Choose an existing campaign or explicit scan travel')
        limits=np.asarray(args.travel).reshape(2,2)
        if not np.isfinite(limits).all() or np.any(limits[:,0]>=limits[:,1]):
            p.error('Check scan travel in mm')
        from uuid import uuid4
        mount=dict(id=f'{args.mount}-{uuid4().hex}',name=args.mount,xy_bounds_mm=limits.tolist())
    elif args.campaign:
        mount=mosaic.active_mount(args.campaign,args.mount)
    else:
        p.error('Provide --travel for a new sample or --campaign for a saved mounting')
    if args.corners:
        from flakefinder.positioning import named
        poses=[named(k) for k in args.corners]
        from flakefinder.positioning import mounting
        if any('mount_id' in r and r['mount_id']!=mounting()['mount_id'] for r in poses):
            p.error('Corners belong to another mounting. Record both current corners or use --area.')
        mount.setdefault('rotation_unit',poses[0]['rotation_unit'])
        mount.setdefault('rotation',poses[0]['rotation'])
        if any(r['rotation_unit']!=mount['rotation_unit'] or abs(r['rotation']-mount['rotation'])>.02
               for r in poses):
            p.error('Stage rotation differs from the two recorded corners')
        args.area=[[v['x_mm'],v['y_mm']] for v in poses]
    area=np.asarray(args.area,float)
    if area.shape==(2,2):
        (x,y),(u,v)=area
        area=np.array([[x,y],[u,y],[u,v],[x,v]])
    if (area.ndim!=2 or area.shape[1]!=2 or not np.isfinite(area).all() or
            cv2.contourArea(np.float32(area))<=0 or not 0<=args.overlap<.8):
        p.error('Check polygon and overlap')
    area=area.tolist()
    window=tuple(args.window)
    if not np.isfinite([*window,args.seed]).all() or not window[0]<args.seed<window[1]:
        p.error('Start inside the cleared focus interval')
    if not np.isfinite(args.step) or args.step*recipe.Z_SCALE < 1 or abs(round(args.step*recipe.Z_SCALE)-args.step*recipe.Z_SCALE)>1e-6:
        p.error('Choose an integer number of Nikon Z command increments')
    if args.anchors<1 or args.frequency<0 or not 0<args.quality_ratio<=1:
        p.error('Check anchor count, frequency and minimum quality')
    mosaic.require_scan_tiff(args.tiff_level)
    folder=Path(run_directory())/'sample'
    folder.mkdir()
    with mosaic.research.instruments(args.objective,with_camera=True,with_xy=True) as owned:
        camera,z,pose,verify,stage=owned
        run_owned(folder,args,mount,area,window,camera,z,pose,verify,stage)
    print(folder)
