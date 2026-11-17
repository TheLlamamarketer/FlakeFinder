"""Inspect a cross and score its Gaussian second-derivative response."""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
from scipy.signal import convolve2d


size = 101
arm_length = 61
arm_width = 9
blur_sigma = 1
derivative_sigma = 1
use_repository_image = True
roi_center = None  # (column, row); None uses the image centre.
real_roi_half_size = 450  # Pixels; include the whole cross and some background.

if blur_sigma < 0 or derivative_sigma <= 0:
    raise ValueError("blur_sigma must be nonnegative; derivative_sigma must be positive.")


def gaussian_kernel(sigma):
    radius = int(np.ceil(4 * sigma))
    offsets = np.arange(-radius, radius + 1)
    kernel = np.exp(-(offsets**2) / (2 * sigma**2))
    return np.outer(kernel, kernel) / kernel.sum() ** 2


def second_gaussian_kernel(sigma):
    radius = int(np.ceil(4 * sigma))
    offsets = np.arange(-radius, radius + 1)
    gaussian = np.exp(-(offsets**2) / (2 * sigma**2))
    gaussian /= gaussian.sum()
    second = (offsets**2 - sigma**2) / sigma**4 * gaussian
    second -= second.mean()  # Remove the small finite-kernel response to a constant background.
    return np.outer(gaussian, second) + np.outer(second, gaussian)


if use_repository_image:
    image_path = Path(__file__).resolve().parents[1] / "cross_100x1.tif"
    image = np.asarray(plt.imread(image_path), dtype=float)
    if image.ndim == 3:
        image = image[..., :3].mean(axis=2)
    image_title = image_path.name
else:
    image = np.zeros((size, size), dtype=float)
    middle = size // 2
    start = middle - arm_length // 2
    stop = start + arm_length
    thickness_start = middle - arm_width // 2
    thickness_stop = thickness_start + arm_width
    image[start:stop, thickness_start:thickness_stop] = 10
    image[thickness_start:thickness_stop, start:stop] = 10
    image_title = "Synthetic cross"

display_max = image.max()

# Synthetic blur represents a controlled experiment. Real images already contain
# optical blur; the derivative kernel below supplies the processing smoothing.
if use_repository_image or blur_sigma == 0:
    blurred = image.copy()
else:
    blurred = convolve2d(
        image, gaussian_kernel(blur_sigma), mode="same", boundary="symm"
    )

second_derivative = convolve2d(
    blurred,
    second_gaussian_kernel(derivative_sigma),
    mode="same",
    boundary="symm",
)

height, width = image.shape
cx, cy = roi_center if roi_center is not None else (width // 2, height // 2)
half = real_roi_half_size if use_repository_image else size // 2
x0, x1 = max(0, cx - half), min(width, cx + half + 1)
y0, y1 = max(0, cy - half), min(height, cy + half + 1)
if x1 <= x0 or y1 <= y0:
    raise ValueError("The selected focus region is empty; check roi_center and ROI size.")
response_roi = second_derivative[y0:y1, x0:x1]
sharpness = np.mean(response_roi**2)  # Squaring prevents positive/negative cancellation.
print(f"Mean squared Gaussian-derivative response: {sharpness:.6g}")
print(f"ROI: columns [{x0}:{x1}], rows [{y0}:{y1}]; derivative sigma={derivative_sigma:g} px")
print("Compare scores only with the same ROI, intensity settings and derivative sigma.")

limit = max(np.max(np.abs(response_roi)), 1e-12)
fig, axes = plt.subplots(1, 3, figsize=(12, 4), constrained_layout=True)
axes[0].imshow(image, cmap="gray", vmin=0, vmax=display_max)
axes[0].set_title(image_title)
axes[0].add_patch(Rectangle((x0 - 0.5, y0 - 0.5), x1 - x0, y1 - y0,
                            fill=False, edgecolor="cyan"))
extent = (x0 - 0.5, x1 - 0.5, y1 - 0.5, y0 - 0.5)
axes[1].imshow(blurred[y0:y1, x0:x1], cmap="gray", vmin=0, vmax=display_max, extent=extent)
axes[1].set_title("Scored region: no added blur" if use_repository_image else f"Synthetic blur, σ={blur_sigma:g}")
axes[2].imshow(response_roi, cmap="RdBu_r", vmin=-limit, vmax=limit, extent=extent)
axes[2].set_title(f"Second Gaussian response, σ={derivative_sigma:g}")
fig.suptitle(f"Sharpness score (mean squared response): {sharpness:.6g}")

for axis in axes:
    axis.set_xlabel("Column (pixels)")
    axis.set_ylabel("Row (pixels)")

plt.show()
