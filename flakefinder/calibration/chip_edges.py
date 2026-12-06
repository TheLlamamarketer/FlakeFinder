"""Locate a chip boundary from operator-identified edge points in original images."""

from pathlib import Path

import numpy as np

from flakefinder.imaging.images import read_image
from flakefinder.calibration.objective_review import observation, verify_profile


SIDES = ("x_low", "y_low", "x_high", "y_high")


def analyze(root, optics, mag):
    lens = optics["objectives"][str(mag)]
    matrix = np.asarray(lens["pixel_to_stage_um"])
    mid = (np.asarray(lens["frame_wh"])-1)/2
    offset = np.asarray(lens["parcentric_vs_50_um"])/1000
    sides = {}
    for side in SIDES:
        rows = []
        for index in (1, 2):
            folder = root/f"{side}_{index}"
            if not folder.is_dir():
                continue
            point = observation(folder)
            if (point["objective"] != mag or point["slot"] != lens["slot"]
                    or point["feature_id"] != folder.name or point["mounting_id"] != optics["mounting_id"]
                    or point["stage_rotation_unit_code"] != optics["stage_rotation_unit_code"]
                    or abs(point["stage_rotation_deg"]-optics["stage_rotation_deg"]) > .02):
                raise ValueError(f"{folder.name}: use verified edge observations from this objective and mounting")
            verify_profile(point["metadata"], lens["profile"])
            pixel = np.asarray(point["pixel"])
            xy = point["stage_mm"]+matrix@(pixel-mid)/1000-offset
            rows.append(dict(xy_at_50_mm=xy.tolist(), pixel=pixel.tolist(), z_um=point["z_um"],
                             source=str(folder.resolve())))
        sides[side] = rows
    corners = None
    transform = None
    if all(len(rows) == 2 for rows in sides.values()):
        lines = []
        for rows in sides.values():
            a, b = [np.asarray(row["xy_at_50_mm"]) for row in rows]
            d = b-a
            if np.linalg.norm(d) < .10:
                raise ValueError("Separate the two marks on each side by at least 0.10 mm")
            normal = np.array([-d[1], d[0]])/np.linalg.norm(d)
            lines.append((normal, normal@a))
        points = []
        for (a, c), (b, d) in zip(lines, lines[1:]+lines[:1]):
            m = np.array([a, b])
            if np.linalg.cond(m) > 5:
                raise ValueError("Adjacent marked edges do not define stable corners")
            points.append(np.linalg.solve(m, [c, d]))
        vertices = np.array(points)
        edges = np.roll(vertices, -1, axis=0)-vertices
        next_edges = np.roll(edges, -1, axis=0)
        turns = edges[:, 0]*next_edges[:, 1]-edges[:, 1]*next_edges[:, 0]
        if not (np.all(turns > 0) or np.all(turns < 0)):
            raise ValueError("Check the optical identities and order of the four edges")
        corners = vertices.tolist()
        transform = dict(origin_xy_at_50_mm=corners[0],
                         stage_mm_per_chip_mm=np.column_stack(
                             (edges[0]/np.linalg.norm(edges[0]), -edges[3]/np.linalg.norm(edges[3]))).tolist())
    return dict(mounting_id=optics["mounting_id"], objective=mag, sides=sides,
                verified_sides=[side for side, rows in sides.items() if rows],
                inferred_corners_xy_at_50_mm=corners, chip_to_stage=transform)


def figures(dest, result):
    from flakefinder.analysis.evidence_plots import manifest, plt, save_figure

    fig, axes = plt.subplots(2, 4, figsize=(11, 4.6), layout="constrained")
    sources = []
    for side, column in zip(SIDES, axes.T):
        for i, ax in enumerate(column):
            ax.axis("off")
            if i >= len(result["sides"][side]):
                continue
            row = result["sides"][side][i]
            path = Path(row["source"])/"observation.png"
            sources.extend((path, path.with_name("observation.json")))
            ax.imshow(read_image(path))
            ax.plot(*row["pixel"], marker="+", color="#e92230", markersize=10)
            ax.set_title(f"{side.replace('_', ' ')} · {i+1}", fontsize=9)
    paths = save_figure(fig, dest, "optically_marked_edges")
    manifest(dest, sources, {"optically_marked_edges": paths}, code=(__file__,))
