'''Only virtual controllers. No service submission, SDK or serial/COM initialization.'''
from types import SimpleNamespace
import json
from pathlib import Path
import numpy as np
import pytest
from flakefinder.workflows import attended_scan as live
from flakefinder.workflows import single_scan as single
from flakefinder.stage_settings import context,store,load


class Controller:
    def __init__(self):
        self.z=50.
        self.xy=[1.,2.]
        self.owner=object()
        self.args=SimpleNamespace()
        self.n=0
        self.commands=[]
        self.settings=dict(gain=100,exposure_us=5000,white_balance_rgb=[1,2,3],processing={'scene':80},
                           scene=80,width=256,height=192,serial='simulated')
        self.image=single.simulation()
        self.ctx=self.image.begin(0,self.xy)
        self.wrong=False
        self.freeze=False

    def rotation_unit_code(self):
        return 3

    def rotation_status(self):
        return 'S'

    def axes_native(self,count):
        return [*self.xy,1.]

    def position_native(self):
        return self.xy[:]

    def position(self):
        return self.z

    def pose(self):
        return dict(stage_mm=list(self.xy),stage_rotation_deg=1.,stage_rotation_unit_code=3,z_um=self.z)

    def verify(self):
        return 2,20

    def check(self,z):
        assert self.args.z_min<=z<=self.args.z_max

    def move(self,z,*,expected_z):
        assert expected_z==self.z
        self.commands.append(z)
        self.z=z+(.1 if self.wrong else 0)

    def fresh_frame(self, *args,**kwargs):
        self.n+=int(not self.freeze)
        return SimpleNamespace(metadata=dict(self.settings,frame_number=self.n,sdk_end_time64=self.n*1000),
                pixels=self.image.read(self.ctx,self.z)[1])

    next_frame=fresh_frame


@pytest.fixture
def rig(tmp_path,monkeypatch):
    from contextlib import ExitStack
    hw=Controller()
    monkeypatch.setattr(live,'checkpoint',lambda *_:None)
    monkeypatch.setattr(live,'observed',lambda *a:None)
    monkeypatch.setattr(live.mosaic,'imaging_optics',lambda *_:dict(observation_mode=1,aperture_mm=2.4))
    monkeypatch.setattr(live.mosaic,'FRAME_WH',np.array([256,192]))
    monkeypatch.setattr(live.mosaic,'verified_matrix',lambda *a:(np.eye(2)*.25,'fixture'))
    monkeypatch.setattr(live.mosaic,'first_scene_frame',lambda cam,*a:cam.fresh_frame())
    monkeypatch.setattr(live.mosaic,'verified_exposure',lambda cam,*a,initial:initial)
    monkeypatch.setattr(live.mosaic,'jog_xy',lambda stage,i,d,b:stage.xy.__setitem__(i,stage.xy[i]+d))
    monkeypatch.setattr(live,'profile',lambda r:{'illumination':'bf'})
    monkeypatch.setattr(live,'verify_profile',lambda *a,**kw:None)
    monkeypatch.setattr(live.mosaic,'ConstantSettings',lambda:SimpleNamespace(check=lambda f:None))
    mount=dict(id='fixture',xy_bounds_mm=[[0.,5.],[0.,5.]],rotation_unit=3,rotation=1.)
    with ExitStack() as stack:
        source=live.bind(hw,hw,hw.pose,hw.verify,hw,window=(45,55),seed=50,objective=20,illumination='bf',
            area=[[.99,1.99],[1.01,1.99],[1.01,2.01],[.99,2.01]],overlap=.2,expected_mount=mount,
            folder=tmp_path,calibration=None,count=2,level=1,stack=stack)
        yield hw,source


def test_quanta_average_and_landing(rig,tmp_path):
    hw,s=rig
    ctx=s.begin(0,s.sites[0])
    s.delivery.kind='probe'
    actual,image=s.read(ctx,50.019)
    assert hw.commands[-1]==live.recipe.snapped_z(50.019,(45,55))
    assert actual==hw.commands[-1]
    assert len(s.delivery.frames)==2
    np.testing.assert_allclose(image,np.mean([f.pixels for f in s.delivery.frames],axis=0),atol=.5)
    assert s.delivery.frames[0].metadata['frame_number']!=s.delivery.frames[1].metadata['frame_number']


@pytest.mark.parametrize('bad',['gain','white_balance_rgb','processing','exposure_us','serial','freeze'])
def test_bad_delivery(rig,bad,tmp_path):
    hw,s=rig
    ctx=s.begin(0,s.sites[0])
    s.delivery.kind='probe'
    if bad=='freeze':
        hw.freeze=True
    else:
        hw.settings[bad]=42
    with pytest.raises(RuntimeError):
        s.read(ctx,50.)
    assert not json.loads((tmp_path/'deliveries.jsonl').read_text().splitlines()[-1])['valid']


def test_bad_feedback_no_retry(rig):
    hw,s=rig
    ctx=s.begin(0,s.sites[0])
    hw.wrong=True
    with pytest.raises(RuntimeError):
        s.land(ctx,51.)
    assert len(hw.commands)==1 and hw.n==1


def test_storage_and_metadata(rig,tmp_path):
    hw,s=rig
    info=single.scan(s,tmp_path,attended=True,seed=50.,window=(45.,55.),anchors=1,step=.5,policy='record')
    assert info['assessed']==1
    entry=json.loads((tmp_path/'site-0.json').read_bytes())
    assert entry['captures'][-1]['kind']=='landing'
    assert entry['captures'][-1]['pose']['z_um']==entry['z']
    assert len(entry['captures'][-1]['metadata'])==2
    import tifffile
    for product in entry['products']:
        with tifffile.TiffFile(tmp_path/product['file']) as f:
            assert f.pages[0].compression==50000
            assert np.array_equal(f.asarray(),hw.fresh_frame().pixels)
    assert entry['products'][0]['metadata']['gain']==100


def test_saved_scope(tmp_path):
    path=tmp_path/'current.json'
    scope=context(dict(xy_port='COM7'),3,62.2,2)
    store(scope,[20,24],path)
    assert load(scope,path)==(20,24)
    assert load(dict(scope,slot=4),path) is None
    store(dict(scope,slot=4),[10,12],path)
    assert load(scope,path)==(20,24)
    assert load(dict(scope,slot=4),path)==(10,12)
    assert load(dict(scope,rotation=64.),path) is None


def test_no_profile_transfer():
    from flakefinder.detection.discovery import Profile
    assert not Profile(acquisition=dict(scene=16)).compatible(dict(scene=80))


def test_fixed_controller_settings_and_trigger(tmp_path):
    src=single.simulation()
    src.sites=src.sites[:6]
    single.scan(src,tmp_path,frequency=0,anchors=1,metric='tenengrad',recovery_steps=3)
    records=[json.loads((tmp_path/f'site-{i}.json').read_bytes())['focus'] for i in range(6)]
    assert records[1]['trigger']!='prediction'
    assert records[2]['trigger']!='prediction'
    assert records[1]['assessment']['value'] is None
    assert records[0]['attempted']==7
    assert any(v['trigger']=='prediction' for v in records[3:])


def test_xy_fails_closed_before_focus(rig,monkeypatch):
    stage,source=rig
    moves=[]
    def failed(*args):
        moves.append(args[1])
        raise OSError('stage disconnect')
    monkeypatch.setattr(live.mosaic,'jog_xy',failed)
    with pytest.raises(OSError,match='disconnect'):
        source.begin(0,[1.1,2.1])
    assert moves==[0] and not stage.commands and stage.n==1


def test_sensor_lifetime_and_corrupt_clock(rig,tmp_path):
    stage,source=rig
    first=stage.fresh_frame()
    saved=source.delivery.accept(first,'probe',stage.pose())
    first.pixels[:]=255
    assert saved.pixels.max()<255
    bad=stage.fresh_frame()
    bad.metadata['sdk_end_time64']=0
    with pytest.raises(RuntimeError):
        source.delivery.accept(bad,'probe',stage.pose())
    assert not json.loads((tmp_path/'deliveries.jsonl').read_text().splitlines()[-1])['valid']


def test_landing_failure_no_site_or_anchor(rig,tmp_path):
    hw,s=rig
    def fail(*args):
        raise RuntimeError('interrupted at landing')
    s.land=fail
    with pytest.raises(RuntimeError,match='interrupted'):
        single.scan(s,tmp_path,attended=True,seed=50.,window=(45.,55.),anchors=1,policy='record')
    assert not (tmp_path/'site-0.json').exists()
    assert not list(tmp_path.glob('*.tif'))
    assert len((tmp_path/'deliveries.jsonl').read_text().splitlines())>1


def test_controller_changed_objective_before_command(rig):
    stage,s=rig
    ctx=s.begin(0,s.sites[0])
    stage.verify=lambda: (4,100)
    stage.xy[0]+=.01
    with pytest.raises(RuntimeError):
        s.read(ctx,51)
    assert stage.commands==[]


def test_live_entry_inside_owner_only(monkeypatch,tmp_path):
    monkeypatch.setattr(live,'attended',lambda:False)
    monkeypatch.setattr(live.mosaic,'active_mount',lambda *a:pytest.fail('offline must not open mounting'))
    with pytest.raises(PermissionError):
        live.main(['--campaign','fixture','--mount','a','--objective','20',
                   '--area','[[1,2],[2,3]]','--seed','50','--window','45','55'])


def test_native_replay_can_read_landing(rig,tmp_path):
    hw,src=rig
    single.scan(src,tmp_path,attended=True,seed=50.,window=(45.,55.),anchors=1,policy='record')
    replay=single.recorded(tmp_path/'run.json')
    assert len(replay.groups)==1
    assert replay.groups[0][0].xy_mm==tuple(src.sites[0])
    assert replay.recording.capture(0).unavailable is None
    assert replay.groups[0][0].metadata['gain']==100


def test_real_driver_order_rejects_repeated_pair_and_camera_setting(monkeypatch,tmp_path):
    import io
    from flakefinder.calibration.objective_review import PROFILE_KEYS
    from flakefinder.hardware import camera
    from flakefinder.calibration import objective_review
    meta={k:0 for k in PROFILE_KEYS}
    meta.update(exposure_mode=2,trigger_mode=0,exposure_us=5000,gain=2,width=10,height=10,
                frame_number=7,sdk_end_time64=11,sdk_image_info_hex='00'*512)
    first=SimpleNamespace(pixels=np.zeros((10,10,3),np.uint8),metadata=meta)
    d=live.Delivery(None,20,'bf',dict(aperture_mm=2.),first,(42,55),io.StringIO(),1)
    with pytest.raises(RuntimeError,match='[Rr]epeated|[Ss]tale'):
        d.accept(first,'focus',None)
    raw=bytearray(512)
    raw[126]=80
    bad=SimpleNamespace(pixels=first.pixels,metadata=dict(meta,frame_number=8,sdk_end_time64=12,
                                                         sdk_image_info_hex=raw.hex()))
    with pytest.raises(RuntimeError):
        d.accept(bad,'focus',None)


def test_cli_runs_through_owner(monkeypatch,rig,tmp_path):
    from contextlib import contextmanager
    hw,_=rig
    entered=[]
    @contextmanager
    def owner(mag,*,with_camera,with_xy):
        entered.append((mag,with_camera,with_xy))
        yield hw,hw,hw.pose,hw.verify,hw
    monkeypatch.setattr(live,'attended',lambda:True)
    import re
    # Match the configured lab host from the actual CLI guard only in this test.
    import inspect
    name=re.search(r"casefold\(\)!='([^']+)'",inspect.getsource(live.main))[1]
    monkeypatch.setattr(live.socket,'gethostname',lambda:name)
    monkeypatch.setattr(live,'run_directory',lambda:tmp_path)
    monkeypatch.setattr(live.mosaic.research,'instruments',owner)
    monkeypatch.setattr(live.mosaic,'active_mount',lambda *a:dict(id='mount',xy_bounds_mm=[[0.,5.],[0.,5.]],rotation_unit=3,rotation=1.))
    live.main(['--campaign','fixture','--mount','m','--objective','20',
               '--area','[[0.99,1.99],[1.01,2.01]]','--seed','50','--window','45','55',
               '--metric','tenengrad','--step','0.5','--anchors','1','--frames','2',
               '--frequency','2','--recovery-steps','4','--policy','record'])
    assert entered==[(20,True,True)]
    catalogue=json.loads((tmp_path/'sample'/'fields.json').read_bytes())
    assert len(catalogue)==1 and catalogue[0]['products'][0]['metadata']['gain']==100


def test_aperture_and_changed_start_are_checked_before_motion(rig,monkeypatch):
    stage,source=rig
    monkeypatch.setattr(live.mosaic,'imaging_optics',lambda *_:dict(observation_mode=1,aperture_mm=4.5))
    with pytest.raises(RuntimeError,match='Optics'):
        source.begin(0,source.sites[0])
    assert not stage.commands


def test_interrupt_before_focus(rig,tmp_path):
    hw,s=rig
    report=single.scan(s,tmp_path,attended=True,seed=50.,window=(45.,55.),stop=lambda:True)
    assert report['status']=='cancelled' and not hw.commands and hw.n==1


def test_new_sample_multifield_owned_scan(tmp_path,monkeypatch,rig):
    from flakefinder.detection.catalogue import run
    from flakefinder.hardware import camera
    from flakefinder.calibration import objective_review
    from contextlib import contextmanager
    import inspect,re
    hw,_=rig
    # Exercise SDK byte decoding and the production guard, with no synthetic top-level scene.
    monkeypatch.setattr(live,'profile',objective_review.profile)
    monkeypatch.setattr(live,'verify_profile',objective_review.verify_profile)
    from flakefinder.hardware.camera import ConstantSettings
    # The fixture replaces this symbol in the mosaic module, not in the driver.
    monkeypatch.setattr(live.mosaic,'ConstantSettings',ConstantSettings)
    raw=bytearray(512)
    raw[99]=16
    hw.settings={k:0 for k in objective_review.PROFILE_KEYS}
    hw.settings.update(exposure_mode=2,trigger_mode=0,exposure_us=5000,gain=2,width=256,height=192,
                       sdk_image_info_hex=raw.hex())
    first=hw.fresh_frame()
    cfg=objective_review.profile(dict(metadata=first.metadata,illumination='bf'))
    assert cfg['processing']['scene']==16
    cfg={k:v for k,v in cfg.items() if v is not None}
    from flakefinder.detection.discovery import Profile
    from dataclasses import asdict
    calibration=Profile(acquisition=dict(cfg,scene=16,objective=20),aperture_mm=2.4)
    profile=tmp_path/'detector.json'
    profile.write_text(json.dumps(asdict(calibration)))
    @contextmanager
    def owned(*a,**kw):
        yield hw,hw,hw.pose,hw.verify,hw
    requested=[]
    def select(camera,scene):
        requested.append(scene)
        return camera.fresh_frame()
    monkeypatch.setattr(live.mosaic,'first_scene_frame',select)
    monkeypatch.setattr(live.mosaic.research,'instruments',owned)
    monkeypatch.setattr(live.mosaic,'active_mount',lambda *a: pytest.fail('must not need a research mounting'))
    monkeypatch.setattr(live,'attended',lambda:True)
    monkeypatch.setattr(live.socket,'gethostname',lambda:re.search("casefold\\(\\)!='([^']+)'",inspect.getsource(live.main))[1])
    monkeypatch.setattr(live,'run_directory',lambda:tmp_path)
    hw.z=51.5
    hw.ctx[1][60:119,90:162]=[68,118,110]
    native=hw.fresh_frame
    def drift(*a,**kw):
        f=native()
        # A local step following the first field must trigger unscheduled autofocus.
        target=52.5 if hw.xy[0]>1.04 else 51.5
        f.pixels=hw.image.read((0,hw.ctx[1],target),hw.z)[1]
        return f
    hw.fresh_frame=hw.next_frame=drift
    live.main(['--travel','0','5','0','5','--mount','fresh','--objective','20',
               '--area','[[0.95,1.99],[1.09,2.01]]','--seed','51.5','--window','45','55',
               '--anchors','1','--step','0.5','--frequency','0','--frames','2',
               '--policy','record','--profile',str(profile)])
    out=tmp_path/'sample'
    assert requested==[16]
    deliveries=[json.loads(line) for line in (out/'deliveries.jsonl').read_text().splitlines()]
    assert all(event['metadata']['scene']==16 and event['metadata']['processing']['scene']==16
               for event in deliveries)
    assert all('sdk_image_info_hex' in event['metadata'] for event in deliveries)
    reports=json.loads((out/'fields.json').read_bytes())
    assert len(reports)==3 and all(r['calibrated'] for r in reports)
    assert {r['focus_state'] for r in reports}=={'measured','predicted'}
    assert any(r['focus']['trigger']=='prediction' for r in reports)
    assert any(r['focus'].get('assessment') and r['focus']['trigger']!='prediction'
               and r['focus']['accepted'] for r in reports)
    current=json.loads((out/'candidates.json').read_bytes())
    assert current
    run(out/'run.json',profile,tmp_path/'reanalysis')
    replay=json.loads((tmp_path/'reanalysis'/'candidates.json').read_bytes())
    assert [(r['field'],r['bbox_px']) for r in current]==[(r['field'],r['bbox_px']) for r in replay]


def test_rejected_pair_originals_not_averaged(rig,tmp_path,monkeypatch):
    stage,source=rig
    import flakefinder.workflows.predicted_raster as raster
    monkeypatch.setattr(raster,'pair_quality',lambda *a:dict(stable=False))
    single.scan(source,tmp_path,attended=True,seed=50.,window=(45.,55.),anchors=1,policy='record')
    entry=json.loads((tmp_path/'site-0.json').read_bytes())
    assert len(entry['products'])==2
    assert entry['storage']['analysis']=='first_native_only'
    assert json.loads((tmp_path/'fields.json').read_bytes())[0]['frames']==1
    from flakefinder.detection.catalogue import run
    run(tmp_path/'run.json','generic',tmp_path/'rerun')
    field=json.loads((tmp_path/'rerun'/'fields.json').read_bytes())[0]
    assert field['frames']==1 and field['excluded_sources']

def test_current_focus(rig):
    from flakefinder.workflows.autofocus import focus_here
    hw,_=rig
    hw.z=53.
    result=focus_here(hw,hw,hw.pose,hw.verify,z_bounds=(45,55),frames=2)
    assert result['accepted'] and hw.z==result['final_um']
    assert result['frames']==1+2*result['images']
    assert hw.xy==[1.,2.]


def test_focus_diagnostics_and_faults(rig):
    from flakefinder.workflows.autofocus import focus_here
    hw,_=rig
    def focus(**options):
        return focus_here(hw,hw,hw.pose,hw.verify,z_bounds=(45,55),**options)
    with pytest.raises(ValueError):
        focus(roi=(0,0,500,500))
    hw.z=53.
    result=focus(diagnostic=True,return_start=True,roi=(10,10,200,160))
    assert result['accepted'] and hw.z==53.
    assert result['images']==9
    hw.z=47.
    assert not focus()['accepted'] and hw.z==47.
    hw.freeze=True
    with pytest.raises(RuntimeError):
        focus()


def test_fresh_microscope_book(tmp_path,monkeypatch):
    from flakefinder import positioning as pos,stage_settings as settings
    monkeypatch.setattr(pos,'BOOK',tmp_path/'positions.json')
    monkeypatch.setattr(settings,'SETTINGS',tmp_path/'limits.json')
    assert pos.catalogue()=={}
    pos.manage(['mount','slide'])
    r=dict(xy=[2.,3.],z=49.,objective_slot=1,objective_slots={1:20},
           rotation_native=1.,rotary_dim_code=3)
    pos.named('a',pos.snapshot(r))
    pos.manage(['rename','a','b'])
    pos.named('b',pos.snapshot(dict(r,z=51.)),action='update')
    saved=pos.named('b')
    assert saved['sample']=='slide' and saved['timestamp']
    assert pos.saved_axes(saved,saved,1,20,'z')==dict(z_um=51.)
    assert pos.saved_axes(saved,saved,2,50,'xy')==dict(x_mm=2.,y_mm=3.)
    with pytest.raises(ValueError):
        pos.saved_axes(saved,saved,2,50,'xyz')
    pos.manage(['mount','slide'])
    with pytest.raises(ValueError):
        pos.saved_axes(saved,saved,1,20,'z')
    pos.manage(['delete','b'])
    assert pos.catalogue()=={}
    key=settings.instrument_key(20,1,(200,300),dict(aperture_mm=2.4))
    matrix=tmp_path/'cal.json'
    matrix.write_text('{}')
    settings.remember_instrument(key,matrix,dict(scene=80,serial='simulated'))
    assert settings.instrument_profile(key)['camera']['scene']==80
    assert settings.instrument_profile(settings.instrument_key(50,2,(200,300),{}))=={}
    matrix.write_text('changed')
    with pytest.raises(ValueError):
        settings.instrument_profile(key)


def test_viewer_releases_preview_before_focus(rig,monkeypatch):
    from unittest.mock import Mock
    from contextlib import nullcontext
    pytest.importorskip('PyQt6')
    from flakefinder.ui.live_qt_view import Viewer
    from flakefinder.ui import live_qt_view as qt
    hw,_=rig
    hw.z=53.
    viewer=Mock()
    viewer.focus_roi=(10,10,200,160)
    viewer.args.z_bounds=(45,55)
    viewer.stage.config={'auto_limits':False}
    viewer.process.exitcode=0
    viewer.metric.currentText.return_value='log1'
    old=viewer.stage
    def open_focus(*a,**kw):
        old.close.assert_called_once()
        assert viewer.stage is None
        return nullcontext((hw,hw,hw.pose,hw.verify,hw))
    monkeypatch.setattr(live.mosaic.research,'instruments',open_focus)
    monkeypatch.setattr(qt,'open_stage',lambda *a,**kw:old)
    Viewer.focus_between_sessions(viewer)
    assert viewer.stage is old
    assert viewer.evidence.log.call_args.kwargs['accepted']
    assert viewer.evidence.log.call_args.kwargs['final_um']==hw.z
    viewer.timer.start.assert_called_once()


def test_iris_requires_measured_brightfield():
    from unittest.mock import Mock
    from time import monotonic
    from flakefinder.ui.viewer_stage import StageMonitor
    monitor=object.__new__(StageMonitor)
    monitor.process=Mock()
    monitor.config=dict(xy_port='COM7',xy_baud=9600)
    r=monitor.latest=dict(xy=[1,2],z=51,objective_slot=2,objective_slots={2:50},
                          rotation_native=0,rotary_dim_code=3,motion_fault=False,
                          sampled_monotonic_s=monotonic(),iris_limits=(1.2,8.5),
                          optics={'observation_mode':1})
    assert monitor.ready('iris')
    r['objective_slots'][2]=100
    assert not monitor.ready('iris')
    r['objective_slots'][2]=20
    assert monitor.ready('iris')
    r['optics']['observation_mode']=2
    assert not monitor.ready('iris')
    r['optics']['observation_mode']=1
    r['iris_limits']=None
    assert not monitor.ready('iris')
    r['iris_limits']=(1.2,8.5)
    r['sampled_monotonic_s']-=3
    assert not monitor.ready('iris')
