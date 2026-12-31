"""Dec 2 wafer-scene and Dec 4 Linear blank controls, in native sensor coordinates."""
from pathlib import Path
import json
import cv2
import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d
from tools.lab import chip20
from flakefinder.imaging.images import read_image


def substrate(path):
    doc=json.loads(path.read_bytes())
    views=[]
    for site in doc['sites']:
        acc=np.zeros((256,360,3),np.float32)
        for name in site['images']:
            im=read_image(path.parent/name)
            acc+=cv2.resize(im.astype(np.float32),(360,256),interpolation=cv2.INTER_AREA)
        views.append(acc/len(site['images']))
    return np.stack(views)


def main(root,work,out):
    import matplotlib.pyplot as plt
    folder,tiles,matrix,xy=chip20.archive(root)
    field=cv2.resize(np.load(folder.parent/'dither20-reviewed/full-gain.npy'),(360,256),interpolation=cv2.INTER_AREA)
    old=substrate(folder.parent/'dither20/quiet-substrate/manifest.json')
    linear=substrate(next((root/'2026-12-04').glob("**/linear20-flatfield*/independent/manifest.json")))
    # Locate the center only from the gain surface, without inspecting the processed TIFF.
    yy,xx=np.mgrid[4:2048:8,4:2880:8].astype(np.float32)
    y0,x0=np.where(field<=np.percentile(field,1))
    ox,oy=float(np.mean(xx[y0,x0])),float(np.mean(yy[y0,x0]))
    rr=np.hypot(xx-ox,yy-oy)
    rot=matrix/np.linalg.norm(matrix[:,0])
    rot[1]*=-1
    pos=np.stack([xx-1439.5,yy-1023.5],axis=2)@rot.T
    u,v=np.moveaxis((pos/4+[368,264]).astype('float32'),-1,0)
    def sensor(path):
        return cv2.remap(np.load(path)['flat'],u,v,cv2.INTER_LINEAR)
    def robust(stack):
        centered=stack-np.median(stack[:,::4,::4],axis=(1,2),keepdims=True)
        mid=np.median(centered,axis=0)
        return mid+np.clip(centered-mid,-1.5,1.5).mean(0)
    # Use the exposure-matched substrate level from control scans, without fitting radii.
    dn=np.rint(np.median(old[:,::6,::6],axis=(0,1,2)))
    value=field[...,None]*dn
    maps=dict(wafer=robust(old),linear=robust(linear),corrected_float=robust(old*field[...,None]),
              rounding=np.rint(value)-value,original_export=sensor(work/'ring.npz'),
              ring_review=sensor(work/'diagnostic/ring.npz'))
    limit=92
    roi=(np.abs(pos[...,0])<975)&(np.abs(pos[...,1])<745)
    bins=np.rint(rr/8).astype(int)
    records=[]
    for tag,arr in maps.items():
        for j,c in enumerate('RGB'):
            x=arr[...,j]
            levels=np.bincount(bins[roi],weights=x[roi])/np.maximum(1,np.bincount(bins[roi]))
            levels=levels[:limit]
            hp=levels-gaussian_filter1d(levels,10)
            for i,(val,d) in enumerate(zip(levels,hp)):
                records.append(dict(step=tag,channel=c,radius_px=8*i,dn=val,band_dn=d))
    table=pd.DataFrame(records)
    table.to_csv(out/'radial.csv',index=False,float_format='%.6f')
    fig,ax=plt.subplots(2,3,figsize=(11,5.5),layout='constrained')
    styles=dict(wafer='Wafer/IC substrate',linear='Linear substrate',corrected_float='Floating gain',
                rounding='Predicted rounding',original_export='Original OME',ring_review='New review')
    for j,c in enumerate('RGB'):
        part=table[table.channel==c]
        for tag,label in styles.items():
            r=part[part.step==tag]
            if tag in ('wafer','linear','corrected_float'):
                ax[0,j].plot(r.radius_px,r.dn,label=label)
            ax[1,j].plot(r.radius_px,r.band_dn,label=label,ls='--' if tag=='rounding' else '-',lw=1.3)
        ax[0,j].set_title(c+' / substrate')
        ax[1,j].set_xlabel('Radius (sensor pixels)')
        for q in ax[:,j]:
            q.axhline(0,color='.55',lw=.6)
            q.grid(alpha=.14)
    ax[0,0].set_ylabel('Change from median (DN)')
    ax[1,0].set_ylabel('Ring-scale residual (DN)')
    ax[0,2].legend(fontsize=7)
    ax[1,2].legend(fontsize=7,ncol=2)
    fig.savefig(out/'radial.png',dpi=165)
    plt.close(fig)
    print('center and control codes',ox,oy,dn)
    print(table.groupby(['step','channel']).band_dn.std().unstack().round(3))
    print(table.pivot(index=['channel','radius_px'],columns='step',values='band_dn').corr().round(2)['rounding'])


if __name__=="__main__":
    main(Path('../lab-data'),Path('.local/field20'),Path('results/chip20-reference'))
