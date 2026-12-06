import cv2
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LogNorm
from matplotlib.colors import ListedColormap
from matplotlib.patches import Circle, Polygon
from matplotlib.path import Path as PlotPath
from matplotlib.widgets import LassoSelector
# Support direct execution from editors as well as python -m.
if __package__ in (None, ""):
    import sys
    from pathlib import Path as _Path
    sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))
    __package__ = "flakefinder.detection"

from .dataset import IMAGE_PATH, LAYER_STYLES, load_image
BINS = 140
MASK_FULL_OPACITY_COUNT = 200
MASK_COLOR_PERCENTILE = 95
MASK_COLOR_GAMMA = 0.65
CHANNEL_PAIRS = (("R", "G"), ("G", "B"), ("R", "B"))
SURFACE_SMOOTH_SIGMA_BINS = 1.0
SURFACE_MAX_GRID = 100
SHOW_SURFACES = False
PEAK_RADIUS_BINS = 3
CLAHE_CLIP_LIMIT = 2.0
GRADIENT_PERCENTILE = 98
MIN_SATURATION = 35
MIN_BRIGHTNESS = 40
COLOR_CLOSE_SIZE = 7
MIN_REGION_AREA = 2000


def make_mask_overlay(layer_masks, ambiguous, selected=None):
    """Color each layer; brighten pixels selected in the color plot."""
    overlay = np.zeros((*ambiguous.shape, 4), dtype=np.uint8)
    for name, mask in layer_masks.items():
        rgb = LAYER_STYLES[name]["rgb"]
        overlay[mask] = (*rgb, 95)
        if selected is not None:
            overlay[mask & selected] = (*rgb, 220)
    if selected is not None:
        unlabelled = selected.copy()
        for mask in layer_masks.values():
            unlabelled &= ~mask
        overlay[unlabelled & ~ambiguous] = (255, 0, 0, 170)
    overlay[ambiguous] = (255, 255, 255, 210)
    return overlay


def plot_image_mask(image, layer_masks, ambiguous):
    """Show all layer masks on top of the microscopy image."""
    fig, ax = plt.subplots(figsize=(10, 7), constrained_layout=True)
    ax.imshow(image)
    ax.imshow(make_mask_overlay(layer_masks, ambiguous))
    ax.set_title("1L green, 2L cyan, 3L orange, 4L magenta; overlap white")
    ax.axis("off")
    plt.show()
    plt.close(fig)


def sobel_magnitude(gray):
    """Combine the horizontal and vertical Sobel gradients."""
    gradient_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gradient_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.magnitude(gradient_x, gradient_y)


def enclosed_color_regions(image):
    """Find colored regions that do not touch the image boundary."""
    hsv = cv2.cvtColor(image, cv2.COLOR_RGB2HSV)
    saturation = hsv[:, :, 1]
    brightness = hsv[:, :, 2]
    candidates = np.uint8(
        (saturation >= MIN_SATURATION) & (brightness >= MIN_BRIGHTNESS)
    )
    kernel = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (COLOR_CLOSE_SIZE, COLOR_CLOSE_SIZE)
    )
    candidates = cv2.morphologyEx(candidates, cv2.MORPH_CLOSE, kernel)

    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        candidates, connectivity=8
    )
    border_labels = np.unique(np.concatenate((
        labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]
    )))

    keep = stats[:, cv2.CC_STAT_AREA] >= MIN_REGION_AREA
    keep[0] = False  # Label 0 is the background.
    keep[border_labels] = False
    return (keep[labels] * 255).astype(np.uint8)


def plot_sobel_gradient(image):
    """Compare Sobel gradients and show enclosed colored shapes."""
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    original_gradient = sobel_magnitude(gray)

    # Local contrast enhancement makes subtle intensity changes more visible.
    enhanced_gray = cv2.createCLAHE(clipLimit=CLAHE_CLIP_LIMIT).apply(gray)
    enhanced_gradient = sobel_magnitude(enhanced_gray)

    # Scale against a high percentile so a few strong edges do not hide weak ones.
    positive = enhanced_gradient[enhanced_gradient > 0]
    scale = np.percentile(positive, GRADIENT_PERCENTILE) if positive.size else 1.0
    enhanced_view = np.clip(
        enhanced_gradient * (255.0 / scale), 0, 255
    ).astype(np.uint8)

    # Color separates the flake from the pale and dark background more reliably
    # than requiring every gradient pixel to complete a loop.
    regions = enclosed_color_regions(image)
    contours, _ = cv2.findContours(regions, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outlined_image = image.copy()
    cv2.drawContours(outlined_image, contours, -1, (255, 0, 0), thickness=12)
    print(f"Enclosed color regions found: {len(contours)}")

    fig, axes = plt.subplots(1, 4, figsize=(20, 6), constrained_layout=True)
    for ax, view, title in zip(
        axes,
        (original_gradient, enhanced_view, regions, outlined_image),
        (
            "Sobel gradient", "Enhanced gradient", "Enclosed color regions",
            "Detected boundaries",
        ),
    ):
        if view.ndim == 2:
            ax.imshow(view, cmap="gray", vmin=0)
        else:
            ax.imshow(view)
        ax.set_title(title)
        ax.axis("off")
    plt.show()
    plt.close(fig)


def rgb_fractions(image):
    """Return per-pixel RGB fractions and a mask of nonblack pixels."""
    rgb = image.astype(np.float32)
    total = rgb.sum(axis=2)
    valid = total > 0
    fractions = np.divide(
        rgb,
        total[..., None],
        out=np.zeros_like(rgb),
        where=valid[..., None],
    )
    channels = {
        name: fractions[:, :, index]
        for index, name in enumerate(("R", "G", "B"))
    }
    return channels, valid


def mask_density_rgba(counts, cmap):
    """Keep sparse label bins visible while giving dense bins more visual weight."""
    positive = counts[counts > 0]
    scale = max(1.0, np.percentile(positive, MASK_COLOR_PERCENTILE))
    strength = np.clip((counts / scale) ** MASK_COLOR_GAMMA, 0.15, 1.0)
    rgba = plt.get_cmap(cmap)(strength.T)
    rgba[:, :, 3] = np.where(
        counts.T > 0,
        0.08 + 0.92 * np.minimum(counts.T / MASK_FULL_OPACITY_COUNT, 1.0),
        0.0,
    )
    return rgba


def plot_density(ax, counts, extent, title, cmap, *, layer_mask=False):
    """Display a histogram with empty bins transparent and nonempty bins on a log scale."""
    ax.set_title(title)
    if not np.any(counts):
        return
    if layer_mask:
        ax.imshow(
            mask_density_rgba(counts, cmap), origin="lower", extent=extent,
            aspect="auto", interpolation="nearest",
        )
        return
    ax.imshow(
        np.ma.masked_equal(counts.T, 0),
        origin="lower",
        extent=extent,
        aspect="auto",
        interpolation="nearest",
        cmap=cmap,
        norm=LogNorm(vmin=1, vmax=max(2, counts.max())),
    )


def plot_histogram_surfaces(x_edges, y_edges, all_counts, layer_counts,
                            x_label, y_label, title):
    """Use color-bin densities as heights above the existing 2D color plane."""
    all_smooth = cv2.GaussianBlur(
        all_counts.astype(np.float32), (0, 0), SURFACE_SMOOTH_SIGMA_BINS
    )
    layer_smooth = {
        name: cv2.GaussianBlur(counts.astype(np.float32), (0, 0), SURFACE_SMOOTH_SIGMA_BINS)
        for name, counts in layer_counts.items()
    }
    x_centers = (x_edges[:-1] + x_edges[1:]) / 2
    y_centers = (y_edges[:-1] + y_edges[1:]) / 2
    x_grid, y_grid = np.meshgrid(x_centers, y_centers, indexing="ij")
    step = max(1, int(np.ceil(max(all_counts.shape) / SURFACE_MAX_GRID)))
    view = (slice(None, None, step), slice(None, None, step))

    surfaces = [
        (np.where(all_smooth >= 0.5, np.log1p(all_smooth), np.nan),
         "All pixels", "viridis"),
    ]
    for name, smooth in layer_smooth.items():
        surfaces.append((
            np.where(smooth >= 0.5, np.log1p(smooth), np.nan),
            name, LAYER_STYLES[name]["cmap"],
        ))
    surface_rows = int(np.ceil(len(surfaces) / 3))
    fig = plt.figure(figsize=(18, 5 * surface_rows), layout="constrained")
    for index, (height, panel_title, cmap) in enumerate(surfaces, 1):
        ax = fig.add_subplot(surface_rows, 3, index, projection="3d")
        ax.plot_surface(
            x_grid[view], y_grid[view], height[view], cmap=cmap,
            linewidth=0, antialiased=False,
            rcount=x_grid[view].shape[0], ccount=x_grid[view].shape[1],
        )
        ax.set(xlabel=x_label, ylabel=y_label, zlabel="log(1 + smoothed pixels/bin)",
               xlim=(x_edges[0], x_edges[-1]),
               ylim=(y_edges[0], y_edges[-1]))
        ax.set_title(panel_title)
        ax.set_box_aspect((1, 1, 0.7))
        ax.view_init(elev=32, azim=-60)
    fig.suptitle(f"{title}: color-density landscapes")
    return fig


def plot_channel_pair(x_name, y_name, fractions, valid, layer_masks):
    x = fractions[x_name]
    y = fractions[y_name]
    x_edges = np.linspace(x[valid].min(), x[valid].max(), BINS + 1)
    y_edges = np.linspace(y[valid].min(), y[valid].max(), BINS + 1)
    bins = (x_edges, y_edges)
    all_counts, _, _ = np.histogram2d(x[valid], y[valid], bins=bins)
    layer_counts = {
        name: np.histogram2d(x[mask], y[mask], bins=bins)[0]
        for name, mask in layer_masks.items()
    }
    extent = (x_edges[0], x_edges[-1], y_edges[0], y_edges[-1])

    panel_count = len(layer_counts) + 2
    rows = int(np.ceil(panel_count / 3))
    fig, grid = plt.subplots(rows, 3, figsize=(17, 5 * rows), constrained_layout=True)
    axes = grid.ravel()
    overlay_ax = axes[panel_count - 1]
    plot_density(axes[0], all_counts, extent, "All pixels", "viridis")
    for index, (name, counts) in enumerate(layer_counts.items(), 1):
        plot_density(axes[index], counts, extent, f"{name} mask pixels",
                     LAYER_STYLES[name]["cmap"], layer_mask=True)
    plot_density(overlay_ax, all_counts, extent, "All layers over all pixels", "Greys")
    for name, counts in layer_counts.items():
        if np.any(counts):
            rgba = mask_density_rgba(counts, LAYER_STYLES[name]["cmap"])
            rgba[:, :, 3] *= 0.5
            overlay_ax.imshow(
                rgba,
                origin="lower", extent=extent, aspect="auto",
                interpolation="nearest",
            )

    for ax in axes[:panel_count]:
        ax.set_xlabel(f"{x_name} / (R+G+B)")
        ax.set_ylabel(f"{y_name} / (R+G+B)")
    for ax in axes[panel_count:]:
        ax.axis("off")
    if SHOW_SURFACES:
        plot_histogram_surfaces(
            x_edges, y_edges, all_counts, layer_counts,
            f"{x_name} / total", f"{y_name} / total", f"{x_name}-{y_name}",
        )



def plot_rgb_plane(image, fractions, valid, layer_masks, ambiguous):
    """Look straight at the normalized RGB plane using triangle coordinates."""
    # The R, G and B corners are (0, 0), (1, 0) and (1/2, sqrt(3)/2).
    # This projection preserves distances within the plane r + g + b = 1.
    x = fractions["G"] + 0.5 * fractions["B"]
    y = (np.sqrt(3) / 2) * fractions["B"]
    x_min, x_max = x[valid].min(), x[valid].max()
    y_min, y_max = y[valid].min(), y[valid].max()
    # Give both axes the same span: equal data scale then also makes square panels.
    span = 1.05 * max(x_max - x_min, y_max - y_min)
    x_center = (x_min + x_max) / 2
    y_center = (y_min + y_max) / 2
    x_edges = np.linspace(x_center - span / 2, x_center + span / 2, BINS + 1)
    y_edges = np.linspace(y_center - span / 2, y_center + span / 2, BINS + 1)
    bins = (x_edges, y_edges)
    all_counts, _, _ = np.histogram2d(x[valid], y[valid], bins=bins)
    layer_counts = {
        name: np.histogram2d(x[mask], y[mask], bins=bins)[0]
        for name, mask in layer_masks.items()
    }
    extent = (x_edges[0], x_edges[-1], y_edges[0], y_edges[-1])

    panel_count = len(layer_counts) + 2
    rows = int(np.ceil(panel_count / 3))
    fig, grid = plt.subplots(rows, 3, figsize=(17, 5.25 * rows), layout="constrained")
    all_axes = grid.ravel()
    axes = all_axes[:panel_count]
    overlay_ax = axes[-1]
    plot_density(axes[0], all_counts, extent, "All pixels", "viridis")
    for index, (name, counts) in enumerate(layer_counts.items(), 1):
        plot_density(axes[index], counts, extent, f"{name} mask pixels",
                     LAYER_STYLES[name]["cmap"], layer_mask=True)
    plot_density(overlay_ax, all_counts, extent, "All layers over all pixels", "Greys")
    for name, counts in layer_counts.items():
        if np.any(counts):
            rgba = mask_density_rgba(counts, LAYER_STYLES[name]["cmap"])
            rgba[:, :, 3] *= 0.5
            overlay_ax.imshow(
                rgba,
                origin="lower", extent=extent, aspect="auto",
                interpolation="nearest",
            )
    for ax in axes:
        ax.set_aspect("equal")
        ax.set_xlabel("g + b/2  (R â†’ G)")
        ax.set_ylabel("âˆš3 Â· b/2  (toward B)")
    # Use otherwise empty panels to compare the measured layer sequence with
    # the RGB intensities that normalization removes. These are observations,
    # not a physical prediction of the next layer.
    layer_centers = []
    for layer_number, (name, mask) in enumerate(layer_masks.items(), 1):
        core = cv2.erode(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        if not np.any(core):
            core = mask
        if np.any(core):
            layer_centers.append((
                layer_number, name,
                float(np.median(x[core])), float(np.median(y[core])),
                np.median(image[core], axis=0),
            ))
    extra_axes = all_axes[panel_count:]
    if len(extra_axes) >= 1 and layer_centers:
        trajectory_ax = extra_axes[0]
        plot_density(trajectory_ax, all_counts, extent,
                     f"Measured layer centers (1L to {len(layer_centers)}L)", "Greys")
        trajectory_ax.plot(
            [row[2] for row in layer_centers],
            [row[3] for row in layer_centers], "k-", linewidth=1.5,
        )
        for layer_number, name, center_x, center_y, _ in layer_centers:
            color = np.asarray(LAYER_STYLES[name]["rgb"]) / 255
            trajectory_ax.scatter(center_x, center_y, s=100, c=[color],
                                  edgecolors="white", linewidths=1.5, zorder=3)
            trajectory_ax.annotate(f"{layer_number}L", (center_x, center_y),
                                   xytext=(7, 7), textcoords="offset points",
                                   color="black", weight="bold")
        trajectory_ax.set(xlabel="g + b/2", ylabel="sqrt(3) b/2")
        trajectory_ax.set_aspect("equal")
        trajectory_ax.set_xlim(extent[:2])
        trajectory_ax.set_ylim(extent[2:])
    if len(extra_axes) >= 2 and layer_centers:
        intensity_ax = extra_axes[1]
        layer_numbers = [row[0] for row in layer_centers]
        raw_medians = np.stack([row[4] for row in layer_centers])
        for channel, color in enumerate("rgb"):
            intensity_ax.plot(layer_numbers, raw_medians[:, channel],
                              marker="o", color=color, label="RGB"[channel])
        intensity_ax.set(title="Measured RGB median by layer",
                         xlabel="Layer number", ylabel="8-bit channel value",
                         xticks=layer_numbers)
        intensity_ax.legend()
    for ax in extra_axes[2:]:
        ax.axis("off")
    fig.suptitle("Normalized RGB plane: left-click a circle, scroll to resize, right-drag a custom shape")
    surface_fig = None
    if SHOW_SURFACES:
        surface_fig = plot_histogram_surfaces(
            x_edges, y_edges, all_counts, layer_counts,
            "g + b/2", "sqrt(3) b/2", "Face-on RGB plane",
        )

    # Inspect which image locations contribute to a selected color-space peak.
    stride = max(1, int(np.ceil(max(image.shape[:2]) / 1400)))
    image_preview = image[::stride, ::stride]
    layer_previews = {
        name: mask[::stride, ::stride] for name, mask in layer_masks.items()
    }
    ambiguous_preview = ambiguous[::stride, ::stride]
    inspect_fig, inspect_ax = plt.subplots(figsize=(11, 7), layout="constrained")
    inspect_ax.imshow(image_preview)
    overlay_artist = inspect_ax.imshow(
        make_mask_overlay(layer_previews, ambiguous_preview)
    )
    inspect_ax.set_axis_off()
    inspect_fig.suptitle("Bright layer colors = selected; red = selected unlabelled; white = mask overlap")
    inspect_ax.set_title("Select a color region in the face-on plot")

    radius_bins = [PEAK_RADIUS_BINS]
    last_center = [None]
    selection_mode = [None]
    x_centers = (x_edges[:-1] + x_edges[1:]) / 2
    y_centers = (y_edges[:-1] + y_edges[1:]) / 2
    x_grid, y_grid = np.meshgrid(x_centers, y_centers, indexing="ij")
    bin_points = np.column_stack((x_grid.ravel(), y_grid.ravel()))
    x_bin = np.floor((x - x_edges[0]) / (x_edges[1] - x_edges[0])).astype(np.int16)
    y_bin = np.floor((y - y_edges[0]) / (y_edges[1] - y_edges[0])).astype(np.int16)
    np.clip(x_bin, 0, BINS - 1, out=x_bin)
    np.clip(y_bin, 0, BINS - 1, out=y_bin)

    shades = [ax.imshow(
        np.ma.masked_all((BINS, BINS)), origin="lower", extent=extent,
        interpolation="nearest", cmap=ListedColormap(["cyan"]), alpha=0.28,
        zorder=5,
    ) for ax in axes]
    circles = [Circle((0, 0), 0, fill=False, color="cyan", linewidth=2,
                      visible=False, zorder=6) for _ in axes]
    polygons = [Polygon(np.zeros((3, 2)), fill=False, color="cyan", linewidth=2,
                        visible=False, zorder=6) for _ in axes]
    for ax, circle, polygon in zip(axes, circles, polygons):
        ax.add_patch(circle)
        ax.add_patch(polygon)

    def show_selected_bins(selected_bins, description):
        shaded = np.ma.masked_where(~selected_bins.T, np.ones((BINS, BINS)))
        for artist in shades:
            artist.set_data(shaded)
        selected = valid & selected_bins[x_bin, y_bin]
        selected_preview = selected[::stride, ::stride]
        overlay_artist.set_data(
            make_mask_overlay(layer_previews, ambiguous_preview, selected_preview)
        )

        selected_count = int(np.count_nonzero(selected))
        layer_summary = ", ".join(
            f"{name}: {np.count_nonzero(selected & mask):,}"
            for name, mask in layer_masks.items()
        )
        ambiguous_count = int(np.count_nonzero(selected & ambiguous))
        inspect_ax.set_title(
            f"{description}: {np.count_nonzero(selected_bins):,} color bins, "
            f"{selected_count:,} image pixels\n"
            f"{layer_summary}; overlap: {ambiguous_count:,}\n"
            "Cyan shading in the plots shows the exact selected bins"
        )
        fig.canvas.draw_idle()
        inspect_fig.canvas.draw_idle()

    def on_click(event):
        if (event.button == 1 and event.inaxes in axes
                and event.xdata is not None and event.ydata is not None):
            last_center[0] = (event.xdata, event.ydata)
            selection_mode[0] = "circle"
            radius = radius_bins[0] * (x_edges[1] - x_edges[0])
            selected_bins = (x_grid - event.xdata) ** 2 + (y_grid - event.ydata) ** 2 <= radius ** 2
            for circle, polygon in zip(circles, polygons):
                circle.center = last_center[0]
                circle.radius = radius
                circle.set_visible(True)
                polygon.set_visible(False)
            show_selected_bins(selected_bins, f"Circle radius {radius_bins[0]} bins")

    def on_scroll(event):
        if event.inaxes in axes and selection_mode[0] == "circle":
            radius_bins[0] = max(1, min(30, radius_bins[0] + (1 if event.button == "up" else -1)))
            center = last_center[0]
            radius = radius_bins[0] * (x_edges[1] - x_edges[0])
            selected_bins = (x_grid - center[0]) ** 2 + (y_grid - center[1]) ** 2 <= radius ** 2
            for circle in circles:
                circle.radius = radius
            show_selected_bins(selected_bins, f"Circle radius {radius_bins[0]} bins")

    def on_lasso(vertices):
        if len(vertices) < 3:
            return
        selection_mode[0] = "lasso"
        selected_bins = PlotPath(vertices).contains_points(bin_points).reshape((BINS, BINS))
        for circle, polygon in zip(circles, polygons):
            circle.set_visible(False)
            polygon.set_xy(vertices)
            polygon.set_visible(True)
        show_selected_bins(selected_bins, "Freehand selection")

    fig.canvas.mpl_connect("button_press_event", on_click)
    fig.canvas.mpl_connect("scroll_event", on_scroll)
    fig._lasso_selectors = [LassoSelector(ax, onselect=on_lasso, button=3) for ax in axes]
    plt.show()
    plt.close(fig)
    plt.close(inspect_fig)
    if surface_fig is not None:
        plt.close(surface_fig)


def main():
    image = load_image(IMAGE_PATH)
    raw_masks = {
        name: load_image(style["path"], True)
        for name, style in LAYER_STYLES.items()
    }
    for name, mask in raw_masks.items():
        if image.shape[:2] != mask.shape:
            raise ValueError(
                f"Image dimensions {image.shape[:2]} do not match "
                f"{LAYER_STYLES[name]['path'].name}: {mask.shape}"
            )

    label_count = np.zeros(image.shape[:2], dtype=np.uint8)
    for mask in raw_masks.values():
        label_count += mask
    ambiguous = label_count > 1
    layer_masks = {
        name: mask & ~ambiguous for name, mask in raw_masks.items()
    }
    if np.any(ambiguous):
        print(f"{np.count_nonzero(ambiguous):,} pixels appear in multiple masks; shown in white.")

    blurred_image = cv2.GaussianBlur(image, (5, 5), sigmaX=1.0)
    plot_image_mask(blurred_image, layer_masks, ambiguous)
    #plot_sobel_gradient(blurred_image)

    fractions, valid = rgb_fractions(image)
    layer_masks = {
        name: mask & valid for name, mask in layer_masks.items()
    }
    for x_name, y_name in CHANNEL_PAIRS:
        plot_channel_pair(x_name, y_name, fractions, valid, layer_masks)
    plt.show()
    plt.close("all")
    plot_rgb_plane(image, fractions, valid, layer_masks, ambiguous & valid)


if __name__ == "__main__":
    main()
