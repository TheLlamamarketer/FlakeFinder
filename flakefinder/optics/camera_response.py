"""Explicit opt-in camera transformations, downstream of optical intensity."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter


def linear_exposure_dn(intensity, exposure_us, gain_dn_per_unit_ms, black_level_dn):
    """Render a measured linear profile’s effective channel gain and dark offset.

    Gain is a radiometric calibration at the selected hardware settings, not
    the camera's dimensionless gain code.
    """
    signal, gain, dark = map(np.asarray, (intensity, gain_dn_per_unit_ms, black_level_dn))
    if (not all(np.isfinite(a).all() for a in (signal,gain,dark,exposure_us))
            or np.any(signal<0) or np.any(gain<=0) or np.any(dark<0) or exposure_us<=0):
        raise ValueError("Supply finite nonnegative signal and dark level, and positive exposure and gain")
    return np.clip(dark + signal * gain * (exposure_us / 1000), 0, 255)


@dataclass(frozen=True)
class CameraResponse:
    black_level: float | tuple = 0.
    gain: float | tuple = 1.
    gamma: float = 1.
    sharpening: float = 0.
    sigma_px: float = 1.

    def __call__(self, image):
        if (self.gamma <= 0 or self.sigma_px <= 0 or np.any(np.asarray(self.gain) <= 0)
                or self.sharpening < 0):
            raise ValueError("Use positive gain, gamma and filter width, with nonnegative sharpening")
        result = np.maximum(0,np.asarray(image)*self.gain)**(1/self.gamma)
        if self.sharpening:
            sigma = (self.sigma_px,)*(result.ndim if result.ndim < 3 else 2)
            if result.ndim == 3:
                sigma += (0.,)
            result += self.sharpening*(result-gaussian_filter(result,sigma))
        return result+self.black_level
