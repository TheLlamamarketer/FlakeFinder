"""RGB image discovery in camera order. All contrast thresholds are percentage points."""
from dataclasses import dataclass, field
from typing import Protocol

import cv2
import numpy as np


@dataclass(frozen=True)
class Profile:
    material: str = "unknown"
    substrate: str = "unknown"
    thickness_nm: float | None = None
    acquisition: dict = field(default_factory=dict)
    references: dict = field(default_factory=dict)
    aperture_mm: float | None = None
    flat: str | None = None
    substrate_rgb: list | None = None
    binning: int = 1
    length: float = 5
    width: float = 0
    extended: bool = False
    diameter: float = 0
    area: float = 0
    threshold: float = 4
    tolerance: float = 12**.5
    opening: int = 3
    min_pixels: int = 5
    core_pixels: int = 1
    sigma: float = 1
    pixel_to_stage_um: list | None = None

    def __post_init__(self):
        if not isinstance(self.binning,int) or self.min_pixels<1 or self.core_pixels<1:
            raise ValueError('Check pixel counts and binning')
        if self.binning < 1 or self.opening < 1 or self.opening%2 != 1 or self.sigma <= 0:
            raise ValueError("Check binning, odd opening and smoothing")
        for value in (self.length,self.width,self.diameter,self.area,self.threshold,self.tolerance):
            if not np.isfinite(value) or value < 0:
                raise ValueError("Expected finite nonnegative thresholds")
        for rgb in self.references.values():
            if np.shape(rgb)!=(3,) or not np.isfinite(rgb).all():
                raise ValueError("Expected RGB contrast triples")

    def compatible(self, recorded):
        required = {'objective','scene','exposure_us','gain','white_balance_rgb','illumination','processing'}
        return (self.aperture_mm is None or recorded.get('aperture_mm')==self.aperture_mm) and required <= self.acquisition.keys() and all(
            v is not None and recorded.get(k)==v for k,v in self.acquisition.items())


class Detector(Protocol):
    def __call__(self, rgb, profile, matrix, calibrated, gain=None): ...


def contrast(rgb, profile, gain=None):
    """Robust, support-weighted substrate smoothing with iterative deposit exclusion."""
    h,w=rgb.shape[:2]
    grid=(max(1,w//8),max(1,h//8))
    coarse=cv2.resize(rgb,grid,interpolation=cv2.INTER_AREA)
    if gain is not None:
        gain=cv2.resize(gain,grid,interpolation=cv2.INTER_AREA)
        if gain.ndim==2:
            gain=gain[...,None]
        coarse=coarse/gain
    anchor=np.asarray(profile.substrate_rgb,np.float32) if profile.substrate_rgb else np.median(
        coarse.reshape(-1,3),axis=0)
    valid=np.max(abs(coarse/np.maximum(anchor,1)-1),axis=2)<.20
    if valid.sum()>100:
        anchor=np.median(coarse[valid][::7],axis=0)
    ref=np.broadcast_to(np.maximum(anchor,1),coarse.shape)
    for width,cutoff in [(7,.05),(4,.027),(4,.018)]:
        use=(valid & (np.max(abs(coarse/ref-1),axis=2)<cutoff)).astype(np.float32)
        support=cv2.GaussianBlur(use,(0,0),width)
        mean=cv2.GaussianBlur(coarse*use[...,None],(0,0),width)
        ref=np.where((support>.18)[...,None],mean/np.maximum(support[...,None],.01),ref)
    background=cv2.resize(ref if gain is None else ref*gain,(w,h))
    return 100*(rgb/np.maximum(background,1e-5)-1),cv2.resize(support,(w,h))


def regions(rgb, profile, matrix, calibrated, gain=None):
    delta,support=contrast(rgb.astype(np.float32,copy=False),profile,gain)
    smooth=cv2.GaussianBlur(delta,(0,0),profile.sigma)
    names=list(profile.references) if calibrated else []
    prototypes=np.float32([[0,0,0],*[profile.references[k] for k in names]])
    dist=np.stack([cv2.transform((smooth-v)**2,np.ones((1,3),np.float32)) for v in prototypes],axis=2)
    if names:
        labels=dist.argmin(axis=2).astype(np.int32)
        labels[dist.min(axis=2)>profile.tolerance**2]=0
    else:
        # Keep adjacent positive and negative contrast regions separate.
        labels=np.where(dist[:,:,0]>=profile.threshold**2,1+np.argmax(
            np.concatenate([smooth,-smooth],axis=2),axis=2),0)
    labels[support<.3]=0
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(profile.opening,)*2)
    scale=np.sqrt(abs(np.linalg.det(matrix)))*profile.binning
    result=[]
    for label in np.unique(labels[labels>0]):
        binary=cv2.morphologyEx(np.uint8(labels==label),cv2.MORPH_OPEN,kernel)
        _,ids,stats,_=cv2.connectedComponentsWithStats(binary)
        for k in np.flatnonzero(stats[1:,4]>=profile.min_pixels)+1:
            x,y,w,h,n=map(int,stats[k])
            sl=np.s_[y:y+h,x:x+w]
            mask=np.uint8(ids[sl]==k)
            inside=cv2.distanceTransform(np.pad(mask,1),cv2.DIST_L2,5)[1:-1,1:-1]
            iy,ix=np.unravel_index(inside.argmax(),inside.shape)
            pts=cv2.findNonZero(mask).reshape(-1,2)
            physical=pts.astype('float32')@np.float32(matrix).T*profile.binning
            length,width=sorted(cv2.minAreaRect(physical)[1],reverse=True)
            sizes=dict(length_um=float(length),width_um=float(width),area_um2=float(n*scale**2),
                       diameter_um=float(2*inside.max()*scale))
            reasons=[key for key,v in sizes.items() if v<getattr(profile,key.split('_')[0])]
            if profile.extended and sizes['diameter_um']<5 and (
                    sizes['diameter_um']<2.4 or sizes['length_um']<5 or sizes['area_um2']<25):
                reasons.append('insufficient extended support')
            core=inside>1.5
            values=smooth[sl][core]
            if len(values)<profile.core_pixels:
                reasons.append("insufficient interior")
            if not len(values):
                values=smooth[sl][mask>0]
            color=np.median(values,axis=0)
            scatter=float(np.median(np.linalg.norm(values-color,axis=1)))
            d=np.linalg.norm(prototypes-color,axis=1)
            known=bool(names and d.argmin()==label and d[label]<=profile.tolerance)
            confidence=max(0.,1-float(d[label])/profile.tolerance) if known and profile.tolerance else 0.
            if names and (not known or scatter>2.3):
                reasons.append("inconsistent interior")
            b=profile.binning
            row=dict(x_px=(x+int(ix)+.5)*b-.5,y_px=(y+int(iy)+.5)*b-.5,
                     layer=names[label-1] if known else ('unknown' if names else 'unsupported'),
                     material=profile.material if known else 'unknown',confirmation=None,
                     confidence=confidence,contrast_rgb=color.tolist(),spread_pp=scatter,
                     score=float(np.sqrt(n)*scale/(1+scatter)*(1+confidence)),
                     reasons=reasons,**sizes)
            result.append((row,pts+[x,y]))
    return result, float(np.mean(support>=.3))


def edges(rgb, profile, matrix, calibrated, gain=None):
    """Uncalibrated darkfield edge proposals. Never classify edge signal as thickness."""
    from dataclasses import replace
    gray=cv2.cvtColor(rgb.astype(np.float32,copy=False),cv2.COLOR_RGB2GRAY)
    gradient=cv2.magnitude(cv2.Sobel(gray,cv2.CV_32F,1,0),cv2.Sobel(gray,cv2.CV_32F,0,1))
    med=np.median(gradient)
    noise=max(1.,np.median(abs(gradient-med))*1.4826)
    signal=np.clip((gradient-med)/noise,0,20)
    # Embed the local edge signal on a neutral baseline for shared geometry extraction.
    proposals=np.repeat((100+signal*2)[...,None],3,axis=2)
    result,support=regions(proposals,replace(profile,references={},substrate_rgb=None),matrix,False)
    for row,pts in result:
        row['edge_score']=row['contrast_rgb'][0]
        row['contrast_rgb']=None
        row['layer']='unsupported'
    return result,support
