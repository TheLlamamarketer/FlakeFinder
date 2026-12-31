"""Compare repeatable sensor shading in the December 2 preview and search paths."""
from pathlib import Path

import cv2
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from tools.lab import chip20


def measure(folder, work, out):
    old = cv2.resize(np.load(folder.parent/'mosaic20-review/flatfield-gain.npy'), (180,128))
    field = chip20.field_map(work,out)
    groups = {name: [] for name in ('Original','Archive correction','20x RGB field','Detector background')}
    for i in pd.read_csv(out/'local.csv').tile:
        image = chip20.load(work,i).astype('float32') / 8
        grid = cv2.resize(image,(180,128),interpolation=cv2.INTER_AREA)
        mask = chip20.oxide(grid) & (np.max(abs(grid-cv2.GaussianBlur(grid,(5,5),1)),axis=2)<2)
        ref, _ = chip20.local_field(image,field)
        for group, values in zip(groups.values(), (grid, grid*old[...,None], grid/field, grid/field/ref)):
            clean = np.where(mask[...,None],values,np.nan)
            group.append(100*(clean/np.nanmedian(clean[::3,::3],axis=(0,1))-1))
    return groups


def main():
    folder,*_ = chip20.archive('../lab-data')
    work, out = Path('.local/field20'), Path('results/chip20')
    groups = measure(folder,work,out)
    fig,axes = plt.subplots(1,len(groups),figsize=(12,2.7),layout="constrained")
    rows = []
    for ax,(method,tiles) in zip(axes,groups.items()):
        fixed = np.nanmedian(np.stack(tiles),axis=0)
        err = np.nanpercentile(abs(fixed),95,axis=(0,1))
        chromatic = np.nanpercentile(abs(fixed[...,1]-fixed[...,0]),95)
        rows.append(dict(method=method,**dict(zip("RGB",err)),RG=chromatic))
        plot = ax.imshow(fixed.mean(axis=2),cmap="RdBu_r",vmin=-3,vmax=3)
        ax.axis('off')
        ax.set_title(method)
        ax.text(.5,-.06,'RGB P95: '+' / '.join(f'{v:.2f}' for v in err)+'%',
                transform=ax.transAxes,ha='center',fontsize=8)
    fig.colorbar(plot,ax=axes,label='Repeatable background (%)',shrink=.75)
    fig.savefig(out/'bands.png',dpi=150)
    chip20.save_csv(out/'bands.csv',rows)


if __name__ == '__main__':
    main()

