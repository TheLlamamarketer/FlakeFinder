"""Explicit opt-in camera transformations, downstream of optical intensity."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter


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
