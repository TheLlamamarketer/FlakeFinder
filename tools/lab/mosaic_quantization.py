"""Test the old 20x mosaic residual against one-DN rounding of a smooth gain."""
from pathlib import Path
import cv2
import numpy as np
from tools.lab import chip20
from tools.lab.mosaic_rings import model

def main():
    import matplotlib.pyplot as plt
    work=Path('.local/field20')
    out=Path('results/chip20')
    folder,tiles,matrix,_=chip20.archive('../lab-data')
    gain=np.load(folder.parent/'dither20-reviewed/full-gain.npy')
    field=cv2.resize(gain,(180,128),interpolation=cv2.INTER_AREA)
    images=chip20.blocks(work,len(tiles))
    train=np.stack([a for i,a in enumerate(images) if i%5==3 and chip20.oxide(a).mean()>.97])
    # Infer whole-number display levels from the archived frames alone.
    dn=np.rint(np.median(np.stack([np.median(t[::5,::5],axis=(0,1)) for t in train]),axis=0))
    def stack(arr):
        z=arr-np.median(arr[:,::4,::4],axis=(1,2),keepdims=True)
        mid=np.median(z,axis=0)
        return mid+np.clip(z-mid,-1.5,1.5).mean(0)
    raw=stack(train)
    floating=stack(train*field[...,None])
    mapped=field[...,None]*dn
    predicted=np.rint(mapped)-mapped
    yy,xx=np.mgrid[8:2048:16,8:2880:16].astype('float32')
    transform=matrix/np.linalg.norm(matrix[:,0])
    transform[1]*=-1
    pos=np.stack([xx-1439.5,yy-1023.5],axis=2)@transform.T
    u,v=np.moveaxis((pos/4+[368,264]).astype('float32'),-1,0)
    def sensor(path):
        return cv2.remap(np.load(path)['flat'],u,v,cv2.INTER_LINEAR)
    def band(img):
        return (img-cv2.GaussianBlur(img,(0,0),6))[18:-18,24:-24]
    old=sensor(work/'ring.npz')
    other=work/'diagnostic'
    model_for_copy=other/'ring.npz'
    if not model_for_copy.exists():
        raise FileNotFoundError(model_for_copy)
    fig,axes=plt.subplots(1,5,figsize=(14,3),layout='constrained')
    results=[]
    for ax,(name,img) in zip(axes,[('Camera pairs',raw),('Float gain',floating),
                              ('Predicted rounding',predicted),('Old OME',old),('Ring-corrected OME',sensor(model_for_copy))]):
        y=band(img)
        x=band(predicted)
        cors=[float(np.corrcoef(y[...,k].ravel(),x[...,k].ravel())[0,1]) for k in range(3)]
        print(name,dn,np.round(cors,3))
        results.append(dict(stage=name,**dict(zip("RGB",cors))))
        ax.imshow(np.clip(.5+cv2.GaussianBlur(y,(0,0),.55)*.65,0,1))
        ax.axis('off')
        ax.set_title(name)
        ax.set_xlabel(name)
    fig.supxlabel('Sensor coordinates | same spatial filter and stretch | +/-0.77 code values')
    fig.savefig(out/'quantization.png',dpi=150)
    chip20.save_csv(out/'quantization.csv',results)


if __name__=="__main__":
    main()
