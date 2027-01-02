"""Attended autofocus at the current stage position. Distances in micrometres."""
import argparse
import io
import json
import socket
import time
import warnings

import numpy as np

from flakefinder.imaging.adaptive import Surface, autofocus
from flakefinder.stage_settings import context, load
from . import attended_scan as live

mosaic = live.mosaic
recipe = live.recipe


def focus_here(camera, z, pose, verify, *, step=.5, recovery_steps=4, frames=1,
               metric='log1', roi=None, diagnostic=False, return_start=False,
               z_bounds=None, scene=None, log=None):
    started = time.monotonic()
    start = pose()
    height = start['z_um']
    lens = verify()
    scope = context(dict(xy_port='COM7'), lens[0], start['stage_rotation_deg'],
                    start['stage_rotation_unit_code'])
    limits = z_bounds or load(scope)
    if not limits:
        raise ValueError('Specify --z-bounds LOW HIGH or save with position --remember-z --z-bounds LOW HIGH')
    low, high = limits
    if (not np.isfinite([low, high, height, step]).all() or not low < height < high
            or not 1 <= frames <= 8 or not 3 <= recovery_steps <= 32
            or step <= 0 or abs(step*recipe.Z_SCALE-round(step*recipe.Z_SCALE)) > 1e-6
            or step*recipe.Z_SCALE < 1):
        raise ValueError('Start inside the focus interval and choose a positive native Z increment and valid burst/range')
    if lens[1] == 100:
        warnings.warn('100x Z: check objective clearance before focusing', RuntimeWarning)
    z.args.z_min, z.args.z_max = limits
    z.check(height)
    optics = mosaic.imaging_optics(z.owner)
    if not optics or optics['observation_mode'] != 1:
        raise ValueError('Select brightfield before autofocus')
    first = camera.fresh_frame() if scene is None else mosaic.first_scene_frame(camera, scene)
    delivery = live.Delivery(camera, lens[1], 'bf', optics, first, limits,
                             log if log is not None else io.StringIO(), frames)
    if roi:
        x, y, w, h = roi
        if min(x,y)<0 or min(w,h)<12 or x+w>first.pixels.shape[1] or y+h>first.pixels.shape[0]:
            raise ValueError('Supply an in-frame native ROI X Y WIDTH HEIGHT at least 12 by 12')
    current = start
    if scene is not None and delivery.expected.get('scene')!=scene:
        raise RuntimeError('Camera did not deliver the requested scene')

    def locked():
        live.checkpoint('autofocus')
        if verify() != lens or mosaic.imaging_optics(z.owner) != optics:
            raise RuntimeError('Objective or illumination changed during focus')
        actual = pose()
        mosaic.research.check_pose(actual, current)
        return actual

    def land(target):
        nonlocal current
        previous = locked()
        goal = recipe.snapped_z(target, limits)
        z.check(goal)
        if abs(previous['z_um']-goal) > .02:
            z.move(goal, expected_z=previous['z_um'])
        current = dict(start, z_um=goal)
        current = locked()
        return current['z_um']

    def read(target):
        actual = land(target)
        pixels, _ = delivery.burst(current, 'focus', locked)
        locked()
        if roi:
            pixels = pixels[y:y+h, x:x+w]
        return actual, pixels

    radius = recovery_steps*step
    window = max(low,height-radius), min(high,height+radius)
    result = autofocus(read, Surface(height,'constant'), tuple(start['stage_mm']), window,
                       mode='diagnostic' if diagnostic else 'recover', step=step,
                       recovery_steps=recovery_steps, metric=metric)
    target = result['z_um'] if result['accepted'] and not return_start else height
    final = land(target)
    return dict(result, camera_settings=delivery.settings, start_um=height, final_um=final, objective=lens,
                frames=1 + frames*result['images'],
                elapsed_s=time.monotonic()-started)


def main(argv=None):
    p = argparse.ArgumentParser(prog='ff autofocus', description=__doc__)
    p.add_argument('--metric', choices=['log1','log2','log4','tenengrad','laplacian','brenner','R','G','B','fft'],default='log1')
    p.add_argument('--step', type=float, default=.5)
    p.add_argument('--recovery-steps', type=int, default=4, help='Maximum steps either side of measured Z')
    p.add_argument('--frames', type=int, choices=range(1,9), default=1)
    p.add_argument('--roi', type=int, nargs=4)
    p.add_argument('--z-bounds', type=float, nargs=2)
    p.add_argument('--scene', type=int, choices=range(256), metavar='CODE')
    p.add_argument('--diagnostic', action='store_true')
    p.add_argument('--return-start', action='store_true')
    args = p.parse_args(argv)
    if not live.attended() or socket.gethostname().casefold()!='bolotin18':
        raise PermissionError('Use the attended microscope service on the lab PC')
    with mosaic.research.instruments(None,with_camera=True,with_xy=True) as owned:
        result = focus_here(*owned[:4], **vars(args))
    print(json.dumps(result,default=float,allow_nan=False))
    return 0 if result['accepted'] else 2
