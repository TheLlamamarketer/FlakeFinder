"""Template correlation and local cross tracking, independent of hardware."""

from dataclasses import asdict, dataclass

import cv2
import numpy as np

from flakefinder.imaging.images import gray, read_image


@dataclass
class Cross:
    id: int
    x: float
    y: float
    correlation: float
    angle_deg: float
    scale: float
    width: int
    height: int

    def to_dict(self):
        return asdict(self)


def cross_template(length, arm_fraction=0.22):
    """An analytical matching kernel, never a substitute acquired image."""
    if length < 7 or not 0 < arm_fraction < 1:
        raise ValueError("Invalid cross template dimensions")
    size = int(np.ceil(length * 1.5)) | 1
    image = np.zeros((size, size), np.uint8)
    centre, radius = size//2, length//2
    half_arm = max(1, int(round(length * arm_fraction / 2)))
    image[centre-radius:centre+radius+1, centre-half_arm:centre+half_arm+1] = 255
    image[centre-half_arm:centre+half_arm+1, centre-radius:centre+radius+1] = 255
    return image


def load_template(objective):
    if objective.template:
        template = gray(read_image(objective.template))
    elif objective.cross_length_px:
        template = gray(cross_template(objective.cross_length_px, objective.arm_fraction))
    else:
        raise ValueError("Set a tightly cropped template file or measured cross_length_px for this objective")
    if min(template.shape) < 7 or max(template.shape) > 4096 or template.std() < 1e-6:
        raise ValueError("Template must have contrast and dimensions between 7 and 4096 pixels")
    return template


def detect_crosses(image, objective, *, template_pixels=None):
    source = gray(image)
    template = load_template(objective) if template_pixels is None else gray(template_pixels)
    candidates = []
    angles = np.arange(-objective.rotation_range_deg,
                       objective.rotation_range_deg + objective.rotation_step_deg/2,
                       objective.rotation_step_deg)
    for scale in objective.scales:
        scaled = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        h, w = scaled.shape
        if h > source.shape[0] or w > source.shape[1]:
            continue
        separation = max(3, min(h, w)//3)
        kernel = np.ones((separation | 1, separation | 1), np.uint8)
        for angle in angles:
            matrix = cv2.getRotationMatrix2D(((w-1)/2, (h-1)/2), float(angle), 1)
            rotated = cv2.warpAffine(scaled, matrix, (w, h),
                                     borderMode=cv2.BORDER_CONSTANT,
                                     borderValue=float(np.median(scaled[[0, -1], :])))
            response = cv2.matchTemplate(source, rotated, cv2.TM_CCOEFF_NORMED)
            peaks = (response >= objective.match_threshold) & (response >= cv2.dilate(response, kernel))
            ys, xs = np.nonzero(peaks)
            if len(xs) > 10000:
                raise ValueError("Too many matching peaks; tighten threshold or template")
            for y, x in zip(ys, xs):
                candidates.append(Cross(0, float(x+(w-1)/2), float(y+(h-1)/2),
                                        float(response[y, x]), float(angle), float(scale), w, h))
    selected = []
    for cross in sorted(candidates, key=lambda c: -c.correlation):
        if any(np.hypot(cross.x-c.x, cross.y-c.y) < 0.5*min(cross.width, cross.height, c.width, c.height)
               for c in selected):
            continue
        selected.append(cross)
        if len(selected) > objective.max_crosses:
            raise ValueError("Detected more than max_crosses; check template/threshold")
    selected.sort(key=lambda c: (c.y, c.x))
    for i, cross in enumerate(selected):
        cross.id = i
    return selected


def bounds(cross, shape):
    x = int(round(cross.x - (cross.width-1)/2))
    y = int(round(cross.y - (cross.height-1)/2))
    if x < 0 or y < 0 or x+cross.width > shape[1] or y+cross.height > shape[0]:
        raise ValueError("Cross ROI extends beyond image; partial crosses are excluded")
    return x, y, cross.width, cross.height


class CrossTracker:
    """Track against a fixed reference to avoid accumulating drift."""

    def __init__(self, image, crosses, radius=8, threshold=0.3):
        self.shape, self.radius, self.threshold = image.shape, radius, threshold
        self.references = []
        source = gray(image)
        for cross in crosses:
            x, y, w, h = bounds(cross, source.shape)
            self.references.append((cross, (x, y, w, h), source[y:y+h, x:x+w].copy()))

    def extract(self, image):
        if image.shape != self.shape:
            raise ValueError("Image shape changed within stack")
        # Convert only the small search patches, not the whole frame per target.
        for cross, (x, y, w, h), reference in self.references:
            x0, y0 = max(0, x-self.radius), max(0, y-self.radius)
            x1, y1 = min(image.shape[1], x+w+self.radius), min(image.shape[0], y+h+self.radius)
            response = cv2.matchTemplate(gray(image[y0:y1, x0:x1]), reference, cv2.TM_CCOEFF_NORMED)
            _, correlation, _, (dx, dy) = cv2.minMaxLoc(response)
            px, py = x0+dx, y0+dy
            shift = (px-x, py-y)
            # A peak touching the search boundary can indicate lost tracking.
            boundary = self.radius > 0 and max(abs(shift[0]), abs(shift[1])) >= self.radius
            valid = correlation >= self.threshold and not boundary
            roi = image[py:py+h, px:px+w] if valid else None
            yield cross, roi, float(correlation), shift
