"""Scalar Abbe source integration with a finite circular objective pupil."""

from dataclasses import dataclass

import numpy as np
from scipy import fft
from numpy.polynomial.legendre import leggauss


@dataclass(frozen=True)
class Pupil:
    na: float
    medium_index: float = 1.
    # Real unnormalized Zernike coefficients in waves at the evaluated wavelength.
    # Defocus is represented by z_um in propagation.
    astigmatism: tuple[float,float] = (0.,0.)
    coma: tuple[float,float] = (0.,0.)
    spherical: float = 0.

    def transfer(self, fx, fy, wavelength_um, z_um, *, cutoff_smoothing=0.):
        if (not np.isfinite([self.na,self.medium_index,wavelength_um,*self.astigmatism,
                             *self.coma,self.spherical]).all()
                or not 0 < self.na <= self.medium_index or wavelength_um <= 0):
            raise ValueError("Use positive wavelength and 0 < NA <= medium index")
        radius = np.hypot(fx,fy)
        rho = radius*wavelength_um/self.na
        aperture = rho <= 1
        if cutoff_smoothing:
            aperture = np.clip(.5+(self.na/wavelength_um-radius)/cutoff_smoothing,0,1)
        kz = np.sqrt(np.maximum(0,(self.medium_index/wavelength_um)**2-radius**2))
        phase = np.asarray(z_um)*(kz-self.medium_index/wavelength_um)
        if any((*self.astigmatism,*self.coma,self.spherical)):
            angle = np.arctan2(fy,fx)
            a,b = self.astigmatism
            c,d = self.coma
            phase = (phase+rho**2*(a*np.cos(2*angle)+b*np.sin(2*angle))
                     +(3*rho**3-2*rho)*(c*np.cos(angle)+d*np.sin(angle))
                     +self.spherical*(6*rho**4-6*rho**2+1))
        return aperture*np.exp(2j*np.pi*phase)


def disk_source(illumination_na, *, radial=2, azimuth=8, imbalance=(0.,0.)):
    """Return (transverse NA x, transverse NA y, weight) rows for a uniform disk."""
    imbalance = np.asarray(imbalance,float)
    if (not np.isfinite(illumination_na) or illumination_na < 0 or min(radial,azimuth) < 1
            or imbalance.shape!=(2,) or not np.isfinite(imbalance).all()
            or np.linalg.norm(imbalance)>1):
        raise ValueError("Use nonnegative illumination NA and positive quadrature orders")
    if illumination_na == 0:
        return np.array([[0.,0.,1.]])
    area,weight = leggauss(radial)
    radius = illumination_na*np.sqrt((area+1)/2)
    phi = 2*np.pi*np.arange(azimuth)/azimuth
    x = radius[:,None]*np.cos(phi)
    y = radius[:,None]*np.sin(phi)
    xy = np.column_stack((x.ravel(),y.ravel()))
    weights = np.repeat(weight/(2*azimuth),azimuth)*(1+xy@imbalance/illumination_na)
    return np.column_stack((xy,weights/weights.sum()))


def integrate_pixels(image, samples_per_pixel):
    """Average equally spaced fine-grid intensities over square camera pixels."""
    s = samples_per_pixel
    if (image.ndim < 2 or int(s) != s or s < 1
            or any(v%s for v in image.shape[:2])):
        raise ValueError("Fine image dimensions must be multiples of the integer sampling")
    s = int(s)
    h,w = image.shape[:2]
    return image.reshape(h//s,s,w//s,s,*image.shape[2:]).mean(axis=(1,3))


def reflection_map(labels, material_amplitudes):
    """Convert integer regions to complex field amplitudes."""
    labels = np.asarray(labels)
    amplitudes = np.asarray(material_amplitudes, complex)
    if (labels.ndim != 2 or labels.dtype.kind not in "biu" or not labels.size or labels.min() < 0
            or labels.max() >= len(amplitudes) or amplitudes.ndim != 1 or not np.isfinite(amplitudes).all()):
        raise ValueError("Each integer label must have a finite reflection amplitude")
    return amplitudes[labels.astype(np.intp,copy=False)]


def monochrome(sample, pitch_um, wavelength_um, z_um, pupil, source, *, samples_per_pixel=1):
    """Propagate a 2D amplitude map or a function of transverse illumination NA.

    The fine-grid pitch can be a scalar or a 2×2 pixel-to-stage matrix. With
    a matrix, source angles and pupil aberrations use the physical stage axes.
    Input is on the fine object grid. The FFT uses periodic boundaries, so
    surround the specimen with substrate when simulating an isolated object.
    """
    source = np.asarray(source,float)
    matrix = np.asarray(pitch_um,float)
    if matrix.ndim == 0:
        if not np.isfinite(matrix) or matrix <= 0:
            raise ValueError("Pixel pitch must be positive and finite")
        matrix = np.eye(2)*matrix
    if matrix.shape != (2,2) or not np.isfinite(matrix).all() or abs(np.linalg.det(matrix)) < 1e-14:
        raise ValueError("Expected an invertible fine-grid pixel-to-stage matrix")
    if (source.ndim != 2 or source.shape[1] != 3 or not np.isfinite(source).all()
            or np.any(source[:,2] < 0) or source[:,2].sum() <= 0
            or not np.isfinite([wavelength_um,z_um]).all() or wavelength_um <= 0
            or np.any(np.linalg.norm(source[:,:2],axis=1) > pupil.medium_index)):
        raise ValueError("Invalid source, sampling, wavelength or defocus")
    angle_dependent = callable(sample)
    sample0 = np.asarray(sample(*source[0,:2]) if angle_dependent else sample,complex)
    if sample0.ndim != 2 or not sample0.size:
        raise ValueError("Expected a nonempty two-dimensional complex object")
    fy,fx = (fft.fftfreq(n) for n in sample0.shape)
    inverse = np.linalg.inv(matrix).T
    physical_x = inverse[0,0]*fx[None,:]+inverse[0,1]*fy[:,None]
    physical_y = inverse[1,0]*fx[None,:]+inverse[1,1]*fy[:,None]
    spectrum = fft.fft2(sample0)
    intensity = np.zeros(sample0.shape)
    for i,(qx,qy,weight) in enumerate(source):
        if angle_dependent and i:
            angular = np.asarray(sample(qx,qy),complex)
            if angular.shape != sample0.shape:
                raise ValueError("All angular reflection maps must have the same shape")
            spectrum = fft.fft2(angular)
        transfer = pupil.transfer(physical_x+qx/wavelength_um,physical_y+qy/wavelength_um,wavelength_um,z_um)
        image = fft.ifft2(transfer*spectrum)
        intensity += weight*abs(image)**2
    return integrate_pixels(intensity/source[:,2].sum(),samples_per_pixel)


def broadband(sample_at_wavelength, pitch_um, wavelengths_um, spectral_weights, z_um, pupil,
              source, *, samples_per_pixel=1, normalize=True):
    """Sum intensities with supplied filter × lamp × sensor quadrature weights.

    Weights may be (bands,) or (bands, channels). Use normalize=False when
    the calibrated weights already encode exposure and absolute throughput.
    """
    bands = np.asarray(wavelengths_um,float)
    weights = np.asarray(spectral_weights,float)
    if (bands.ndim != 1 or not len(bands) or weights.ndim not in (1,2) or len(weights) != len(bands)
            or not np.isfinite(weights).all() or np.any(weights < 0) or np.any(weights.sum(axis=0) <= 0)):
        raise ValueError("Supply finite nonnegative spectral weights for every used channel")
    if normalize:
        weights = weights/weights.sum(axis=0)
    result = sum(monochrome(sample_at_wavelength(wl),pitch_um,wl,z_um,pupil,source,
                            samples_per_pixel=samples_per_pixel)[...,None]*weight
                 for wl,weight in zip(bands,weights,strict=True))
    return result[...,0] if weights.ndim == 1 else result


def spectral_quadrature(wavelength_um, filter_transmission, lamp_spectrum, rgb_response):
    """Trapezoid weights for measured filter, lamp and RGB curves on a common grid."""
    wave = np.asarray(wavelength_um,float)
    transmission, lamp = (np.asarray(v,float) for v in (filter_transmission,lamp_spectrum))
    response = np.asarray(rgb_response,float)
    if (wave.ndim!=1 or len(wave)<2 or np.any(np.diff(wave)<=0) or not np.isfinite(wave).all()
            or transmission.shape!=wave.shape or lamp.shape!=wave.shape or response.shape!=(len(wave),3)
            or not np.isfinite(np.c_[transmission,lamp,response]).all()
            or np.any(np.c_[transmission,lamp,response]<0)):
        raise ValueError("Use finite nonnegative spectra sampled on one increasing wavelength grid")
    spacing = np.diff(wave)
    integration = np.r_[spacing[0],spacing[:-1]+spacing[1:],spacing[-1]]/2
    weights = (integration*transmission*lamp)[:,None]*response
    if np.any(weights.sum(axis=0)<=0):
        raise ValueError("Filter, lamp and sensor overlap is required for every fitted channel")
    return weights
