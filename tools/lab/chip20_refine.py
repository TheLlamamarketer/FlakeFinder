"""Offline, scene-specific comparison to the frozen December 2 search."""
import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from tools.lab import chip20

RGB = list("RGB")
BASE = Path("results/chip20")
UNKNOWN = 255
LIMIT = np.sqrt(12.)


def prototypes():
    source = pd.read_csv(next(Path("results").glob("**/matched-rgb-contrast.csv")))
    def profile(mag):
        part = source[(source.dataset == mag) & source.region.isin(list('ABC'))]
        values = part.pivot(index="region", columns="channel", values="contrast_pct").loc[list('ABC'), RGB].values
        return np.stack([(values[0]+values[2])/2, values[1]])
    curves = pd.read_csv(BASE/"hypotheses.csv")
    models = {prefix: curves.groupby("layer")[[prefix+c for c in RGB]].median().values
              for prefix in ("linear_", "tone_only_")}
    models.update(old50=profile("50x"), old20=profile("20x"))
    return models


def annotate(df, centers, tol=LIMIT):
    result = df.copy()
    rgb = df[RGB].values
    a, b = centers
    d1, d2 = np.linalg.norm(rgb[:, None]-centers, axis=2).T
    nearest = np.minimum(d1, d2)
    oxide = np.linalg.norm(rgb, axis=1)
    v = b-a
    t = np.clip((rgb-a)@v/(v@v), 0, 1)
    line = np.linalg.norm(rgb-(a+t[:, None]*v), axis=1)
    shape = (df.width_um>=5)&(df.core_um>=3.5)&(df.oxide>=.28)&(df.fill>=.2)
    plateau = shape & (df.halo<=.09) & (df.spread<=2.3) & (nearest<=tol) & (nearest<oxide)
    split = shape & (t>.15) & (t<.85) & (line<=tol) & (nearest-line>=.5) & (nearest<oxide)
    quality = (np.minimum(df.width_um/5,1)*np.minimum(df.length_um/8,1)*
               np.minimum(df.core_um/5,1)*np.sqrt(df.oxide*df.fill))
    result["d1_pp"],result["d2_pp"] = d1,d2
    result["d0_pp"],result["line_pp"],result["coordinate"] = oxide,line,t
    result["gap_pp"] = abs(d1-d2)
    result["decision"] = np.select([plateau,split],[np.where(d1<d2,"1L-like","2L-like"),"subdivide"],"unresolved")
    result["priority"] = np.where(plateau,quality/(1+nearest),np.where(split,quality/(1+line),0))
    return result


def queue(a):
    kept = a[a.decision!="unresolved"].sort_values("priority",ascending=False,kind="stable")
    return kept.drop_duplicates('site').copy()


def regions(delta, support, proto, scale):
    cls, smooth = chip20.patch_labels(delta, proto)
    cls[(cls==0) & (np.sum(smooth**2,axis=2)>12)] = UNKNOWN
    cls[(support<.3) | ~np.isfinite(support) | ~np.isfinite(smooth).all(axis=2)] = UNKNOWN
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(5,5))
    data = []
    for layer in (1,2):
        binary = cv2.morphologyEx((cls==layer).astype(np.uint8),cv2.MORPH_OPEN,kernel)
        count, ids, stats, _ = cv2.connectedComponentsWithStats(binary)
        for k in np.flatnonzero(stats[1:,4]>=40)+1:
            x,y,w,h,area = map(int,stats[k])
            if area>40000:
                continue
            left,top = max(x-15,0), max(y-15,0)
            sl = np.s_[top:y+h+15,left:x+w+15]
            mask = (ids[sl]==k).astype(np.uint8)
            inside = cv2.distanceTransform(np.pad(mask,1),cv2.DIST_L2,5)[1:-1,1:-1]
            diameter = 2*scale*inside.max()
            rect = cv2.minAreaRect(cv2.findNonZero(mask))
            length = max(rect[1])*scale
            # Keep extended terraces that fail only the old circularity requirement.
            if diameter<5 and (length<5 or area*scale**2<25 or diameter<2.4):
                continue
            core = inside>1.5
            values = smooth[sl][core]
            if len(values)<12:
                continue
            center = np.median(values,axis=0)
            deviation = float(np.median(np.linalg.norm(values-center,axis=1)))
            d = np.linalg.norm(center-proto,axis=1)
            ring = (cv2.dilate(mask,np.ones((13,13),np.uint8))>0)&(mask==0)
            halo = float(np.mean(np.max(abs(smooth[sl][ring]),axis=1)>13)) if ring.any() else 1.
            near = cls[sl][ring]
            cy,cx = np.unravel_index(inside.argmax(),inside.shape)
            record = dict(layer=layer,x=2*(left+cx)+.5,y=2*(top+cy)+.5,area_um2=area*scale**2,
                          length_um=length,diameter_um=diameter,thin=diameter<5,halo=halo,
                          oxide_ring=np.mean(near==0),unknown_ring=np.mean(near==UNKNOWN),
                          spread=deviation,core_pixels=int(core.sum()),rms_pp=d[layer]/np.sqrt(3),
                          margin_pp=min(np.delete(d,layer))-d[layer],**dict(zip("RGB",center)))
            yy,xx=np.where(mask)
            data.append((record,np.column_stack([xx+left,yy+top]),core[yy,xx]))
    return cls,data


def search(root,work,out):
    start=perf_counter()
    folder,tiles,matrix,xy=chip20.archive(root)
    centers,offset=chip20.registered(folder,matrix)
    field=chip20.field_map(work,BASE)
    proto=chip20.legacy_profiles()
    folder=work/'subdivision'
    folder.mkdir(exist_ok=True)
    scale=2*np.sqrt(abs(np.linalg.det(matrix)))
    def process(i):
        image=chip20.load(work,i).astype(np.float32)/8
        delta,support=chip20.detail(image,field)
        cls,items=regions(delta,support,proto,scale)
        cv2.imwrite(str(folder/f'{i}.png'),cls)
        result=[]
        for row,pts,core in items:
            pt=np.array([row['x'],row['y']])
            center=centers[i]+matrix@(pt-[1439.5,1023.5])/1000
            row.update(tile=i,journal=tiles[i]['id'],world_x_mm=center[0],world_y_mm=center[1])
            result.append((row,pts,core))
        return result,np.bincount(cls.ravel(),minlength=256)[[0,1,2,255]]
    with ThreadPoolExecutor(5) as pool:
        batches=list(pool.map(process,range(len(tiles))))
    records=[item for batch,_ in batches for item in batch]
    print('components',len(records),flush=True)
    np.savez_compressed(folder/'geometry.npz',**{str(i):np.column_stack([p,c]).astype('int16')
                        for i,(_,p,c) in enumerate(records)})
    pd.DataFrame([r for r,_,_ in records]).to_csv(folder/'records.csv',index=False)
    pd.DataFrame([counts for _,counts in batches],columns=['oxide','one','two','unknown']).to_csv(
        out/'coverage.csv',index_label='tile')
    print("seconds",perf_counter()-start)
    (folder/'elapsed.json').write_text(json.dumps(perf_counter()-start))


def intersection(pts,other):
    # Sparse registered specimen cells, with no interpolation of class labels.
    return np.intersect1d(pts,other,assume_unique=True).size


def merge(records, geometry, origin):
    """Align using the archived registration only. Reject conflicts before union."""
    parent=list(range(len(records)))
    def find(i):
        while parent[i]!=i:
            i=parent[i]
        return i
    cells=[]
    interiors=[]
    for i,r in records.iterrows():
        pts=geometry[str(i)]
        x,y=np.rint(origin[int(r.tile)]/2).astype(int)[:,None]+pts[:,:2].astype(int).T
        cells.append(x+100000*y)
        interiors.append(cells[-1][pts[:,2]>0])
    conflicts=set()
    pairs=[]
    for i in range(len(records)):
        for j in range(i):
            if records.tile[i]==records.tile[j]:
                continue
            n=intersection(cells[i],cells[j])
            if not n:
                continue
            overlap=n/min(len(cells[i]),len(cells[j]))
            share=intersection(interiors[i],interiors[j])/min(len(interiors[i]),len(interiors[j]))
            agree=records.layer[i]==records.layer[j]
            conflict=not agree and share>=.15
            if conflict:
                conflicts.update([i,j])
            if agree and overlap>=.25:
                parent[find(i)]=find(j)
            pairs.append(dict(first=j,second=i,shared=n,overlap=overlap,core_overlap=share,
                              iou=n/(len(cells[i])+len(cells[j])-n),agree=agree,conflict=conflict,
                              rgb_rms_pp=np.sqrt(np.mean((records.loc[i,RGB].values.astype(float)-
                                                         records.loc[j,RGB].values.astype(float))**2))))
    indices=[find(i) for i in range(len(records))]
    flags={indices[i] for i in conflicts}
    merged=[]
    for key in sorted(set(indices)):
        members=np.flatnonzero(np.array(indices)==key)
        subset=records.iloc[members]
        occupied,counts=np.unique(np.concatenate([cells[i] for i in members]),return_counts=True)
        interior=np.unique(np.concatenate([interiors[i] for i in members]))
        code=UNKNOWN if key in flags else int(subset.layer.iloc[0])
        layer=str(code) if code!=UNKNOWN else 'ambiguous'
        merged.append(dict(group=key,layer=layer,views=len(subset),tiles=' '.join(map(str,subset.tile)),
                           area_cells=len(occupied),core_cells=len(interior),multi_view_cells=int((counts>1).sum()),
                           diameter_um=subset.diameter_um.max(),max_halo=subset.halo.max(),
                           median_residual_pp=subset.rms_pp.median(),**subset[RGB].median().to_dict()))
    records["group"]=indices
    records["ambiguous"]=[key in flags for key in indices]
    return pd.DataFrame(merged),pd.DataFrame(pairs),cells,interiors


def match_regions(annotations,records,geometry):
    rows=[]
    for a in annotations.itertuples():
        n=a.side_px//4
        low=np.array([int(a.x/2),int(a.y/2)])-n
        masks=[0,0]
        for j,r in records[records.tile==a.tile].iterrows():
            px=geometry[str(j)][:,:2]
            masks[int(r.layer)-1]+=int(np.all((px>=low)&(px<low+2*n),axis=1).sum())
        rows.append(dict(tile=a.tile,region=a.region,one=masks[0]/(4*n*n),two=masks[1]/(4*n*n)))
    return pd.DataFrame(rows)


def sensitivity(sites,proto):
    for rms in (1,1.5,2,2.5):
        d=annotate(sites,proto,rms*np.sqrt(3))
        yield dict(rms_pp=rms,plateaus=d[d.decision.str.endswith('like')].site.nunique(),
                   splits=d[d.decision=='subdivide'].site.nunique(),total=len(queue(d)))


def record(out,frame,name):
    frame.to_csv(out/(name+'.csv'),index=False,float_format="%.7g",lineterminator=chr(10))


def audit(root,work,out):
    base=pd.read_csv(BASE/'sites.csv')
    models=prototypes()
    a=annotate(base,models['old20'])
    primary=queue(a)
    primary['review_order']=np.arange(1,len(primary)+1)
    record(out,primary,'shortlist')
    record(out,pd.DataFrame(sensitivity(base,models['old20'])),'sensitivity')
    old=a[a.visit_rank>0].sort_values("visit_rank")
    record(out,old[~old.site.isin(primary.site)],"secondary")
    directory=work/'subdivision'
    records=pd.read_csv(directory/'records.csv')
    folder,tiles,matrix,_=chip20.archive(root)
    _,offset=chip20.registered(folder,matrix)
    with np.load(directory/'geometry.npz') as data:
        geometry={k:data[k] for k in data.files}
    union,pairs,_,_=merge(records,geometry,offset)
    union['area_um2']=union.area_cells*4*abs(np.linalg.det(matrix))
    record(out,union,"unions")
    record(out,pairs,"agreement")
    record(out,records,"components")
    links=[]
    for r in a.itertuples():
        distances=[]
        for j in records.index[records.tile==r.tile]:
            pix=geometry[str(j)][:,:2]*2+.5
            distances.append((np.linalg.norm((pix-[r.x,r.y])@matrix.T,axis=1).min(),j))
        distance,idx=min(distances,default=(None,None))
        links.append(dict(nearest_mask_um=distance,linked_component=idx if distance is not None and distance<=5 else None))
    a=pd.concat([a,pd.DataFrame(links)],axis=1)
    record(out,a,"audit")
    print(a[a.site.isin(primary.site)].groupby('site').nearest_mask_um.min())
    for name in ('audit','components','shortlist','unions','secondary'):
        path=out/(name+'.csv')
        (out/(name+'.sha256')).write_text(hashlib.sha256(path.read_bytes()).hexdigest())
    # Only evaluation below this point uses annotated field windows.
    ref=pd.read_csv(BASE/'checks.csv')
    record(out,match_regions(ref,records,geometry),'window-fractions')
    results=[]
    for key,centers in models.items():
        d=np.linalg.norm(ref[RGB].values[:,None]-centers,axis=2)
        for r,(x,y) in zip(ref.itertuples(),d):
            target=2 if r.region=='B' else 1
            results.append(dict(model=key,tile=r.tile,region=r.region,expected=target,nearest=1 if x<y else 2,
                                d1_pp=x,d2_pp=y,rms_pp=[x,y][target-1]/np.sqrt(3)))
    record(out,pd.DataFrame(results),'controls')
    print(union[['group','layer','views','area_um2','max_halo']].round(2))
    print(pairs[['agree','conflict','iou','rgb_rms_pp']].round(2).head(15))
    return a,records,geometry


def improve_registration(records,work,offset):
    """Match scene texture without using layer masks or evaluation windows."""
    shift=offset.copy()
    checks=[]
    def high(i):
        image=chip20.load(work,i).astype(np.float32)/8
        red=image[...,0]
        return np.clip(cv2.GaussianBlur(red,(0,0),1)-cv2.GaussianBlur(red,(0,0),9),-8,8)
    for i in sorted(records.tile.unique()):
        prev=sorted(set(records.tile)-{i})
        neighbors=[j for j in prev if j<i and abs(offset[j,0]-offset[i,0])<2880 and abs(offset[j,1]-offset[i,1])<2048]
        if not neighbors:
            continue
        target=high(i)
        candidates=[]
        for j in neighbors:
            source=high(j)
            dx,dy=np.rint((offset[i]-offset[j])/2).astype(int)
            left,right=max(0,-dx)+30,min(1440,1440-dx)-30
            top,bottom=max(0,-dy)+30,min(1024,1024-dy)-30
            if min(right-left,bottom-top)<45:
                continue
            tpl=target[top:bottom,left:right]
            search=source[top+dy-24:bottom+dy+24,left+dx-24:right+dx+24]
            m=cv2.matchTemplate(search,tpl,cv2.TM_CCOEFF_NORMED)
            _,peak,_,pt=cv2.minMaxLoc(m)
            delta=np.array([dx,dy])+np.array(pt)-24
            if peak>.5:
                candidates.append((peak,j,delta))
        if candidates:
            peak,j,delta=max(candidates,key=lambda item:item[0])
            shift[i]=shift[j]+2*delta
            checks.append(dict(tile=i,anchor=j,ncc=peak,delta_px=np.linalg.norm(shift[i]-offset[i])))
    return shift,pd.DataFrame(checks)


def local_review(work,audit,out):
    groups=queue(audit)
    results=[]
    for site in groups.site:
        for sample in audit[audit.site==site].itertuples():
            i=sample.tile
            x,y=int(sample.x//2),int(sample.y//2)
            v=cv2.imread(str(work/'subdivision'/f'{i}.png'),cv2.IMREAD_UNCHANGED)
            sl=np.s_[max(0,y-10):y+11,max(0,x-10):x+11]
            core=v[sl]
            results.append(dict(site=site,tile=i,oxide=np.mean(core==0),one=np.mean(core==1),
                                two=np.mean(core==2),unknown=np.mean(core==255),
                                linked=not pd.isna(sample.linked_component)))
    record_df=pd.DataFrame(results)
    record(out,record_df,'shortlist-support')


def finalize(root,work,out):
    a,r,geom=audit(root,work,out)
    folder,tiles,matrix,_=chip20.archive(root)
    _,offset=chip20.registered(folder,matrix)
    corrected,links=improve_registration(r,work,offset)
    print(links.round(2))
    refined,pairs,_,_=merge(r,geom,corrected)
    refined['area_um2']=refined.area_cells*4*abs(np.linalg.det(matrix))
    record(out,links,'texture-links')
    record(out,refined,'texture-unions')
    record(out,pairs,'texture-agreement')
    local_review(work,a,out)
    print(refined[['group','views','layer','area_um2']].round(1))
    print(pairs[['iou','rgb_rms_pp']].median())
    legacy=pd.read_csv(BASE/'repeat-pass.csv')
    if len(legacy)!=len(r):
        raise ValueError("Component counts differ. Inspect the layer split before comparison.")
    keys=['tile','layer','area_um2']
    baseline=legacy.sort_values(keys).reset_index(drop=True)
    tested=r.sort_values(keys).reset_index(drop=True)
    delta=abs(baseline.area_um2-tested.area_um2)
    if not baseline[['tile','layer']].equals(tested[['tile','layer']]):
        raise ValueError('Layer or view changed')
    record(out,pd.DataFrame(dict(tile=baseline.tile,layer=baseline.layer,
                                 original_area_um2=baseline.area_um2,area_change_um2=delta)),'repeat-comparison')


def report(work,out):
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    a=pd.read_csv(out/'audit.csv')
    shortlist=queue(a)
    results=pd.read_csv(out/'components.csv')
    fields=chip20.field_map(work,BASE)
    fig,axes=plt.subplots(3,5,figsize=(14,7.5),layout="constrained")
    colors=ListedColormap(['#d5d9db','#059a88','#eda337','#252737'])
    for k,item in enumerate(shortlist.itertuples()):
        i=item.tile
        image=chip20.load(work,i).astype(np.float32)/8
        delta,_=chip20.detail(image,fields)
        points=cv2.imread(str(work/'subdivision'/f'{i}.png'),0)
        x,y=int(item.x//2),int(item.y//2)
        dx,dy=max(0,min(1440-160,x-80)),max(0,min(1024-140,y-70))
        area=np.s_[dy:dy+140,dx:dx+160]
        axes[0,k].imshow(np.clip(.47+.04*cv2.GaussianBlur(delta,(0,0),1.25)[area],0,1))
        axes[0,k].set_title(f"{k+1}. Site {item.site} / {item.decision}",fontsize=10)
        axes[1,k].imshow(np.minimum(points[area],3),cmap=colors,vmin=0,vmax=3,interpolation='nearest')
        accepted=np.zeros_like(points)
        with np.load(work/'subdivision/geometry.npz') as masks:
            for j in results.index[results.tile==i]:
                p=masks[str(j)]
                accepted[p[:,1],p[:,0]]=3 if results.ambiguous[j] else results.layer[j]
        axes[2,k].imshow(np.clip(.46+.02*delta[area],0,1))
        axes[2,k].imshow(np.ma.masked_equal(accepted[area],0),cmap=colors,vmin=0,vmax=3,alpha=.78,
                         interpolation='nearest')
        for ax in axes[:,k]:
            ax.set_xticks([])
            ax.set_yticks([])
            ax.plot([7,27.7],[130,130],lw=2,c='white')
            ax.plot(x-dx,y-dy,marker='+',ms=9,c='white',mew=.85)
    for axis,caption in zip(axes[:,0],['RGB contrast','Pixel classification','Retained regions']):
        axis.set_ylabel(caption)
    fig.supxlabel('Gray: oxide-like    /    teal: 1L-like    /    gold: 2L-like    /    dark: unknown    /    10 ?m bars',fontsize=10)
    fig.savefig(out/'subdivision.png',dpi=155)
    plt.close(fig)
    checks=pd.read_csv(out/'controls.csv')
    summary=[]
    for name,g in checks.groupby("model"):
        summary.append(dict(model=name,region_rms_pp=np.sqrt((g.rms_pp**2).groupby(g.region).mean().mean()),
                            isolated_rms_pp=g[g.region=='PL'].rms_pp.iloc[0],
                            matched=int((g.expected==g.nearest).sum()),windows=len(g)))
    record(out,pd.DataFrame(summary),'summary')
    raw=pd.read_csv(out/'agreement.csv')
    refined=pd.read_csv(out/'texture-agreement.csv')
    fig,ax=plt.subplots(1,2,figsize=(9,3.8),layout="constrained")
    for mode,g in checks.groupby("model"):
        z=np.sqrt((g.rms_pp**2).groupby(g.region).mean())
        ax[0].plot(z.index,z,'o-',label=mode.rstrip('_'))
    ax[0].set_ylabel('RGB RMS error (percentage points)')
    ax[0].set_title('Control windows / repeated views combined')
    ax[0].legend(fontsize=8)
    for n,(x,y) in enumerate(zip(raw.iou,refined.iou)):
        ax[1].plot([0,1],[x,y],'o-',color='#117673' if y>x else '#ae5720',alpha=.7)
    ax[1].set_xticks([0,1],['Archive','Texture refinement'])
    ax[1].set_ylabel('Intersection / union')
    ax[1].set_title('Repeated mask pairs')
    for axis in ax:
        axis.grid(alpha=.15)
    fig.savefig(out/'consistency.png',dpi=145)
    plt.close(fig)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('../lab-data'))
    parser.add_argument('--work',type=Path,default=Path('.local/field20'))
    parser.add_argument('--out',type=Path,default=Path('results/chip20-refinement'))
    args=parser.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    cv2.setNumThreads(1)
    if chip20.frozen_digest(BASE)!=(BASE/'frozen.sha256').read_text().split()[0]:
        raise ValueError("Baseline hash mismatch")
    search(args.root,args.work,args.out)
    finalize(args.root,args.work,args.out)
    report(args.work,args.out)


if __name__=="__main__":
    main()
