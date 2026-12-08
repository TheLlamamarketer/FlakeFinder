"""Locate a chip boundary from operator-identified edge points in original images."""

from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d, map_coordinates
from scipy.signal import find_peaks

from flakefinder.imaging.images import read_image
from flakefinder.calibration.objective_review import observation, verify_profile


SIDES = ("x_low", "y_low", "x_high", "y_high")


def assess_edge(image, center, matrix, tangent, outward, *, half_span=145, half_tangent=120):
    """Rank straight transitions using the detached pilot's chromatic and intensity signals."""
    matrix = np.asarray(matrix,float)
    normal_px = matrix.T @ outward
    normal_px /= np.linalg.norm(normal_px)
    tangent_px = np.linalg.solve(matrix,tangent)
    tangent_px /= np.linalg.norm(tangent_px)
    distance = np.arange(-half_span,half_span+1,2.)
    across = np.linspace(-half_tangent,half_tangent,23)
    coords = np.asarray(center)+across[:,None,None]*tangent_px+distance[None,:,None]*normal_px
    h,w = image.shape[:2]
    if np.any(coords<0) or np.any(coords >= [w-1,h-1]):
        return dict(status="insufficient_field_coverage")
    rgb = [map_coordinates(image[...,i].astype(np.float32),coords[...,::-1].transpose(2,0,1),order=1)
           for i in range(3)]
    signals = {"red_minus_blue":(rgb[0]-rgb[2],3.),"green":(rgb[1],10.),
               "red":(rgb[0],10.),"blue":(rgb[2],10.)}
    candidates = []
    for name,(signal, minimum) in signals.items():
        data = gaussian_filter1d(signal,2.,axis=1)
        profile = np.median(data,axis=0)
        gradient = np.gradient(profile)
        peaks = find_peaks(abs(gradient))[0]
        peaks = sorted((i for i in peaks if 15 <= i < len(distance)-15),key=lambda i:abs(gradient[i]),reverse=True)
        for peak in peaks[:4]:
            step = float(np.median(profile[peak+8:peak+15])-np.median(profile[peak-15:peak-8]))
            if abs(step)<minimum or abs(gradient[peak])<.35:
                continue
            left,right = peak-7,peak+8
            maxima = left+np.argmax(np.sign(step)*np.gradient(data,axis=1)[:,left:right],axis=1)
            offsets = distance[maxima]
            slope, intercept = np.polyfit(across,offsets,1)
            deviation = offsets-(across*slope+intercept)
            good = abs(deviation) <= 4
            share = float(good.mean())
            if share<.75 or abs(slope)>.13:
                continue
            residual = float(np.sqrt(np.mean(deviation[good]**2)))
            score = abs(step)/minimum*share/(1+residual+.02*abs(intercept))
            candidates.append(dict(status="supported",signal=name,contrast_dn=step,straight_share=share,
                                   residual_px=residual,offset_px=float(intercept),
                                   pixel=(np.asarray(center)+intercept*normal_px).tolist(),score=float(score)))
    return max(candidates,key=lambda row:row["score"]) if candidates else dict(status="no_supported_straight_transition")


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
            verify_profile(point["metadata"], lens["profile"], optics=point.get("optics"))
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
