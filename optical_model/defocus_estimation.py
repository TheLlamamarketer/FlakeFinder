"""Interpolated edge-profile library and single-image defocus matching."""

import numpy as np
from scipy.interpolate import PchipInterpolator, interp1d
from scipy.signal import find_peaks


def match_curve(z,scores,noise_dn=None):
    """Apply the shared boundary, ambiguity and interval checks to a Z loss."""
    best = int(np.argmin(scores))
    noise2 = 0. if noise_dn is None else float(np.mean(np.asarray(noise_dn)**2))
    cutoff = scores[best]+max(.10*scores[best],noise2)
    plausible = scores<=cutoff
    alternatives = np.union1d(find_peaks(-scores)[0],[0,len(z)-1])
    ambiguous = any(plausible[i] and abs(z[i]-z[best])>.25
                    and not np.all(plausible[min(i,best):max(i,best)+1]) for i in alternatives)
    flags = []
    if best in (0,len(z)-1):
        flags.append("boundary")
    if ambiguous:
        flags.append("competing_minimum")
    interval = [float(z[plausible][0]),float(z[plausible][-1])]
    if interval[1]-interval[0] > .60:
        flags.append("broad_match")
    return best,dict(z_um=float(z[best]),rms_dn=float(np.sqrt(scores[best])),
                     match_interval_um=interval,accepted=not flags,flags=flags)


class EmpiricalModel:
    def __init__(self, x_px, heights_um, profiles):
        x = np.asarray(x_px,float)
        z = np.asarray(heights_um,float)
        values = np.asarray(profiles,float)
        if (len(z) < 3 or len(x) < 5 or values.ndim != 4 or values.shape[0] != len(z)
                or values.shape[2] != len(x) or np.any(np.diff(x)<=0)
                or not np.isfinite(values).all() or not np.isfinite(z).all()):
            raise ValueError("Expected finite (height, edge, sample, channel) data at three or more heights")
        z,group = np.unique(z,return_inverse=True)
        if len(z) < 3:
            raise ValueError("Need three distinct calibration heights")
        self.x = x
        self.z = z
        average = np.stack([values[group==i].mean(axis=0) for i in range(len(z))])
        self.curve = PchipInterpolator(z,average,axis=0,extrapolate=False)

    def predict(self, heights_um):
        return self.curve(heights_um)

    def estimate(self, observed, *, allow_affine=False, shift_limit_px=1., step_um=.04, noise_dn=None,
                 search_um=None):
        """Fit Z and one common normal shift across the supplied oriented edge profiles."""
        y = np.asarray(observed,float)
        interior = (self.x>=self.x[0]+shift_limit_px)&(self.x<=self.x[-1]-shift_limit_px)
        if shift_limit_px < 0 or step_um <= 0 or np.count_nonzero(interior) < 5:
            raise ValueError("Invalid matching grid or lateral search range")
        span = np.asarray([self.z[0],self.z[-1]])
        if search_um is not None:
            span = np.clip(search_um,*span)
        if span[0] >= span[1]:
            raise ValueError("Search interval must overlap the calibration library")
        z = np.linspace(*span,max(3,int(np.ceil(np.ptp(span)/step_um))+1))
        yhat = self.predict(z)
        if y.shape != yhat.shape[1:] or not np.isfinite(y).all():
            raise ValueError("Observed profiles must match the calibrated edge and channel order")
        x = self.x[interior]
        y = y[:,interior,:].reshape(-1,y.shape[-1])
        shifts = np.linspace(-shift_limit_px,shift_limit_px,9) if shift_limit_px else [0.]
        interp = interp1d(self.x,yhat,axis=2,assume_sorted=True,bounds_error=True)
        losses = []
        for shift in shifts:
            model = interp(x+shift).reshape(len(z),-1,y.shape[-1])
            if allow_affine:
                mean = model.mean(axis=1,keepdims=True)
                centered = model-mean
                y_mean = y.mean(axis=0)
                gain = np.clip(np.sum(centered*(y-y_mean),axis=1)/
                               np.maximum(1e-12,np.sum(centered**2,axis=1)),.15,8.)
                model = centered*gain[:,None,:]+y_mean
            losses.append(np.mean((model-y)**2,axis=(1,2)))
        losses = np.asarray(losses)
        k = np.argmin(losses,axis=0)
        scores = losses[k,np.arange(len(z))]
        best,result = match_curve(z,scores,noise_dn)
        return dict(result,shift_px=float(shifts[k[best]]))
