"""December 2 whole-chip experiment. Sensor coordinates are always native pixels."""
import argparse
import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import pandas as pd
from scipy.interpolate import RectBivariateSpline

from flakefinder.imaging.images import read_image


def archive(root):
    source = next(Path(root).glob('2026-12-02/**/mosaic20/run.json'))
    doc = json.loads(source.read_bytes())
    tiles = doc["tiles"]
    plan = doc["plan"]
    profile = plan["profile"]
    if (doc["status"] != "complete" or len(tiles) != 620 or plan["recipe"]["objective"] != 20
            or profile["processing"]["scene"] != 16 or profile["white_balance_rgb"] != [322,100,98]):
        raise ValueError("This experiment is specific to the December 2 Wafer/IC field")
    for tile in tiles:
        if len(tile["images"]) != 2 or len(tile["frames"]) != 2:
            raise ValueError("Both original exposures are required")
        for frame in tile["frames"]:
            if (frame["exposure_us"],frame["gain"],frame["width"],frame["height"],frame["channel_order"]) != (16000,200,2880,2048,"RGB"):
                raise ValueError("Incompatible acquisition settings")
    matrix = np.array(doc["plan"]["pixel_to_stage_um"])
    xy = np.array([t["actual"]["stage_mm"] for t in tiles])
    pixels = (xy-xy[0]) @ np.linalg.inv(matrix.T)*1000
    return source.parent, tiles, matrix, pixels-pixels.min(axis=0)


def cache(root, work):
    folder, tiles, matrix, xy = archive(root)
    work.mkdir(parents=True, exist_ok=True)
    identity=hashlib.sha256((folder/'run.json').read_bytes()).hexdigest()
    marker=work/'run.sha256'
    if marker.is_file() and identity!=marker.read_text().strip():
        raise ValueError('Select a new cache directory for a different source journal')
    marker.write_text(identity)

    def convert(i):
        dest = work / f"{i}.npy"
        if dest.exists():
            previous=load(work,i)
            if previous.shape!=(1024,1440,3) or previous.dtype!=np.uint16:
                raise ValueError('Unexpected cached exposure pair')
            return
        frames = [read_image(folder / name) for name in tiles[i]["images"]]
        if any(im.shape != (2048,2880,3) or im.dtype != np.uint8 for im in frames):
            raise ValueError(f"Unexpected image format in field {i}")
        summed = frames[0].astype(np.uint16) + frames[1]
        tmp = dest.with_suffix(".partial.npy")
        np.save(tmp, summed.reshape(1024, 2, 1440, 2, 3).sum(axis=(1, 3), dtype=np.uint16))
        tmp.replace(dest)

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(convert, range(len(tiles))))
    print(len(tiles), xy.max(axis=0), matrix)


def load(work, i):
    return np.load(work / f"{i}.npy", mmap_mode="r")


def blocks(work, n):
    def reduce(i):
        image = load(work, i)
        return cv2.resize(image, (180, 128), interpolation=cv2.INTER_AREA).astype(np.float32)/8
    with ThreadPoolExecutor(4) as pool:
        return np.stack(list(pool.map(reduce, range(n))))


def oxide(rgb):
    # Broad old-scene substrate gate. Reject mount, exposed rim and strongly colored deposits.
    return (np.max(abs(rgb / [96, 91, 81] - 1), axis=-1) < .20)


def pairs(xy, keep):
    for i in np.flatnonzero(keep):
        delta = (xy-xy[i])/16
        for j in np.flatnonzero(keep & (np.arange(len(xy)) > i) &
                               (abs(delta[:, 0]) < 178) & (abs(delta[:, 1]) < 126)):
            dx, dy = np.rint(delta[j]).astype(int)
            if (180-abs(dx))*(128-abs(dy)) < 1100:
                continue
            y, x = np.mgrid[max(0, dy):min(128, 128+dy):3, max(0, dx):min(180, 180+dx):3]
            yield i, j, y, x, y-dy, x-dx


def polynomial(x, y):
    return np.stack([x**i*y**(k-i) for k in range(1, 5) for i in range(k+1)], axis=-1)


def calibrate(images, xy, train):
    good = oxide(images)
    v = np.log(np.maximum(images, 1))
    use = train & (good.mean((1, 2)) > .90)
    samples = np.where(good[use, :, :, None], v[use], np.nan)
    samples -= np.nanmedian(samples[:, ::4, ::4], axis=(1, 2), keepdims=True)
    pattern = np.nanmedian(samples, axis=0)
    y, x = np.mgrid[:128, :180]
    x, y = (x-89.5)/90, (y-63.5)/64
    basis = polynomial(x, y)
    design = basis.reshape(-1, basis.shape[-1])
    poly = design @ np.linalg.lstsq(design, pattern.reshape(-1, 3), rcond=None)[0]
    radial = np.rint(np.hypot(x*90, y*64)).astype(int)
    profile = np.array([np.median(pattern[radial == r], axis=0) if (radial==r).any() else np.zeros(3) for r in range(radial.max()+1)])
    spline = np.stack([RectBivariateSpline(np.arange(128), np.arange(180), channel, s=.06)(
        np.arange(128), np.arange(180)) for channel in pattern.transpose(2, 0, 1)], axis=-1)
    A, B = [], []
    for i, j, a, c, e, f in pairs(xy, use):
        valid = good[i, a, c] & good[j, e, f]
        diff = v[i, a, c] - v[j, e, f]
        if valid.sum() < 60:
            continue
        valid &= (abs(diff - np.median(diff[valid], axis=0)) < .06).all(axis=2)
        if valid.sum() < 60:
            continue
        A.append((basis[a, c]-basis[e, f])[valid][::3])
        B.append(diff[valid][::3])
    design, target = np.vstack(A), np.vstack(B)
    weights = np.ones((len(target), 1))
    for _ in range(4):
        coeff = np.linalg.lstsq(design*weights, target*weights, rcond=None)[0]
        weights = np.minimum(1, .01 / np.maximum(abs(design@coeff-target).max(axis=1, keepdims=True), 1e-8))**.5
    fields = dict(raw=np.zeros_like(pattern), median=pattern, radial=profile[radial],
                  polynomial=poly.reshape(pattern.shape), spline=spline, overlap=basis@coeff)
    print("training", use.sum(), len(A), flush=True)
    return {k:np.exp(v-np.mean(v, axis=(0, 1))).astype(np.float32) for k,v in fields.items()}


def validate(work, xy, out):
    out.mkdir(parents=True, exist_ok=True)
    images = blocks(work, len(xy))
    hold = np.arange(len(xy)) % 5 == 3
    fields = calibrate(images, xy, ~hold)
    good = oxide(images)
    clean = hold & (good.mean((1,2)) > .97)
    held = images[clean]
    mask = good[clean].copy()

    # Fixed independent high-gradient exclusions; apply identical masks to every method.
    mask &= np.max(abs(held - cv2_blur(held)), axis=-1) < 2
    checks = list(pairs(xy, clean))
    stats = []
    for name, field in fields.items():
        data = np.where(mask[..., None], held/field, np.nan)
        norm = data / np.nanmedian(data[:, ::4, ::4], axis=(1,2), keepdims=True)
        residual = 100*(norm-1)
        diffs = []
        for i,j,a,c,e,f in checks:
            valid = good[i,a,c] & good[j,e,f]
            ratio = (images[i,a,c]/field[a,c]) / np.maximum(images[j,e,f]/field[e,f],1)
            if valid.sum() > 50:
                diffs.append(100*(ratio[valid]-1))
        row = dict(method=name, fields=int(clean.sum()), pairs=len(diffs))
        for key, vals in [('within',residual.reshape(-1,3)),('overlap',np.vstack(diffs)),
                          ('fixed',np.nanmedian(residual,axis=0).reshape(-1,3))]:
            for c, channel in enumerate("RGB"):
                row[key+"_"+channel] = float(np.nanpercentile(abs(vals[:, c]), 68.27))
        stats.append(row)
        print(name,np.round(list(row.values())[3:],3),flush=True)
    save_csv(out/"residuals.csv",stats)
    np.savez_compressed(work/"fields.npz",**fields)
    selected = min(stats,key=lambda r:sum(r["within_"+c]+r["overlap_"+c] for c in "RGB"))["method"]
    print(selected,len(checks),len(held))
    (out/"chosen.json").write_text(json.dumps(dict(method=selected, holdout=np.flatnonzero(hold).tolist())))
    np.savez_compressed(out/"gain.npz",divisor=fields[selected])
    figures(fields, selected, held, mask, out)


def cv2_blur(batch):
    return np.stack([cv2.GaussianBlur(im,(5,5),1) for im in batch])


def save_csv(path, rows):
    with path.open('w',newline="") as file:
        w=csv.DictWriter(file,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


def figures(fields, selected, held, mask, out):
    import matplotlib.pyplot as plt
    field = fields[selected]
    fig, axes=plt.subplots(2,3,figsize=(12,5.6),height_ratios=[1,.72],layout="constrained")
    y,x=np.mgrid[:128,:180]
    radius=np.rint(np.hypot(x-89.5,y-63.5)).astype(int)
    for k,color in enumerate("RGB"):
        ax=axes[0,k]
        plot=ax.imshow(100*(1/field[...,k]-1),extent=[0,2880,2048,0],vmin=-8,vmax=8,cmap="RdBu_r")
        ax.set_title(color+" correction (%)")
        ax=axes[1,k]
        for name, gain in fields.items():
            v=np.where(mask,held[...,k]/gain[...,k],np.nan)
            base=np.nanmedian(v[:,::4,::4],axis=(1,2))
            med=np.nanmedian(v/base[:,None,None],axis=0)
            ax.plot(np.arange(radius.max()+1)*16,[100*(np.nanmedian(med[radius==i])-1) if (radius==i).any() else np.nan
                    for i in range(radius.max()+1)],label=name,lw=2 if name in ('raw',selected) else 1)
        ax.axhline(0,color='k',lw=.6)
        ax.set_xlabel('Radius (sensor pixels)')
        ax.set_ylabel('Oxide residual (%)')
    axes[1,2].legend(ncol=2,fontsize=7)
    fig.colorbar(plot,ax=axes[0,:],shrink=.82)
    fig.savefig(out/'illumination.png',dpi=150)
    plt.close(fig)


def local_field(image, field):
    # At 16 native px per cell, a 5 um object spans at least one cell.
    coarse = cv2.resize(image,(180,128),interpolation=cv2.INTER_AREA) / field
    valid = oxide(coarse)
    anchor = np.median(coarse[valid][::7],axis=0) if valid.sum()>100 else np.array([96,91,81])
    ref = np.broadcast_to(anchor,coarse.shape)
    for width, cutoff in [(7,.05),(4,.027),(4,.018)]:
        use = (valid & (np.max(abs(coarse/ref-1),axis=2)<cutoff)).astype(np.float32)
        support = cv2.GaussianBlur(use,(0,0),width)
        mean = cv2.GaussianBlur(coarse*use[...,None],(0,0),width)
        ref = np.where((support>.18)[...,None],mean/np.maximum(support[...,None],.01),ref)
    return ref.astype(np.float32),support


def detail(image, field):
    ref, support=local_field(image,field)
    background=cv2.resize(ref*field, image.shape[1::-1],interpolation=cv2.INTER_LINEAR)
    return 100*(image/background-1), cv2.resize(support,image.shape[1::-1])


def field_map(work,out):
    return np.load(work/'fields.npz')[json.loads((out/'chosen.json').read_text())['method']]


def paired_controls(root, work, out):
    from scipy.spatial import cKDTree
    folder, tiles, matrix, xy = archive(root)
    doc = json.loads((folder.parent/'mosaic50/run.json').read_bytes())
    basis = np.linalg.solve(matrix, np.array(doc["plan"]["pixel_to_stage_um"]))
    gain = field_map(work,out)
    centers = np.array([t['world_xy_mm'] for t in tiles])
    tree = cKDTree(centers @ np.linalg.inv(matrix.T)*1000)
    rows=[]
    for tile in doc['tiles']:
        pt = np.linalg.solve(matrix, np.array(tile['world_xy_mm'])*1000)
        _, i = tree.query(pt)
        a=load(work,i).astype(np.float32)/8
        delta=pt-np.linalg.solve(matrix,centers[i]*1000)
        M=np.column_stack([basis/2,[719.5,511.5]+delta/2-basis@np.array([1439.5,1023.5])/2])
        full=read_image(folder.parent/'mosaic50'/tile["images"][0])
        b=cv2.warpAffine(full,M,(1440,1024),flags=cv2.INTER_LINEAR).astype(np.float32)
        yy,xx=np.where(b[...,0]>0)
        if not len(xx):
            continue
        x,y=int(np.median(xx)),int(np.median(yy))
        sl=np.s_[y-140:y+140,x-200:x+200]
        def high(v):
            g=cv2.GaussianBlur(v[...,0],(0,0),1)
            return np.clip(g-cv2.GaussianBlur(g,(0,0),6),-10,10)
        A,B=high(a),high(b)
        shift,q=cv2.phaseCorrelate(A[sl].copy(),B[sl].copy(),cv2.createHanningWindow((400,280),cv2.CV_32F))
        if max(map(abs,shift))>100 or q<.1:
            continue
        move=np.float32([[1,0,-shift[0]],[0,1,-shift[1]]])
        aligned=cv2.warpAffine(b,move,(1440,1024))
        corr=np.corrcoef(A[sl].ravel(),cv2.warpAffine(B,move,(1440,1024))[sl].ravel())[0,1]
        if corr<.45:
            continue
        ca=detail(a,gain)[0][sl]
        crop=aligned[sl]
        cb=100*(crop/np.maximum(np.median(crop[::3,::3],axis=(0,1)),1)-1)
        for k,letter in enumerate("RGB"):
            u,v=[cv2.GaussianBlur(im[...,k],(0,0),2) for im in [ca,cb]]
            use=(abs(v)>3)&(abs(v)<18)&(abs(u)<22)
            if use.sum()>150:
                rows.append(dict(tile20=i,tile50=tile['id'],channel=letter,dx_px=shift[0]*2,
                                 dy_px=shift[1]*2,ncc=corr,n=int(use.sum()),sign_agreement=np.mean(u[use]*v[use]>0),
                                 old20_pp=np.median(u[use]),old50_pp=np.median(v[use])))
    if rows:
        save_csv(out/'paired.csv',rows)
    print(len(rows))


def response(root,out,handoff):
    import sys
    from scipy.interpolate import PchipInterpolator
    sys.path.insert(0,str(Path(handoff).resolve()))
    from reference_model import contrast_rgb
    source=next(Path(root).glob('2026-12-04/**/linear-response-*/response.json'))
    rows=json.loads(source.read_bytes())['measurements']
    means=[]
    for label in ('wafer-baseline','linear-baseline'):
        means.append(np.array([np.mean([r['oxide']['mean'] for r in rows if r['label']==label
                            and r['exposure_us']==us and not any(r['oxide']['clipped'])],axis=0)
                            for us in range(4000,24001,4000)]))
    old,linear=means
    if not ((np.diff(old,axis=0)>0).all() and (np.diff(linear,axis=0)>0).all()):
        raise ValueError('Camera means must be finite and increasing')
    curve=[]
    source_models=json.loads((Path(handoff)/'reference_models.json').read_bytes())['calibrations']
    for k,c in enumerate('RGB'):
        for i in range(len(old)):
            use=np.arange(len(old))!=i
            pred=PchipInterpolator(linear[use,k],old[use,k],extrapolate=False)(linear[i,k])
            curve.append(dict(channel=c,us=4000*(i+1),linear=linear[i,k],wafer=old[i,k],
                              held_dn=float(pred) if np.isfinite(pred) else None))
    save_csv(out/'camera.csv',curve)
    independent=[]
    for us in range(4000,24001,4000):
        pair=[]
        for label in ('wafer-baseline','linear-baseline'):
            batch=[r['candidate']['mean'] for r in rows if r['label']==label
                   and r['exposure_us']==us and not any(r['candidate']['clipped'])]
            pair.append(np.mean(batch,axis=0))
        for k,letter in enumerate("RGB"):
            value=PchipInterpolator(linear[:,k],old[:,k],extrapolate=False)(pair[1][k])
            independent.append(dict(us=us,channel=letter,wafer=pair[0][k],linear=pair[1][k],
                                    estimate_dn=float(value) if np.isfinite(value) else None,
                                    measured_pp=100*(pair[0][k]/old[us//4000-1,k]-1),
                                    estimated_pp=100*(value/old[us//4000-1,k]-1) if np.isfinite(value) else None))
    save_csv(out/"camera-feature.csv",independent)
    models=[]
    for name in source_models:
        for layer in (1,2):
            c=contrast_rgb(layer,model=name)
            row=dict(model=name,layer=layer)
            for k,letter in enumerate("RGB"):
                x=[96,91,81][k]
                s=PchipInterpolator(old[:,k],linear[:,k])(x)
                y=PchipInterpolator(linear[:,k],old[:,k])(s*(1+c[k]))
                row["linear_"+letter]=100*c[k]
                row["tone_only_"+letter]=100*(y/x-1)
            models.append(row)
    save_csv(out/'hypotheses.csv',models)


def scan_one(work, i, gain, matrix, folder, tiles):
    image = load(work,i).astype(np.float32)/8
    contrast, support = detail(image,gain)
    side = cv2.resize(image,(180,128),interpolation=cv2.INTER_AREA)
    blank = oxide(side)
    metrics = {}
    if blank.mean()>.97:
        ok=blank & (np.max(abs(side-cv2.GaussianBlur(side,(5,5),1)),axis=2)<2)
        small=cv2.resize(contrast,(180,128),interpolation=cv2.INTER_AREA)
        metrics=dict(zip('RGB',np.percentile(abs(small[ok]),68.27,axis=0)))
    # Seed with chromatic separation, allowing nonlinear changes to brightness and color.
    sm = cv2.GaussianBlur(contrast,(0,0),1.55)
    r,g,b=cv2.split(sm)
    dist=np.maximum(g-r,b-r)
    ok=(support>.3) & (r<-.65) & (g>-.9) & (b>-.9) & (r>-19) & (g<14) & (b<15)
    seed=(ok & (dist>3.1)) | ((support>.3) & (r<1.6) & (r>-10) & (g>4.6) & (g<14) & (b>-.7) & (b<10))
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(5,5))
    seg=cv2.morphologyEx(seed.astype('uint8'),cv2.MORPH_OPEN,kernel)
    seg=cv2.morphologyEx(seg,cv2.MORPH_CLOSE,kernel)
    n,labels,stats,centers=cv2.connectedComponentsWithStats(seg)
    rows=[]
    for label in np.flatnonzero(stats[1:,4]>=44)+1:
        x,y,w,h,area=map(int,stats[label])
        if area>60000:
            continue
        sx,sy=max(0,x-25),max(0,y-25)
        sl=np.s_[sy:y+h+25,sx:x+w+25]
        mask=(labels[sl]==label).astype('uint8')
        core=cv2.erode(mask,kernel)>0
        if core.sum()<12:
            continue
        border=(cv2.dilate(mask,np.ones((25,25),np.uint8))>0)&(cv2.dilate(mask,kernel)==0)
        clean=border & (np.max(abs(sm[sl]),axis=2)<2.4) & (support[sl]>.35)
        if clean.sum()<30:
            continue
        level=np.median(sm[sl][clean],axis=0)
        sample=sm[sl][core]
        median=np.median(sample,axis=0)
        color=100*((100+median)/(100+level)-1)
        noise=np.maximum(.25,1.4826*np.median(abs(sm[sl][clean]-level),axis=0))
        spread=float(np.median(np.linalg.norm(sample-median,axis=1)))
        center=cv2.distanceTransform(np.pad(mask,1),cv2.DIST_L2,5)[1:-1,1:-1]
        cy,cx=np.unravel_index(center.argmax(),center.shape)
        shape=cv2.minAreaRect(cv2.findNonZero(mask))
        dims=sorted([v*2*np.sqrt(abs(np.linalg.det(matrix))) for v in shape[1]])
        # Reject halos, but keep their records for the error analysis.
        halo=float(np.mean(np.max(abs(sm[sl][border]),axis=1)>13))
        px,py=2*(sx+cx)+.5,2*(sy+cy)+.5
        stage=np.array(tiles[i]['actual']['stage_mm'])+matrix@np.array([px-1439.5,py-1023.5])/1000
        rows.append(dict(tile=i,x=px,y=py,stage_x_mm=stage[0],stage_y_mm=stage[1],
                         width_um=dims[0],length_um=dims[1],area_um2=area*4*abs(np.linalg.det(matrix)),
                         core_um=4*center.max()*np.sqrt(abs(np.linalg.det(matrix))),
                         fill=area/(w*h),halo=halo,oxide=clean.sum()/max(1,border.sum()),spread=spread,
                         **dict(zip("RGB",color)),**dict(zip(["sigma_R","sigma_G","sigma_B"],noise))))
    return rows,metrics


def scan(root,work,out):
    start=perf_counter()
    folder,tiles,matrix,xy=archive(root)
    gain=field_map(work,out)
    with ThreadPoolExecutor(5) as pool:
        results=list(pool.map(lambda i:scan_one(work,i,gain,matrix,folder,tiles),range(len(tiles))))
    rows=[row for rs,_ in results for row in rs]
    save_csv(work/"regions.csv",rows)
    save_csv(out/'local.csv',[dict(tile=i,**v) for i,(_,v) in enumerate(results) if i%5==3 and v])
    print("regions",len(rows),perf_counter()-start)
    (work/'seconds.json').write_text(json.dumps(perf_counter()-start))


def frozen_digest(out):
    """Make evaluation portable between Git worktrees with LF and CRLF."""
    data=(out/"candidates.csv").read_bytes()
    return hashlib.sha256(data.replace(bytes([13,10]), bytes([10]))).hexdigest()


def rank(out,work,xy):
    from scipy.spatial import cKDTree
    df=pd.read_csv(work/'regions.csv')
    ref=pd.read_csv(out/'hypotheses.csv')
    cols=['tone_only_'+k for k in 'RGB']
    # Uncertainty floor includes the unknown objective, iris, and channel mixing.
    # No use of any isolated-site record or label in selection, training or ranking.
    prototypes=np.vstack([np.zeros(3),ref.loc[ref.layer==1,cols].median(axis=0),
                          ref.loc[ref.layer==2,cols].median(axis=0)])
    z=df[list('RGB')].to_numpy()
    noise=df[['sigma_R','sigma_G','sigma_B']].to_numpy()
    errors=np.sqrt(noise**2+df.spread.to_numpy()[:,None]**2/3 + np.array([3,3,2.5])**2)
    distances=np.sqrt(np.mean(((z[:,None]-prototypes)/errors[:,None])**2,axis=2))
    one,two=distances[:,1],distances[:,2]
    # Empirical search: preserve the oxide, interior and background checks from the handoff.
    # Rank by the measured chromatic direction plus the quality of the plateau.
    red,green,blue=z.T
    mono=(-red+0.25*blue) / np.hypot(noise[:,0],1.)
    bi=(green+.25*blue) / np.hypot(noise[:,1],1.)
    support=np.maximum(mono,bi)
    quality=(np.minimum(df.width_um/5,1)*np.minimum(df.length_um/8,1)*
             np.minimum(df.core_um/5,1)*np.sqrt(df.oxide*df.fill)*
             np.exp(-2*df.halo-.42*df.spread))
    df['distance_1L']=one
    df['distance_2L']=two
    df['margin']=abs(one-two)
    df['score']=quality*support/(1+np.minimum(one,two)*.4)
    df['provisional']=np.where(mono>=bi,'1L-like','2L-like')
    df['reason']=np.select([df.halo>.09,df.oxide<.28,df.spread>2.3,df.width_um<5,
                            (df.core_um<3.5)|(df.fill<.2),support<2.2,(abs(mono-bi)<.45)],
                           ['strong halo','poor oxide','heterogeneous','narrow','thin or irregular',
                            'weak','ambiguous'],default='review')
    df['class']=np.where(df.reason=='review',df.provisional,'unknown')
    df['confidence']=np.where((df.score>1.3)&(df.reason=='review')&(df.margin>.28),'higher',
                              np.where(df.reason=='review','tentative','unresolved'))
    df[['global_x','global_y']]=xy[df.tile.to_numpy()]+df[['x','y']].to_numpy()
    df=df.sort_values('score',ascending=False,kind='stable').reset_index(drop=True)
    tree=cKDTree(df[['stage_x_mm','stage_y_mm']])
    dup={}
    for i,pt in enumerate(tree.data):
        if i in dup:
            continue
        for j in tree.query_ball_point(pt,.006):
            if j>i and df.tile[i]!=df.tile[j] and np.linalg.norm(
                    df.loc[i,list('RGB')].to_numpy(float)-df.loc[j,list('RGB')].to_numpy(float))<4:
                dup.setdefault(j,i)
    df['duplicate_of']=[dup.get(i,-1)+1 for i in df.index]
    df['proposal_id']=df.index+1
    df['rank']=np.where(df.duplicate_of==0,(df.duplicate_of==0).cumsum(),0)
    df.to_csv(out/'candidates.csv',index=False,float_format='%.7f',lineterminator=chr(10))
    digest=frozen_digest(out)
    (out/'frozen.sha256').write_text(digest+'  candidates.csv'+chr(10))
    print(digest,df.reason.value_counts())


def overview(work,out,xy):
    import tifffile
    field=field_map(work,out)
    resolution=4
    h,w=map(int,np.ceil((xy.max(0)[::-1]+[2048,2880])/resolution))
    # Choose the closest well-supported sensor interior in every overlap.
    finest=tifffile.memmap(work/'contrast.tif',shape=(h,w,3),dtype='float32',bigtiff=True,photometric='rgb')
    finest[:]=np.nan
    weight=np.zeros((h,w),np.uint8)
    Y,X=np.mgrid[:512,:720]
    interior=cv2.resize(np.minimum.reduce([X+1,Y+1,720-X,512-Y]).astype('float32'),(720,512))
    preview=[np.zeros(((h+2)//3,(w+2)//3,3),np.uint8) for _ in range(2)]
    for i,pt in enumerate(xy):
        im=load(work,i).astype(np.float32)/8
        grid=cv2.resize(im,(720,512),interpolation=cv2.INTER_AREA)
        ref,confidence=local_field(im,field)
        bright=cv2.resize(field,(720,512))
        corrected=grid/bright
        delta=100*(corrected/cv2.resize(ref,(720,512))-1)
        delta[cv2.resize(confidence,(720,512))<.30]=np.nan
        x,y=np.rint(pt/resolution).astype(int)
        sl=np.s_[y:y+512,x:x+720]
        take=interior>weight[sl]
        finest[sl][take]=delta[take]
        weight[sl][take]=interior[take]
        sy,sx=(-y)%3,(-x)%3
        sub=np.s_[sy::3,sx::3]
        for canvas,data in zip(preview,[grid,corrected]):
            view=canvas[(y+sy)//3:(y+511)//3+1,(x+sx)//3:(x+719)//3+1]
            view[take[sub]]=np.clip(data[sub][take[sub]],0,255)
    finest.flush()
    for name,pic in zip(['original','corrected'],preview):
        cv2.imwrite(str(work/(name+'.png')),pic[...,::-1])
    print("map",finest.shape)


def registered(folder, matrix):
    record=json.loads((folder.parent/'mosaic20-review/raster-review.json').read_bytes())
    centers=np.array(record['registered_xy_mm'])
    uv=(centers-centers[0])@np.linalg.inv(matrix.T)*1000
    return centers,uv-uv.min(0)


def reconcile(folder, matrix, out, xy):
    from scipy.spatial import cKDTree
    digest=frozen_digest(out)
    if digest != (out/"frozen.sha256").read_text().split()[0]:
        raise ValueError("Frozen search results changed")
    table=pd.read_csv(out/'candidates.csv')
    centers,pos=registered(folder,matrix)
    u=table[['x','y']].to_numpy()
    view=table.tile.to_numpy()
    native=pos[view]+u
    table[['registered_x','registered_y']]=native
    table[['world_x_mm','world_y_mm']]=centers[view]+(u-[1439.5,1023.5])@matrix.T/1000
    # Greedy association with the highest-scoring first observation, never chains.
    tree=cKDTree(native)
    seen={}
    rgb=table[list('RGB')].to_numpy()
    for i,pt in enumerate(native):
        if i in seen:
            continue
        for j in sorted(tree.query_ball_point(pt,42)):
            if j>i and view[j]!=view[i] and np.linalg.norm(rgb[i]-rgb[j])<4:
                seen.setdefault(j,i)
    table["site"]=[seen.get(i,i)+1 for i in table.index]
    table["visit_rank"]=0
    visits=table[table.reason=='review'].drop_duplicates('site').copy()
    table.loc[visits.index,"visit_rank"]=np.arange(1,len(visits)+1)
    visits["visit_rank"]=table.loc[visits.index,"visit_rank"]
    table["tile_number"]=table.tile+1
    table.to_csv(out/'sites.csv',index=False,float_format="%.6f",lineterminator=chr(10))
    print("sites",table.site.nunique(),"reviews",len(visits))
    return table,visits


def verify_location(root,work,out):
    # The previously sequestered field. Find the bright object first, independently of scores.
    source=next(Path(root).glob('2026-12-16/**/verified-mono*/01*/samples/frames.json'))
    image=read_image(source.parent/"frame-01.tif").astype(np.float32)
    def bright(im):
        return cv2.resize((im[...,0]>185).astype(np.float32),(360,256),interpolation=cv2.INTER_AREA)
    t=bright(image)[16:58,196:240]
    peaks=[]
    count=len(archive(root)[1])
    for i in range(count):
        v=bright(load(work,i).astype(np.float32)/8)
        for deg in [-20,0,20]:
            temp=cv2.warpAffine(t,cv2.getRotationMatrix2D((22,21),deg,1),(44,42))
            _,q,_,pos=cv2.minMaxLoc(cv2.matchTemplate(v,temp,cv2.TM_CCORR_NORMED))
            peaks.append((q,i,deg,pos))
    peaks.sort(reverse=True)
    q,i,deg,pos=peaks[0]
    if deg!=0 or q<.90 or q-peaks[1][0]<.05:
        raise ValueError('Reference registration requires independent review')
    def high(im):
        g=cv2.resize(im,(1440,1024),interpolation=cv2.INTER_AREA)
        return np.clip(g[...,1]-g[...,0]*np.median(g[::8,::8,1]/np.maximum(1,g[::8,::8,0])),-8,12)
    ctrl=high(image)
    match=high(load(work,i).astype(np.float32)/8)
    checks=[]
    for x,y in [(1740,295),(1482,1009)]:
        t=ctrl[y//2-65:y//2+65,x//2-65:x//2+65]
        _,score,_,(x1,y1)=cv2.minMaxLoc(cv2.matchTemplate(match,t,cv2.TM_CCOEFF_NORMED))
        checks.append(dict(tile=i,x=x,y=y,ncc=score,dx=2*(x1+65)-x,dy=2*(y1+65)-y))
    save_csv(out/'held-registration.csv',checks)
    return image,checks


def review(root,work,out):
    folder,tiles,matrix,xy=archive(root)
    table,visits=reconcile(folder,matrix,out,xy)
    image,checks=verify_location(root,work,out)
    gain=field_map(work,out)
    rows=[]
    series=pd.read_csv(next(Path("results").glob("**/matched-rgb-contrast.csv")))
    series=series[series.dataset.isin(['20x','50x']) & series.region.isin(list('ABC'))]
    ref=read_image(folder.parent/'dither20/blue-flake/01-1.png').astype(np.float32)
    def texture(im):
        c=im[...,1]-im[...,0]
        return np.clip(cv2.GaussianBlur(c,(0,0),2)-cv2.GaussianBlur(c,(0,0),13),-8,8)
    template=texture(cv2.resize(ref,(1440,1024),interpolation=cv2.INTER_AREA))[445:615,540:810]
    for i in [228,229,checks[0]["tile"]]:
        im=load(work,i).astype(np.float32)/8
        delta,_=detail(im,gain)
        if i==checks[0]["tile"]:
            dx,dy=checks[1]['dx'],checks[1]['dy']
            points=[('PL',1482,1009,36)]
            q=checks[1]['ncc']
        else:
            _,q,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(texture(im),template,cv2.TM_CCOEFF_NORMED))
            dx,dy=x*2-1080,y*2-890
            points=[(r.region,int(r.x_native),int(r.y_native),int(r.side_px)) for r in
                    series[(series.dataset=='20x') & (series.channel=='R')].itertuples()]
        for label,x,y,side in points:
            x,y=x+dx,y+dy
            sx,sy=x//2,y//2
            sl=np.s_[sy-side//4:sy+side//4,sx-side//4:sx+side//4]
            values=delta[sl].mean(axis=(0,1))
            rows.append(dict(tile=i,region=label,x=x,y=y,ncc=q,side_px=side,**dict(zip('RGB',values))))
    save_csv(out/'checks.csv',rows)
    compare_layers(out,rows,series)
    gallery(out,work,table,visits,image,rows,gain)
    return table,visits


def compare_layers(out,rows,series):
    import matplotlib.pyplot as plt
    sources=pd.read_csv(out/'hypotheses.csv')
    names=['A','B','C','PL']
    measured=pd.DataFrame(rows).groupby("region")[list("RGB")].mean().loc[names].values
    controls=series.pivot(index='region',columns=['dataset','channel'],values='contrast_pct')
    fig,ax=plt.subplots(1,3,figsize=(11,3.8),layout="constrained",sharex=True)
    for k,c in enumerate("RGB"):
        a=ax[k]
        a.axhline(0,color=".6",lw=.8)
        for x,label in enumerate(names):
            p=sources.loc[sources.layer==(2 if label=="B" else 1),'tone_only_'+c]
            a.plot([x-.20,x+.20],[p.iloc[0]]*2,'k--',lw=1.5,label='Tone only' if x==0 else None)
            v=[r[c] for r in rows if r["region"]==label]
            a.scatter(np.linspace(x-.04,x+.04,len(v)),v,c='#176c9a',s=36,label='Mosaic' if x==0 else None)
            if label!="PL":
                for j,mag in enumerate(['20x','50x']):
                    a.scatter(x+.12+j*.12,controls.loc[label,(mag,c)],marker=['s','^'][j],
                              color=['#c56111','#38855c'][j],s=28,label=mag+' revisit' if x==0 else None)
        a.set_xticks(range(4),['A ? 1L','B ? 2L','C ? 1L','PL ? 1L'])
        a.set_title(c+' contrast (%)')
        a.grid(alpha=.18)
    ax[0].legend(fontsize=8,loc='best')
    fig.savefig(out/'layers.png',dpi=165)
    plt.close(fig)
    # Post-freeze repeatability calculation. Never feed these labels into rank().
    prior=controls['20x'][list('RGB')].values
    templates=np.stack([(prior[0]+prior[2])/2,prior[1]])
    compare=[]
    for r in rows:
        vec=np.array([r[k] for k in 'RGB'])
        dist=np.linalg.norm(templates-vec,axis=1)
        compare.append(dict(region=r['region'],tile=r['tile'],repeat_label=int(np.argmin(dist)+1),
                            d1_pp=dist[0],d2_pp=dist[1]))
    save_csv(out/'repeat-check.csv',compare)


def gallery(out,work,table,visits,image,rows,gain):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle
    from matplotlib.lines import Line2D
    palette={'1L-like':'#40f8de','2L-like':'#ffb341'}
    fig,ax=plt.subplots(1,2,figsize=(11,6.6),layout='constrained')
    for axis,filename,title in zip(ax,['original','corrected'],['Acquired RGB','20x median correction / revisit order']):
        pic=cv2.imread(str(work/(filename+'.png')))[...,::-1]
        axis.imshow(pic)
        axis.set_title(title)
        axis.axis('off')
    for r in visits.itertuples():
        x,y=r.registered_x/12,r.registered_y/12
        color=palette[getattr(r,'provisional')]
        ax[1].add_patch(Circle((x,y),33,edgecolor=color,fill=False,lw=1))
        ax[1].annotate(str(r.visit_rank),(x,y),xytext=(8,8+r.visit_rank%2*8),textcoords="offset points",
                       color=color,fontsize=8,bbox=dict(facecolor='.12',edgecolor='none',pad=.8))
    ax[1].legend(handles=[Line2D([],[],marker='o',color=c,label=n,ls='') for n,c in palette.items()],
                 loc='lower right',fontsize=8)
    fig.savefig(out/'search.png',dpi=215)
    plt.close(fig)
    fig,axs=plt.subplots(2,3,figsize=(11,7),layout='constrained')
    windows=[(149,514,1800,'Registered 1L / first site'),(229,534,635,'Terrace / rejected by halo gate'),
             (190,678,467,'Second site / unverified 2L-like'),(338,56,1600,'Fourth site / residue risk'),
             (394,1659,119,'Fifth site / irregular patch'),(170,2119,1965,'Third site / unverified 2L-like')]
    for ax,(i,x,y,name) in zip(axs.ravel(),windows):
        delta,support=detail(load(work,i).astype(np.float32)/8,gain)
        sx,sy=x//2,y//2
        sl=np.s_[max(0,sy-88):sy+88,max(0,sx-100):sx+100]
        data=cv2.GaussianBlur(delta,(0,0),1.25)[sl]
        im=np.clip(.47+data*.043,0,1)
        ax.imshow(im,extent=[max(0,sx-100)*2,(sx+100)*2,(sy+88)*2,max(0,sy-88)*2])
        for r in rows:
            if r["tile"]==i:
                ax.add_patch(plt.Rectangle((r['x']-r['side_px']/2,r['y']-r['side_px']/2),
                             r['side_px'],r['side_px'],ec='white',fc='none',lw=1))
                ax.text(r['x'],r['y']-14,r['region'],color='w',fontsize=9)
        ax.set_title(name,fontsize=10)
        bar=max(0,sx-100)*2+12
        ax.plot([bar,bar+41.4],[y+144]*2,c='w',lw=3)
        ax.text(bar,y+135,'10 um',color='white',fontsize=8)
        ax.axis('off')
    fig.supxlabel('Local RGB contrast / fixed display stretch, white boxes = evaluation regions',fontsize=10)
    fig.savefig(out/'inspection.png',dpi=180)
    plt.close(fig)


def transfer_check(out):
    import matplotlib.pyplot as plt
    curve=pd.read_csv(out/'camera.csv')
    data=pd.read_csv(out/'residuals.csv')
    fig,axes=plt.subplots(1,4,figsize=(15,3.9),layout="constrained")
    feature=pd.read_csv(out/'camera-feature.csv')
    for k,color in enumerate('RGB'):
        values=curve[curve.channel==color]
        axes[0].plot(values.linear,values.wafer,'o-',color=color.lower(),label=color)
        show=feature[feature.channel==color]
        axes[3].plot(show.us/1000,show.estimated_pp-show.measured_pp,'o-',color=color.lower())
        for ax,stim in zip(axes[1:3],['within','overlap']):
            ax.barh(np.arange(len(data))+(.22*(k-1)),data[stim+'_'+color],height=.21,
                    color=color.lower(),alpha=.7,label=color)
            ax.set_yticks(range(len(data)),data.method)
            ax.axvline(1,color='k',ls='--',lw=.8)
            ax.set_xlabel('68th percentile absolute error (%)')
    for ax,title in zip(axes,['Matched oxide ladder','Held-out fields','Held-out overlaps']):
        ax.set_title(title)
        ax.grid(alpha=.15)
    axes[3].set(title='Unfitted feature / tone error',xlabel='Exposure (ms)',ylabel='Predicted minus measured (pp)')
    axes[3].axhline(0,c='.4',lw=.8)
    axes[0].set_xlabel('Linear oxide (DN)')
    axes[0].set_ylabel('Wafer/IC oxide (DN)')
    axes[0].legend()
    fig.savefig(out/'comparison.png',dpi=150)
    plt.close(fig)


def validation_extra(work, out, folder, matrix, xy):
    _,coords=registered(folder,matrix)
    hold=np.array(json.loads((out/'chosen.json').read_text())['holdout'])
    images=blocks(work,len(xy))
    mask=oxide(images)
    clean=np.isin(np.arange(len(xy)),hold) & (mask.mean((1,2))>.97)
    still=abs(images[clean]-cv2_blur(images[clean])).max(axis=3)<2
    mask[clean]&=still
    maps=dict(np.load(work/'fields.npz'))
    after={}
    for i in np.flatnonzero(clean):
        u=load(work,i).astype(np.float32)/8
        delta,_=detail(u,field_map(work,out))
        after[i]=1+cv2.resize(delta,(180,128),interpolation=cv2.INTER_AREA)/100
    rows=[]
    for i,j,y,x,a,c in pairs(coords,clean):
        use=mask[i,y,x]&mask[j,a,c]
        if use.sum()<40:
            continue
        row=dict(i=i,j=j,blocks=int(use.sum()))
        for name,gain in list(maps.items())+[('local',None)]:
            if gain is None:
                u,v=after[i][y,x],after[j][a,c]
            else:
                u=images[i,y,x]/gain[y,x]
                v=images[j,a,c]/gain[a,c]
            for letter,err in zip('RGB',np.median(abs(100*(u[use]/v[use]-1)),axis=0)):
                row[name+'_'+letter]=err
        rows.append(row)
    save_csv(out/'matched-overlaps.csv',rows)
    print(len(rows),pd.DataFrame(rows).median().round(3).to_dict())
    # Local ROI contrasts against nearby oxide from two independently acquired views.
    points=pd.read_csv(out/"checks.csv")
    measured=[]
    for i,rs in points.groupby('tile'):
        raw=load(work,i).astype(np.float32)/8
        base=field_map(work,out)
        for r in rs.itertuples():
            y,x=int(r.y/2),int(r.x/2)
            half=int(r.side_px/4)
            sl=np.s_[y-half:y+half,x-half:x+half]
            part=np.s_[y-68:y+68,x-68:x+68]
            for name,plane in [('uncorrected',raw),('corrected',raw/cv2.resize(base,(1440,1024)))]:
                window=plane[part]
                center=np.median(window[::3,::3],axis=(0,1))
                use=(abs(window/center-1)<.035).all(axis=2)
                signal=plane[sl].mean(axis=(0,1))
                contrast=100*(signal/np.median(window[use],axis=0)-1)
                measured.append(dict(tile=i,region=r.region,method=name,**dict(zip("RGB",contrast))))
    save_csv(out/"retention.csv",measured)
    transfer_check(out)


def legacy_profiles():
    observed=pd.read_csv(next(Path("results").glob("**/matched-rgb-contrast.csv")))
    rows=observed[observed.dataset.isin(['20x','50x']) & observed.region.isin(list('ABC'))]
    matched=rows.pivot(index='region',columns=['dataset','channel'],values='contrast_pct')
    v=matched['20x'][list('RGB')].values
    return np.array([np.zeros(3),(v[0]+v[2])/2,v[1]],np.float32)


def patch_labels(contrast, prototypes):
    # This second pass is an empirical repeat experiment on the same annotated terrace.
    smooth=cv2.GaussianBlur(contrast,(0,0),1.6)
    d=np.stack([cv2.transform((smooth-center)**2,np.ones((1,3),np.float32))
                for center in prototypes],axis=2)
    cls=d.argmin(axis=2).astype(np.uint8)
    cls[d.min(axis=2)>12]=0
    return cls,smooth


def followup(work,out,folder,tiles,matrix):
    start=perf_counter()
    gain=field_map(work,out)
    templates=legacy_profiles()
    centers,pos=registered(folder,matrix)
    annotations=pd.read_csv(out/'checks.csv')
    def refine(i):
        image=load(work,i).astype(np.float32)/8
        delta,confidence=detail(image,gain)
        labels,sm=patch_labels(delta,templates)
        labels[confidence<.3]=0
        data=[]
        matches=[]
        regions=annotations[annotations.tile==i]
        scale=2*np.sqrt(abs(np.linalg.det(matrix)))
        kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(5,5))
        for layer in (1,2):
            mask=cv2.morphologyEx((labels==layer).astype(np.uint8),cv2.MORPH_OPEN,kernel)
            n,ids,stats,_=cv2.connectedComponentsWithStats(mask)
            for k in np.flatnonzero(stats[1:,4]>=40)+1:
                x,y,w,h,area=map(int,stats[k])
                if area>40000:
                    continue
                start_x,start_y=max(x-15,0),max(y-15,0)
                sl=np.s_[start_y:y+h+15,start_x:x+w+15]
                region=(ids[sl]==k).astype('uint8')
                dist=cv2.distanceTransform(np.pad(region,1),cv2.DIST_L2,5)[1:-1,1:-1]
                width=2*scale*dist.max()
                if width<5:
                    continue
                cy,cx=np.unravel_index(dist.argmax(),dist.shape)
                px=2*(start_x+cx)+.5
                py=2*(start_y+cy)+.5
                samples=sm[sl][dist>1.5]
                center=np.median(samples,axis=0)
                spread=np.median(np.linalg.norm(samples-center,axis=1))
                error=np.linalg.norm(center-templates[layer])
                gate=cv2.dilate(region,np.ones((11,11),np.uint8))>0
                artifacts=np.mean((np.max(abs(sm[sl][gate]),axis=1)>17))
                score=width*np.sqrt(area/(w*h))/(1+spread+error+artifacts*8)
                world=centers[i]+matrix@np.array([px-1439.5,py-1023.5])/1000
                data.append(dict(tile=i,x=px,y=py,layer=layer,max_disc_um=width,
                                 area_um2=area*scale**2,world_x_mm=world[0],world_y_mm=world[1],
                                 residual_pp=error,halo=artifacts,spread=spread,score=score,
                                 **dict(zip("RGB",center))))
                for r in regions.itertuples():
                    cx,cy=int(r.x/2),int(r.y/2)
                    m=r.side_px//4
                    portion=float(np.mean(ids[cy-m:cy+m,cx-m:cx+m]==k))
                    if portion:
                        matches.append(dict(tile=i,region=r.region,layer=layer,coverage=portion))
        return data,matches
    with ThreadPoolExecutor(5) as pool:
        all_rows=list(pool.map(refine,range(len(tiles))))
    frame=pd.DataFrame([r for batch,_ in all_rows for r in batch]).sort_values('score',ascending=False)
    frame['observation']=np.arange(1,len(frame)+1)
    frame.to_csv(out/'repeat-pass.csv',index=False,float_format='%.6f',lineterminator=chr(10))
    save_csv(out/'repeat-masks.csv',[r for _,m in all_rows for r in m])
    print("repeat",len(frame),perf_counter()-start)
    return frame


def panel(work,out,folder,tiles,matrix):
    import matplotlib.pyplot as plt
    from scipy.spatial import cKDTree
    use=pd.read_csv(out/'repeat-pass.csv')
    coords=use[['world_x_mm','world_y_mm']].values
    tree=cKDTree(coords)
    merged={}
    centers,pos=registered(folder,matrix)
    for i,pt in enumerate(coords):
        if i in merged:
            continue
        for j in sorted(tree.query_ball_point(pt,.006)):
            if j>i and use.tile[j]!=use.tile[i] and use.layer[j]==use.layer[i]:
                merged.setdefault(j,i)
    use['linked_to']=[merged.get(i,-1)+1 for i in use.index]
    use['revisit']=np.where(use.linked_to==0,(use.linked_to==0).cumsum(),0)
    use['journal_id']=[tiles[i]['id'] for i in use.tile]
    use[['map_x','map_y']]=pos[use.tile]+use[['x','y']].to_numpy()
    use.to_csv(out/'revisits.csv',index=False,float_format='%.6f',lineterminator=chr(10))
    print("repeat revisits",len(use[use.revisit>0]))
    gain=field_map(work,out)
    priors=legacy_profiles()
    points=pd.read_csv(out/'checks.csv')
    fig,axes=plt.subplots(2,3,figsize=(11,6.2),layout="constrained")
    for row,(i,x,y) in enumerate([(149,522,1794),(229,531,648)]):
        image=load(work,i).astype(np.float32)/8
        delta,support=detail(image,gain)
        labels,sm=patch_labels(delta,priors)
        labels[support<.30]=0
        sl=np.s_[y//2-80:y//2+80,x//2-100:x//2+100]
        crop=sm[sl]
        optic=axes[row,0]
        optic.imshow(np.clip(.47+.04*crop,0,1))
        overlay=np.clip(.47+crop*.023,0,1)
        for k,col in [(1,[.1,.94,.85]),(2,[1,.65,.15])]:
            hit=labels[sl]==k
            overlay[hit]=.35*overlay[hit]+.65*np.array(col)
        axes[row,1].imshow(overlay)
        for point in points[points.tile==i].itertuples():
            for a in axes[row,:2]:
                a.text((point.x-x)/2+100,(point.y-y)/2+80,point.region,fontsize=9,
                       ha='center',va='center',color='k',bbox=dict(fc='w',alpha=.7,pad=.5,ec='none'))
        for a in axes[row,:2]:
            a.axis('off')
            a.plot([10,30.7],[145,145],lw=2,c='white')
            a.text(10,139,'10 um',color='white',fontsize=8)
        ax=axes[row,2]
        ax.scatter(crop[::3,::3,0],crop[::3,::3,1],color='.65',s=3,alpha=.27)
        for r in points[points.tile==i].itertuples():
            ax.scatter(r.R,r.G,s=27,color='k')
            ax.annotate(r.region,(r.R,r.G),xytext=(-9,-10),textcoords="offset points",fontsize=8)
        for c,marker in zip(priors[1:],['#049e94','#d77c00']):
            ax.scatter(c[0],c[1],marker='+',s=150,color=marker,lw=2)
        ax.set(xlim=(-13,6),ylim=(-5,14),xlabel='Red contrast (%)',ylabel='Green contrast (%)')
        ax.grid(alpha=.14)
    for ax,title in zip(axes[0],['Local contrast / reference','Empirical 1L (teal) and 2L (gold)','Pixels and prior 20x centers (+)']):
        ax.set_title(title,fontsize=10)
    fig.savefig(out/'terraces.png',dpi=180)
    plt.close(fig)
    # Downsampled contrast overview: censor unsupported areas instead of painting them as oxide.
    import tifffile
    ras=tifffile.memmap(work/'contrast.tif',mode='r')
    fig,axes=plt.subplots(1,3,figsize=(12,5),layout="constrained")
    for k,c in enumerate('RGB'):
        raster=ras[::8,::8,k]
        plot=axes[k].imshow(raster,cmap="RdBu_r",vmin=-10,vmax=10,interpolation='nearest')
        axes[k].set_facecolor('#262932')
        axes[k].axis('off')
        axes[k].set_title(c+' contrast (%)')
    fig.colorbar(plot,ax=axes,shrink=.75)
    fig.savefig(out/'contrast.png',dpi=165)
    plt.close(fig)


def native_repeat(folder, tiles, work, out):
    """Measure each individual exposure on the same registered sensor windows."""
    points=pd.read_csv(out/'checks.csv')
    divisor=cv2.resize(field_map(work,out),(2880,2048))
    records=[]
    for i,group in points.groupby('tile'):
        for index,name in enumerate(tiles[i]['images']):
            native=read_image(folder/name).astype(np.float32)
            for r in group.itertuples():
                x,y,h=int(r.x),int(r.y),int(r.side_px//2)
                if x<136 or y<136 or x+136>2880 or y+136>2048:
                    raise ValueError("Reference too near the frame boundary")
                sl=np.s_[y-136:y+136,x-136:x+136]
                patch=native[sl]/divisor[sl]
                box=patch[136-h:136+h,136-h:136+h]
                level=np.median(patch[::4,::4],axis=(0,1))
                keep=np.max(abs(patch/level-1),axis=2)<.035
                background=np.median(patch[keep],axis=0)
                color=100*(box.mean(axis=(0,1))/background-1)
                records.append(dict(journal=tiles[i]['id'],tile=i,region=r.region,frame=index+1,
                                    clipped_fraction=np.mean(native[y-h:y+h,x-h:x+h]==255),
                                    **dict(zip('RGB',color))))
    save_csv(out/'native.csv',records)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step',choices=['prepare','search','evaluate','all'])
    parser.add_argument('--root',type=Path,default=Path('../lab-data'))
    parser.add_argument('--work',type=Path,default=Path('.local/field20'))
    parser.add_argument('--out',type=Path,default=Path('results/chip20'))
    parser.add_argument('--handoff',type=Path,default=Path('.local/handoff20'))
    args=parser.parse_args()
    folder,tiles,matrix,xy=archive(args.root)
    out,work=args.out,args.work
    cv2.setNumThreads(1)
    if args.step in ('prepare','all'):
        cache(args.root,work)
        validate(work,xy,out)
        response(args.root,out,args.handoff)
        paired_controls(args.root,work,out)
    if args.step in ('search','all'):
        scan(args.root,work,out)
        rank(out,work,xy)
        overview(work,out,registered(folder,matrix)[1])
    if args.step in ('evaluate','all'):
        review(args.root,work,out)
        native_repeat(folder,tiles,work,out)
        validation_extra(work,out,folder,matrix,xy)
        followup(work,out,folder,tiles,matrix)
        panel(work,out,folder,tiles,matrix)


if __name__=='__main__':
    main()
