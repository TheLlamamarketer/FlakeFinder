"""Experimental RGB region proposals and overlap-constrained fusion, without hardware."""

from dataclasses import dataclass

import cv2
import numpy as np

from flakefinder.analysis.flake_candidates import fit_substrate


@dataclass(frozen=True)
class Settings:
    signal: str = "RGB directions"
    threshold: float = .04
    morph_um: float = .9
    minimum_extent_um: float = 5.
    minimum_area_um2: float = 5.
    bright_halo_um: float = 0.


@dataclass
class Region:
    x: int
    y: int
    mask: np.ndarray
    color: np.ndarray
    strength: float
    texture: float
    edge: bool

    @property
    def bbox(self):
        h, w = self.mask.shape
        return (self.x, self.y, self.x+w, self.y+h)

    @property
    def center(self):
        y, x = np.where(self.mask)
        return np.array([self.x+x.mean(), self.y+y.mean()])


def prepare(image, pitch, step=4, *, gain=None, anchor=None):
    """Block-average a native image and estimate oxide at the analysis resolution."""
    h, w = image.shape[:2]
    if h % step or w % step:
        raise ValueError("Native dimensions must be divisible by the analysis step")
    size = (w//step, h//step)
    if step == 1:
        sample = image.astype(np.float32)
        good = cv2.inRange(image, (8.,8.,8.), (253.,253.,253.))>0
    else:
        sample = cv2.resize(np.asarray(image, dtype=np.float32), size, interpolation=cv2.INTER_AREA)
        native_good = cv2.inRange(image, (8.,8.,8.), (253.,253.,253.))
        good = cv2.resize(native_good.astype(np.float32), size, interpolation=cv2.INTER_AREA) >= 254.99
    if gain is not None:
        sample *= gain
    if anchor is None and np.count_nonzero(good[::4, ::4]) >= 40:
        anchor = np.median(sample[::4, ::4][good[::4, ::4]], axis=0)
    if anchor is None:
        raise ValueError("Insufficient valid support for an oxide reference")
    oxide, proof = fit_substrate(sample, good, np.asarray(anchor))
    if oxide is None:
        raise ValueError(f"No supported oxide surface: {proof}")
    contrast = sample/oxide-1
    sigma = max(.5, .42/(pitch*step))
    weight = cv2.GaussianBlur(good.astype(np.float32), (0, 0), sigma)
    smooth = cv2.GaussianBlur(contrast*good[..., None], (0, 0), sigma)/np.maximum(weight[..., None], .01)
    return contrast, smooth, good & (weight > .8), ~good | (contrast.max(axis=2) > .55)


def propose(prepared, pitch, settings, *, score_override=None):
    """Grow region support from a stronger color core and retain edge fragments."""
    contrast, smooth, valid, bright = prepared
    r, g, b = cv2.split(smooth)
    if score_override is not None:
        if score_override.shape != valid.shape or not np.isfinite(score_override).all():
            raise ValueError("A proposal score must be finite and match the prepared image")
        score = score_override
    elif settings.signal == "red":
        score = -r
    elif settings.signal == "red–green":
        score = np.minimum(g-r, -2*r)
    elif settings.signal == "joint RGB":
        # Orthonormal chromatic plane, scaled to match a two-channel color difference.
        score = np.sqrt((r-g)**2+(r+g-2*b)**2/3)
    elif settings.signal == "RGB directions":
        # Two directions from the prior provisional terrace RGB contrast signs.
        # The second branch admits green-dominant regions with zero or positive red.
        score = np.maximum(.5*(g+b)-r, g-.5*(r+b))
        score = np.minimum(score, 2*np.maximum(g,b))
    else:
        raise ValueError(f"Unknown proposal signal: {settings.signal}")
    halo = round(settings.bright_halo_um/pitch)
    if halo > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*halo+1, 2*halo+1))
        valid = valid & (cv2.dilate(bright.astype(np.uint8),kernel)==0)
    core = valid & (score >= settings.threshold)
    weak = valid & (score >= .58*settings.threshold)
    # Keep folds and chip edges visible in the audit. Mask extreme intensities,
    # where a local-oxide thin-film contrast is poorly defined.
    weak &= (smooth.min(axis=2) > -.55) & (smooth.max(axis=2) < .65)
    binary = weak.astype(np.uint8)
    radius = round(settings.morph_um/pitch)
    if radius > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel, borderType=cv2.BORDER_REPLICATE)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, borderType=cv2.BORDER_REPLICATE)
        binary &= valid
    _, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    support = np.bincount(labels[core], minlength=len(stats))
    result = []
    height, width = valid.shape
    for i in np.flatnonzero(support[1:] >= max(2, np.ceil(.6/pitch**2)))+1:
        x, y, w, h, count = map(int, stats[i])
        extent = max(w, h)*pitch
        if count > .12*valid.size or count/(w*h) < .15:
            continue
        edge = x == 0 or y == 0 or x+w == width or y+h == height
        # Merge pieces before applying the full size cut when the frame truncates one.
        if extent < settings.minimum_extent_um*(.4 if edge else 1):
            continue
        if count*pitch**2 < settings.minimum_area_um2*(.25 if edge else 1):
            continue
        mask = labels[y:y+h, x:x+w] == i
        patch = contrast[y:y+h, x:x+w][mask]
        color = np.median(patch, axis=0)
        texture = np.median(np.linalg.norm(patch-color, axis=1))
        result.append(Region(x, y, mask, color, float(np.median(score[y:y+h, x:x+w][mask])),
                             float(texture), edge))
    return result


def intersection(a, b, delta):
    """Count region overlap with b translated into the tile coordinates of a."""
    ax, ay, ar, ab = a.bbox
    dx, dy = np.rint(delta).astype(int)
    bx, by, br, bb = np.array(b.bbox) + (dx, dy, dx, dy)
    x, y, r, bottom = max(ax, bx), max(ay, by), min(ar, br), min(ab, bb)
    if r <= x or bottom <= y:
        return 0
    return int(np.count_nonzero(a.mask[y-ay:bottom-ay, x-ax:r-ax] &
                                b.mask[y-by:bottom-by, x-bx:r-bx]))


def fuse(regions, origins, links, pitch, settings):
    """Merge mutually corroborated masks in registered overlaps and union their areas."""
    regions = [list(tile) for tile in regions]
    roots = {(i, j): (i, j) for i, tile in enumerate(regions) for j in range(len(tile))}
    support_tiles = {k:{k[0]} for k in roots}

    def root(k):
        while roots[k] != k:
            roots[k] = roots[roots[k]]
            k = roots[k]
        return k

    for i, j, delta in links:
        matches = []
        if not regions[i] or not regions[j]:
            continue
        boxes = np.asarray([b.bbox for b in regions[j]])+np.tile(np.rint(delta).astype(int),2)
        areas = np.array([b.mask.sum() for b in regions[j]])
        for u, a in enumerate(regions[i]):
            x,y,r,bottom = a.bbox
            possible = np.flatnonzero((boxes[:,0]<r)&(boxes[:,2]>x)&(boxes[:,1]<bottom)&(boxes[:,3]>y))
            area = a.mask.sum()
            for v in possible:
                shared = intersection(a, regions[j][v], delta)
                if shared >= 3 and shared/min(area, areas[v]) >= .23:
                    matches.append((shared, u, int(v)))
        used_a, used_b = set(), set()
        for _, u, v in sorted(matches, reverse=True):
            head, tail = root((i, u)), root((j, v))
            if u not in used_a and v not in used_b and support_tiles[head].isdisjoint(support_tiles[tail]):
                roots[tail] = head
                support_tiles[head] |= support_tiles[tail]
                used_a.add(u)
                used_b.add(v)
    groups = {}
    for k in roots:
        groups.setdefault(root(k), []).append(k)
    fused = []
    for keys in groups.values():
        members = [regions[i][j] for i, j in keys]
        boxes = np.array([np.array(region.bbox)+np.tile(np.rint(origins[i]).astype(int), 2)
                          for (i, _), region in zip(keys, members, strict=True)])
        x, y = boxes[:, :2].min(axis=0)
        w, h = boxes[:, 2:].max(axis=0)-(x, y)
        canvas = np.zeros((h, w), bool)
        for (a, b, c, d), region in zip(boxes, members, strict=True):
            canvas[b-y:d-y, a-x:c-x] |= region.mask
        if max(w, h)*pitch < settings.minimum_extent_um or canvas.sum()*pitch**2 < settings.minimum_area_um2:
            continue
        best = max(members, key=lambda a: (not a.edge, a.mask.sum()))
        joined = Region(int(x), int(y), canvas, best.color, best.strength, best.texture,
                        all(region.edge for region in members))
        fused.append((joined, keys))
    return fused
