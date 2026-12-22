"""Reusable experimental forward model for radiometry, plateaus, edges and images."""

from dataclasses import dataclass

import numpy as np
from scipy import fft

from .diffraction import Pupil, disk_source, integrate_pixels
from .directional_physics import shared_edge_basis
from .fresnel import optical_constants


def film_rt(wavelength_um, indices, widths_um, q=0., polar="s"):
    """Tangential E amplitudes and normal-flux R/T for passive planar media."""
    wave, q = np.broadcast_arrays(np.asarray(wavelength_um), np.asarray(q))
    if polar not in ("s","p") or len(indices)<2 or np.any(wave<=0):
        raise ValueError("Supply s or p polarization and at least two media at positive wavelength")
    k = [np.sqrt(np.asarray(n)**2-q*q+0j) for n in indices]
    ys = k if polar == "s" else [np.asarray(n)**2/kz for n, kz in zip(indices,k,strict=True)]
    shape = np.broadcast_shapes(wave.shape, *(v.shape for v in k))
    a,b,c,d = np.ones(shape,complex),np.zeros(shape,complex),np.zeros(shape,complex),np.ones(shape,complex)
    for width, kz, y in zip(widths_um,k[1:-1],ys[1:-1],strict=True):
        delay = 2*np.pi*kz*width/wave
        co, si = np.cos(delay), -1j*np.sin(delay)
        a,b,c,d = a*co+b*si*y, a*si/y+b*co, c*co+d*si*y, c*si/y+d*co
    el, ma = a+b*ys[-1], c+d*ys[-1]
    den = ys[0]*el+ma
    r,t = (ys[0]*el-ma)/den, 2*ys[0]/den
    return r,t,abs(r)**2,abs(t)**2*np.real(ys[-1])/np.real(ys[0])


@dataclass(frozen=True)
class Specimen:
    material: str
    oxide_nm: float
    gold_nm: float = 150.

    @property
    def layer_count(self):
        if self.material not in ("gold","wse2"):
            raise ValueError(f"Unknown specimen material {self.material!r}")
        return 2 if self.material=="gold" else 3

    def fields(self, wave_um, q, polar):
        wave = np.asarray(wave_um)
        tables = optical_constants()
        def index(key):
            x,n,k = tables[key].T
            if wave.min()<x[0] or wave.max()>x[-1]:
                raise ValueError(f"{key} wavelength outside the tabulation")
            return np.interp(wave,x,n)+1j*np.interp(wave,x,k)
        silica = np.sqrt(1+sum(b*wave**2/(wave**2-c**2) for b,c in
                              ((.6961663,.0684043),(.4079426,.1162414),(.8974794,9.896161))))
        si = index("si")
        bare = film_rt(wave,[1,silica,si],[self.oxide_nm/1000],q,polar)[0]
        result = [bare]
        layers = (("au_johnson",self.gold_nm),) if self.layer_count==2 else tuple((f"wse2_{i}",.7*i) for i in (1,2))
        for key,height in layers:
            refl = film_rt(wave,[1,index(key),silica,si],[height/1000,self.oxide_nm/1000],q,polar)[0]
            if self.material=="gold":
                refl *= np.exp(-4j*np.pi*np.sqrt(1-np.asarray(q)**2)*height/(1000*wave))
            result.append(refl)
        return np.stack(result,axis=-1)


@dataclass(frozen=True)
class Instrument:
    objective_na: float
    fill_at_2mm: float
    chromatic_um_per_um: float = 0.
    imbalance: tuple = (0.,0.)
    coma_um: tuple = (0.,0.)
    astig_um: tuple = (0.,0.)

    def cone(self, iris):
        return self.objective_na*min(.985,self.fill_at_2mm*iris/2)

    def focus(self, wavelength, z):
        return z-self.chromatic_um_per_um*(wavelength-.540)

    def basis(self, wave, iris, z, x, matrix, normals):
        # The underlying FFT basis covers x<0. Public profiles put high material
        # on the positive side, so reverse both the coordinates and the normal.
        return shared_edge_basis(wave,tuple(self.focus(wave,np.asarray(z))),tuple(-np.asarray(x)),
                                 tuple(np.asarray(matrix).ravel()),tuple(-np.asarray(normals).ravel()),
                                 self.objective_na,self.cone(iris),imbalance=self.imbalance,
                                 coma_um=self.coma_um,astig_um=self.astig_um,angle_resolved=True)


def field_table(sample, wave, rays):
    """Axes are wavelength, source radius, polarization and material."""
    return np.stack([sample.fields(np.asarray(wave)[:,None],np.asarray(rays)[None,:],pol)
                     for pol in ("s","p")],axis=2)


def plateau(sample, instrument, iris, wavelengths_um, weights, *, radial=5, pupil=True):
    """Absolute model reflectance after the objective and source weighting."""
    u,w = np.polynomial.legendre.leggauss(radial)
    rays = instrument.cone(iris)*np.sqrt((u+1)/2)
    powers = abs(field_table(sample,wavelengths_um,rays))**2
    if pupil:
        powers *= (rays<=instrument.objective_na)[None,:,None,None]
    return np.einsum("wspm,s,wc->mc",powers,w/4,np.asarray(weights))


def band_quadrature(bands_nm, width_nm=20.):
    u,w = np.polynomial.legendre.leggauss(7)
    return (np.asarray(bands_nm)[:,None]+width_nm*u/2)/1000, w/2


def contrast(plateaus):
    return 100*(plateaus[1:]/plateaus[:1]-1)


@dataclass(frozen=True)
class SpectralCalibration:
    """Fitted hypotheses anchored at the physical narrowband iris setting."""
    shift_nm: float = 0.
    pedestal: float = 0.
    cone_na: float = .35
    wse2_oxide_offset_nm: float = 0.
    gold_oxide_offset_nm: float = 0.

    def specimen(self, material):
        return Specimen(material, (280+self.gold_oxide_offset_nm if material=="gold"
                                   else 90+self.wse2_oxide_offset_nm))

    def instrument(self, objective, reference_iris):
        return Instrument(objective, 2*self.cone_na/(reference_iris*objective))

    def predict(self, sample, instrument, iris, wave, weights, *, shift_grid=False):
        nodes = np.asarray(wave)+self.shift_nm/1000 if shift_grid else wave
        powers = plateau(sample,instrument,iris,nodes,weights)
        return contrast(powers+self.pedestal*powers[:1])

    def relative_image(self, power, oxide):
        """Uniform incoherent pedestal expressed relative to modeled oxide."""
        return (power/oxide+self.pedestal)/(1+self.pedestal)


def hybrid_scales(physical, forecast_pct):
    """Map calibrated plateau forecasts onto complex fields, retaining optical phase."""
    return np.vstack([np.ones(physical.shape[1]),
                      np.sqrt((1+np.asarray(forecast_pct)/100)*physical[:1]/physical[1:])])


def edge_power(basis, amplitudes, low, high):
    """Actual low/high amplitudes, optionally channel-scaled, with one shared geometry."""
    a,b,dc,source = basis
    u,v = amplitudes[...,low],amplitudes[...,high]
    delta = v-u
    ws = source[:,2]/2
    base = np.einsum("zs,sp,s->z",dc,abs(u)**2,ws)
    linear = 2*np.real(np.einsum("zesx,sp,s->zex",a,np.conj(u)*delta,ws))
    quadratic = np.einsum("zesx,sp,s->zex",b,abs(delta)**2,ws)
    return base[:,None,None]+linear+quadratic,base


def edge_profile(sample, instrument, iris, z, x, matrix, normals, pair, wave, weights, scales=None, opd_um=0.):
    """Return camera-channel signed contrasts relative to the predicted left plateau."""
    power = background = None
    for nm,row in zip(wave,weights,strict=True):
        basis = instrument.basis(float(nm),iris,z,x,matrix,normals)
        fields = field_table(sample,[nm],np.linalg.norm(basis[3][:,:2],axis=1))[0]
        fields *= np.exp(2j*np.pi*opd_um*np.arange(fields.shape[-1])/nm)
        if power is None:
            power = np.zeros((len(z),len(normals),len(x),len(row)))
            background = np.zeros((len(z),len(row)))
        for c, weight in enumerate(row):
            if weight<=0:
                continue
            physical = fields if scales is None else fields*scales[:,c]
            values, lower = edge_power(basis,physical,*pair)
            power[...,c] += weight*values
            background[:,c] += weight*lower
    return 100*(power/background[:,None,None,:]-1)


def image_power(labels, sample, instrument, iris, z, matrix, wave, weights, scales=None, oversample=1, opd_um=0.):
    """2D angular/spectral incoherent intensity sum, with coherent propagation per ray."""
    shape = labels.shape
    inverse = np.linalg.inv(matrix).T
    v,u = (fft.fftfreq(n) for n in shape)
    fx,fy = inverse @ np.stack(np.broadcast_arrays(u[None,:],v[:,None])).reshape(2,-1)
    fx,fy = fx.reshape(shape),fy.reshape(shape)
    source = disk_source(instrument.cone(iris),radial=2,azimuth=6,imbalance=instrument.imbalance)
    powers = np.zeros((*shape,weights.shape[1]))
    if labels.min()<0 or labels.max()>=sample.layer_count:
        raise ValueError("Every image label must refer to a material in the sample")
    spectra = np.stack([fft.fft2(np.float32(labels==i)) for i in range(sample.layer_count)])
    for nm,row in zip(wave,weights,strict=True):
        pupil = Pupil(instrument.objective_na,coma=tuple(np.array(instrument.coma_um)/nm),
                      astigmatism=tuple(np.array(instrument.astig_um)/nm))
        table = field_table(sample,[nm],np.linalg.norm(source[:,:2],axis=1))[0]
        table *= np.exp(2j*np.pi*opd_um*np.arange(table.shape[-1])/nm)
        for i,(qx,qy,weight) in enumerate(source):
            transfer = pupil.transfer(fx+qx/nm,fy+qy/nm,nm,instrument.focus(nm,z))
            for pol in table[i]:
                if scales is None:
                    energy = abs(fft.ifft2(np.einsum("m,mxy->xy",pol,spectra)*transfer))**2
                    powers += energy[...,None]*(row*weight/2)
                else:
                    for c,w in enumerate(row):
                        if w>0:
                            field = np.einsum("m,mxy->xy",pol*scales[:,c],spectra)
                            powers[...,c] += (weight*w/2)*abs(fft.ifft2(field*transfer))**2
    return integrate_pixels(powers,oversample)


@dataclass(frozen=True)
class Radiometry:
    """DN model with full-scale offset and a fitted repeat-noise variance curve."""
    offset_dn: np.ndarray
    variance_floor_dn2: np.ndarray
    variance_per_dn: np.ndarray

    def render(self, optical_power, exposure_ms, gain, shading=1.):
        return np.clip(self.offset_dn+optical_power*exposure_ms*gain*shading,0,255)

    def sigma(self, dn, frames=1):
        return np.sqrt((self.variance_floor_dn2+self.variance_per_dn*np.maximum(dn-self.offset_dn,0))/frames)
