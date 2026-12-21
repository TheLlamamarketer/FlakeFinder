"""Offline application regressions. Temporary observations and controls here are synthetic."""
import json
import os
from pathlib import Path
import threading
import time

import pytest

from flakefinder.catalogue import describe_readbacks

from flakefinder import ownership, runtime, sessions
from flakefinder.history import history_path
from flakefinder.workspace import roots
from flakefinder.hardware.optics import snapshot


def test_catalogue_expands_sdk_reference_and_preserves_rotary_units():
    from tests.instrument.fixtures import raw_frame
    raw, n = raw_frame()
    packed = bytearray(raw[n:n+256])
    packed[65] = 2
    packed[99] = 80
    record = dict(reference_metadata=dict(sdk_image_info_hex=packed.hex()),
                  stage_rotation_deg=61.113,stage_rotation_unit_code=2)
    result = describe_readbacks(record)
    assert result['camera_metadata_scope'] == 'reference_metadata'
    assert result['sdk_sensor_mode'] == 'roi'
    assert result['sdk_scene_code'] == 80
    assert result['rotary_value_recorded'] == 61.113
    assert result['rotary_interpretation'] == 'controller native; physical scale unverified'
    record['reference_metadata']['sdk_image_info_hex'] = '00'
    assert 'sdk_metadata_error' in describe_readbacks(record)


def test_import_compatibility_and_runtime_dll():
    from flakefinder.hardware.camera import NikonCamera as original
    from flakefinder.hardware.camera import NikonCamera
    from flakefinder.imaging import focus
    from flakefinder.imaging import focus as migrated
    assert NikonCamera is original and migrated is focus
    assert NikonCamera().dll.is_file()


def test_sessions_require_independent_matching_evidence(tmp_path):
    with sessions.database(tmp_path/'sessions.db') as db:
        session=sessions.start(db,'synthetic offline test')
        substrate=tmp_path/'substrate.json'
        substrate.write_text(json.dumps(dict(schema_version=1,id='synthetic-profile',base_material='Si',
                                            oxide_material='SiO2',oxide_thickness_nm=90)))
        sessions.store_substrate_profile(db,substrate)
        sessions.register(db,session,'chip','mount-A','fixture',[0.,0.],substrate_profile='synthetic-profile')
        sessions.register(db,session,'chip','mount-B','fixture',[1.,1.])
        assert all(m['substrate_profile']['id']=='synthetic-profile' for m in sessions.status(db,session))
        sites=[]
        for i,(x,y) in enumerate([(0,0),(1,0),(1,1),(0,1),(.4,.6)]):
            z=2*x+3*y
            peaks={d:dict(accepted=True,z_um=z,sigma_um=.05) for d in ('forward','reverse')}
            data=dict(mounting_id='mount-A',status='complete',stage_mm=[x,y],objective=50,objective_slot=4,
                      illumination='synthetic BF',log_sigma_px=2.,stage_rotation_deg=0.,stage_rotation_unit_code=2,
                      log_backend='opencv_cached',reference_metadata=dict(exposure_us=100,gain=2,color_format='RGB24',
                      sdk_image_info_hex='00'*256,width=32,height=32,mode=1,roi_left=1,roi_top=1,
                      exposure_mode=2,trigger_mode=0),focus={'log_energy':peaks},
                      frames=[dict(x_mm=x,y_mm=y),dict(x_mm=x,y_mm=y)])
            path=tmp_path/f'stack-{i}.json'
            path.write_text(json.dumps(data))
            sites.append(dict(role='edge' if i<4 else 'interior',stack=path.name))
        layout=tmp_path/'layout.json'
        spec=dict(mounting_id='mount-A',max_holdout_error_um=.2,sites=sites)
        layout.write_text(json.dumps(spec))
        assert sessions.calibrate(db,'mount-A',layout)['status']=='interior_verified'
        assert [x['surface'] for x in sessions.status(db,session)]==['interior_verified','unmeasured']
        point=tmp_path/'observation.json'
        reading=dict(mounting_id='mount-A',objective=50,slot=4,illumination='synthetic BF',
                     stage_rotation_deg=0.,stage_rotation_unit_code=2,stage_mm=[.4,.6],
                     metadata=data['reference_metadata'])
        point.write_text(json.dumps(reading))
        checked=sessions.check_observation(db,'mount-A',point)
        assert checked['status']=='compatible_observation'
        assert checked['predicted_z_um']==pytest.approx(2.6)
        point.write_text(json.dumps({**reading,'stage_mm':[2.,.6]}))
        assert sessions.check_observation(db,'mount-A',point)['status']=='outside_calibrated_hull'
        point.write_text(json.dumps({**reading,'illumination':'synthetic DF'}))
        assert sessions.check_observation(db,'mount-A',point)['mismatches']==['illumination']
        # Completed acquisitions can reject focus without corrupting the surface input.
        rejected = json.loads((tmp_path/'stack-4.json').read_bytes())
        rejected['focus']['log_energy']['forward'] = dict(accepted=False, flags=['flat_curve'])
        (tmp_path/'stack-4.json').write_text(json.dumps(rejected))
        provisional = sessions.calibrate(db,'mount-A',layout)
        assert provisional['status']=='provisional_edge_only'
        assert provisional['rejected_sites'][0]['flags']['forward']==['flat_curve']
        assert provisional['coverage']['hull_area_mm2']==pytest.approx(1.0)
        assert sessions.check_observation(db,'mount-A',point)['predicted_z_um'] is None

        evidence = tmp_path/'evidence'
        for i, site in enumerate(sites):
            directory = evidence/site['role']/f'site-{i}'
            directory.mkdir(parents=True)
            data = (tmp_path/site['stack']).read_bytes()
            (directory/'stack.json').write_bytes(data)
        replacement = evidence/'interior'/'qualified'
        replacement.mkdir()
        peaks = {direction:dict(accepted=True,z_um=2.5,sigma_um=.05) for direction in ('forward','reverse')}
        data_for_interior = dict(rejected, stage_mm=[.5,.5], focus={'log_energy':peaks},
                                 frames=[dict(x_mm=.5,y_mm=.5)]*2)
        (replacement/'stack.json').write_text(json.dumps(data_for_interior))
        assessed = sessions.calibrate(db,'mount-A',evidence=evidence,holdout_limit=.2)
        assert assessed['status']=='interior_verified'
        assert len(assessed['rejected_sites'])==1

        with pytest.raises(ValueError):
            sessions.calibrate(db,'mount-B',layout)
        spec['sites'][-1]['stack']=spec['sites'][0]['stack']
        layout.write_text(json.dumps(spec))
        with pytest.raises(ValueError):
            sessions.calibrate(db,'mount-A',layout)


def test_runtime_pause_cancel_and_revision(tmp_path,monkeypatch):
    monkeypatch.setattr(ownership,'state_dir',lambda:tmp_path)
    monkeypatch.setattr(runtime,'_active',dict(id='fixture',directory=tmp_path))
    with runtime.connection() as db:
        db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',
                   ('fixture','synthetic','running','capture',None,0,str(tmp_path),time.time()))
        db.execute('INSERT INTO viewer VALUES(1,?)',(time.time(),))
    with runtime.connection() as db:
        assert runtime.request(db,'fixture','pause')
    thread=threading.Thread(target=lambda:runtime.checkpoint('frame',segmented=True),daemon=True)
    thread.start()
    deadline=time.monotonic()+3
    while time.monotonic()<deadline:
        with runtime.connection() as db:
            if runtime.current(db)['status']=='paused':
                break
        time.sleep(.02)
    with runtime.connection() as db:
        assert runtime.request(db,'fixture','resume')
    thread.join(3)
    assert not thread.is_alive()
    with runtime.connection() as db:
        assert runtime.current(db)['revision']==1
        assert runtime.request(db,'fixture','cancel')
    with pytest.raises(runtime.Cancelled):
        runtime.checkpoint('frame',segmented=True)
    with pytest.raises(runtime.Cancelled):
        runtime.checkpoint('next native operation')


def test_conflicting_process_ownership(tmp_path,monkeypatch):
    import subprocess
    import sys
    monkeypatch.delenv(ownership._TOKEN,raising=False)
    ownership.join(tmp_path)
    try:
        env=os.environ.copy()
        env.pop(ownership._TOKEN)
        cmd=[sys.executable,'-c','import sys;from flakefinder.ownership import join;join(sys.argv[1])',str(tmp_path)]
        denied=subprocess.run(cmd,capture_output=True,env=env)
        assert denied.returncode and b'owns the microscope' in denied.stderr
        assert subprocess.run(cmd,capture_output=True).returncode==0
    finally:
        ownership.leave()


def test_named_optics_readback_is_separate_from_physical_state():
    from types import SimpleNamespace
    owner=SimpleNamespace(Device=SimpleNamespace(Connected=1,IsSimulation=0),
                          Presets=SimpleNamespace(ObservationMode=2),
                          Nosepiece=SimpleNamespace(IsMounted=1,Position=4,IsInterlockEnabled=1,
                          Objectives=[SimpleNamespace(Position=4,Name='fixture',Magnification=50)]))
    read=snapshot(owner)
    assert read['preset_observation_mode']['declared_name']=='DarkField'
    assert read['physical_illumination']=='unverified'
    assert read['active_objective']['status']=='controller_configured'
    assert read['active_objective']['Magnification']['value']==50
    assert read['NDFilter']['status']=='unavailable'


def test_external_dec04_regression():
    from flakefinder.friday_review import review
    from flakefinder.workspace import ROOT
    path=history_path(roots()['history'], '2026-12-04/flakefinder/dec04-candidate')
    if not path.is_dir():
        pytest.skip('External physical 4 December corpus unavailable')
    expected=json.loads((ROOT/'docs/inventory/dec04-replay.json').read_bytes())
    result=review(path)
    assert result['journal_sha256']==expected['journal_sha256']
    for name,row in result['focus_stacks'].items():
        assert row['n_frames']==expected['focus_stacks'][name]['n_frames']
        assert row['maximum_absolute_score_difference']<1e-5
        assert row['accepted']==expected['focus_stacks'][name]['accepted']
    assert result['fixed_z_rasters']==expected['fixed_z_rasters']
    assert result['registration']==expected['registration']
    for sweep in result['df_sweeps']:
        assert all(s['max_mean_rgb_difference_dn']<1.e-6 for s in sweep['settings'])


def test_registered_initialization_plan_replays_saved_overview(tmp_path):
    from flakefinder.workflows.chip_initialization import plan

    overview = history_path(roots()['history'], '2026-11-30/sample/overview5')
    if not overview.is_dir():
        pytest.skip('External physical 5x overview unavailable')
    original = json.loads((overview/'run.json').read_bytes())['plan']
    mount = original['start']['mounting_id']
    corners = original['polygon_xy_mm']
    seed = [sum(point[axis] for point in corners)/len(corners) for axis in (0,1)]
    with sessions.database(tmp_path/'sessions.db') as db:
        session = sessions.start(db,'offline replay of recorded overview')
        sessions.register(db,session,'replay-chip',mount,'recorded-support',seed)
        result = plan(db,mount,overview,tmp_path/'initialization')
    assert result['status']=='candidate_review'
    assert result['motion_authorized'] is False
    assert len(result['candidate_slots'])==12
    assert {row['side'] for row in result['candidate_slots']}=={'top','bottom','right','left'}
    assert all(len(row['reserves'])==1 for row in result['candidate_slots'])
