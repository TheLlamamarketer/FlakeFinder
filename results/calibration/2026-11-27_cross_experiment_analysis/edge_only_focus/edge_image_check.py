"""Compare taught edge images and stack images at the same physical sites."""

import argparse
from pathlib import Path, PureWindowsPath
import sys

import numpy as np
from scipy.ndimage import gaussian_filter1d

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze import cv2, load_rgb, metrics, plt, read_json, write_csv


def edge_position(rgb):
    vertical = rgb.shape[0] > rgb.shape[1]
    profile = np.median(rgb, axis=0 if vertical else 1)
    gradient = np.linalg.norm(gaussian_filter1d(profile, 4, axis=0, order=1), axis=1)
    return np.argmax(gradient[16:-16]) + 16


def score(rgb):
    return metrics(rgb, False)[0]["gray LoG 2"]


def compare(folder, output):
    accepted = {p["site"] for p in read_json(folder / "edge_plane.json")["edges"]}
    taught = read_json(folder / "manual-outline-and-plane.json")
    picks = {p["file"]: p["edge_px"] for p in taught["edge_sites"]}
    paths = sorted((folder / "observations").glob("*/observation.json"))
    fig, axes = plt.subplots(len(paths), 3, figsize=(10, 18))
    fig.subplots_adjust(top=.944, bottom=.055, left=.10, right=.975, wspace=.12, hspace=.44)
    fig.suptitle("The physical chip edge in the teaching image and focus stack", fontsize=17, y=.983)
    titles = ("Manual teaching snapshot", "Stack sample at manual Z", "Best upward stack sample")
    rows = []
    for path, panels in zip(paths, axes, strict=True):
        name = path.parent.name
        obs = read_json(path)
        source = PureWindowsPath(obs["source_snapshot"])
        base = folder / "stacks" / name
        stack = read_json(base / "stack.json")
        x, y, w, h = stack["roi_xywh"]
        teaching = load_rgb(folder / source.parent.name / source.name)[y:y+h, x:x+w]
        stack_zs = {d: stack["focus"]["log_energy"][d] for d in ("forward", "reverse")}
        row = {"site": name, "accepted_in_original_plane": name in accepted,
               "manual_z_um": obs["z_um"], "manual_teaching_single_frame_log": score(teaching),
               "stack_xy_shift_um": np.linalg.norm(np.subtract(stack["stage_mm"], obs["stage_mm"])) * 1000}
        vertical = h > w
        offset = x if vertical else y
        row["taught_edge_pick_sensor_px"] = picks[source.name][0 if vertical else 1]
        row["teaching_roi_transition_sensor_px"] = edge_position(teaching) + offset
        images = [teaching]
        for direction, curve in stack_zs.items():
            zs = np.array(curve["z_positions_um"])
            scores = np.array(curve["scores"])
            indices = [np.argmin(abs(zs - obs["z_um"])), np.argmax(scores)]
            for index, label in zip(indices, ("manual", "best"), strict=True):
                z = zs[index]
                names = [f["path"] for f in stack["frames"]
                         if f["direction"] == direction and np.isclose(f["z_um"], z, atol=.001, rtol=0)]
                first, second = [load_rgb(base / PureWindowsPath(name).name) for name in names]
                pixels = cv2.addWeighted(first, .5, second, .5, 0)
                np.testing.assert_allclose(score(pixels), scores[index], rtol=1e-6)
                row[f"{direction}_{label}_z_um"] = z
                row[f"{direction}_{label}_log"] = scores[index]
                row[f"{direction}_{label}_transition_sensor_px"] = edge_position(pixels) + offset
                if direction == "forward":
                    images.append(pixels)
            row[f"{direction}_manual_percent_of_best"] = 100 * scores[indices[0]] / scores[indices[1]]
        rows.append(row)
        for i, (ax, img) in enumerate(zip(panels, images, strict=True)):
            ax.imshow(np.rot90(img) if vertical else img, interpolation="nearest")
            ax.set_xticks([])
            ax.set_yticks([])
            for spine in ax.spines.values():
                spine.set_visible(False)
            if i == 0:
                ax.set_ylabel(name.replace("_", " ") + (" *" if name in accepted else ""),
                              labelpad=9, rotation=0, ha="right", va="center", fontsize=9)
            z = [obs["z_um"], row["forward_manual_z_um"], row["forward_best_z_um"]][i]
            ax.set_xlabel(f"Z {z:.2f} µm · LoG {score(img):.3f}", labelpad=1, fontsize=8)
            if path == paths[0]:
                ax.set_title(titles[i], fontsize=11, pad=9)
    fig.text(.1, .019, "* Used in the automatic plane. Vertical strips rotated for display. Teaching uses one frame; stack samples average two.", fontsize=9)
    fig.savefig(output / "edge-teaching-vs-stack.png", dpi=150)
    plt.close(fig)
    write_csv(output / "edge-teaching-vs-stack.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edge_folder", type=Path)
    args = parser.parse_args()
    compare(args.edge_folder, Path(__file__).resolve().parent)
