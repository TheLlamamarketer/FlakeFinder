from pathlib import Path
import cv2
import numpy as np
import tifffile as tf
import json
from scipy.spatial import cKDTree


def compare(root, cache, out):
    """Same-flake comparison, in registered one-eighth scale mosaic coordinates."""
    import matplotlib.pyplot as plt
    sources=[(next(root.glob('*20x.ome.tif')),3),
             (next((root/'Compact corrected').glob('*20x*review*.tif')),2),
             (next(cache.glob('*20x*rings.ome.tif')),2)]
    source=np.load(cache/'ring.npz')
    box=np.s_[3958:4278,2942:3282]
    c=source['centers']-[2942*8,3958*8]
    profile=correction((320,340),c,source['flat'],8)
    # Keep a fixed quiet window bounded well inside the illustrated oxide.
    sl=np.s_[62:244,68:229]
    def band(im):
        return (cv2.GaussianBlur(im,(0,0),2)-cv2.GaussianBlur(im,(0,0),15))[sl]
    field=band(profile)
    fig,axes=plt.subplots(1,3,figsize=(12,4),layout='constrained')
    for ax,(file,n),title in zip(axes,sources,['Original 20x','First review copy','Sensor-ring correction']):
        with tf.TiffFile(file) as t:
            a=t.series[0].levels[n].asarray(maxworkers=5)[box].astype('float32')
            print(file.name,t.series[0].shape)
        s=band(a)
        # Include a fitted constant, so a change in mean does not count as ring removal.
        x=field-field.mean((0,1))
        strength=(s*x).sum((0,1))/(x**2).sum((0,1))
        view=cv2.GaussianBlur(a,(0,0),1.2)
        center=np.median(view[sl],axis=(0,1))
        print('response',strength.round(3),'rms',s.std((0,1)).round(3))
        ax.imshow(np.clip(.47+.1*(view-center),0,1))
        ax.set_title(title);ax.axis('off')
    fig.supxlabel('Same bare patch and color scale. Background deviations amplified 25x for inspection.')
    fig.savefig(out/'same-patch.png',dpi=151)
    plt.close(fig)


def model(root, cache, *, review=False):
    src=next((root/"Mosaics").glob("*20x.ome.tif"))
    cx=geometry(src)
    if review:
        src=next((src.parent/"Compact corrected").glob("*20x*rings.ome.tif"))

    with tf.TiffFile(src) as t:
        img=t.series[0].levels[1 if review else 2].asarray(maxworkers=5)
    y,x=np.mgrid[-1056:1056:4,-1472:1472:4].astype(np.float32)
    def sample(i):
        u,v=(cx[i]/4-.5).astype('float32')
        return cv2.remap(img,u+x/4,v+y/4,cv2.INTER_LINEAR)
    center=np.array([100,95,85],dtype=np.float32)
    ids=[i for i in range(len(cx)) if i%5!=3 and (np.max(abs(sample(i)[::5,::5]-center),axis=2)<12).mean()>.95]
    print('train',len(ids))
    batch=np.stack([sample(i) for i in ids])
    # Zero-centered sensor residuals, not an absolute oxide color reference.
    residual=[]
    for channel in range(3):
        data=batch[...,channel].astype(np.float32)
        data-=np.median(data[:,::10,::10],axis=(1,2))[:,None,None]
        # Smooth redescending tails using a clipped mean around a median.
        a=np.median(data,axis=0)
        data-=a
        np.clip(data,-2,2,out=data)
        residual.append(a+data.mean(0))
        del data
    med=np.stack(residual,axis=2)
    med-=np.median(med,axis=(0,1))
    s=cv2.GaussianBlur(med,(0,0),1.2)
    cache.mkdir(exist_ok=True,parents=True)
    np.savez(cache/'ring.npz',centers=cx,flat=s)
    print('limits',np.percentile(s,[3,97],axis=(0,1)))
    cv2.imwrite(str(cache/'pattern.png'),np.clip(125+s[...,::-1]*40,0,255).astype('uint8'))


def geometry(src):
    meta=json.loads(next(src.parent.parent.glob("**/*20x.ome.json")).read_bytes())
    reg=json.loads(next(Path('results').glob("**/mosaic20-registration/registration.json")).read_bytes())
    return (np.array(reg['registered_centers_mm'])*1000-meta['top_left_stage_xy_um'])*[1,-1]/meta['um_per_pixel']


def correction(shape, centers, flat, factor):
    # Compute field membership on the real registered mosaic, in native coordinates.
    h,w=shape[:2]
    tree=cKDTree(centers)
    X,Y=np.meshgrid((np.arange(w,dtype=np.float32)+.5)*factor-.5,(np.arange(h,dtype=np.float32)+.5)*factor-.5)
    _,idx=tree.query(np.stack([X,Y],axis=-1),workers=6)
    u=centers[:,0].astype('float32')[idx]
    v=centers[:,1].astype('float32')[idx]
    return cv2.remap(flat,(X-u)/4+flat.shape[1]/2,(Y-v)/4+flat.shape[0]/2,
                     cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)


def build(source, dest, cache):
    from tools.lab.mosaic_review_copy import estimate
    from xml.etree import ElementTree
    dest.parent.mkdir(parents=True,exist_ok=True)
    part=dest.with_suffix(".partial")
    if part.exists() or dest.exists():
        raise FileExistsError(dest)
    d=np.load(cache/"ring.npz")
    with tf.TiffFile(source) as tif:
        doc=ElementTree.fromstring(tif.ome_metadata).find(".//{*}Pixels")
        sx,sy=[2*float(doc.attrib["PhysicalSize"+c]) for c in "XY"]
        levels=tif.series[0].levels
        preview=levels[3].asarray(maxworkers=5).astype("float32")
        preview-=correction(preview.shape,d["centers"],d["flat"],8)
        gain,_=estimate(preview)
        del preview
        meta=dict(axes="YXS",PhysicalSizeX=sx,PhysicalSizeY=sy,PhysicalSizeXUnit=chr(181)+"m",
                  PhysicalSizeYUnit=chr(181)+"m",Name="20x substrate / ring correction",
                  Description="Review only. 2x binning. Registered per-channel sensor residual and slow oxide compensation.")
        rng=np.random.default_rng(20261202)
        with tf.TiffWriter(part,ome=True,bigtiff=True) as wr:
            for k,level in enumerate(levels[1:]):
                im=level.asarray(maxworkers=6)
                h,w=im.shape[:2]
                for y in range(0,h,384):
                    patch=im[y:y+384]
                    scale=2**(k+1)
                    centers=d["centers"]-[0,y*scale]
                    # Sensor model is smooth, so only query nearest fields at coarse resolution.
                    f=max(4,scale)
                    sample=correction((int(np.ceil(len(patch)*scale/f)),int(np.ceil(w*scale/f))),centers,d["flat"],f)
                    bias=cv2.resize(sample,(w,len(patch)))
                    u,v=np.meshgrid((np.arange(w,dtype=np.float32)+.5)*scale/8-.5,
                                    (np.arange(y,y+len(patch),dtype=np.float32)+.5)*scale/8-.5)
                    g=cv2.remap(gain,u,v,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
                    # Preserve highlights and unmeasured black margins. Dither sub-DN corrections.
                    corrected=(patch-bias)*g
                    change=np.clip((np.min(patch,axis=2).astype("float32")-12)/32,0,1)
                    change*=np.clip((255.-np.max(patch,axis=2))/50,0,1)
                    value=patch+(corrected-patch)*change[...,None]
                    patch[:]=np.clip(np.floor(value+rng.random(change.shape,dtype=np.float32)[...,None]),0,255).astype('uint8')
                wr.write(im,photometric='rgb',tile=(512,512),compression='deflate',compressionargs=dict(level=2),
                         predictor=2,maxworkers=6,subifds=len(levels)-2 if k==0 else None,
                         subfiletype=1 if k else 0,metadata=meta if not k else None,
                         resolution=(1e4/(sx*2**k),1e4/(sy*2**k)),resolutionunit='CENTIMETER')
                del im
                print('zoom',k,flush=True)
        with tf.TiffFile(part) as updated:
            assert updated.is_ome and [l.shape for l in updated.series[0].levels]==[l.shape for l in levels[1:]]
            for level in updated.series[0].levels:
                page=level.pages[0]
                for i in (0,len(page.dataoffsets)//2,len(page.dataoffsets)-1):
                    updated.filehandle.seek(page.dataoffsets[i])
                    assert page.decode(updated.filehandle.read(page.databytecounts[i]),i)[0].shape==(1,512,512,3)
    part.rename(dest)


if __name__=="__main__":
    root=Path("../lab-data/2026-12-02")
    cache=Path(".local/field20")
    model(root,cache)
    src=next((root/"Mosaics").glob("*20x.ome.tif"))
    build(src,cache/src.name.replace(".ome.tif","-rings.ome.tif"),cache)
    compare(src.parent,cache,Path("results/chip20"))
