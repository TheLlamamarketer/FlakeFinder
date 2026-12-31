"""Correlate saved flake fields to old-scene sensor data, in native-pixel coordinates."""
from pathlib import Path

import json
from time import perf_counter

import cv2
import numpy as np
import pandas as pd
from PIL import Image

from tools.lab import chip20, chip20_refine as frozen
from tools.lab import dec16_terraces as terrace
from flakefinder.imaging.images import read_image


def texture(im):
    x=im.astype(np.float32)
    ordinary=x[::6,::6]
    ratio=np.median(ordinary[...,1]/np.maximum(1,ordinary[...,0]))
    signal=np.clip(x[...,1]-x[...,0]*ratio,-22,24)
    return cv2.GaussianBlur(signal,(0,0),1.2)-cv2.GaussianBlur(signal,(0,0),15)


def scale_image(image,k):
    return cv2.resize(image,None,fx=k,fy=k,interpolation=cv2.INTER_AREA)


def match(source,ref,box,ratios):
    """Match local landmark texture with per-frame channel normalization."""
    x,y,w,h=box
    target=texture(source)
    best=(-1,None)
    for k in ratios:
        roi=ref[y:y+h,x:x+w]
        pattern=texture(scale_image(roi,k))
        if min(np.subtract(target.shape,pattern.shape))<0:
            continue
        _,q,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(target,pattern,cv2.TM_CCOEFF_NORMED))
        if q>best[0]:
            best=(q,np.float64([[k,0,u-k*x],[0,k,v-k*y]]))
    return best


def read_mean(sub):
    files=sorted(sub.glob('frame-*.tif'))
    arrays=[read_image(f) for f in files[:5]]
    return np.mean(arrays,axis=0,dtype=np.float32)


def sources(root):
    snap=sorted(root.glob('2026-12-1[67]/Snapshots/*.png'))
    refs=dict()
    for i,path in enumerate(snap):
        ctx=json.loads(Image.open(path).info['Description'])['viewer_snapshot']['stage_at_snapshot_request'] or {}
        refs[f'snap{i:02}']=(path,ctx.get('objective_magnification'),ctx.get('stage_mm'))
    for tag in ('verified-mono','annotated-intermediate','transfer-terrace-auto'):
        path=next(q for q in (root/'2026-12-16').glob('**/'+tag+'*') if q.is_dir())
        for p in sorted(path.glob('*/samples/frames.json')):
            d=json.loads(p.read_bytes())['context']
            refs[tag+'-'+p.parent.parent.name[:2]]=(p.parent/'frame-01.tif',d['objective'],d['stage_mm'])
    for tag in ('terrace-center-exposure','terrace-wb'):
        path=next(q for q in (root/'2026-12-16').glob('**/'+tag+'*') if q.is_dir())
        for p in sorted(path.glob('*/frame-01.tif')):
            refs[tag+'-'+p.parent.name]=(p,None,None)
    for p in sorted((root/'2026-12-17/Spectra').glob("*/reference.tif")):
        if 'terrace' in p.parent.name or 'monolayer' in p.parent.name:
            j=json.loads((p.parent/'run.json').read_bytes())
            for group in j['bands']:
                for frame in sorted((p.parent/group['attempt']).glob('**/frame*')):
                    if frame.suffix in ('.tif','.png'):
                        refs[p.parent.name+'-'+group['label']+'-'+frame.stem]=(frame,50,None)
                        break
            refs[p.parent.name]=(p,j['objective_operator_confirmed'],(j['pose_operator_recorded'] or {}).get("stage_mm"))
    for p in (root/'2026-12-16').glob("**/transfer-mono*/01*/observation.tif"):
        refs["transfer-mono"]=(p,50,None)
    path=terrace.ref_data(root/'2026-12-15')[1][1.2][1][0]
    refs['published']=(path,20,None)
    return refs


def whole_search(work,refs):
    # Score the whole archive before bringing in detector coordinates or labels.
    keys=['verified-mono-01','annotated-intermediate-01','published','snap11','snap08']
    thumbnails={name:texture(scale_image(read_image(refs[name][0]),.125))[87:167,141:219] for name in keys}
    x,y,w,h=terrace.WINDOW
    side=read_image(refs['published'][0])
    thumbnails['right']=texture(scale_image(side,.125))[y//8-17:y//8+52,x//8-22:x//8+48]
    best={k:[] for k in thumbnails}
    for i in range(620):
        im=scale_image(chip20.load(work,i).astype(np.float32)/8,.25)
        if chip20.oxide(im).mean()<.4:
            continue
        low=texture(im)
        for name,t in thumbnails.items():
            _,q,_,loc=cv2.minMaxLoc(cv2.matchTemplate(low,t,cv2.TM_CCOEFF_NORMED))
            if low.std()>.25 and np.max(low)>4 and low[loc[1]:loc[1]+t.shape[0],loc[0]:loc[0]+t.shape[1]].std()>.9:
                best[name].append((float(q),i,*loc))
    return {k:sorted(v,reverse=True) for k,v in best.items()}
def assess_components(segments, rgb, centers, scale, tile, variant):
    """Fixed color model. Inspect geometric acceptance separately from color fit."""
    rows=[]
    for layer in (1,2):
        seed=(segments==layer).astype('uint8')
        for opening in [5,3]:
            kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(opening,opening))
            binary=cv2.morphologyEx(seed,cv2.MORPH_OPEN,kernel)
            n,ids,stats,_=cv2.connectedComponentsWithStats(binary)
            for k in np.flatnonzero(stats[1:,4]>=40)+1:
                x,y,w,h,area=map(int,stats[k])
                if area>40000:
                    continue
                sl=np.s_[y:y+h,x:x+w]
                shape=np.uint8(ids[sl]==k)
                distance=cv2.distanceTransform(np.pad(shape,1),cv2.DIST_L2,5)[1:-1,1:-1]
                width=2*scale*distance.max()
                length=max(cv2.minAreaRect(cv2.findNonZero(shape))[1])*scale
                core=distance>1.5
                if core.sum()<12:
                    continue
                plateau=rgb[sl][core]
                color=np.median(plateau,axis=0)
                spread=np.median(np.linalg.norm(plateau-color,axis=1))
                d=np.linalg.norm(color-centers,axis=1)
                mask_area=area*scale**2
                elongated=(length>=5 and mask_area>=25 and width>=2.4)
                old=width>=5
                coherent=(d[layer]<=frozen.LIMIT and d[layer]<min(np.delete(d,layer)) and spread<=2.3)
                iy,ix=np.unravel_index(distance.argmax(),shape.shape)
                rows.append(dict(tile=tile,variant=variant,opening=opening,layer=layer,x=2*(ix+x)+.5,
                                 y=2*(iy+y)+.5,area_um2=mask_area,extent_um=length,diameter_um=width,
                                 core_px=core.sum(),distance_pp=d[layer],spread_pp=spread,
                                 original_size=old,thin_alternative=elongated and not old,
                                 supported=coherent and (old or elongated),**dict(zip('RGB',color))))
    return rows


def replay(root,work,out):
    from concurrent.futures import ThreadPoolExecutor
    start=perf_counter()
    _,tiles,matrix,_=chip20.archive(root)
    scale=2*np.sqrt(abs(np.linalg.det(matrix)))
    gain=chip20.field_map(work,Path("results/chip20"))
    proto=chip20.legacy_profiles()
    def one(i):
        im=chip20.load(work,i).astype('float32')/8
        delta,support=chip20.detail(im,gain)
        cls,sm=chip20.patch_labels(delta,proto)
        cls[(support<.3)|~np.isfinite(support)|~np.isfinite(sm).all(axis=2)]=255
        data=assess_components(cls,sm,proto,scale,i,'frozen')
        # Half the spatial bandwidth cost, identical color distance and shape gates.
        compact=cv2.GaussianBlur(delta,(0,0),.8)
        d=np.stack([cv2.transform((compact-v)**2,np.ones((1,3),np.float32)) for v in proto],axis=2)
        labels=np.argmin(d,axis=2).astype('uint8')
        labels[(support<.3)|~np.isfinite(support)|~np.isfinite(compact).all(axis=2)|(d.min(axis=2)>12)]=255
        data+=assess_components(labels,compact,proto,scale,i,'fine')
        return data
    with ThreadPoolExecutor(5) as pool:
        rows=[r for group in pool.map(one,range(len(tiles))) for r in group]
    df=pd.DataFrame(rows)
    df.to_csv(out/'ablation.csv',index=False,float_format='%.5f')
    print(len(df),perf_counter()-start)
    print(df.groupby(['variant','opening']).agg(observed=('tile','size'),supported=('supported','sum'),
                                                additional=('thin_alternative','sum')))
    return df
def apply(M,pts):
    return np.asarray(pts)@M[:,:2].T+M[:,2]


def compose(A,B):
    return A@np.vstack([B,[0,0,1]])


def inverse(M):
    return cv2.invertAffineTransform(M)


def improve(dst,ref,initial,region):
    # Refine only translation using texture near the landmark. Independent subpatch shifts.
    x,y,w,h=region
    trans=initial.copy()
    q=0
    for radius in [4.,1.4]:
        a=texture(dst)
        b=cv2.warpAffine(texture(ref),trans,dst.shape[1::-1],flags=cv2.INTER_LINEAR)
        a,b=[cv2.GaussianBlur(im,(0,0),radius) for im in [a,b]]
        pad=22 if radius>2 else 6
        xx,yy,ww,hh=x,y,w,h
        if x<pad or y<pad or x+w+pad>a.shape[1] or y+h+pad>a.shape[0]:
            raise ValueError(f'outside search {region}')
        c=cv2.matchTemplate(a[y-pad:y+h+pad,x-pad:x+w+pad],b[y:y+h,x:x+w],cv2.TM_CCOEFF_NORMED)
        _,q,_,(x1,y1)=cv2.minMaxLoc(c)
        tx,ty=[float(k-pad) for k in (x1,y1)]
        for idx,(u,v) in enumerate([(x1,y1),(y1,x1)]):
            line=(c[y1,:],c[:,x1])[idx]
            if 0<u<len(line)-1:
                t=.5*(line[u-1]-line[u+1])/(line[u-1]+line[u+1]-2*line[u]+1e-10)
                trans[idx,2]+=np.clip(t,-.5,.5)
        trans[:,2]+=[tx,ty]
    return trans,float(q)


def assign(name):
    if name in ['snap03','snap16','transfer-mono'] or 'monolayer' in name or name.startswith('verified-mono'):
        return 'mono'
    if name in ['snap05','snap06']:
        return 'side'
    if name.startswith('snap') and name not in ('snap00','snap01','snap04','snap08','snap09','snap10','snap11','snap15'):
        return None
    return 'terrace'


def register(root,work,out):
    refs=sources(root)
    baseline=json.loads((work/'loc-ref.json').read_text())
    leaders={key:rows[0][1] for key,rows in baseline.items()}
    assert leaders['published']==leaders['right']==leaders['annotated-intermediate-01']
    mono=read_image(refs['verified-mono-01'][0])
    pub=read_image(refs['published'][0])
    views={k:chip20.load(work,leaders[k]).astype('float32')/8 for k in ['verified-mono-01','published']}
    rows=[]
    for site,anchor,tpl,box in [('mono','verified-mono-01',mono,(1200,820,510,400)),
                                ('terrace','published',pub,(1110,611,1360,680))]:
        target=views[anchor]
        q,T=match(target,tpl,box,[.5])
        H=np.array([[2.,0,.5],[0,2.,.5]])
        T=compose(H,T)
        print(site,leaders[anchor],T,flush=True)
        for key,(path,mag,pose) in refs.items():
            where=assign(key)
            if not where or (where=='mono')!=(site=='mono'):
                continue
            image=read_image(path)
            if key==anchor:
                quality,warp=1.,np.eye(2,3,dtype=float)
            else:
                h,w=image.shape[:2]
                if w<1440:
                    region=(64,64,w-128,h-128)
                elif mag==50:
                    region=(400,240,2000,1550)
                elif site=='mono':
                    region=(890,230,1240,1260)
                else:
                    region=(970,595,1600,695)
                ratios=[.398,.4,.402,.404] if mag==50 else [1.]
                quality,warp=match(tpl,image,region,ratios)
                if warp is None:
                    continue
                x,y,w,h=region
                point=apply(warp,[x+w/2,y+h/2])
                if quality>.27:
                    try:
                        warp,quality=improve(tpl,image,warp,(int(point[0]-w*warp[0,0]*.39),
                                        int(point[1]-h*warp[0,0]*.39),int(w*warp[0,0]*.78),int(h*warp[0,0]*.78)))
                    except ValueError:
                        pass
            mat=compose(T,warp)
            rows.append(dict(name=key,file=path.relative_to(root).as_posix(),objective=mag,
                             group=where,tile=leaders[anchor],score=quality,scale=mat[0,0],
                             dx=mat[0,2],dy=mat[1,2],x_mm=pose[0] if pose else None,y_mm=pose[1] if pose else None))
    df=pd.DataFrame(rows)
    df['review_only']=df.score<.27
    df.to_csv(out/"registration.csv",index=False,float_format="%.6f")
    return df
def retained(work,i):
    data=pd.read_csv("results/chip20-refinement/components.csv")
    mask=np.zeros((1024,1440),np.uint8)
    with np.load(work/'subdivision/geometry.npz') as geom:
        for idx,r in data[data.tile==i].iterrows():
            x,y,_=geom[str(idx)].T
            mask[y,x]=r.layer
    return mask


def profiles(work,i):
    gain=chip20.field_map(work,Path("results/chip20"))
    delta,support=chip20.detail(chip20.load(work,i).astype('float32')/8,gain)
    cls,sm=chip20.patch_labels(delta,chip20.legacy_profiles())
    cls[(support<.3)|~np.isfinite(support)|~np.isfinite(sm).all(axis=2)]=255
    return sm,cls,retained(work,i)


def review(root,work,out):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    folder,_,matrix,_=chip20.archive(root)
    offsets=chip20.registered(folder,matrix)[1]
    reg=pd.read_csv(out/'registration.csv').set_index('name')
    refs=sources(root)
    scores=json.loads((work/'loc-ref.json').read_text())
    pd.DataFrame([(k,*v[0],v[1][0],len(v)) for k,v in scores.items()],
                 columns=['field','score','tile','x8','y8','runner_score','eligible']).to_csv(out/'landmarks.csv',index=False)
    pd.DataFrame([(key,p.relative_to(root).as_posix(),mag,key in reg.index)
                  for key,(p,mag,_) in refs.items()],columns=['key','file','objective','attempted_match']).to_csv(out/'inventory.csv',index=False)
    audit=pd.read_csv('results/chip20-refinement/audit.csv')
    remaining=audit.sort_values('rank').drop_duplicates('site').head(10)
    remaining[['site','rank','tile','reason','decision','spread','halo','core_um']].to_csv(
        out/'review.csv',index=False,float_format='%.4f')
    chosen=audit[audit.site.isin([63,145,138,11])].copy()
    chosen[['local_x','local_y']]=[offsets[r.tile]+[r.x,r.y]-offsets[338 if r.site==11 else 229]
                                   for r in chosen.itertuples()]
    chosen[['site','tile','local_x','local_y','decision','reason','halo','oxide','R','G','B']].to_csv(
        out/'visits.csv',index=False,float_format='%.3f')
    fig,axes=plt.subplots(3,3,figsize=(12,10),layout='constrained')
    locations=[('Isolated 1L',150,2580,1710,410,'snap03'),('Main terrace',229,600,577,460,'snap04'),
               ('Right fragment',229,1490,555,300,'snap05')]
    fields={i:profiles(work,i) for i in [150,229,338]}
    counts=[]
    for region,x,y,layer in [('A window vicinity',1496,520,2),('63 apex',712,446,1),('145 shoulder',656,562,2)]:
        sm,cls,mask=fields[229]
        for n in (1,3,5):
            kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(n,n))
            binary=cv2.morphologyEx(np.uint8(cls==layer),cv2.MORPH_OPEN,kernel)
            _,ids,stats,_=cv2.connectedComponentsWithStats(binary)
            roi=ids[y//2-6:y//2+6,x//2-8:x//2+8]
            components=np.unique(roi[roi>0])
            k=max(components,key=lambda j:stats[j,4],default=None)
            pixels=int(stats[k,4]) if k else 0
            length=max(cv2.minAreaRect(cv2.findNonZero(np.uint8(ids==k)))[1]) if k else 0
            counts.append(dict(region=region,layer=layer,opening=n,pixels=pixels,
                               extent_um=length*2*np.sqrt(abs(np.linalg.det(matrix))),
                               shared_with_frozen=int((mask[ids==k]==layer).sum()) if k else 0))
    pd.DataFrame(counts).to_csv(out/'gates.csv',index=False,float_format='%.3f')
    for row,(name,i,x,y,w,key) in enumerate(locations):
        sm,cls,mask=fields[i]
        rec=reg.loc[key]
        img=read_image(refs[key][0]).astype('float32')
        high=np.clip(.45+.021*(img-np.median(img[::6,::6],axis=(0,1))),0,1)
        low=np.clip(.45+.042*sm,0,1)
        if row==2:
            # Wider display range for the bright fragment. Scoring uses unscaled contrast.
            high=np.clip(.24+.007*(img-np.median(img[::6,::6],axis=(0,1))),0,1)
            low=np.clip(.24+.017*sm,0,1)
        for col,ax in enumerate(axes[row]):
            if col==1:
                ax.imshow(high,extent=(rec.dx,rec.dx+high.shape[1]*rec.scale,rec.dy+high.shape[0]*rec.scale,rec.dy))
            else:
                ax.imshow(low,extent=(-.5,2879.5,2047.5,-.5))
            if col:
                for layer,color in [(1,'cyan'),(2,'#ff65b6')]:
                    if mask.any():
                        ax.contour((mask==layer).astype(float),levels=[.5],colors=color,linewidths=1,
                                   extent=(.5,2878.5,.5,2046.5))
                if row==1:
                    for r in chosen.query('tile==229 or site==145').itertuples():
                        ax.text(r.local_x,r.local_y,str(r.site),color='white',fontsize=9,backgroundcolor='#252533')
                if row==2:
                    for label,(u,v,a,h) in terrace.BOXES.items():
                        if label.startswith('terrace'):
                            u+=reg.loc['published'].dx
                            v+=reg.loc['published'].dy
                            ax.add_patch(Rectangle((u,v),a,h,fill=False,color='white',lw=1))
                            ax.text(u+a+4,v+h,label[-1],color='white',fontsize=9)
            ax.set(xlim=(x-w/2,x+w/2),ylim=(y+w*.38,y-w*.38))
            ax.axis('off')
            ax.set_title([name+' | 20x','50x reference', '20x retained regions'][col])
    fig.suptitle('Cyan: 1L-like    Pink: 2L-like    White boxes: published sampling windows',fontsize=13)
    fig.savefig(out/'matches.png',dpi=155)
    plt.close(fig)
    fig,(ax,zoom)=plt.subplots(1,2,figsize=(10,6),width_ratios=[1.45,1],layout='constrained')
    ax.imshow(cv2.imread(str(work/'corrected.png'))[:,:,::-1])
    for name,i,x,y,w,key in locations[:2]:
        u,v=(offsets[i]+[x,y])/12
        ax.scatter(u,v,s=95,facecolors='none',edgecolors='cyan')
        ax.text(u+90,v,name if i==150 else 'Terrace pair',color='white',fontsize=10)
    zoom.imshow(np.clip(.45+.042*fields[229][0],0,1),extent=(0,2880,2048,0))
    for name,i,x,y,w,key in locations[1:]:
        zoom.add_patch(Rectangle((x-w/2,y-.38*w),w,.76*w,fill=False,color='cyan'))
        zoom.text(x-w/2,y-.38*w-35,name,color='white')
    zoom.set(xlim=(250,1770),ylim=(1050,50))
    ax.axis('off')
    zoom.axis('off')
    fig.savefig(out/'chip.png',dpi=175)
    plt.close(fig)
    sm,cls,mask=fields[229]
    rows=[]
    def measure(name,box):
        x,y,w,h=box
        for shift in [0,2,4]:
            vals=[]
            for dx in sorted(set([-shift,0,shift])):
                for dy in sorted(set([-shift,0,shift])):
                    sl=np.s_[int((y+dy)/2):int((y+dy+h)/2),int((x+dx)/2):int((x+dx+w)/2)]
                    vals.append(np.median(sm[sl],axis=(0,1)))
            rgb=vals[len(vals)//2]
            dist=np.linalg.norm(np.array(vals)[:,None]-chip20.legacy_profiles(),axis=2)
            rows.append(dict(region=name,jitter_px=shift,R=rgb[0],G=rgb[1],B=rgb[2],
                             min_1=min(dist[:,1]),min_2=min(dist[:,2]),max_1=max(dist[:,1]),max_2=max(dist[:,2]),
                             seed_1=(cls[sl]==1).mean() if not shift else None,seed_2=(cls[sl]==2).mean() if not shift else None,
                             kept=(mask[sl]>0).mean() if not shift else None))
    for label,(x,y,w,h) in terrace.BOXES.items():
        measure(label,(x+reg.loc['published'].dx,y+reg.loc['published'].dy,w,h))
    pd.DataFrame(rows).to_csv(out/'windows.csv',index=False,float_format='%.3f')
    fig,axes=plt.subplots(1,3,figsize=(10,3.8),layout='constrained')
    for ax,i in zip(axes,[338,357,356]):
        u,v=offsets[338]+[56.5,1600.5]-offsets[i]
        rgb,labels,_=fields[i] if i in fields else profiles(work,i)
        ax.imshow(np.clip(.45+.042*rgb,0,1),extent=(0,2880,2048,0))
        ax.contour(np.float32(labels==1),levels=[.5],colors='cyan',linewidths=.65,extent=(.5,2878.5,.5,2046.5))
        ax.set(xlim=(u-125,u+125),ylim=(v+125,v-125),facecolor='#242533',title=f'Tile {i}')
        ax.set_xticks([])
        ax.set_yticks([])
    fig.suptitle('Site 11 | cyan: initial color mask, gray: outside sensor')
    fig.savefig(out/'site11.png',dpi=145)
    plt.close(fig)


if __name__=='__main__':
    cv2.setNumThreads(1)
    root=Path('../lab-data')
    work=Path('.local/field20')
    out=Path('results/chip20-reference')
    out.mkdir(exist_ok=True,parents=True)
    (work/'loc-ref.json').write_text(json.dumps(whole_search(work,sources(root))))
    register(root,work,out)
    replay(root,work,out)
    review(root,work,out)
