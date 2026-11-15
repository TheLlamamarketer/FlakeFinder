"""Inspect a finite synthetic target before measuring focus.

This first experiment supplies the scene and plots. Add your existing edge-width
measurement to selected_profile next; focus estimation is deliberately not added.
Earlier experiments remain in blur.py and blur_libraries.py.
"""

import cv2
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Rectangle


# Synthetic scene: array indices are [row, column], distances are in pixels.
image_height = 500
image_width = 500
edge_intensity = 10.0
box_top, box_bottom = 150, 350
box_left, box_right = 150, 350

# The averaging strip crosses only the box's left edge, away from its corners.
row_start, row_stop = 225, 275
column_start, column_stop = 80, 220

# Illustrative blur model, not a calibration of a real objective.
minimum_blur_sigma = 1.5  # Pixels at synthetic best focus.
derivative_scale = 1.0  # Fixed processing scale for the measurement you add next.
k = 3.31  # Pixels squared per micrometre squared.
true_focus_z = 0.093  # Micrometres; used only to generate synthetic frames.
stack_spacing = 0.2  # Micrometres; this script does not control hardware.
stack_half_range = 1.2  # Micrometres around zero.
input_noise_std = 0.0
output_noise_std = 0.0
random_seed = 0

# Generate a finite target: it contains a rising edge and a falling edge.
sharp_image = np.zeros((image_height, image_width))
sharp_image[box_top:box_bottom, box_left:box_right] = edge_intensity
rng = np.random.default_rng(random_seed)
input_image = sharp_image + rng.normal(0, input_noise_std, size=sharp_image.shape)

steps_each_side = int(np.floor(stack_half_range / stack_spacing + 1e-9))
heights = stack_spacing * np.arange(-steps_each_side, steps_each_side + 1)

# Preview the middle sampled height and the low end of the stack.
# Selection uses the sampling grid, not the hidden true focus height.
preview_heights = [heights[np.argmin(np.abs(heights))], heights[0]]
previews = [("Sharp reference (no blur or noise)", sharp_image)]
for z in preview_heights:
    sigma = np.sqrt(minimum_blur_sigma**2 + k * (z - true_focus_z)**2)
    radius = int(np.ceil(4 * sigma))
    kernel_size = 2 * radius + 1
    frame = cv2.GaussianBlur(
        input_image,
        (kernel_size, kernel_size),
        sigmaX=sigma,
        sigmaY=sigma,
        borderType=cv2.BORDER_REFLECT_101,
    )
    frame += rng.normal(0, output_noise_std, size=frame.shape)
    previews.append((f"z = {z:+.2f} um; sigma = {sigma:.2f} px", frame))

# Input to your next measurement: a local profile, in original column coordinates.
selected_frame = previews[1][1]
selected_profile = selected_frame[row_start:row_stop, column_start:column_stop].mean(axis=0)
selected_positions = np.arange(column_start, column_stop)
print("Sampled Z positions (um):", heights)
print("Selected profile shape:", selected_profile.shape)
print("Next: measure the rising edge in selected_profile using selected_positions.")

# Inspection plots: same image coordinates and color scale in every panel.
fig = plt.figure(figsize=(14, 8), constrained_layout=True)
grid = fig.add_gridspec(2, 3)
image_axes = [fig.add_subplot(grid[0, column]) for column in range(3)]
profile_ax = fig.add_subplot(grid[1, :])
color_min = min(frame.min() for _, frame in previews)
color_max = max(frame.max() for _, frame in previews)
columns = np.arange(image_width)

for ax, (title, frame) in zip(image_axes, previews):
    ax.imshow(frame, cmap="viridis", vmin=color_min, vmax=color_max)
    ax.add_patch(Rectangle(
        (column_start - 0.5, row_start - 0.5),
        column_stop - column_start,
        row_stop - row_start,
        fill=False, edgecolor="red", linewidth=1.5,
    ))
    ax.set_title(title)
    ax.set_xlabel("Column (pixels)")
    ax.set_ylabel("Row (pixels)")
    full_profile = frame[row_start:row_stop, :].mean(axis=0)
    profile_ax.plot(columns, full_profile, label=title)

profile_ax.axvspan(
    column_start - 0.5, column_stop - 0.5,
    color="red", alpha=0.08, label="Selected measurement window",
)
profile_ax.axvline(box_left - 0.5, color="gray", linestyle=":")
profile_ax.axvline(box_right - 0.5, color="gray", linestyle=":")
profile_ax.set_title("Profiles averaged over the same row band")
profile_ax.set_xlabel("Column (pixels)")
profile_ax.set_ylabel("Intensity")
profile_ax.legend()
plt.show()
