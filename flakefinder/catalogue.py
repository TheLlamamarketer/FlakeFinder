"""Catalogue saved acquisition journals without changing their schema or originals."""
import csv
import hashlib
import json
import os
from pathlib import Path

JOURNALS = {'stack.json', 'observation.json', 'run.json', 'results.json', 'measurements.json',
            'tango-status.json', 'optics.json',
            'flatfield-report.json', 'comparison.json', 'edge-review.json', 'calibration.json',
            'manual_stack.json', 'suite.json', 'source-tiles.json', 'session.json', 'profile.json'}
FIELDS = ('session_folder', 'journal', 'kind', 'status', 'objective', 'mounting', 'feature',
          'illumination', 'time_recorded', 'chip', 'substrate', 'oxide_nm', 'filter_recorded',
          'exposure_us', 'gain', 'white_balance_rgb', 'camera_metadata_scope', 'sdk_sensor_mode',
          'sdk_frame_wh', 'sdk_color_format', 'sdk_scene_code', 'sdk_trigger_mode', 'sdk_metering_mode',
          'sdk_roi_origin', 'sdk_capture_mode', 'sdk_metadata_error',
          'rotary_value_recorded', 'rotary_unit_code', 'rotary_interpretation',
          'code_version', 'image_files_in_folder', 'sha256_journal', 'read_error')


def describe_readbacks(doc):
    row = {}
    for field in ('metadata','reference_metadata','initial_camera'):
        meta = doc.get(field)
        if isinstance(meta,dict) and meta:
            row['camera_metadata_scope'] = field
            row.update(exposure_us=meta.get('exposure_us'),gain=meta.get('gain'))
            if 'sdk_image_info_hex' in meta:
                from flakefinder.hardware.camera import recorded_profile
                try:
                    packed = recorded_profile(meta)
                except (TypeError, ValueError) as exc:
                    row['sdk_metadata_error']=str(exc)
                else:
                    row.update(sdk_sensor_mode=packed['sensor_mode'], sdk_frame_wh=packed['frame_wh'],
                               sdk_color_format=packed['color_format'], sdk_scene_code=packed['processing']['scene'],
                               sdk_trigger_mode=packed['trigger_mode'], sdk_metering_mode=packed['metering_mode_code'],
                               sdk_roi_origin=packed['roi_origin'], sdk_capture_mode=packed['capture_mode_code'])
                    row.setdefault('white_balance_rgb',packed['white_balance_rgb'])
                    for key in ('exposure_us','gain'):
                        if meta.get(key) is None:
                            row[key]=packed[key]
                        elif meta[key]!=packed[key]:
                            row['sdk_metadata_error']='JSON camera values disagree with original SDK line'
            break
    if doc.get('white_balance_rgb') is not None:
        row['white_balance_rgb']=doc['white_balance_rgb']
    if 'stage_rotation_deg' in doc:
        code = doc.get('stage_rotation_unit_code')
        row.update(rotary_value_recorded=doc['stage_rotation_deg'], rotary_unit_code=code,
                   rotary_interpretation='degrees' if code==3 else 'controller native; physical scale unverified')
    return row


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
                    row.update(chip=d.get('chip_id'),substrate=d.get('substrate'),oxide_nm=d.get('oxide_thickness_nm'),
                               filter_recorded=d.get('filter'),
                               code_version=d.get('git_commit'),status=d.get('status'), objective=d.get('objective', d.get('objective_operator_selected')),
                               mounting=d.get('mounting_id'), feature=d.get('feature_id'),
                               illumination=d.get('illumination', d.get('illumination_operator_recorded')),
                               time_recorded=d.get('utc', d.get('started_utc')))
                    row.update(describe_readbacks(d))
                except (ValueError, UnicodeError) as exc:
                    row['read_error'] = str(exc)
                writer.writerow(row)
                count += 1
    return count


def raise_error(error):
    raise error
