"""Streaming recorded field analysis. Stage coordinates remain in the journal mounting."""
import argparse
import csv
import json
from collections import deque
from concurrent.futures import ThreadPoolExecutor


def bounded_results(pool, fn, source, limit):
    pending=deque()
    for item in source:
        if len(pending)>=limit:
            yield pending.popleft().result()
        pending.append(pool.submit(fn,item))
    while pending:
        yield pending.popleft().result()

from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from flakefinder.replay import Recording
from flakefinder.imaging.images import read_image
from .discovery import Profile, regions, edges

METHODS = {"rgb": regions, "edges": edges}


def load_profile(path):
    if str(path) in ("generic","pdms","oxide"):
        return Profile(substrate={"generic":"unknown","oxide":"SiO2","pdms":"PDMS/glass"}[str(path)])
    return Profile(**json.loads(Path(path).read_bytes()))


def fields(source):
    if source.is_dir():
        source=source/'run.json'
    if source.suffix.lower() not in ('.json','.jsonl'):
        return {},[[source]],{},[None]
    replay=Recording(source)
    plan=replay.document.get('plan') or {}
    meta=dict(plan.get('profile') or {})
    meta.update(objective=replay.objective,scene=(meta.get('processing') or {}).get('scene'))
    if plan.get('recipe',{}).get('aperture_mm') is not None:
        meta['aperture_mm']=plan['recipe']['aperture_mm']
    groups={}
    for frame in replay.frames:
        key=frame.pointer.split('/')[1] if frame.pointer.startswith('tiles/') else frame.index
        groups.setdefault(key,[]).append(frame)
    if 'tiles' in replay.document:
        groups={str(i):groups.get(str(i),[]) for i in range(len(replay.document['tiles']))}
        for key,group in groups.items():
            if not group:
                from types import SimpleNamespace
                tile=replay.document['tiles'][int(key)]
                group.append(SimpleNamespace(path=None,reference=None,index=None,
                            xy_mm=(tile.get('actual') or {}).get('stage_mm'),z_um=None))
    return plan,list(groups.values()),meta,replay


def analyze(index, group, replay, cfg, matrix, meta, gain, methods, polygon):
    start=perf_counter()
    first=group[0]
    xy=getattr(first,'xy_mm',None)
    info=dict(field=index,xy_mm=xy,z_um=getattr(first,'z_um',None),sources=[],errors=[],frames=0)
    if polygon is not None and xy is None:
        info['errors'].append('missing XY')
        return info,[],None,None
    image=None
    settings=[]
    if len(group)==2 and replay is not None and hasattr(replay,'document') and 'tiles' in replay.document:
        tile=replay.document['tiles'][index]
        storage=tile.get('storage') or tile.get('averaging') or {}
        if isinstance(storage,dict) and (storage.get('analysis')=='first_native_only' or
                storage.get('status')=='originals_kept'):
            info['errors'].append('Rejected pair: analyzing first native frame only')
            info['excluded_sources']=[str(group[1].path)]
            group=group[:1]
    for f in group:
        path=getattr(f,'path',f)
        info['sources'].append(str(path) if path else getattr(f,'reference',None))
        try:
            if path is None:
                raise ValueError('Missing source or unresolved reference')
            if getattr(f,'pixels',None) is not None:
                pixels=f.pixels
            elif isinstance(f,Path):
                pixels=read_image(f)
            else:
                capture=replay.capture(f.index)
                if capture.unavailable:
                    raise ValueError(capture.unavailable)
                pixels=capture.pixels
            if pixels.ndim!=3 or pixels.shape[2]!=3:
                raise ValueError("RGB required")
            size=pixels.shape[1]//cfg.binning,pixels.shape[0]//cfg.binning
            if min(size)<2 or any(d%cfg.binning for d in pixels.shape[:2]):
                raise ValueError("Incompatible binning")
            if image is None:
                image=np.zeros((*size[::-1],3),np.float32)
                info['shape']=list(pixels.shape[:2])
            if list(pixels.shape[:2])!=info['shape']:
                raise ValueError("Frame size changed")
            image_dtype=pixels.dtype
            settings.append({**meta,**getattr(f,'metadata',{})})
            image+=cv2.resize(pixels.astype(np.float32),size,interpolation=cv2.INTER_AREA)
            info['frames']+=1
        except (ValueError,OSError,RuntimeError,cv2.error,EOFError) as exc:
            info['errors'].append(str(exc))
    if not info['frames']:
        info['seconds']=perf_counter()-start
        return info,[],None,None
    if len({(s.get('exposure_us'),s.get('gain'),s.get('scene')) for s in settings})>1:
        info['errors'].append('Mixed camera settings. Analyze frames separately')
        return info,[],None,None
    if polygon is not None:
        w,h=info['shape'][::-1]
        corners=np.float32(xy)+(np.float32([[0,0],[w,0],[w,h],[0,h]])-[w/2,h/2])@matrix.T/1000
        if cv2.intersectConvexConvex(np.float32(corners),cv2.convexHull(polygon))[0]<=0:
            info['errors'].append('outside selection')
            return info,[],None,None
    image/=info['frames']
    calibrated=all(cfg.compatible(s) for s in settings)
    if len({json.dumps([v.get('white_balance_rgb'),v.get('processing'),v.get('objective')],sort_keys=True)
            for v in settings})>1:
        info['errors'].append('Mixed white balance, processing or objective')
        return info,[],None,None
    if info['frames']!=len(group):
        info['errors'].append('Partial frame set')
    info['saturation_fraction']=float(np.mean(image>=np.iinfo(image_dtype).max))
    info['mean_rgb']=cv2.mean(image)[:3]
    if not calibrated and cfg.substrate_rgb:
        from dataclasses import replace
        cfg=replace(cfg,substrate_rgb=None)
    if cfg.references and not calibrated:
        info['errors'].append('Unsupported profile. Generic search only')
    info.update(calibrated=calibrated,settings={k:settings[0].get(k) for k in cfg.acquisition})
    rows=[]
    mask=np.zeros(image.shape[:2],np.uint8)
    for method in methods:
        candidates,support=METHODS[method](image,cfg,matrix,calibrated,gain if calibrated else None)
        info['background_fraction']=support
        for row,pts in candidates:
            row.update(field=index,method=method)
            row['review_only']=bool(info.get('excluded_sources')) or not calibrated or len(group)!=info['frames']
            row['source_indices']=[v.index if not isinstance(v,Path) else 0 for v in group]
            if info['frames']<len(group):
                row['partial']=True
            if xy is not None:
                pos=xy+matrix@(np.array([row['x_px'],row['y_px']])-(np.array(info['shape'][::-1])-1)/2)/1000
                row.update(x_mm=float(pos[0]),y_mm=float(pos[1]),z_um=info['z_um'])
            if polygon is not None and cv2.pointPolygonTest(polygon,(row['x_mm'],row['y_mm']),False)<0:
                row['reasons'].append('outside selected region')
            if not row['reasons']:
                row['_region']=pts
                row['_bin']=cfg.binning
                mask[pts[:,1],pts[:,0]]=1+list(cfg.references).index(row['layer']) if row['layer'] in cfg.references else 255
                x,y,w,h=cv2.boundingRect(np.int32(pts))
                crop=image[max(0,y-18):y+h+18,max(0,x-18):x+w+18]
                row['crop']=f"{index}-{method}-{len(rows)}.png"
                row['bbox_px']=[int(v*cfg.binning) for v in (x,y,w,h)]
                row['crop_data']=np.clip(crop,0,np.iinfo(image_dtype).max).astype(image_dtype)
            rows.append(row)
    if not info.get('background_fraction'):
        info['errors'].append('no supported background')
    info['seconds']=perf_counter()-start
    size=tuple(max(1,v//12) for v in info['shape'][::-1])
    visible=mask
    if profile_scale:=12//cfg.binning:
        visible=cv2.dilate(mask,np.ones((profile_scale,profile_scale),np.uint8))
    if image_dtype==np.uint16:
        image/=257
    if any(not item['reasons'] for item in rows):
        info['_red']=cv2.resize(image[:,:,0],(info['shape'][1]//2,info['shape'][0]//2),interpolation=cv2.INTER_AREA)
    return info,rows,np.uint8(cv2.resize(image,size,interpolation=cv2.INTER_AREA)),cv2.resize(visible,size,interpolation=cv2.INTER_NEAREST)


def register(thumbs, rows, matrix):
    """Refine stage-seeded overlap translations from red texture in candidate fields."""
    inverse=np.linalg.inv(matrix)*1000
    components={}
    used={r['field'] for r in rows if not r['reasons']}
    previous={}
    for info,thumb,_ in thumbs:
        i=info['field']
        if i not in used or info['xy_mm'] is None:
            info.pop('_red',None)
            continue
        red=info.pop('_red',thumb[:,:,0]).astype(np.float32)
        signal=cv2.GaussianBlur(red,(0,0),.55)-cv2.GaussianBlur(red,(0,0),3)
        origin=inverse@info['xy_mm']
        h,w=signal.shape
        best=.55
        shift=np.zeros(2)
        for j,(prior,other,offset) in previous.items():
            if other.shape!=signal.shape:
                continue
            dx,dy=np.rint((origin-prior)/2).astype(int)
            x,y=max(0,-dx)+30,max(0,-dy)+30
            xe,ye=min(w,w-dx)-30,min(h,h-dy)-30
            if min(xe-x,ye-y)<45:
                continue
            template=signal[y:ye,x:xe]
            if template.std()<.3:
                continue
            window=other[y+dy-24:ye+dy+24,x+dx-24:xe+dx+24]
            _,peak,_,pt=cv2.minMaxLoc(cv2.matchTemplate(window,template,cv2.TM_CCOEFF_NORMED))
            if peak>best:
                best=peak
                shift=prior+offset+2*(np.array([dx,dy])+pt-24)-origin
                info.update(anchor=j,ncc=peak)
        components[i]=components[info['anchor']] if 'anchor' in info else i
        info['registration_group']=components[i]
        previous[i]=origin,signal,shift
        info['shift_px']=shift.tolist()
        for row in rows:
            if row['field']==i:
                if '_region' in row:
                    pts=row['_region']
                    b=row['_bin']
                    xy=pts+np.rint((origin+shift-(np.array(info['shape'][::-1])-1)/2)/b).astype(int)
                    row['_component']=components[i]
                    row['_mask']=set(map(tuple,xy))
                    x,y,w,h=cv2.boundingRect(np.int32(pts))
                    roi=np.zeros((h+2,w+2),np.uint8)
                    roi[pts[:,1]-y+1,pts[:,0]-x+1]=1
                    ds=cv2.distanceTransform(roi,cv2.DIST_L2,5)
                    row['_core']=set(map(tuple,xy[ds[pts[:,1]-y+1,pts[:,0]-x+1]>1.5]))
                row['registered_um']=(matrix@(origin+shift+np.array([row['x_px'],row['y_px']])-
                                      (np.array(info['shape'][::-1])-1)/2)).tolist()


def merge(rows, matrix):
    """Match only overlapping same-method views. Keep every native observation."""
    groups=[]
    for row in sorted(rows,key=lambda r:-r['score']):
        if row['reasons']:
            continue
        row['views']=[row['field']]
        for other in groups:
            if 'x_mm' not in row or 'x_mm' not in other or row['field'] in other['views']:
                continue
            if (other['method'],other['layer'])!=(row['method'],row['layer']):
                continue
            distance=np.hypot(row['x_mm']-other['x_mm'],row['y_mm']-other['y_mm'])*1000
            if 'registered_um' in row and 'registered_um' in other:
                distance=np.linalg.norm(np.subtract(row['registered_um'],other['registered_um']))
            if distance<.5*min(row['diameter_um'],other['diameter_um']):
                other['views'].append(row['field'])
                row['duplicate']=other['id']
                break
        else:
            row['id']=len(groups)+1
            groups.append(row)
    return groups


def save_table(out,name,rows):
    (out/(name+'.json')).write_text(json.dumps(rows,indent=2,allow_nan=False))
    with (out/(name+'.csv')).open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)


def run(source, profile, output, methods=('rgb',), polygon=None, workers=2, merging='mask'):
    start=perf_counter()
    source=Path(source).resolve()
    if polygon is not None:
        polygon=np.float32(polygon)
        if polygon.shape==(2,2):
            (x,y),(u,v)=polygon
            polygon=np.float32([[x,y],[u,y],[u,v],[x,v]])
        if polygon.ndim!=2 or polygon.shape[1]!=2 or not np.isfinite(polygon).all() or cv2.contourArea(polygon)==0:
            raise ValueError('Use nondegenerate XY polygon or opposite corners in mm')
    cfg=load_profile(profile)
    plan,groups,meta,replay=fields(source)
    if workers<1 or not methods:
        raise ValueError('Select workers and at least one detector')
    matrix=np.asarray(plan.get('pixel_to_stage_um') or cfg.pixel_to_stage_um,float)
    if matrix.shape!=(2,2) or not np.isfinite(matrix).all() or abs(np.linalg.det(matrix))<1e-10:
        raise ValueError("Provide a nonsingular pixel_to_stage_um in profile or journal")
    gain=np.load(Path(profile).parent/cfg.flat) if cfg.flat else None
    if gain is not None and (gain.ndim not in (2,3) or (gain.ndim==3 and gain.shape[2]!=3)):
        raise ValueError('Flat field must contain a 2D gain or three sensor channels')
    if gain is not None and (not np.isfinite(gain).all() or gain.min()<=0):
        raise ValueError('Invalid flat field')
    out=Path(output)
    out.mkdir(parents=True,exist_ok=False)
    (out/'crops').mkdir()
    quality=[]
    rows=[]
    thumbs=[]
    with ThreadPoolExecutor(workers) as pool:
        def process(pair):
            return analyze(*pair,replay,cfg,matrix,meta,gain,methods,polygon)
        for info,items,thumb,mask in bounded_results(pool,process,enumerate(groups),2*workers):
            quality.append(info)
            for row in items:
                if 'crop_data' in row:
                    crop=row.pop('crop_data')
                    if not cv2.imwrite(str(out/'crops'/row['crop']),crop[:,:,::-1]):
                        raise OSError("Crop write failed")
                rows.append(row)
            if thumb is not None:
                thumbs.append((info,thumb,mask))
    register(thumbs,rows,matrix)
    from .overlap import union_masks
    center=merge([dict(r) for r in rows],matrix)
    for row in rows:
        row.pop('_bin',None)
    unions=union_masks(rows,cfg.binning*np.sqrt(abs(np.linalg.det(matrix))))
    candidates=unions if merging=='mask' else center
    for row in center:
        for key in list(row):
            if key.startswith('_'):
                del row[key]
    save_table(out,'center_baseline',center)
    overview(out,thumbs,matrix,candidates)
    save_table(out,'candidates',candidates)
    save_table(out,'observations',rows)
    save_table(out,'fields',quality)
    save_table(out,'revisits',[{k:r[k] for k in ['id','x_mm','y_mm','z_um','score']} for r in candidates if 'x_mm' in r])
    import hashlib
    mounting=None
    if replay:
        doc=replay.document
        mount=doc.get('mounting_id') or plan.get('mounting_id')
        if mount:
            mounting=dict(id=mount,objective_slot=plan.get('objective_slot'),
                          angle_deg=(plan.get('recipe') or {}).get('stage_rotation_deg'))
    summary=dict(source=str(source),merging=merging,center_count=len(center),mounting=mounting,journal_sha256=hashlib.sha256(replay.journal.read_bytes()).hexdigest() if replay else None,
                 selection_mm=polygon.tolist() if polygon is not None else None,
                 flat_sha256=hashlib.sha256(gain.tobytes()).hexdigest() if gain is not None else None,profile=vars(cfg),recorded=meta,methods=methods,
                 pixel_to_stage_um=matrix.tolist(),fields=len(groups),assessed=len(thumbs),
                 candidates=len(candidates),seconds=perf_counter()-start,
                 bytes_written=sum(p.stat().st_size for p in out.rglob('*') if p.is_file()))
    (out/'summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps({k:summary[k] for k in ['fields','assessed','candidates','seconds','bytes_written']}))
    return summary


def overview(out,thumbs,matrix,candidates):
    if not thumbs:
        return
    origin=next((info['xy_mm'] for info,_,_ in thumbs if info['xy_mm'] is not None),None)
    inv=np.linalg.inv(matrix)*1000/12
    pos=np.array([inv@(np.array(info['xy_mm'])-origin) if info['xy_mm'] is not None else
                  [i*thumb.shape[1],0] for i,(info,thumb,_) in enumerate(thumbs)])
    pos=np.int32(np.rint(pos-pos.min(axis=0)))
    w,h=np.max([p+t.shape[1::-1] for p,(_,t,_) in zip(pos,thumbs)],axis=0)
    if int(w)*int(h)>60000000:
        raise ValueError('Stage extent too large for overview')
    canvas=np.zeros((h,w,3),np.uint8)
    mask=np.zeros((h,w),np.uint8)
    locations={}
    for (x,y),(info,t,m) in zip(pos,thumbs):
        locations[info['field']]=[int(x),int(y)]
        sl=np.s_[y:y+t.shape[0],x:x+t.shape[1]]
        canvas[sl]=t
        np.maximum(mask[sl],m,out=mask[sl])
    for r in candidates:
        point=np.rint(np.array(locations[r['field']])+np.array([r['x_px'],r['y_px']])/12).astype(int)
        r['overview_px']=point.tolist()
        cv2.circle(canvas,tuple(point),8,(0,255,255),1)
    if not cv2.imwrite(str(out/'overview.png'),canvas[:,:,::-1]) or not cv2.imwrite(str(out/'layers.png'),mask):
        raise OSError("Overview write failed")
    (out/'origins.json').write_text(json.dumps(locations))


def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument('--replay',type=Path,required=True)
    p.add_argument('--profile',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--method',action='append',choices=list(METHODS))
    p.add_argument('--merge',choices=['mask','center'],default='mask')
    p.add_argument('--polygon',type=json.loads)
    args=p.parse_args(argv)
    run(args.replay,args.profile,args.output,args.method or ['rgb'],
        np.float32(args.polygon) if args.polygon else None,merging=args.merge)


if __name__=='__main__':
    main()
