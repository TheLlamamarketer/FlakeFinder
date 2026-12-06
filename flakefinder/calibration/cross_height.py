"""Compare focus heights from saved, explicitly selected cross stacks."""

import json
import math
from pathlib import Path

from flakefinder.imaging.images import new_run_directory, write_json


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def check_site(label, source):
    path = Path(source)
    if path.is_dir():
        path = path / 'stack.json'
    result = {'site': label, 'source': str(path.resolve()), 'height_um': None,
              'relative_um': None, 'flags': []}
    try:
        stack = json.loads(path.read_text(encoding='utf-8-sig'))
        result['objective'] = stack['objective']
        result['sigma_px'] = stack['settings']['sigma']
        if stack['status'] != 'complete':
            result['flags'].append('incomplete_stack')
            return result
        if stack['readback_units'] != 'um, no division by command scale':
            result['flags'].append('unknown_z_units')
            return result
        fits = stack['focus']['log_energy']
        heights, spacings = [], []
        for direction in ('forward', 'reverse'):
            fit = fits[direction]
            value = fit['z_um']
            z = fit['z_positions_um']
            if fit['accepted'] is True and finite(value) and len(z) >= 5 and all(map(finite, z)):
                steps = [b-a for a, b in zip(z, z[1:])]
                if all(step > 0 for step in steps) and z[0] < value < z[-1]:
                    result[f'{direction}_um'] = value
                    heights.append(value)
                    spacings.append(max(steps))
                    continue
            result['flags'].extend(f'{direction}: {flag}' for flag in (fit['flags'] or ['invalid_peak']))
        if len(heights) == 2:
            gap = abs(heights[0]-heights[1])
            result['direction_gap_um'] = gap
            result['largest_sample_spacing_um'] = max(spacings)
            if gap > max(spacings)+1e-9:
                result['flags'].append('direction_gap_exceeds_one_sample_spacing')
            else:
                result['height_um'] = sum(heights)/2
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        result['flags'].append(f'could_not_read_focus_stack: {exc}')
    return result


def compare(sites):
    results = [check_site(label, path) for label, path in sites]
    reference = results[0]
    for site in results:
        if site['height_um'] is None:
            continue
        if reference['height_um'] is None:
            site['flags'].append('reference_height_unavailable')
        elif (site['objective'], site['sigma_px']) != (reference['objective'], reference['sigma_px']):
            site['flags'].append('objective_or_sigma_differs_from_reference')
        else:
            site['relative_um'] = site['height_um']-reference['height_um']
    return {'reference_site': reference['site'], 'sites': results,
            'method': 'Mean of accepted forward/reverse LoG peaks, with a one-sample-spacing agreement check.',
            'units': 'um', 'scope': 'Relative focus-coordinate heights for one objective and unchanged Z reference.'}


def run(args):
    labels = [site[0] for site in args.site]
    if len(set(labels)) != len(labels):
        raise ValueError('Use a unique label for each cross site')
    result = compare(args.site)

    def display(value):
        return '—' if value is None else f'{value:.3f}'

    lines = ['# Cross focus heights', '', f"Reference site {result['reference_site']}. Heights in µm.", '',
             '| Site | Objective | Forward | Reverse | Mean height | Relative to reference | Direction gap | Review |',
             '| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |']
    for site in result['sites']:
        numbers = [display(site.get(key)) for key in
                   ('forward_um', 'reverse_um', 'height_um', 'relative_um', 'direction_gap_um')]
        fields = [site['site'], str(site.get('objective', '—')), *numbers, ', '.join(site['flags']) or '—']
        lines.append('| ' + ' | '.join(field.replace('|', r'\|').replace('\n', ' ') for field in fields) + ' |')
    lines += ['', result['method'], result['scope'],
              'The direction gap measures agreement between these two sweeps. Physical height accuracy requires independent calibration.']
    summary = '\n'.join(lines)+'\n'
    print(summary, end='')
    if args.output is not None:
        directory = new_run_directory(args.output)
        write_json(directory/'cross_heights.json', result)
        (directory/'SUMMARY.md').write_text(summary, encoding='utf-8')
    return 2 if any(site['flags'] for site in result['sites']) else 0
