"""One mounting per scan. Live bindings must come from the attended acquisition owner."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import time
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
import hashlib

import cv2
import numpy as np
from flakefinder.detection.inbox import FieldQueue
from flakefinder.detection.catalogue import fields,load_profile,analyze,register,overview,save_table
from flakefinder.detection.overlap import union_masks
from flakefinder.imaging.adaptive import Surface,autofocus,quality
from flakefinder.imaging.images import write_tiff
from .predicted_raster import grid


@dataclass
class Source:
    sites: list
    matrix: np.ndarray
    begin: object
    read: object
    land: object
    metadata: dict
    identity: str
    simulated: bool=False
    live: bool=False


def rectangle(corners,matrix,wh,overlap=.2):
    poly=np.asarray(corners,float)
    if poly.shape==(2,2):
        (x,y),(u,v)=poly
        poly=np.array([[x,y],[u,y],[u,v],[x,v]])
    return [xy.tolist() for _,xy in grid(poly,np.asarray(matrix,float),np.array(wh),overlap)]


def distributed(sites,count):
    if not 0<=count<=len(sites):
        raise ValueError('Check anchor count')
    a=np.asarray(sites)
    remaining=list(range(len(a)))
    result=[]
    for _ in range(count):
        ref=a[result] if result else a.mean(axis=0,keepdims=True)
        index=max(remaining,key=lambda i:np.linalg.norm(ref-a[i],axis=1).min() if result else -np.linalg.norm(ref-a[i]))
        result.append(index)
        remaining.remove(index)
    return result+remaining


def recorded(path):
    plan,groups,meta,replay=fields(path)
    if replay is None:
        raise ValueError('Choose a journal')
    sites=[group[0].xy_mm for group in groups]
    def begin(i,xy):
        return groups[i]
    source=Source(sites,np.array(plan['pixel_to_stage_um']),begin,None,None,meta,
                  hashlib.sha256(replay.journal.read_bytes()).hexdigest())
    source.recording=replay
    source.groups=groups
    return source


def instrument(sites,matrix,*,stage,focus,camera,verify,translate,metadata,identity,window):
    """Adapter for existing open instruments. translate is the owner's checked planar move.
    camera returns a fresh frame after landing. No connection or driver setup here.
    """
    from .predicted_raster import fresh_pose
    if not identity or not metadata.get("mounting"):
        raise ValueError('Provide the current mounting and instrument configuration')
    def begin(i,xy):
        verify()
        translate(xy)
        pose=fresh_pose(stage,focus,verify)
        if np.max(abs(np.subtract(pose['stage_mm'],xy)))>.0005:
            raise RuntimeError('Stage feedback differs from requested XY. Inspect before continuing')
        return pose
    def capture(ctx,z):
        if not window[0]<=z<=window[1]:
            raise ValueError('Outside the objective focus window')
        verify()
        from flakefinder.calibration.map_recipe import snapped_z
        z=snapped_z(z,window)
        focus.check(z)
        before=getattr(source,'before_focus',None)
        if before is not None:
            before(z)
        focus.move(z,expected_z=ctx['z_um'])
        # The pre-command pose is no longer the expected pose once the command succeeds.
        expected=dict(ctx,z_um=z)
        pose=fresh_pose(stage,focus,lambda:verify(expected))
        if (abs(pose['z_um']-z)>.02 or not np.isfinite([pose['z_um'],*pose['stage_mm'],pose['stage_rotation_deg']]).all() or
                pose['stage_rotation_unit_code']!=ctx['stage_rotation_unit_code'] or
                abs(pose['stage_rotation_deg']-ctx['stage_rotation_deg'])>.02 or
                np.max(abs(np.subtract(pose['stage_mm'],ctx['stage_mm'])))>.0005):
            raise RuntimeError('Pose changed. Stop and inspect readbacks')
        ctx.update(pose)
        frame=camera(ctx)
        return pose['z_um'],frame[0]
    source=Source(sites,matrix,begin,capture,capture,metadata,identity,live=True)
    return source


def simulation():
    matrix=np.array([[.25,0],[0,.25]])
    sites=rectangle([[0,0],[.24,.15]],matrix,[256,192])
    def begin(i,xy):
        rng=np.random.default_rng(i)
        rgb=np.full((192,256,3),100,np.float32)
        rgb[50:100,68:137]=[86,112,107]
        texture=cv2.resize(rng.normal(0,4,(24,32)).astype('float32'),(256,192))
        rgb+=texture[...,None]+rng.normal(0,4,rgb.shape)
        return i,rgb,50+.24*np.sin(35*xy[0])+xy[1]+(1.25 if i==0 else 0)
    def read(ctx,target):
        index,rgb,z=ctx
        if index==1:
            return None
        if index==2:
            return target,np.full(rgb.shape,100,np.uint8)
        return target,np.uint8(cv2.GaussianBlur(rgb,(0,0),.32+abs(z-target)*1.5))
    return Source(sites,matrix,begin,read,read,{},'synthetic-v1',simulated=True)


def persist(out,name,value):
    temp=out/(name+'.tmp')
    temp.write_text(json.dumps(value,allow_nan=False,default=lambda v:v.item()))
    temp.replace(out/(name+'.json'))


def scan(source,out,*,profile='generic',seed=50.,window=(45.,55.),step=.5,model='local',
         frequency=1,anchors=1,policy='skip',metric='tenengrad',recovery_steps=4,quality_ratio=.6,stop=lambda:False,paused=lambda:False,attended=False):
    """begin returns a field handle. read and land return measured Z and a stable native RGB array."""
    if source.live and not attended:
        raise PermissionError('Use the instrument owner for attended acquisition')
    if source.live and (source.simulated or hasattr(source,'recording')):
        raise ValueError('Conflicting source modes')
    from collections import deque
    if not 0<quality_ratio<=1 or not 3<=recovery_steps<=32 or frequency<0 or policy not in ('skip','record','stop'):
        raise ValueError('Choose a valid cadence and field policy')
    cfg=load_profile(profile)
    gain=np.load(Path(profile).parent/cfg.flat) if cfg.flat else None
    matrix=np.asarray(source.matrix,float)
    if matrix.shape!=(2,2) or not np.isfinite(matrix).all() or abs(np.linalg.det(matrix))<1e-10:
        raise ValueError('Need a calibrated camera transform')
    out=Path(out)
    if len(source.sites)==0:
        raise ValueError('Provide at least one field')
    out.mkdir(exist_ok=True,parents=True)
    (out/'crops').mkdir(exist_ok=True)
    surface=Surface(seed,model)
    if source.live and not source.metadata.get('mounting'):
        raise ValueError("Attended scans require mounting identity for resume")
    archived=hasattr(source,'recording')
    if not archived and (step<=0 or not np.isfinite([seed,*window,step]).all() or not window[0]<=seed<=window[1]):
        raise ValueError('Check initial focus and measurable Z window before beginning')
    if not archived and anchors<1:
        raise ValueError('Provide an initial focus anchor')
    order=list(range(len(source.sites))) if archived else distributed(source.sites,anchors)
    config=dict(identity=source.identity,sites=source.sites,metadata=source.metadata,
                flat_hash=None if gain is None else hashlib.sha256(gain.tobytes()).hexdigest(),profile=vars(cfg),seed=seed,window=window,step=step,
                mode='archive' if archived else ('simulation' if source.simulated else 'attended'),
                model=model,frequency=frequency,anchors=anchors,policy=policy,metric=metric,recovery_steps=recovery_steps,quality_ratio=quality_ratio,matrix=matrix.tolist())
    state=out/'config.json'
    if not state.exists() and (any(out.glob('site-*')) or (out/'summary.json').exists()):
        raise ValueError('Choose an empty scan folder')
    if source.live and state.exists():
        raise ValueError('Never auto-resume a physical scan after a fault. Choose a new run.')
    if state.exists() and json.loads(state.read_bytes())!=json.loads(json.dumps(config)):
        raise ValueError('Resume requires identical scan settings and source')
    persist(out,'config',config)
    if (out/'CANCEL').exists():
        raise ValueError('Remove CANCEL to resume this scan')
    rows=[]
    thumbs=[]
    reports=[]
    work=deque()
    writes={}
    started=perf_counter()
    trusted=[]
    if (out/'summary.json').exists():
        (out/'summary.json').replace(out/'previous-summary.json')

    def process(packet,*args):
        index,group=packet
        if not archived:
            pending=writes.pop(index,None)
            if pending is not None:
                future,reading=pending
                future.result()
                persist(out,f'site-{index}',reading)
            from flakefinder.imaging.images import read_image
            for frame in group:
                frame.pixels=read_image(frame.path)
        return analyze(index,group,getattr(source,'recording',None),cfg,matrix,source.metadata,gain,['rgb'],None)

    def publish(i,item):
        info,items,thumb,mask=item
        reading=json.loads((out/f'site-{i}.json').read_bytes())
        info['focus']=reading['focus']
        info['storage']=reading.get('storage')
        if reading.get('detection_input'):
            info['errors'].append(reading['detection_input'])
            for row in items:
                row['review_only']=True
        info['products']=reading.get('products',[])
        info['quality_issue']=reading.get('quality_issue')
        info['xy_stage_mm']=reading['xy']
        info['focus_state']=('recorded' if archived else 'measured' if reading['focus']['accepted']
                             else 'predicted' if reading['z'] is not None else 'unassessed')
        if reading.get('quality_issue') or (not archived and not reading['focus']['accepted'] and
                reading['focus'].get('trigger')!='prediction'):
            info['focus_state']='uncertain'
        if 'focus' in info:
            info['measured_z_um']=reading['z']
        if not archived and info['focus_state']=='uncertain':
            for row in items:
                row['review_only']=True
        for row in items:
            if 'crop_data' in row:
                crop=row.pop('crop_data')
                if not cv2.imwrite(str(out/'crops'/row['crop']),crop[:,:,::-1]):
                    raise OSError('Crop failed')
        if thumb is not None:
            thumbs.append((info,thumb,mask))
            if len(thumbs)==1 or perf_counter()-publish.last>=10:
                overview(out,thumbs,matrix,[r for r in rows+items if not r['reasons']])
                publish.last=perf_counter()
        rows.extend(items)
        reports.append(info)
        persist(out,'progress',dict(fields=len(source.sites),completed=len(reports),
                remaining_s=(perf_counter()-started)*(len(order)-len(reports))/len(reports),
                latest=i,candidates=[{k:v for k,v in row.items() if not k.startswith('_')}
                    for row in rows if not row['reasons']],readings=[{k:v for k,v in field.items() if not k.startswith('_')} for field in reports]))

    publish.last=0.
    queue=FieldQueue(3,process)
    def collect(block=False):
        if block and work:
            work[0].result()
        for i,value in queue.drain():
            publish(i,value)
        work.clear()
        work.extend(f for _,f in queue.pending)

    class CancelScan(InterruptedError):
        pass

    def checkpoint():
        if source.live:
            source.checkpoint()
        while paused() and not stop():
            collect()
            time.sleep(.05)
        if stop():
            raise CancelScan('Scan stopped at checkpoint')

    saved=ThreadPoolExecutor(1)
    status='running'
    try:
        for index,i in enumerate(order):
            checkpoint()
            for future,_ in list(writes.values()):
                if future.done():
                    future.result()
            collect(len(work)>=3)
            xy=source.sites[i]
            key=f'site-{i}'
            marker=out/(key+'.json')
            if marker.exists():
                entry=json.loads(marker.read_bytes())
                if entry['index']!=i or ((entry['xy'] is None)!=(xy is None)) or (
                        xy is not None and np.max(np.abs(np.subtract(entry['xy'],xy)))>.0005):
                    raise RuntimeError('Invalid field checkpoint')
                xy=entry['xy']
                if xy is not None:
                    surface.observe(*xy,entry['focus'])
                    if entry['focus']['accepted'] and entry.get('landing_quality'):
                        trusted.append(entry['landing_quality'])
            elif archived:
                entry=dict(index=i,xy=xy,z=source.groups[i][0].z_um,focus=dict(accepted=False,flags=['recorded height only']))
            else:
                ctx=source.begin(i,xy)
                if source.live:
                    xy=list(ctx['stage_mm'])
                    source.delivery.trace=[]
                    source.delivery.kind='focus'
                def read(z):
                    checkpoint()
                    if source.live:
                        from flakefinder.calibration.map_recipe import snapped_z
                        z=snapped_z(z,window)
                    return source.read(ctx,z)
                mode='recover' if index<anchors or (frequency and index%frequency==0) else 'predict'
                trigger='scheduled' if mode=='recover' else 'prediction'
                assessment=None
                if mode=='predict':
                    predicted=surface.predict(*xy)['z_um']
                    probe=read(predicted) if predicted is not None and window[0]<=predicted<=window[1] else None
                    value,reason=quality(probe[1],metric) if probe is not None else (None,'missing prediction or frame')
                    threshold=float(np.median(trusted[-5:])*quality_ratio) if trusted else None
                    assessment=dict(z_um=probe[0] if probe else None,value=value,reason=reason,threshold=threshold)
                    if value is None or threshold is None or value<threshold:
                        mode='recover'
                        trigger=reason or ('no reference' if threshold is None else 'quality drop')
                focus=autofocus(read,surface,xy,window,mode=mode,step=step,metric=metric,recovery_steps=recovery_steps)
                focus.update(trigger=trigger,assessment=assessment)
                if focus['accepted']:
                    # Readback and durable storage must both succeed before publishing the anchor.
                    surface.history.pop()
                if not focus['accepted'] and mode!='predict' and policy=='record':
                    focus['review_only']=True
                landing=focus.get('z_um') if focus['accepted'] else focus['prediction']['z_um']
                if mode=='predict' and assessment and assessment['z_um'] is not None:
                    landing=assessment['z_um']
                entry=dict(index=i,xy=xy,z=None,focus=focus)
                if source.live:
                    entry['captures']=source.delivery.trace
                if not focus['accepted'] and mode!='predict' and policy=='stop':
                    persist(out,'failed',entry)
                    raise RuntimeError('Focus rejected. Inspect failed.json')
                if landing is not None and (focus['accepted'] or mode=='predict' or policy=='record'):
                    if not window[0]<=landing<=window[1]:
                        raise ValueError('Landing outside focus window')
                    checkpoint()
                    if source.live:
                        from flakefinder.calibration.map_recipe import snapped_z
                        entry['requested_z_um']=float(landing)
                        landing=snapped_z(landing,window)
                        source.delivery.kind='landing'
                    final=source.land(ctx,landing)
                    if final is None and focus['accepted']:
                        focus['accepted']=False
                        focus['flags'].append('missing landing image')
                    if final is not None:
                        actual,image=final
                        if not np.isfinite(actual) or abs(actual-landing)>.02:
                            raise RuntimeError('Focus landing mismatch')
                        entry['z']=float(actual)
                        score,issue=quality(image,metric)
                        entry['landing_quality']=score
                        entry['quality_issue']=issue
                        if score is None or (trusted and score<quality_ratio*np.median(trusted[-5:])):
                            focus['accepted']=False
                            entry['quality_issue']=issue or 'weak final focus'
                            focus['flags'].append(entry['quality_issue'])
                            if policy=='stop':
                                persist(out,'failed',entry)
                                raise RuntimeError('Landing image rejected. Inspect failed.json')
                        if focus['accepted']:
                            trusted.append(score)
                        if focus['accepted']:
                            focus['estimate_um']=focus['z_um']
                            focus['z_um']=float(actual)
                        entry['file']=f"{key}-{time.time_ns()}.tif"
                        path=out/entry['file']
                        if source.live:
                            entry['products']=[]
                            # The SDK may recycle buffers. Delivery already owns stable copies.
                            entry['file']=None
                            future=saved.submit(store_landing,out,key,entry,source.delivery.frames,source.metadata)
                        else:
                            future=saved.submit(write_tiff,path,image.copy(),zstd_level=source.metadata.get('zstd_level'))
                        writes[i]=(future,entry)
            if archived:
                group=source.begin(i,xy)
            elif source.live and i in writes:
                writes[i][0].result()
                # Preserve both originals in the site journal. Rejected pairs use a single native observation.
                assets=entry['products']
                if len(assets)==2:
                    assets=assets[:1]
                    entry['detection_input']='first original; pair not accepted for averaging'
                group=[SimpleNamespace(path=out/item['file'],index=j,xy_mm=xy,z_um=entry['z'],
                                       metadata=item['metadata']) for j,item in enumerate(assets)]
                surface.observe(*xy,entry['focus'])
            elif entry.get('file'):
                path=out/entry['file']
                if not marker.exists():
                    surface.observe(*xy,entry['focus'])
                if marker.exists() and not path.is_file():
                    raise FileNotFoundError(f'Missing saved landing {path}. Restore it before resuming.')
                group=[SimpleNamespace(path=path,index=i,xy_mm=xy,z_um=entry['z'],metadata=source.metadata)]
            else:
                group=None
            if not marker.exists() and i not in writes:
                persist(out,key,entry)
            if group:
                work.append(queue.submit(i,(i,group),cfg,matrix,source.metadata))
            else:
                publish(i,(dict(field=i,xy_mm=xy,frames=0,errors=entry['focus']['flags']),[],None,None))
        status='complete'
    except CancelScan:
        status='cancelled'
    finally:
        saved.shutdown()
        for i,value in queue.close():
            publish(i,value)
    reports.sort(key=lambda t:t['field'])
    # Replay visits the journal in field order. Acquisition order can differ for anchors.
    thumbs.sort(key=lambda t:t[0]['field'])
    rows.sort(key=lambda row:row['field'])
    register(thumbs,rows,matrix)
    from flakefinder.detection.overlap import union_masks
    merged=union_masks(rows,cfg.binning*np.sqrt(abs(np.linalg.det(matrix))))
    overview(out,thumbs,matrix,merged)
    for result in merged:
        result['views']=sorted(result['views'])
    for name,records in [('fields',reports),('observations',rows),('candidates',merged),('revisits',merged)]:
        save_table(out,name,records)
    if source.live:
        # Keep the acquisition journal independently replayable, including skipped sites.
        tiles=[]
        for r in reports:
            site=json.loads((out/f"site-{r['field']}.json").read_bytes())
            assets=site.get('products',[])
            tiles.append(dict(id=str(r['field']),actual=dict(stage_mm=site['xy'],z_um=site['z']),
                              images=[v['file'] for v in assets],frames=[v['metadata'] for v in assets],
                              storage=site.get('storage'),focus_state=r['focus_state']))
        persist(out,'run',dict(status=status,tiles=tiles,mounting_id=source.metadata['mounting']['id'],
                plan=dict(pixel_to_stage_um=matrix.tolist(),profile=source.metadata,
                          recipe=dict(objective=source.metadata.get('objective')))))
    summary=dict(status=status,source=source.identity,fields=len(source.sites),completed=len(reports),
                 assessed=len(thumbs),unassessed=[i for i in order if not any(r['field']==i and r['frames'] for r in reports)],
                 mounting=source.metadata.get('mounting'),
                 pixel_to_stage_um=matrix.tolist(),profile=vars(cfg),candidates=len(merged),seconds=perf_counter()-started)
    persist(out,'summary',summary)
    print({k:v for k,v in summary.items() if k!='profile'})
    return summary


def store_landing(folder,key,entry,frames,meta):
    from .predicted_raster import save_scan_tile
    names,settings,averaging=save_scan_tile(folder,frames,dict(average=len(frames)==2,
            zstd_level=meta['zstd_level']),stem=f'{key}-{time.time_ns()}')
    entry['products']=[dict(file=name,metadata=setting) for name,setting in zip(names,settings,strict=True)]
    if len(frames)==2 and len(names)==2:
        averaging['analysis']='first_native_only'
    entry['storage']=averaging
    entry['file']=names[0]


def controls(p):
    p.add_argument('--frequency',type=int,default=1)
    p.add_argument('--model',choices=['constant','global','local','triangle'],default='local')
    p.add_argument('--policy',choices=['skip','record','stop'],default='skip')
    p.add_argument('--metric',choices=['tenengrad','log1','log2','log4','R','G','B','fft'],default='tenengrad')
    p.add_argument('--anchors',type=int,default=1)
    p.add_argument('--step',type=float,default=.5)
    p.add_argument('--recovery-steps',type=int,choices=range(3,33),default=4)
    p.add_argument('--quality-ratio',type=float,default=.6)


def settings(args):
    return {k:getattr(args,k) for k in ('frequency','anchors','model','step','policy','metric','recovery_steps','quality_ratio')}


def main(argv=None):
    p=argparse.ArgumentParser()
    choice=p.add_mutually_exclusive_group(required=True)
    choice.add_argument('--simulate',action='store_true')
    choice.add_argument('--replay',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--profile',default='generic')
    p.add_argument('--area',type=json.loads,help='Simulation XY polygon or opposite corners in mm')
    controls(p)
    args=p.parse_args(argv)
    cv2.setNumThreads(1)
    source=simulation() if args.simulate else recorded(args.replay)
    if args.area:
        if not args.simulate:
            p.error('Use find-flakes --polygon to subset an existing scan')
        source.sites=rectangle(args.area,source.matrix,[256,192])
    events=args.output/'CANCEL'
    scan(source,args.output,profile=args.profile,stop=events.exists,paused=(args.output/'PAUSE').exists,
         **settings(args))
