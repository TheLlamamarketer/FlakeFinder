"""Persist chip identity and mounting-specific observations in a local session database."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import uuid

import numpy as np
from scipy.spatial import ConvexHull
from flakefinder.calibration.geometry import fit_plane
from flakefinder.workspace import roots


def timestamp():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def database(path=None):
    path = Path(path or roots()['data']/'sessions.sqlite3')
    path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=5)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript('''
          CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, started TEXT NOT NULL, note TEXT);
          CREATE TABLE IF NOT EXISTS chips(id TEXT PRIMARY KEY, substrate TEXT, material TEXT);
          CREATE TABLE IF NOT EXISTS substrate_profiles(id TEXT PRIMARY KEY, profile TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS chip_substrates(chip TEXT PRIMARY KEY REFERENCES chips,
            profile TEXT NOT NULL REFERENCES substrate_profiles);
          CREATE TABLE IF NOT EXISTS mounts(id TEXT PRIMARY KEY, session TEXT REFERENCES sessions,
            chip TEXT REFERENCES chips, support TEXT, x_mm REAL, y_mm REAL, created TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS boundaries(id INTEGER PRIMARY KEY, mount TEXT REFERENCES mounts,
            created TEXT NOT NULL, result TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS supplies(mount TEXT PRIMARY KEY REFERENCES mounts, observation TEXT NOT NULL,
            sha256 TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS surfaces(id INTEGER PRIMARY KEY, mount TEXT REFERENCES mounts,
            created TEXT NOT NULL, objective INTEGER, profile TEXT, result TEXT NOT NULL);
        ''')
        with db:
            yield db


def start(db,note):
    uid = uuid.uuid4().hex
    db.execute('INSERT INTO sessions VALUES(?,?,?)',(uid,timestamp(),note))
    return uid


def store_substrate_profile(db, path):
    profile = json.loads(Path(path).read_bytes())
    if not isinstance(profile,dict) or profile.get('schema_version')!=1:
        raise ValueError('Provide a substrate profile with schema_version 1')
    for key in ('id','base_material'):
        if not isinstance(profile.get(key),str) or not profile[key].strip():
            raise ValueError(f'Substrate profile requires a nonempty {key}')
    for key in ('oxide_thickness_nm','oxide_thickness_uncertainty_nm'):
        value=profile.get(key)
        if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0):
            raise ValueError(f'{key} must be a nonnegative finite number or null')
    if profile.get('oxide_thickness_nm') is not None and not profile.get('oxide_material'):
        raise ValueError('Specify oxide_material when a thickness is recorded')
    payload=json.dumps(profile,sort_keys=True,allow_nan=False)
    old=db.execute('SELECT profile FROM substrate_profiles WHERE id=?',(profile['id'],)).fetchone()
    if old and old[0]!=payload:
        raise ValueError('This substrate profile ID already exists. Use a new ID for a changed profile.')
    db.execute('INSERT OR IGNORE INTO substrate_profiles VALUES(?,?)',(profile['id'],payload))
    return profile


def register(db,session,chip,mount,support,xy,substrate=None,material=None, *, substrate_profile=None):
    if not all(s and s.strip() for s in (chip,mount,support)) or not all(map(math.isfinite,xy)):
        raise ValueError('Enter chip, mounting, support and a finite approximate XY in mm')
    old = db.execute('SELECT substrate,material FROM chips WHERE id=?',(chip,)).fetchone()
    if old is None:
        db.execute('INSERT INTO chips VALUES(?,?,?)',(chip,substrate,material))
    elif any(a is not None and b is not None and a != b for a,b in zip(old,(substrate,material))):
        raise ValueError('Conflicting physical chip metadata')
    else:
        db.execute('UPDATE chips SET substrate=coalesce(substrate,?), material=coalesce(material,?) WHERE id=?',
                   (substrate,material,chip))
    if substrate_profile:
        link=db.execute('SELECT profile FROM chip_substrates WHERE chip=?',(chip,)).fetchone()
        if link and link[0]!=substrate_profile:
            raise ValueError('Physical chip already has a different substrate profile')
        if not db.execute('SELECT 1 FROM substrate_profiles WHERE id=?',(substrate_profile,)).fetchone():
            raise ValueError('Unknown substrate profile')
        db.execute('INSERT OR IGNORE INTO chip_substrates VALUES(?,?)',(chip,substrate_profile))
    db.execute('INSERT INTO mounts VALUES(?,?,?,?,?,?,?)',(mount,session,chip,support,*xy,timestamp()))


def register_point(db,session,chip,mount,support,point,substrate,material, *, substrate_profile=None):
    point=Path(point)
    if point.is_dir():
        point=point/'observation.json'
    raw=point.read_bytes()
    d=json.loads(raw)
    if d['mounting_id']!=mount:
        raise ValueError('Selected observation belongs to another mounting')
    register(db,session,chip,mount,support,d['stage_mm'],substrate,material,substrate_profile=substrate_profile)
    db.execute('INSERT INTO supplies VALUES(?,?,?)',(mount,str(point.resolve()),hashlib.sha256(raw).hexdigest()))


def boundary(db,mount,points,optics,objective):
    from flakefinder.calibration.chip_edges import analyze
    raw=Path(optics).read_bytes()
    calibration=json.loads(raw)
    if calibration['mounting_id']!=mount:
        raise ValueError('Optical calibration belongs to a different mounting')
    result=analyze(Path(points),calibration,objective)
    result['optics_sha256']=hashlib.sha256(raw).hexdigest()
    result['marks_sha256']={p.parent.name:hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in Path(points).glob('*/observation.json')}
    db.execute('INSERT INTO boundaries(mount,created,result) VALUES(?,?,?)',
               (mount,timestamp(),json.dumps(result,allow_nan=False)))
    return result


def calibrate(db,mount,layout=None, *, evidence=None, holdout_limit=None):
    """Fit on marked perimeter sites and check independent in-hull interiors."""
    if not db.execute('SELECT 1 FROM mounts WHERE id=?',(mount,)).fetchone():
        raise ValueError('Unknown mounting')
    if evidence is not None:
        if layout is not None or holdout_limit is None:
            raise ValueError('Provide a holdout tolerance with the evidence directory')
        source_root = Path(evidence)
        if not (source_root/'edge').is_dir():
            raise ValueError('The evidence directory needs an edge subdirectory')
        sites = []
        for role in ('edge','interior'):
            for path in sorted((source_root/role).glob('*/stack.json')):
                decision = path.with_name('adaptive-focus.json')
                if decision.is_file():
                    recovery = json.loads(decision.read_bytes())
                    if recovery.get('followup_accepted') is True:
                        path = path.parent/'adaptive-followup'/'stack.json'
                sites.append(dict(role=role, stack=path.relative_to(source_root).as_posix()))
        spec = dict(mounting_id=mount, max_holdout_error_um=holdout_limit, sites=sites)
        raw = json.dumps(spec,sort_keys=True,allow_nan=False).encode()
    else:
        layout = Path(layout)
        source_root = layout.parent
        raw = layout.read_bytes()
        spec = json.loads(raw)
    limit = float(spec['max_holdout_error_um'])
    if spec['mounting_id'] != mount or not math.isfinite(limit) or limit <= 0:
        raise ValueError('Provide the mounting and a positive prespecified verification tolerance')
    prediction_limit = float(spec.get('max_prediction_sigma_um', limit))
    if not math.isfinite(prediction_limit) or prediction_limit <= 0:
        raise ValueError('Provide a positive prediction uncertainty limit')
    points, rejected, seen = [], [], set()
    profile = None
    for site in spec['sites']:
        path = source_root/site['stack']
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        d = json.loads(content)
        role = site['role']
        focus = d['focus']['log_energy']
        peaks = [focus[k] for k in ('forward','reverse')]
        if (role not in ('edge','interior') or digest in seen or d['mounting_id'] != mount
                or d['status'] != 'complete' or any(type(p['accepted']) is not bool for p in peaks)):
            raise ValueError(f'Incompatible, duplicate or incomplete acquisition: {path}')
        seen.add(digest)
        meta = d['reference_metadata']
        from flakefinder.hardware.camera import processing_codes, white_balance_codes
        key = dict(objective=d['objective'],slot=d['objective_slot'],illumination=d['illumination'],
                   exposure_us=meta['exposure_us'],gain=meta['gain'],wb=white_balance_codes(meta),
                   processing=processing_codes(meta),sigma_px=d['log_sigma_px'],rotation=d['stage_rotation_deg'],
                   rotation_unit=d['stage_rotation_unit_code'],backend=d['log_backend'],format=meta['color_format'],
                   gamma=d.get('gamma'), optics=d.get('optics'), image_profile={name:meta.get(name) for name in
                       ('width','height','mode','roi_left','roi_top','exposure_mode','trigger_mode')})
        if profile is not None and key != profile:
            raise ValueError('Stack acquisition or focus profiles differ')
        profile = key
        measured = np.array([[r['x_mm'], r['y_mm']] for r in d['frames']], float)
        reported = np.asarray(d['stage_mm'], float)
        if (reported.shape != (2,) or not np.isfinite(reported).all()
                or measured.ndim != 2 or measured.shape[1] != 2 or not np.isfinite(measured).all()
                or np.max(abs(measured-reported)) > .0005):
            raise ValueError('Stack XY feedback differs from its fixed site')
        provenance = dict(role=role, xy=np.median(measured, axis=0).tolist(),
                          stack=str(site['stack']), sha256=digest)
        if not all(p['accepted'] for p in peaks):
            rejected.append(dict(**provenance, reason='focus_rejected',
                                 flags={key: focus[key].get('flags', []) for key in ('forward','reverse')}))
            continue
        z = np.array([p['z_um'] for p in peaks], float)
        uncertainties = np.array([p['sigma_um'] for p in peaks], float)
        if not np.isfinite(z).all() or not np.isfinite(uncertainties).all() or (uncertainties <= 0).any():
            raise ValueError('Invalid peak or conditional fit uncertainty')
        points.append(dict(**provenance, z=float(z.mean()), sigma=max(float(uncertainties.max()),float(np.ptp(z))/2)))
    edge = [p for p in points if p['role']=='edge']
    hold = [p for p in points if p['role']=='interior']
    xy = np.asarray([p['xy'] for p in points], float).reshape(-1, 2)
    if profile is None or len(np.unique(xy, axis=0)) != len(xy):
        raise ValueError('Provide distinct sites with acquisition metadata')
    status = 'review_needed'
    model = fit_plane(np.asarray([p['xy'] for p in edge],float).reshape(-1,2),
                      [p['z'] for p in edge],[p['sigma'] for p in edge])
    errors, checks = [], []
    coverage = None
    if model['status']=='fit':
        inliers = np.array([p['xy'] for p in edge])[model['inliers']]
        hull = ConvexHull(inliers)
        covariance = np.asarray(model['covariance'])
        design = np.column_stack((inliers[hull.vertices] - model['origin_xy'], np.ones(len(hull.vertices))))
        worst_sigma = float(np.sqrt(np.maximum(np.einsum('ij,jk,ik->i',design,covariance,design),0)).max())
        coverage = dict(hull_area_mm2=float(hull.volume), inlier_count=len(inliers),
                        max_conditional_prediction_sigma_um=worst_sigma)
        for p in hold:
            if np.any(hull.equations[:,:2] @ p['xy'] + hull.equations[:,2] >= -1e-9):
                checks.append(dict(stack=p['stack'], status='outside_fitted_hull'))
                continue
            a,b,c = model['coefficients']
            dx,dy = np.asarray(p['xy'])-model['origin_xy']
            error = float(a*dx+b*dy+c-p['z'])
            errors.append(error)
            checks.append(dict(stack=p['stack'], status='accepted' if abs(error)<=limit else 'out_of_tolerance',
                               residual_um=error))
        if worst_sigma <= prediction_limit:
            if errors and max(map(abs,errors)) <= limit:
                status = 'interior_verified'
            elif not errors:
                status = 'provisional_edge_only'
    result = dict(status=status, model=model, sites=points, rejected_sites=rejected,
                  holdout_checks=checks, coverage=coverage,
                  max_holdout_error_um=limit, max_prediction_sigma_um=prediction_limit,
                  holdout_residuals_um=errors,layout_sha256=hashlib.sha256(raw).hexdigest(),
                  source_root=str(source_root.resolve()), layout=spec,
                  scope='recorded mounting, objective, profile and sampled hull', units=['mm','mm','um'])
    db.execute('INSERT INTO surfaces(mount,created,objective,profile,result) VALUES(?,?,?,?,?)',
               (mount,timestamp(),profile['objective'],json.dumps(profile),json.dumps(result,allow_nan=False)))
    return result


def require_session(db,session):
    row = db.execute('SELECT started,note FROM sessions WHERE id=?',(session,)).fetchone()
    if row is None:
        raise ValueError('Unknown session')
    return row


def describe(db,session):
    started,note = require_session(db,session)
    folder = roots()['data']/'sessions'/session
    workflows = []
    latest = started
    for path in sorted(folder.glob('*/events.jsonl')):
        first = last = {}
        survey = None
        tango = None
        destinations = []
        with path.open(encoding='utf8') as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    # A concurrent reader may see the final line while it is written.
                    if not line.endswith('\n'):
                        break
                    raise
                first = first or row
                last = row
                if row.get('event')=='optics_readback':
                    survey=row['readback']
                if row.get('event')=='tango_readback':
                    tango=row['readback']
                if row.get('event')=='dataset_destination':
                    destinations.append(row['path'])
        if not first:
            continue
        state = last.get('event')
        updated = datetime.fromtimestamp(last['time_unix'],timezone.utc).isoformat()
        latest = max(latest,updated)
        workflows.append(dict(directory=str(path.parent), workflow=first.get('workflow'),
                              host=first.get('host'), argv=first.get('argv'), updated=updated,
                              working_directory=first.get('working_directory'),
                              status=state if state in ('completed','cancelled','failed') else 'no_terminal_event',
                              historical_optics_readback=survey,historical_tango_readback=tango,
                              dataset_destinations=destinations))
    for table in ('mounts','boundaries','surfaces'):
        source = 'mounts' if table=='mounts' else f'{table} JOIN mounts ON mounts.id={table}.mount'
        date = db.execute(f'SELECT max({table}.created) FROM {source} WHERE mounts.session=?',(session,)).fetchone()[0]
        latest = max(latest,date or started)
    return dict(id=session,created=started,last_update=latest,note=note,mounts=status(db,session),
                workflows=workflows,current_hardware='requires live readback')


def status(db,session):
    require_session(db,session)
    result = []
    for mount,chip,support,x,y,substrate,material in db.execute(
            'SELECT mounts.id,chip,support,x_mm,y_mm,substrate,material FROM mounts '
            'JOIN chips ON chips.id=mounts.chip WHERE session=? ORDER BY created,mounts.id',(session,)):
        surface = db.execute('SELECT profile,result FROM surfaces WHERE mount=? ORDER BY id DESC LIMIT 1',(mount,)).fetchone()
        row=db.execute('SELECT result FROM boundaries WHERE mount=? ORDER BY id DESC LIMIT 1',(mount,)).fetchone()
        perimeter=json.loads(row[0]) if row else {}
        recorded_surface = json.loads(surface[1]) if surface else {}
        profile=db.execute('SELECT p.profile FROM chip_substrates c JOIN substrate_profiles p ON c.profile=p.id '
                           'WHERE c.chip=?',(chip,)).fetchone()
        result.append(dict(boundary='four_sides' if perimeter.get('chip_to_stage') else
                           ('partial' if perimeter.get('verified_sides') else 'unmeasured'),mount=mount,chip=chip,support=support, approximate_xy_mm=[x,y],
                           substrate=substrate,material=material,substrate_profile=json.loads(profile[0]) if profile else None,
                           boundary_evidence=perimeter or None,
                           surface=recorded_surface.get('status','unmeasured'),
                           surface_evidence=recorded_surface or None,
                           profile=json.loads(surface[0]) if surface else None,
                           current_hardware='requires live readback'))
    return result


def check_observation(db, mount, path):
    """Evaluate profile and interpolation coverage using a supplied pose journal."""
    from flakefinder.hardware.camera import processing_codes, white_balance_codes

    if not db.execute('SELECT 1 FROM mounts WHERE id=?',(mount,)).fetchone():
        raise ValueError('Unknown mounting')
    source = Path(path)
    if source.is_dir():
        source = source/'observation.json'
    raw = source.read_bytes()
    obs = json.loads(raw)
    record = db.execute('SELECT profile,result FROM surfaces WHERE mount=? ORDER BY id DESC LIMIT 1',
                        (mount,)).fetchone()
    result = dict(mount=mount, observation=str(source.resolve()),
                  observation_sha256=hashlib.sha256(raw).hexdigest(),
                  observation_utc=obs.get('utc'), mismatches=[], predicted_z_um=None)
    if not record or obs.get('mounting_id')!=mount:
        result['status']='unmeasured' if not record else 'mounting_mismatch'
        return result
    expected, evidence = map(json.loads,record)
    if evidence['status']!='interior_verified':
        return {**result, 'status':'surface_review_needed', 'qualification':evidence['status']}
    meta = obs['metadata']
    actual = dict(objective=obs['objective'],slot=obs['slot'],illumination=obs.get('illumination'),
                  rotation=obs.get('stage_rotation_deg'),rotation_unit=obs.get('stage_rotation_unit_code'),
                  gamma=obs.get('gamma'),optics=obs.get('optics') if 'optics' in expected else None,exposure_us=meta.get('exposure_us'),gain=meta.get('gain'),
                  format=meta.get('color_format'),wb=list(white_balance_codes(meta)),processing=processing_codes(meta),
                  image_profile={key:meta.get(key) for key in expected.get('image_profile',{})})
    for key in actual:
        if key == 'rotation' and actual[key] is not None and expected.get(key) is not None:
            if abs(actual[key]-expected[key]) <= .02:
                continue
        if actual[key] != expected.get(key):
            result['mismatches'].append(key)
    if not expected.get('image_profile') or any(v is None for v in expected['image_profile'].values()):
        result['mismatches'].append('incomplete_recorded_image_profile')
    if result['mismatches']:
        return {**result, 'status':'profile_mismatch'}

    model = evidence['model']
    edge = np.array([site['xy'] for site in evidence['sites'] if site['role']=='edge'])
    hull = ConvexHull(edge[model['inliers']])
    xy = np.asarray(obs['stage_mm'],float)
    if xy.shape!=(2,) or not np.isfinite(xy).all():
        raise ValueError('Observation must contain finite XY readback in mm')
    if np.any(hull.equations[:,:2] @ xy + hull.equations[:,2] > 1e-9):
        return {**result, 'status':'outside_calibrated_hull'}
    a,b,c = model['coefficients']
    dx,dy = xy-model['origin_xy']
    return {**result, 'status':'compatible_observation', 'predicted_z_um':float(a*dx+b*dy+c),
            'scope':'Recorded optical profile and spatial coverage'}
