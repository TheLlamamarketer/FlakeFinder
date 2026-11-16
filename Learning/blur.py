import matplotlib.pyplot as plt
import numpy as np
from scipy.signal import find_peaks


# Experiment settings. Distances and sigma are in pixels.
image_width = 200
image_height = 100
edge_column = image_width // 2
edge_intensity = 10
input_noise_std = 0.3
output_noise_std = 0.05
sigma = 5
peak_prominence = 0.001
random_seed = None  # Set an integer for repeatable noise.

# Row indices in the cropped, blurred image; None includes its last row.
profile_row_start = 0
profile_row_stop = None


def refine_position(values, positions, index):
    """Estimate an extremum's position from three equally spaced samples."""
    a, b, c = values[index - 1:index + 2]
    denominator = 2 * (a - 2 * b + c)
    if denominator == 0:
        return np.nan
    delta = (a - c) / denominator
    spacing = positions[1] - positions[0]
    return positions[index] + delta * spacing


# Construct the synthetic edge and add noise before blur.
rng = np.random.default_rng(random_seed)
image = np.zeros((image_height, image_width))
image[:, edge_column:] = edge_intensity
image += rng.normal(0, input_noise_std, size=image.shape)

# Construct a normalized Gaussian kernel.
if sigma == 0:
    blurred_image = image.copy()
    radius = 0
    output_height, output_width = blurred_image.shape
else:
    radius = int(np.ceil(4 * sigma))
    kernel_size = 2 * radius + 1
    if kernel_size > min(image.shape):
        raise ValueError("The Gaussian kernel must fit inside the image.")

    kernel_1d = np.zeros(kernel_size)
    for offset in range(-radius, radius + 1):
        kernel_1d[offset + radius] = np.exp(-offset**2 / (2 * sigma**2))
    kernel_1d /= np.sum(kernel_1d)
    kernel_2d = np.outer(kernel_1d, kernel_1d)

    # Valid convolution: store one weighted sum per complete image patch.
    output_height = image_height - kernel_size + 1
    output_width = image_width - kernel_size + 1
    blurred_image = np.empty((output_height, output_width))

    for row in range(output_height):
        for column in range(output_width):
            patch = image[row:row + kernel_size, column:column + kernel_size]
            blurred_image[row, column] = np.sum(patch * kernel_2d[::-1, ::-1])

# This noise is added after blur, unlike input_noise_std.
blurred_image += rng.normal(0, output_noise_std, size=blurred_image.shape)


def gaussian_derivative_2(x, sigma):
    """Second derivative of a Gaussian function."""
    return (x**2 - sigma**2) * np.exp(-x**2 / (2 * sigma**2)) / (sigma**5 * np.sqrt(2 * np.pi))

sigma_gauss = 2.0
radius_gauss = int(np.ceil(4 * sigma_gauss))

kernel_size_gauss = 2 * radius_gauss + 1
x_gauss = np.arange(-radius_gauss, radius_gauss + 1)
y_gauss = gaussian_derivative_2(x_gauss, sigma_gauss)
y_gauss /= np.sum(np.abs(y_gauss))  # Normalize absolute weights to sum to 1.

g_gauss = np.exp(-x_gauss**2 / (2 * sigma_gauss**2))
g_gauss /= np.sum(g_gauss)
y_gauss = np.outer(g_gauss, y_gauss)  # Smooth rows; second derivative along columns.

output_height_gauss = blurred_image.shape[0] - kernel_size_gauss + 1
output_width_gauss = blurred_image.shape[1] - kernel_size_gauss + 1
if min(output_height_gauss, output_width_gauss) <= 0:
    raise ValueError("The derivative kernel must fit inside the blurred image.")
derivative_image = np.empty((output_height_gauss, output_width_gauss))
for row in range(output_height_gauss):
    for column in range(output_width_gauss):
        patch = blurred_image[row:row + kernel_size_gauss, column:column + kernel_size_gauss]
        derivative_image[row, column] = np.sum(patch * y_gauss[::-1, ::-1])


# Average rows while retaining one value per original column position.
profile_rows = blurred_image[profile_row_start:profile_row_stop, :]
if profile_rows.shape[0] == 0:
    raise ValueError("The profile must include at least one row.")

profile = np.mean(profile_rows, axis=0)
positions = np.arange(output_width) + radius

# Keep the first difference to locate the dominant edge.
first_derivative = profile[1:] - profile[:-1]
first_positions = (positions[:-1] + positions[1:]) / 2

# Measure the lobes of the Gaussian second derivative applied AFTER blur.
derivative_rows = derivative_image[profile_row_start:profile_row_stop, :]
if derivative_rows.shape[0] == 0:
    raise ValueError("The derivative profile must include at least one row.")
second_derivative = np.mean(derivative_rows, axis=0)
second_positions = np.arange(output_width_gauss) + radius + radius_gauss

# Select lobes around the dominant edge. This example assumes a rising edge.
edge_index = np.argmax(np.abs(first_derivative))
edge_position = first_positions[edge_index]
peaks, _ = find_peaks(second_derivative, prominence=peak_prominence)
troughs, _ = find_peaks(-second_derivative, prominence=peak_prominence)

left_peaks = peaks[
    (second_positions[peaks] < edge_position) & (second_derivative[peaks] > 0)
]
right_troughs = troughs[
    (second_positions[troughs] > edge_position) & (second_derivative[troughs] < 0)
]

measurement_valid = False
peak_position = trough_position = width = sigma_estimate = np.nan
if left_peaks.size and right_troughs.size:
    best_peak = left_peaks[np.argmax(second_derivative[left_peaks])]
    best_trough = right_troughs[np.argmin(second_derivative[right_troughs])]
    peak_position = refine_position(second_derivative, second_positions, best_peak)
    trough_position = refine_position(second_derivative, second_positions, best_trough)
    measurement_valid = bool(
        np.isfinite(peak_position) and np.isfinite(trough_position)
    )

if measurement_valid:
    width = trough_position - peak_position
    sigma_estimate = width / 2
    print("Measured width (pixels):", width)
    print("Estimated effective sigma, including derivative smoothing (pixels):", sigma_estimate)
else:
    print("Invalid measurement: no usable peak-trough pair.")

# Plotting uses the same coordinates as the measurement.
fig, (original_ax, blurred_ax, derivative_ax) = plt.subplots(
    1, 3, figsize=(16, 4), constrained_layout=True
)
colors = dict(
    cmap="viridis",
    vmin=min(image.min(), blurred_image.min()),
    vmax=max(image.max(), blurred_image.max()),
)

original_ax.imshow(image, **colors)
original_ax.set_title("Original edge")
blurred_ax.imshow(
    blurred_image,
    extent=(
        radius - 0.5,
        radius + output_width - 0.5,
        radius + output_height - 0.5,
        radius - 0.5,
    ),
    **colors,
)
blurred_ax.set_title(f"Gaussian blur: sigma = {sigma} pixels")

for ax in (original_ax, blurred_ax):
    ax.set_xlim(-0.5, image_width - 0.5)
    ax.set_ylim(image_height - 0.5, -0.5)
    ax.set_xlabel("Column")
    ax.set_ylabel("Row")

derivative_ax.axvline(
    edge_position, color="black", linestyle="--", label="Edge"
)
derivative_ax.plot(
    first_positions, first_derivative, label="First derivative", color="green"
)
derivative_ax.plot(
    second_positions, second_derivative,
    label="Gaussian second derivative after blur", color="purple",
)
if measurement_valid:
    # Heights are sampled values; horizontal positions are refined estimates.
    derivative_ax.plot(
        peak_position, second_derivative[best_peak], "ro", label="Selected peak"
    )
    derivative_ax.plot(
        trough_position, second_derivative[best_trough], "bo", label="Selected trough"
    )
derivative_ax.set_title("Edge derivatives")
derivative_ax.set_xlabel("Column position (pixels)")
derivative_ax.legend()

# Show the signed response before averaging its rows into a profile.
limit = np.max(np.abs(derivative_image))
plt.figure()
plt.imshow(derivative_image, cmap="RdBu_r", vmin=-limit, vmax=limit)
plt.colorbar(label="Gaussian second-derivative response")
plt.title("Second derivative after blur")
plt.xlabel("Column in cropped response")
plt.ylabel("Row in cropped response")

plt.show()
