"""Catalogue saved acquisition journals without changing their schema or originals."""
import csv
import hashlib
import json
import os
from pathlib import Path

JOURNALS = {'stack.json', 'observation.json', 'run.json', 'results.json', 'measurements.json',
            'flatfield-report.json', 'comparison.json', 'edge-review.json', 'calibration.json',
            'manual_stack.json', 'suite.json', 'source-tiles.json', 'session.json', 'profile.json'}
FIELDS = ('session_folder', 'journal', 'kind', 'status', 'objective', 'mounting', 'feature',
          'illumination', 'time_recorded', 'chip', 'substrate', 'oxide_nm', 'filter_recorded',
          'exposure_us', 'gain', 'white_balance_rgb', 'code_version', 'image_files_in_folder', 'sha256_journal', 'read_error')


def catalogue(root, output):
    root, output = Path(root).resolve(), Path(output)
    if not root.is_dir():
        raise FileNotFoundError(root)
    if output.resolve().is_relative_to(root):
        raise ValueError('Store the catalogue outside the acquisition tree')
    count = 0
    with output.open('x', encoding='utf8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for folder, dirs, names in os.walk(root, onerror=raise_error):
            dirs.sort()
            for name in sorted(JOURNALS.intersection(names)):
                path = Path(folder) / name
                rel = path.relative_to(root)
                raw = path.read_bytes()
                row = dict(session_folder=rel.parts[0], journal=rel.as_posix(), kind=path.stem,
                           sha256_journal=hashlib.sha256(raw).hexdigest(),
                           image_files_in_folder=sum(Path(n).suffix.lower() in {'.png','.tif','.tiff'} for n in names))
                try:
                    d = json.loads(raw)
                    if isinstance(d, list) and name=='measurements.json':
                        d={'status': None}
                    if not isinstance(d, dict):
                        raise ValueError('journal is not an object')
                    meta=d.get('metadata') or d.get('reference_metadata') or {}
                    if not isinstance(meta,dict):
                        meta={}
                    row.update(chip=d.get('chip_id'),substrate=d.get('substrate'),oxide_nm=d.get('oxide_thickness_nm'),
                               filter_recorded=d.get('filter'),exposure_us=meta.get('exposure_us'),
                               gain=meta.get('gain'),white_balance_rgb=d.get('white_balance_rgb'),
                               code_version=d.get('git_commit'),status=d.get('status'), objective=d.get('objective', d.get('objective_operator_selected')),
                               mounting=d.get('mounting_id'), feature=d.get('feature_id'),
                               illumination=d.get('illumination', d.get('illumination_operator_recorded')),
                               time_recorded=d.get('utc', d.get('started_utc')))
                except (ValueError, UnicodeError) as exc:
                    row['read_error'] = str(exc)
                writer.writerow(row)
                count += 1
    return count


def raise_error(error):
    raise error
