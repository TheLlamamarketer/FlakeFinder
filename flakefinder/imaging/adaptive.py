"""Device-free focus decisions. One surface instance per mounting, objective and direction."""
import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial import Delaunay
from .focus import estimate_focus, score
from .focus_evaluation import measures


class Surface:
    def __init__(self, height, method="local", neighbors=8):
        if not np.isfinite(height) or neighbors<3 or method not in ('local','global','constant','triangle'):
            raise ValueError("Check seed, method and neighborhood")
        self.height,self.method,self.neighbors=height,method,neighbors
        self.history=[]

    def observe(self,x,y,result):
        if result.get("accepted") is True and np.isfinite([x,y,result["z_um"]]).all():
            self.history.append((x,y,result["z_um"]))

    def predict(self,x,y):
        from flakefinder.calibration.surface_models import triangle_interpolator
        if not np.isfinite([x,y]).all():
            raise ValueError("Invalid position")
        a=np.array(self.history,float).reshape(-1,3)
        distances=np.linalg.norm(a[:,:2]-[x,y],axis=1)
        order=np.argsort(distances)
        if self.method=="local":
            order=order[:self.neighbors]
        xy=a[order,:2]-[x,y]
        report=dict(z_um=self.height,anchors=order.tolist(),nearest_mm=float(distances.min()) if len(a) else None,
                    extrapolation=True,uncertainty_um=None,reason=None,method=self.method)
        if self.method=="constant":
            return dict(report,anchors=[],reason="fixed seed")
        if len(xy)<3 or np.linalg.matrix_rank(xy-xy.mean(axis=0))<2:
            return dict(report,reason="need three non-collinear anchors",z_um=float(a[order[0],2]) if len(a) else self.height)
        outside=Delaunay(xy).find_simplex([0.,0.])<0
        report['extrapolation']=bool(outside)
        heights=a[order,2]
        if self.method=="triangle":
            if outside:
                return dict(report,z_um=None,reason="outside triangulation")
            return dict(report,z_um=triangle_interpolator(xy,heights)([0.,0.]))
        design=np.c_[xy,np.ones(len(xy))]
        weights=1/np.maximum(distances[order],.01) if self.method=="local" else np.ones(len(xy))
        initial=np.linalg.lstsq(design,heights,rcond=None)[0]
        fit=least_squares(lambda p:(design@p-heights)*np.sqrt(weights/weights.mean()),initial,loss='soft_l1')
        return dict(report,z_um=float(fit.x[2]),training_rms_um=float(np.mean((design@fit.x-heights)**2)**.5))


def quality(image,metric='log1',boundary=None):
    if image is None or min(image.shape[:2])<12 or not np.isfinite(image).all():
        return None,'missing or invalid pixels'
    ceiling=np.iinfo(image.dtype).max if image.dtype.kind=='u' else 255
    if np.mean(image>=ceiling)>.1:
        return None,'saturation'
    if metric=='edge':
        from flakefinder.analysis.flake_focus_metrics import edge_profile
        widths,_,_=edge_profile(image,boundary)
        valid=[v for v in widths if v]
        return (1/float(np.median(valid)),None) if valid else (None,'no resolved edge')
    def single(tile):
        if callable(metric):
            return metric(tile)
        if metric in ('log1','log2','log4'):
            from .log_backends import grayscale_energy
            from .images import gray
            return grayscale_energy(gray(tile),int(metric[-1]))
        if metric in ('fft','R','G','B','regional_median'):
            return dict(measures(tile))[metric]
        return score(tile,metric)
    tiles=[t for band in np.array_split(image,3) for t in np.array_split(band,3)]
    use=[t for t in tiles if np.std(t.astype(float).mean(axis=2) if t.ndim==3 else t)>=1
         and (t>=ceiling).mean()<.02]
    if len(use)<2:
        return None,'weak texture or isolated feature'
    values=[single(tile) for tile in use]
    if not np.isfinite(values).all():
        return None,'invalid score'
    return float(np.median(values)),None


def decide(samples,reverse_peak=None,tolerance=.5):
    good=[(z,s) for z,s,*_ in samples if s is not None and np.isfinite([z,s]).all()]
    out=dict(samples=samples,images=len(samples),accepted=False,z_um=None,flags=[],
             prominence=None, competing_peaks=[],calibrated=False)
    if good:
        positions,scores=map(np.asarray,zip(*sorted(good)))
        out['prominence']=float(np.ptp(scores)/max(scores.max(),1e-20))
        out['competing_peaks']=[float(positions[i]) for i in range(1,len(scores)-1)
                if scores[i]>=scores[i-1] and scores[i]>scores[i+1] and i!=scores.argmax()]
    if not good:
        return dict(out,flags=['unusable'])
    z,v=np.array(sorted(good)).T
    if len(np.unique(z))<3:
        return dict(out,flags=['insufficient positions'])
    if len(z)==3:
        prom=float(np.ptp(v)/max(v.max(),1e-20))
        out.update(prominence=prom,z_um=float(z[1]))
        if v[1]<=max(v[0],v[2]) or prom<.08:
            out['flags'].append('weak or boundary peak')
        else:
            out['accepted']=True
    else:
        out.update(estimate_focus(z,v))
    if out.get('accepted') and any(v is None for _,v,*_ in samples):
        out['accepted']=False
        out['flags'].append('missing or unusable measurement')
    if reverse_peak is not None and out['z_um'] is not None and abs(reverse_peak-out['z_um'])>tolerance:
        out.update(accepted=False)
        out['flags'].append('direction disagreement')
    return out


def autofocus(read, surface, xy, bounds, *, mode='fast', step=.5, metric='log1',
              current=None, boundary=None, reverse_peak=None, scorer=quality, recovery_steps=4):
    """read(requested_um) returns (actual_um, pixels), or None for absent measurements."""
    prediction=surface.predict(*xy)
    center=prediction['z_um']
    if mode=='predict':
        return dict(prediction=prediction,accepted=False,images=0)
    lo,hi=bounds
    if not 3<=recovery_steps<=32 or step<=0 or not np.isfinite([lo,hi,step]).all() or lo>=hi:
        raise ValueError('Invalid focus window')
    if mode=='assess':
        if current is None or not lo<=current<=hi:
            raise ValueError("Provide current measured Z within bounds")
        targets=[current]
    elif mode=='diagnostic':
        targets=np.arange(lo,hi+step*.001,step)
    elif mode in ('fast','recover') and center is not None:
        targets=center+step*np.arange(-2,3)
    else:
        raise ValueError('Choose a supported mode and starting height')
    samples=[]
    def visit(targets):
        for target in targets:
            if target is None or not lo<=target<=hi:
                continue
            data=read(float(target))
            if data is None:
                samples.append((float(target),None,'unrecorded'))
                continue
            actual,image=data
            if not lo<=actual<=hi:
                raise ValueError('Readback outside focus bounds')
            value,reason=scorer(image,metric,boundary)
            samples.append((actual,value,reason))
        result=decide(samples,reverse_peak)
        return result
    from time import perf_counter
    started=perf_counter()
    result=visit(targets)
    if mode=='recover' and not result['accepted']:
        result=visit(center+step*np.r_[np.arange(-recovery_steps,-2),np.arange(3,recovery_steps+1)])
    result['seconds']=perf_counter()-started
    result['attempted']=len(samples)
    result['images']=sum(len(s)<3 or s[-1]!='unrecorded' for s in samples)
    if mode!='assess':
        surface.observe(*xy,result)
    return dict(result,prediction=prediction,metric=getattr(metric,'__name__',str(metric)),
                usable=any(value is not None for _,value,*_ in samples))
