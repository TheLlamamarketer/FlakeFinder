"""Render focus scores at a fixed cross."""
from collections import defaultdict
from statistics import mean

import cv2
import numpy as np


def snapshot(block, limits):
    rows = block["samples"]
    early = tuple((z, score) for row in rows for z, score in zip(row["measured_um"], row["scores"]))
    late = tuple((z, score) for row in rows
                 for z, score in zip(row.get("reference_um", ()), row.get("reference_scores", ())))
    fits = tuple(block.get(name, {}).get("z_um") if block.get(name, {}).get("accepted") else None
                 for name in ("early", "late"))
    title = block["name"].replace("_", " ")
    return title, tuple(limits), early, late, fits, block["direction"] != "step_checks"


def draw(plot):
    title, (z_min, z_max), early, late, fits, connect = plot
    image = np.full((258, 640, 3), (29, 29, 29), dtype=np.uint8)
    white, grid = (225, 225, 225), (68, 68, 68)
    colors = ((240, 192, 83), (94, 180, 246))
    left, top, right, bottom = 83, 56, 614, 214
    scores = [y for _, y in (*early, *late)]
    lo, hi = (min(scores), max(scores)) if scores else (0., 1.)
    pad = max((hi-lo)*.08, abs(hi)*.002, 1e-8)
    lo, hi = lo-pad, hi+pad
    z_min, z_max = z_min-.02, z_max+.02

    def label(text, x, y, color=white, size=.4):
        cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, size, color, 1, cv2.LINE_AA)

    def pixel(x, y):
        return (round(left + (x-z_min)/(z_max-z_min)*(right-left)),
                round(bottom - (y-lo)/(hi-lo)*(bottom-top)))

    label(f"Focus score  |  {title}", 16, 24, size=.53)
    label("LoG score", 16, 46)
    for index in range(5):
        y = lo + (hi-lo)*index/4
        _, py = pixel(z_min, y)
        cv2.line(image, (left, py), (right, py), grid)
        label(f"{y:.4g}", 16, py+4)
        x = z_min + (z_max-z_min)*index/4
        px, _ = pixel(x, lo)
        cv2.line(image, (px, top), (px, bottom), grid)
        label(f"{x:.2f}", px-18, bottom+17)
    label("Measured Z (um)", 285, 250)
    for color, series, fit, legend, x in zip(colors, (early, late), fits,
                                             ("Sweep frames", "Later reference"), (315, 449)):
        if not series:
            continue
        label(legend, x, 46, color)
        grouped = defaultdict(list)
        for z, score in series:
            cv2.circle(image, pixel(z, score), 3, color, 1, cv2.LINE_AA)
            grouped[z].append(score)
        means = [pixel(z, mean(grouped[z])) for z in sorted(grouped)]
        if connect and len(means) > 1:
            cv2.polylines(image, [np.asarray(means, np.int32)], False, color, 1, cv2.LINE_AA)
        if fit is not None and z_min <= fit <= z_max:
            px, _ = pixel(fit, lo)
            for y in range(top, bottom, 8):
                cv2.line(image, (px, y), (px, min(y+4, bottom)), color, 1)
    return image
