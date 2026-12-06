"""Replay the 4 December saved pixels and journals on the analysis computer."""
from collections import Counter
import hashlib
import json
from pathlib import Path

import numpy as np
from flakefinder.imaging.images import read_image
from flakefinder.imaging.log_backends import grayscale_energy


def saved_frame(folder, name):
    """The take-home archive may carry PNG copies under the same stem."""
    path = folder / name
    if path.is_file():
        return path
    if path.suffix.lower() in ('.tif', '.tiff') and path.with_suffix('.png').is_file():
        return path.with_suffix('.png')
    raise FileNotFoundError(path)


def review(root):
    root = Path(root)
    sources = {}
    def read(path):
        raw = path.read_bytes()
        sources[path.relative_to(root).as_posix()] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)

    remaining, = root.glob('remaining-*')
    stacks = {}
    for folder in sorted(remaining.glob('*-stack')):
        d = read(folder/'stack.json')
        errors = []
        formats = Counter()
        for row in d['frames']:
            path = saved_frame(folder, row['path'])
            formats[path.suffix] += 1
            pixels = read_image(path)
            if list(pixels.shape[:2][::-1]) != d['roi_xywh'][2:]:
                raise ValueError(f'Unexpected ROI geometry at {path}')
            value = grayscale_energy(pixels, d['log_sigma_px'], d['log_backend'])
            errors.append(abs(value-row['log_energy']))
        peaks = d['focus']['log_energy']
        stacks[folder.name] = dict(status=d['status'], objective=d['objective'], n_frames=len(errors),
            pixel_files=dict(formats), maximum_absolute_score_difference=max(errors), feature=d['feature_id'],
            forward=peaks['forward']['z_um'], reverse=peaks['reverse']['z_um'],
            accepted=[peaks[k]['accepted'] for k in ('forward','reverse')], z_unit='um')

    observations = {}
    for mode in ('BF','DF'):
        folder = remaining/mode
        d = read(folder/'observation.json')
        pixels = read_image(folder/'observation.png')
        observations[mode] = dict(stage_mm=d['stage_mm'], z_um=d['z_um'], objective=d['objective'],
            exposure_us=d['metadata']['exposure_us'], gain=d['metadata']['gain'], wb=d['white_balance_rgb'],
            illumination=d['illumination'], median_rgb_dn=np.median(pixels,axis=(0,1)).tolist())
    sweeps = []
    for path in sorted(remaining.glob('DF-exposure/*/results.json')):
        d = read(path)
        settings = []
        for s in d['settings']:
            errors, levels, clips = [], [], []
            for frame in s['frames']:
                im = read_image(saved_frame(path.parent, frame['image']))
                mean = im.mean(axis=(0,1))
                levels.append(mean)
                clips.append(float((im == np.iinfo(im.dtype).max).mean()))
                errors.append(float(np.max(abs(mean-frame['mean_rgb']))))
            settings.append(dict(exposure_us=s['exposure_us'], gain=s['gain'], wb=s['white_balance_rgb'],
                frames=len(levels), mean_rgb_dn=np.mean(levels,axis=0).tolist(),
                max_clipped_channel_fraction=max(clips), max_mean_rgb_difference_dn=max(errors)))
        sweeps.append(dict(journal=path.relative_to(root).as_posix(), illumination=d['illumination_operator_recorded'],
                           objective=d['objective_operator_selected'], settings=settings))

    edges = {}
    for path in sorted(root.glob('edge-*/*review*/edge-review.json')):
        d = read(path)
        edges[path.parent.relative_to(root).as_posix()] = dict(status=d['status'], accepted_slots=d['accepted_slots'],
            latest_flags={slot: rows[-1]['flags'] for slot,rows in d['attempts'].items() if rows})
    rasters = {}
    for path in sorted(root.glob('final-raster-20x/*/run.json')):
        d = read(path)
        tiles = d['tiles']
        files = [saved_frame(path.parent, name) for t in tiles for name in t['images']]
        rasters[path.parent.name] = dict(status=d['status'], tiles=len(tiles), image_files=len(files),
            file_types=dict(Counter(p.suffix for p in files)), measured_z_um=sorted({t['actual']['z_um'] for t in tiles}))
    registration = read(root/'final-raster-20x/stiched/source-tiles.json')['registration']
    flatfield = {}
    for path in sorted(root.glob('*/review/flatfield-report.json')):
        d = read(path)
        before, after = d['independent_uncorrected'], d['models']['full']['freeform']['independent']
        flatfield[path.parent.parent.name] = dict(objective=d['objective'], pairs=after['pairs'],
            median_before_pct=before['median_brightness_pct'],median_after_pct=after['median_brightness_pct'])
    interface = read(remaining/'darkfield-interface.json')
    declarations = {t['name']:[m['names'][0] for m in t['members'] if 'names' in m]
                    for t in interface['interfaces']}
    return dict(schema_version=1, session='2026-12-04', evidence='physical archive',
        focus_stacks=stacks, observations=observations, df_sweeps=sweeps, edge_reviews=edges,
        fixed_z_rasters=rasters, registration=registration, flatfields=flatfield,
        dispatched_interfaces=declarations, journal_sha256=sources,
        limitations=['Same-field repeats are technical replicates.',
                     'PNG companions are decoded as stored; pixel equivalence to absent TIFFs is unverified.',
                     'Spot checks of archived scalar scores constrain differences without proving pixel identity.',
                     'Filter and illumination names are operator observations.'])
