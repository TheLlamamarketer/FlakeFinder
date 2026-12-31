"""Compact OME review copies of the Dec 2 oxide chip. Never overwrite source files."""
import argparse
from pathlib import Path
import json
from time import perf_counter
from xml.etree import ElementTree

import cv2
import numpy as np
from flakefinder.imaging.display_rgb import quantize_rgb
import tifffile


def estimate(rgb):
    """Estimate a smooth scene background on the 1:8 preview, excluding colored debris."""
    rgb=rgb.astype(np.float32)
    center=np.median(rgb[::5,::5],axis=(0,1))
    ratio=rgb/center
    mask=(np.max(abs(ratio-1),axis=2)<.16)
    sample=mask & (np.max(abs(rgb-cv2.blur(rgb,(3,3))),axis=2)<2.5)
    def blur(a,sigma):
        return cv2.GaussianBlur(a,(0,0),sigma)
    # Anchor in peaks of the most common substrate population of this objective.
    level=np.median(rgb[::4,::4][sample[::4,::4]],axis=0)
    background=level
    for radius,cutoff in [(21,.12),(12,.045),(12,.03)]:
        use=(sample & (np.max(abs(rgb/background-1),axis=2)<cutoff)).astype(np.float32)
        weight=blur(use,radius)
        average=blur(rgb*use[...,None],radius)/np.maximum(.01,weight[...,None])
        background=np.where((weight>.10)[...,None],average,background)
    factor=np.clip(level/background,.85,1.15)
    gain=1+(factor-1)*np.clip((weight-.15)/.45,0,1)[...,None]
    return gain.astype(np.float32),sample


def export(source, dest):
    start=perf_counter()
    if dest.exists():
        raise FileExistsError(dest)
    tmp=dest.with_suffix('.partial')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tifffile.TiffFile(source) as tif:
        levels=tif.series[0].levels
        meta=ElementTree.fromstring(tif.ome_metadata).find('.//{*}Pixels')
        preview=levels[3].asarray(maxworkers=4)
        gain,sample=estimate(preview)
        del preview
        h,w=levels[1].shape[:2]
        sx,sy=[float(meta.attrib['PhysicalSize'+c])*2 for c in "XY"]
        description=dict(axes='YXS',PhysicalSizeX=sx,PhysicalSizeY=sy,
                         PhysicalSizeXUnit=chr(181)+'m',PhysicalSizeYUnit=chr(181)+'m',
                         Name=source.stem+' / corrected review',
                         Description="2x downsampled review. Local oxide normalization in camera RGB. Quantify on original frames.")
        with tifffile.TiffWriter(tmp,ome=True,bigtiff=True) as writer:
            for k,series in enumerate(levels[1:]):
                im=series.asarray(maxworkers=6)
                height,width=im.shape[:2]
                for y in range(0,height,384):
                    # Resample the same field on each pyramid grid, in bounded strips.
                    u,v=np.meshgrid((np.arange(width,dtype=np.float32)+.5)*gain.shape[1]/width-.5,
                                    (np.arange(y,min(y+384,height),dtype=np.float32)+.5)*gain.shape[0]/height-.5)
                    g=cv2.remap(gain,u,v,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
                    crop=im[y:y+384]
                    limited=np.minimum(g,255/np.maximum(crop,1))
                    crop[:]=quantize_rgb(crop*limited, origin=(0,y))
                writer.write(im,photometric='rgb',tile=(512,512),compression='deflate',
                             compressionargs={'level':2},predictor=2,maxworkers=6,
                             subifds=len(levels)-2 if k==0 else None,subfiletype=1 if k else 0,
                             metadata=description if k==0 else None,
                             resolution=(1e4/(sx*2**k),1e4/(sy*2**k)),resolutionunit='CENTIMETER')
                del im
                print(source.name,k,round(perf_counter()-start),flush=True)
        with tifffile.TiffFile(tmp) as check:
            series=check.series[0]
            assert check.is_ome and len(series.levels)==len(levels)-1 and series.shape==(h,w,3)
            doc=ElementTree.fromstring(check.ome_metadata).find('.//{*}Pixels')
            assert float(doc.attrib['PhysicalSizeX'])==sx and float(doc.attrib['PhysicalSizeY'])==sy
            for level in series.levels:
                page=level.pages[0]
                for i in [0,len(page.dataoffsets)//2,len(page.dataoffsets)-1]:
                    check.filehandle.seek(page.dataoffsets[i])
                    tile=page.decode(check.filehandle.read(page.databytecounts[i]),i)[0]
                    assert tile.shape==(1,512,512,3)
            before=levels[3].asarray().astype(np.float32)
            after=series.levels[2].asarray().astype(np.float32)
            def stats(a):
                samples=a[::3,::3][sample[::3,::3]]
                return np.round(np.percentile(abs(100*(samples/np.median(samples,axis=0)-1)),68.27,axis=0),3).tolist()
            print(source.name,stats(before),stats(after),tmp.stat().st_size,flush=True)
    tmp.rename(dest)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    for path in sorted(args.folder.glob('*.ome.tif'),key=lambda p:p.stat().st_size):
        dest=args.out/path.name.replace('.ome.tif','-review.ome.tif')
        if not dest.exists():
            export(path,dest)


if __name__=='__main__':
    main()

