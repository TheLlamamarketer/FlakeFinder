"""Complex planar reflection. Wavelength and layer thickness use µm."""

from functools import lru_cache
from pathlib import Path

import numpy as np


def reflection(wavelength_um, indices, thickness_um=(), *, transverse_na=0., polarization="s"):
    """Return field reflection for exp(+ikz), with passive n + ik and specular angles.

    The incident and terminal media are semi-infinite. The p convention uses
    tangential electric fields, so it agrees with s at normal incidence.
    """
    n = np.asarray(indices, complex)
    d = np.asarray(thickness_um, float)
    if (n.ndim != 1 or len(n) < 2 or d.shape != (len(n)-2,)
            or not np.isfinite(np.r_[n,d,wavelength_um,transverse_na]).all()
            or wavelength_um <= 0 or np.any(d < 0) or np.any(n.real <= 0) or np.any(n.imag < 0)):
        raise ValueError("Supply passive media and one nonnegative thickness per internal layer")
    kz = np.sqrt(n**2-transverse_na**2+0j)
    if polarization == "s":
        left,right = kz[:-1],kz[1:]
    elif polarization == "p":
        left,right = n[:-1]**2*kz[1:],n[1:]**2*kz[:-1]
    else:
        raise ValueError("Polarization must be s or p")
    coefficients = np.divide(left-right,left+right,out=np.zeros_like(left),where=left+right!=0)
    value = coefficients[-1]
    for interface in reversed(range(len(d))):
        returned = value*np.exp(4j*np.pi*kz[interface+1]*d[interface]/wavelength_um)
        value = (coefficients[interface]+returned)/(1+coefficients[interface]*returned)
    return value


def measured_pair(intensity_ratio, phase_rad):
    """Reference material is normalized to unit intensity and zero phase."""
    if not np.isfinite([intensity_ratio,phase_rad]).all() or intensity_ratio <= 0:
        raise ValueError("Use a positive measured intensity ratio and finite relative phase")
    return 1.+0j,np.sqrt(intensity_ratio)*np.exp(1j*phase_rad)


def wse2_on_oxide(wavelength_um, layer, *, transverse_na=0., polarization="s", oxide_um=.090):
    """Fresnel field prior using Hsu 1?3L WSe2 and Green silicon indices."""
    if layer not in (0,1,2,3) or oxide_um<=0:
        raise ValueError("Use the bare substrate or one of the measured Hsu layer counts")
    wave = float(wavelength_um)
    silica_coefficients = ((.6961663,.0684043),(.4079426,.1162414),(.8974794,9.896161))
    silica = np.sqrt(1+sum(B*wave**2/(wave**2-C**2) for B,C in silica_coefficients))
    tables = optical_constants()
    def index(table):
        wavelengths,n,k = table.T
        if not wavelengths[0]<=wave<=wavelengths[-1]:
            raise ValueError("Wavelength outside the literature optical constants")
        return complex(np.interp(wave,wavelengths,n),np.interp(wave,wavelengths,k))
    silicon = index(tables["si"])
    interlayers = [(index(tables[f"wse2_{layer}"]),layer*.0007)] if layer else []
    media,thickness = zip(*[(1.,0.),*interlayers,(silica,oxide_um),(silicon,0.)],strict=True)
    return reflection(wave,media,thickness[1:-1],transverse_na=transverse_na,polarization=polarization)


@lru_cache(maxsize=1)
def optical_constants():
    with np.load(Path(__file__).with_name("research-optical-constants.npz"),allow_pickle=False) as data:
        return {key:data[key] for key in data.files}
