"""Synthetic edge experiment: OpenCV blur and SciPy Gaussian derivatives."""

import cv2
import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import convolve1d
from scipy.signal import find_peaks
from scipy.optimize import least_squares


def refine_position(values, positions, index):
    """Estimate an extremum's position from three equally spaced points."""
    if index == 0 or index == len(values) - 1:
        return np.nan
    a, b, c = values[index - 1:index + 2]
    d = 2 * (a - 2 * b + c)
    if  np.isclose(d, 0):
        return np.nan
    delta = (a - c) / d
    spacing = positions[1] - positions[0]
    return positions[index] + delta * spacing

# Distances are in pixels so 1 pixel = 1 unit. Keep processing smoothing separate from image blur.
image_width = 200
image_height = 200
edge_column = image_width // 2
edge_intensity = 10
blur_sigma =  1.5
derivative_scale = 4.0 # Fixed processing smoothing; must stay positive.
input_noise_std = 1
output_noise_std = 0.4
k = 3.31  # Blur falloff in pixels²/μm²
seed = 0  # Change this integer for a different noise realization.
show_frame_plots = True
show_stack_plots = True
profile_row_start = 0
profile_row_stop = None

if blur_sigma < 0 or derivative_scale <= 0:
    raise ValueError("blur_sigma must be nonnegative; derivative_scale positive.")

# Sample G''(x) at pixel offsets, using a fixed processing scale for the stack.
derivative_radius = int(4 * derivative_scale + 0.5)
offsets = np.arange(-derivative_radius, derivative_radius + 1)
gaussian = np.exp(-offsets**2 / (2 * derivative_scale**2))
gaussian /= gaussian.sum()
second_derivative_kernel = (
    (offsets**2 - derivative_scale**2) / derivative_scale**4 * gaussian
)

stack_spacing = 0.2     # in μm how the z stack are spaced
stack_range = 1.2
z0 = 0.093
def blur_function(z, z0, k):
    """Blur function for a z stack. Returns the variance of the Gaussian PSF."""
    return blur_sigma**2 + k * (z - z0)**2

heights = np.arange(-stack_range, stack_range + stack_spacing, stack_spacing)
rng = np.random.default_rng(seed)
image = np.zeros((image_height, image_width))
image[:, edge_column:] = edge_intensity
image += rng.normal(0, input_noise_std, size=image.shape)
widths = []

# Input noise is shared across this stack; output noise varies per frame.
for z in heights:
    sigma = np.sqrt(blur_function(z, z0, k))
    radius = int(np.ceil(4 * sigma))
    kernel_size = 2 * radius + 1
    if kernel_size > min(image.shape):
        raise ValueError("The Gaussian kernel must fit inside the image.")

    if sigma == 0:
        blurred_image = image.copy()
    else:
        radius = int(np.ceil(4 * sigma))
        kernel_size = 2 * radius + 1
        blurred_image = cv2.GaussianBlur(
            image,
            (kernel_size, kernel_size),
            sigmaX=sigma,
            sigmaY=sigma,
            borderType=cv2.BORDER_REFLECT_101,
        )

    blurred_image += rng.normal(0, output_noise_std, size=blurred_image.shape)

    profile_rows = blurred_image[profile_row_start:profile_row_stop, :]
    if profile_rows.shape[0] == 0:
        raise ValueError("The profile must include at least one row.")
    profile = np.mean(profile_rows, axis=0)
    positions = np.arange(image_width)

    # Convolve the already-blurred profile with the second-derivative Gaussian.
    second_derivative = convolve1d(profile, second_derivative_kernel, mode="reflect")

    # Find the indices of the left and right edges.
    left_edge_index = np.argmax(second_derivative)
    right_edge_index = np.argmin(second_derivative)

    left_edge_position = refine_position(second_derivative, positions, left_edge_index)
    right_edge_position = refine_position(second_derivative, positions, right_edge_index)

    width = right_edge_position - left_edge_position
    #print(f"Edge width (pixels): {width:.2f}, width predicted = {2*np.sqrt(sigma**2 + derivative_scale**2):.2f}")
    #print(f"sigma = {np.sqrt(width**2/4 - derivative_scale**2)} vs blur_sigma = {sigma}, z = {z:.2f}")

    widths.append(width**2 if np.isfinite(width) and width > 0 else np.nan)
    if show_frame_plots:
        fig, axes = plt.subplots(2, 2, figsize=(12, 8), constrained_layout=True)
        original_ax, blurred_ax = axes[0]
        profile_ax, derivative_ax = axes[1]
        colors = dict(
            cmap="viridis",
            vmin=min(image.min(), blurred_image.min()),
            vmax=max(image.max(), blurred_image.max()),
        )

        original_ax.imshow(image, **colors)
        original_ax.set_title("Input edge")
        blurred_ax.imshow(blurred_image, **colors)
        blurred_ax.set_title(f"OpenCV Gaussian blur: S = {sigma:.2f} px at z = {z:.2f} μm")
        for ax in (original_ax, blurred_ax):
            ax.set_xlabel("Column")
            ax.set_ylabel("Row")

        profile_ax.plot(positions, image.mean(axis=0), "--", label="Before blur")
        profile_ax.plot(positions, profile, label="After blur")
        profile_ax.set_title("Averaged intensity profile")
        profile_ax.set_ylabel("Intensity")
        profile_ax.legend()

        derivative_ax.plot(positions, second_derivative, label="Gaussian second-derivative convolution")
        derivative_ax.legend()
        derivative_ax.set_title(f"Second derivative after blur: scale = {derivative_scale} px")

        for ax in (profile_ax, derivative_ax):
            ax.set_xlabel("Column position (pixels)")
            ax.axvline(edge_column - 0.5, color="gray", linestyle=":", label="True edge")

        if z == heights[6]:
            plt.show()
        plt.close()

widths = np.asarray(widths)
valid_widths = np.isfinite(widths)
estimated_focus = np.nan
failure_reason = ""

if np.count_nonzero(valid_widths) < 3:
    failure_reason = "Fewer than three valid width measurements."
else:
    fit_heights = heights[valid_widths]
    try:
        a, b, c = np.polyfit(fit_heights, widths[valid_widths], 2)
        if not np.all(np.isfinite([a, b, c])) or a <= 0:
            failure_reason = "Fit has no finite, positive curvature."
        else:
            candidate_focus = -b / (2 * a)
            if not fit_heights.min() < candidate_focus < fit_heights.max():
                failure_reason = "Fitted minimum is not bracketed by measurements."
            else:
                estimated_focus = candidate_focus
    except np.linalg.LinAlgError:
        failure_reason = "Quadratic fit failed."


if show_stack_plots and np.isfinite(estimated_focus):
    x = np.linspace(heights.min(), heights.max(), 100)
    fitted_widths = a * x**2 + b * x + c
    fig, ax = plt.subplots(figsize=(6, 4), constrained_layout=True)
    ax.plot(heights, widths, marker="o", linestyle="None")
    ax.plot(x, fitted_widths, label=f"Found focus height: {estimated_focus:.3f}")
    ax.plot(
        z0, 4 * (blur_function(z0, z0, k) + derivative_scale**2),
        "rx", label=f"True focus height: {z0:.3f}",
    )
    ax.set_xlabel("Z position (μm)")
    ax.set_ylabel("Measured edge width² (pixels²)")
    ax.set_title(f"k = {k}, seed = {seed}")
    ax.legend()
    plt.show()

if np.isfinite(estimated_focus):
    print(f"k={k}, seed={seed}: estimated focus={estimated_focus:.5f} μm, "
          f"error={estimated_focus - z0:+.5f} μm")
else:
    print(f"Invalid focus estimate: {failure_reason}")
