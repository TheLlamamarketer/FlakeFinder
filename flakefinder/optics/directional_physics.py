"""Fit signed-edge profiles with a shared finite pupil, source and focal plane."""

import numpy as np
from scipy import fft
from scipy.optimize import least_squares

from flakefinder.optics.calibration import edge_intensity,step_spectrum
from flakefinder.optics.diffraction import Pupil,disk_source
from flakefinder.optics.directional import camera_normal_geometry


TERMS = {"A": (), "B": ("source_x","source_y"), "C": ("coma_x","coma_y"),
         "D": ("astig_0","astig_45")}
BASE = ("na","fill","z0_um","phase_rad","outline_um","dx_camera_px","dy_camera_px")
LIMITS = dict(source_x=.65,source_y=.65,coma_x=.23,coma_y=.23,astig_0=.23,astig_45=.23)


def instruments(parameters, *, azimuth=8):
    p = parameters
    pupil = Pupil(p["na"],coma=(p.get("coma_x",0.),p.get("coma_y",0.)),
                  astigmatism=(p.get("astig_0",0.),p.get("astig_45",0.)))
    source = disk_source(p["na"]*p["fill"],azimuth=azimuth,
                         imbalance=(p.get("source_x",0.),p.get("source_y",0.)))
    return pupil,source


def predict(parameters,wave,z,x,matrix,normals,ratio,*,azimuth=8):
    """Evaluate the angular Abbe sum for all straight half-planes and Z positions."""
    p = parameters
    physical,pitch = camera_normal_geometry(matrix,normals)
    fine,freq,step = step_spectrum(float(pitch.min()))
    pupil,source = instruments(p,azimuth=azimuth)
    q = source[:,:2]/wave
    coordinates = physical[:,None,None,:]*freq[None,None,:,None]+q[None,:,None,:]
    offsets = (np.asarray(z)-p["z0_um"])[None,:,None,None]
    transfer = pupil.transfer(coordinates[:,:,:,0][:,None],coordinates[:,:,:,1][:,None],wave,offsets,
                              cutoff_smoothing=abs(freq[1]))
    field = fft.ifft((transfer*step).astype(np.complex64),axis=-1)
    dc = pupil.transfer(q[:,0][None,None,:,None],q[:,1][None,None,:,None],wave,offsets)
    weights = source[None,None,:,2,None]
    first = np.sum(weights*dc.conj()*field,axis=2)
    square = np.sum(weights*abs(field)**2,axis=2)
    full = edge_intensity((first,square),ratio,p["phase_rad"])
    # Integrate two camera axes of the pixel footprint projected onto the
    # physical edge normal. The contour moves by one shared camera XY vector.
    camera_offsets = (np.arange(4)+.5)/4-.5
    pixel = np.stack(np.meshgrid(camera_offsets,camera_offsets),axis=-1).reshape(-1,2)
    projected = (physical@matrix)
    translation = p["outline_um"]+projected@np.array([p["dx_camera_px"],p["dy_camera_px"]])
    target = np.asarray(x)[None,:,None]-translation[:,None,None]+(projected@pixel.T)[:,None,:]
    return np.stack([np.stack([np.interp(grid,fine,y).mean(axis=-1) for y in rows])
                     for grid,rows in zip(target,full,strict=True)],axis=1)


def fit(wave,z,x,matrix,normals,observed,ratio,terms=(),*,baseline=None,fixed=None):
    """One material phase, one focus and one geometry for all contributing edges."""
    names = (*BASE,*terms)
    fixed = fixed or {}
    lower = [.39,.04,-1.7,-np.pi,-.34,-2.,-2.,*[-LIMITS[t] for t in terms]]
    upper = [.65,.84,1.7,np.pi,.38,2.,2.,*[LIMITS[t] for t in terms]]
    starts = [[.57,.45,0.,-1.6,.16,0.,0.],[.53,.39,.2,1.2,.19,0.,0.]]
    if baseline:
        starts = [[baseline.get(k,0.) for k in names]]
    elif terms:
        raise ValueError("Fit the symmetric baseline before adding directional terms")
    free = [i for i,k in enumerate(names) if k not in fixed]
    names = tuple(names[i] for i in free)
    lower = np.asarray(lower)[free]
    upper = np.asarray(upper)[free]
    starts = [np.asarray(p)[free] for p in starts]
    cache = {}

    def residual(values):
        key = tuple(values)
        if key not in cache:
            if len(cache)>24:
                cache.clear()
            p = dict(fixed,**dict(zip(names,values,strict=True)))
            cache[key] = (predict(p,wave,z,x,matrix,normals,ratio)-observed).ravel()
        return cache[key]

    def jacobian(values):
        # A fixed absolute perturbation avoids near-zero derivatives from
        # single-precision FFT roundoff at zero directional coefficients.
        center = residual(values)
        return np.asarray([(residual(values+shift)-center)/.001
                           for shift in np.eye(len(values))*.001]).T

    fits = [least_squares(residual,np.clip(start,np.asarray(lower)+.001,np.asarray(upper)-.001),
                          jac=jacobian,bounds=(lower,upper),x_scale="jac",max_nfev=24 if terms else 32,
                          ftol=.0002,xtol=.0003) for start in starts]
    result = min(fits,key=lambda r:r.cost)
    singular = np.linalg.svd(result.jac,compute_uv=False)
    return dict(parameters=dict(fixed,**{k:float(v) for k,v in zip(names,result.x,strict=True)}),
                free_parameters=list(names),
                cost=float(result.cost),evaluations=int(result.nfev),converged=bool(result.success),
                active_bounds=result.active_mask.tolist(),jacobian_singular_values=singular.tolist())
