"""Measure stream startup in one fixed ROI using one-second bins."""

import csv
from statistics import median

import numpy as np

from flakefinder.imaging.focus import tenengrad
from flakefinder.imaging.images import gray, write_json


class StartupStability:
    def __init__(self, seconds, roi_size):
        self.seconds = seconds
        self.roi_size = roi_size
        self.first = None
        self.bins = [[] for _ in range(seconds)]
        self.result = None

    def add(self, elapsed, frame):
        if self.first is None:
            self.first = elapsed
        second = int(elapsed - self.first)
        if second >= self.seconds:
            return True
        pixels = frame.pixels
        height, width = pixels.shape[:2]
        size = min(height, width, self.roi_size)
        x, y = (width-size)//2, (height-size)//2
        roi = pixels[y:y+size,x:x+size]
        meta = frame.metadata
        settings = tuple(meta[k] for k in ('exposure_us', 'gain', 'exposure_mode', 'color_format'))
        self.bins[second].append((float(gray(roi).mean()), tenengrad(roi), settings,
                                  float(np.mean(roi == np.iinfo(roi.dtype).max))))
        return False

    def save(self, directory, completed):
        rows = []
        for i, samples in enumerate(self.bins):
            settings = {sample[2] for sample in samples}
            rows.append({'second_after_first': i, 'frames': len(samples),
                         'brightness': median(s[0] for s in samples) if samples else None,
                         'tenengrad': median(s[1] for s in samples) if samples else None,
                         'clipped_fraction': max((s[3] for s in samples), default=None),
                         'settings': repr(next(iter(settings))) if len(settings) == 1 else None})
        baseline = rows[-3:]
        tolerances = {'brightness': .01, 'tenengrad': .05, 'frames': .20}
        stable = None
        if completed and all(row['frames'] and row['settings'] for row in baseline):
            reference = {key: median(r[key] for r in baseline) for key in tolerances}
            settings = baseline[-1]['settings']

            def agrees(row):
                return (row['settings'] == settings and row['frames'] > 0 and
                        all(abs(row[key]-reference[key]) <= fraction*max(abs(reference[key]), 1e-9)
                            for key, fraction in tolerances.items()))

            for row in reversed(rows):
                if not agrees(row):
                    break
                stable = row['second_after_first']
            if stable is not None and self.seconds-stable < 3:
                stable = None
        self.result = {'first_frame_s': self.first, 'stable_from_s': None if stable is None else self.first+stable,
                       'measured_seconds_after_first': self.seconds, 'completed': completed,
                       'status': 'stable' if stable is not None else 'no_plateau' if completed else 'incomplete',
                       'relative_tolerances': tolerances, 'center_roi_max_px': self.roi_size,
                       'reference': 'Median of final three one-second bins. Requires at least three agreeing bins through the end.',
                       'timing_origin': 'Host time immediately before opening the camera. One-second resolution.'}
        with (directory/'startup_stability.csv').open('x', newline='', encoding='utf8') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        write_json(directory/'startup_stability.json', self.result)
        return self.result
