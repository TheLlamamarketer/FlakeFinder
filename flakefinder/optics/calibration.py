"""Fit effective finite pupils against measured, normalized straight-edge profiles."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import fft
from scipy.optimize import least_squares

from flakefinder.optics.diffraction import Pupil,disk_source


@lru_cache(maxsize=8)
def step_spectrum(pitch_um, *, padding_um=16., samples_per_pixel=4):
    if padding_um<=0 or samples_per_pixel<2 or pitch_um<=0:
        raise ValueError("Require positive optical support and at least two samples per pixel")
    dx = min(.030,pitch_um/4)*4/samples_per_pixel
    n = fft.next_fast_len(int(np.ceil(padding_um/dx)))
    coordinates = (np.arange(n)-n//2+.5)*dx
    spectrum = fft.fft((coordinates<0).astype(float))
    return coordinates,fft.fftfreq(n,dx),spectrum


def edge_basis(wavelength_um, z_um, na, fill, pitch_um, x_um, *, spherical=0., azimuth=6):
    """Return angular means of conj(E_background)*E_step and |E_step|².

    An FFT-bin-wide cutoff transition approximates integration across the
    aperture boundary during fitting. Camera pixels are integrated separately.
    """
    coordinate,frequency,spectrum = step_spectrum(pitch_um)
    source = disk_source(na*fill,radial=2,azimuth=azimuth)
    fx,fy = source[:,:2].T/wavelength_um
    z = np.asarray(z_um)[:,None,None]
    pupil = Pupil(na,spherical=spherical)
    edge = pupil.transfer(frequency[None,None,:]+fx[None,:,None],fy[None,:,None],wavelength_um,z,
                          cutoff_smoothing=abs(frequency[1]))
    field = fft.ifft(edge*spectrum,axis=-1)
    dc = pupil.transfer(fx[None,:,None],fy[None,:,None],wavelength_um,z)
    weights = source[None,:,2,None]
    linear = np.sum(weights*dc.conj()*field,axis=1)
    square = np.sum(weights*abs(field)**2,axis=1)
    # Pixel interval at each requested perpendicular coordinate.
    locations = np.asarray(x_um)[:,None]+pitch_um*((np.arange(5)+.5)/5-.5)
    return tuple(np.stack([np.interp(locations,coordinate,row).mean(axis=-1) for row in values])
                 for values in (linear,square))


def edge_intensity(basis, intensity_ratio, phase):
    delta = np.sqrt(intensity_ratio)*np.exp(1j*phase)-1
    linear,square = basis
    return 1+2*np.real(delta*linear)+abs(delta)**2*square


@dataclass(frozen=True)
class CalibrationGroup:
    key: str
    wavelength_um: float
    nominal_na: float
    z_stage_um: np.ndarray
    x_px: np.ndarray
    pitch_um: float
    normalized: np.ndarray
    ratio: float
    origin_um: float

    def prediction(self, na, fill, focus_offset, phase, *, z=None, pitch=None, x=None):
        pitch = self.pitch_um if pitch is None else pitch
        x = self.x_px if x is None else x
        z = self.z_stage_um if z is None else np.asarray(z)
        basis = edge_basis(self.wavelength_um,z-self.origin_um-focus_offset,na,fill,pitch,x*pitch)
        return edge_intensity(basis,self.ratio,phase)


def best_fit(residual, starts, bounds, *, max_nfev):
    attempts = [least_squares(residual,start,bounds=bounds,max_nfev=max_nfev,x_scale="jac",
                              ftol=5e-5,xtol=5e-5) for start in starts]
    result = min(attempts,key=lambda r:r.cost)
    singular = np.linalg.svd(result.jac,compute_uv=False)
    details = dict(cost=float(result.cost),nfev=int(result.nfev),converged=bool(result.success),
                   start_costs=[float(a.cost) for a in attempts],active_bounds=result.active_mask.tolist(),
                   jacobian_singular_values=singular.tolist())
    return result.x,details


def fit_independent(group):
    def residual(params):
        return (group.prediction(*params)-group.normalized).ravel()

    nominal = group.nominal_na
    return best_fit(residual,[(nominal*f,fill,offset,phase)
                             for f,fill,offset,phase in ((1.,.55,0.,-.7),(.85,.28,.35,.9),(1.05,.78,-.35,1.8))],
                    ([nominal*.65,.015,-4,-np.pi],[nominal*1.12,.96,4,np.pi]),max_nfev=42)


def fit_shared(groups, independent):
    @lru_cache(maxsize=10*len(groups))
    def basis(i, scale, fill, focus_offset):
        g = groups[i]
        return edge_basis(g.wavelength_um,g.z_stage_um-g.origin_um-focus_offset,g.nominal_na*scale,fill,
                          g.pitch_um,g.x_px*g.pitch_um)

    def residual(params):
        scale,fill = params[:2]
        return np.concatenate([(edge_intensity(basis(i,scale,fill,params[2+2*i]),g.ratio,params[3+2*i])
                                -g.normalized).ravel()/np.sqrt(g.normalized.size)
                               for i,g in enumerate(groups)])

    pairs = np.asarray([p[2:] for p in independent]).ravel()
    initial = [np.median([p[0]/g.nominal_na for g,p in zip(groups,independent,strict=True)]),
               np.median([p[1] for p in independent]),*pairs]
    alternative = [1.,.48,*pairs]
    return best_fit(residual,[initial,alternative],
                    ([.65,.015,*([-4,-np.pi]*len(groups))],[1.12,.96,*([4,np.pi]*len(groups))]),max_nfev=55)
