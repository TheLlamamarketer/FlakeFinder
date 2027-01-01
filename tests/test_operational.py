import json
from types import SimpleNamespace
import numpy as np
import cv2
import pytest

from flakefinder import positioning
from flakefinder.imaging.adaptive import Surface,autofocus,decide,quality
from flakefinder.analysis.sparse_focus import replay_curve,spatial
from flakefinder.detection.discovery import Profile,regions
from flakefinder.detection.catalogue import run,merge
from flakefinder.ui.flake_results import Results


class XY:
    x=1.
    y=2.
    def rotation_unit_code(self):
        return 3
    def axes_native(self,n):
        return self.x,self.y,5.


class Z:
    height=50.
    def position(self):
        return self.height
    def check(self,v):
        assert 40<=v<=60
    def move(self,v,expected_z):
        assert self.height==expected_z
        self.height=v


def test_position(monkeypatch,tmp_path):
    xy,z=XY(),Z()
    cfg=dict(xy_bounds=(0,4,0,4),z_bounds=(40,60),scale=20,xy_step=.05,z_step=1)
    def jog(stage,axis,delta,bounds,*,start):
        assert start==[stage.x,stage.y]
        assert axis==0
        stage.x+=delta
    monkeypatch.setattr(positioning,'jog_xy',jog)
    result=positioning.move(xy,z,cfg,dict(x_mm=.08,z_um=-2),True)
    assert result['actual']==result['target']
    assert z.height==48 and xy.x==pytest.approx(1.08) and xy.y==2
    path=tmp_path/'saved.json'
    positioning.named('one',result['actual'],path)
    assert positioning.named('one',book=path)==result['actual']
    with pytest.raises(RuntimeError,match='bounds'):
        positioning.move(xy,z,cfg,dict(x_mm=2,z_um=65))
    assert xy.x==pytest.approx(1.08)
    with pytest.raises(RuntimeError,match='Cancel'):
        positioning.move(xy,z,cfg,dict(z_um=49),cancelled=lambda:True)
    assert z.height==48


def test_surface_control():
    for method in ('global','local','triangle'):
        model=Surface(100,method)
        model.observe(0,0,dict(accepted=False,z_um=99))
        assert not model.history
        for x,y in [(0,0),(1,0),(0,1)]:
            model.observe(x,y,dict(accepted=True,z_um=80+x+y))
        assert model.predict(.2,.3)['z_um']==pytest.approx(80.5)
        assert not model.predict(.2,.3)['extrapolation']
        assert model.predict(2,2)['extrapolation']
    assert spatial([(0,0,50,False),(1,1,80,True)],10)[1]['z_um']==10


def test_sparse():
    data=[(i,float(100-(i-6)**2)) for i in range(13)]
    assert {r['n'] for r in replay_curve(data)}=={'3','5','7','full'}
    assert not decide([(0,0),(1,1),(2,2)])['accepted']
    assert not decide(data,9)['accepted']
    sample=np.zeros((36,36,3),np.uint8)
    assert quality(sample)[0] is None
    model=Surface(5)
    result=autofocus(lambda v:(v,sample),model,(0,0),(3,7),mode='recover')
    assert not result['accepted'] and not model.history


def test_profile():
    cfg=Profile(acquisition=dict(scene=16))
    assert not cfg.compatible(dict(scene=80))
    rgb=np.full((128,128,3),100,np.float32)
    rgb[50:58,20:108,0]=70
    rows,_=regions(rgb,Profile(length=5,width=0),np.eye(2),False)
    assert any(r['layer']=='unsupported' and not r['reasons'] for r,_ in rows)


def test_overlaps():
    rows=[dict(field=i,x_mm=x,y_mm=2.,diameter_um=8.,method='rgb',layer='unknown',score=2,reasons=[])
          for i,x in enumerate([1.,1.001,2.])]
    assert len(merge(rows,np.eye(2)))==2


def test_scan(tmp_path):
    (tmp_path/'bad.png').write_bytes(b'broken')
    image=np.full((128,128,3),100,np.uint8)
    image[48:70,50:73,2]=70
    cv2.imwrite(str(tmp_path/'a.png'),image)
    journal=tmp_path/'run.json'
    journal.write_text(json.dumps(dict(plan=dict(pixel_to_stage_um=[[1,0],[0,1]]),
                        tiles=[dict(actual=dict(stage_mm=[1,2],z_um=3),images=[name],frames=[{}])
                               for name in ['a.png','bad.png','absent.png']])))
    out=tmp_path/'result'
    summary=run(journal,'generic',out)
    assert summary['fields']==3 and summary['assessed']==1
    data=Results(out)
    assert data.select() and data.fields[1]['errors'] and data.fields[2]['errors']
    hit=data.rows[0]
    assert hit['x_mm']==pytest.approx(1+(hit['x_px']-63.5)/1000)
    data.export(data.select(),tmp_path/'targets.csv')
    assert data.select(length=500)==[]


def test_no_blind_revisit(tmp_path):
    viewer=Results.__new__(Results)
    viewer.summary={}
    pose=dict(rotation=21,rotation_unit=3)
    hit=dict(x_mm=1.,y_mm=2.,z_um=100.)
    with pytest.raises(ValueError):
        viewer.target(hit,'M',pose,1)
    viewer.summary['mounting']=dict(id='M',angle_deg=21,objective_slot=1)
    assert viewer.target(hit,'M',pose,1)=={'x_mm':1.,'y_mm':2.}
    with pytest.raises(ValueError):
        viewer.target(hit,'M',pose,2)


def test_backpressure_and_exceptions():
    from flakefinder.detection.inbox import FieldQueue
    from threading import Event
    release=Event()
    def blocked(*args):
        release.wait(5)
        return 'done'
    queue=FieldQueue(1,blocked)
    queue.submit('a',None,Profile(),np.eye(2),{})
    with pytest.raises(TimeoutError):
        queue.submit('b',None,Profile(),np.eye(2),{},timeout=0)
    release.set()
    assert queue.close()==[('a','done')]


def test_generic_edge_no_layer_and_scene_guard():
    from flakefinder.detection.discovery import edges
    image=np.full((120,120,3),100,np.float32)
    image[35:61,40:90]=180
    profile=Profile(references={'1L':[5,6,7]},acquisition=dict(scene=16))
    proposals,_=edges(image,profile,np.eye(2),False)
    assert proposals and all(row['layer']=='unsupported' for row,_ in proposals)
    assert not profile.compatible({'scene':80})


def test_color_neighbors_remain_distinct():
    rgb=np.full((144,144,3),100,np.float32)
    rgb[61:77,45:71]=[90,103,103]
    rgb[61:77,71:94]=[100,110,102]
    profile=Profile(references={'A':[-10,3,3],'B':[0,10,2]},opening=3)
    proposals,_=regions(rgb,profile,np.eye(2),True)
    assert {row['layer'] for row,_ in proposals if not row['reasons']}=={'A','B'}


def test_sensor_axis_and_direction(monkeypatch):
    stage,z=XY(),Z()
    cfg=dict(xy_bounds=(0,3,0,3),z_bounds=(40,60),scale=20,xy_step=.05,z_step=1)
    calls=[]
    def changed(*args,**kwargs):
        calls.append(1)
        stage.y+=.1
    monkeypatch.setattr(positioning,'jog_xy',changed)
    with pytest.raises(RuntimeError):
        positioning.move(stage,z,cfg,{'x_mm':1.2})
    assert len(calls)==1
    with pytest.raises(RuntimeError):
        positioning.move(stage,z,cfg,{'z_um':50.011})
    assert z.height==50


def test_stack_holdout_uses_read_positions():
    curve=[(float(i),10.-abs(i-5)) for i in range(11)]
    subset=[r for r in replay_curve(curve) if r['n']=='3' and r['offset']==0 and r['stride']==1][0]
    curve[0]=(0.,20.)
    repeat=[r for r in replay_curve(curve) if r['n']=='3' and r['offset']==0 and r['stride']==1][0]
    assert subset['estimate_um']==repeat['estimate_um']==5.
    assert repeat['reference_um'] is None


@pytest.mark.parametrize('magnification',[5,10,20,50,100])
def test_direct_manual_xy_no_limits(monkeypatch,magnification):
    import warnings
    from threading import Event
    import flakefinder.ui.viewer_stage as stage
    controller=XY()
    z=Z()
    z.drive=object()
    z.owner=SimpleNamespace(Nosepiece=SimpleNamespace(Objectives=[object()]))
    config=dict(xy_bounds=None,z_bounds=(40,60),scale=20,xy_step=.05,z_step=1,
                read_xy=True,objective_switch=True,cancel=Event(),xy_port='fixture')
    monkeypatch.setattr(positioning,'verify_tango_port',lambda port:None)
    monkeypatch.setattr(positioning,'read_property',lambda obj,key: magnification if key=='Magnification' else 1)
    monkeypatch.setattr(stage,'check_nosepiece',lambda *args:None)
    def jog(xy,axis,delta,bounds,**kw):
        assert bounds is None and kw['verified_manual']
        xy.x+=delta
    monkeypatch.setattr(positioning,'jog_xy',jog)
    with warnings.catch_warnings(record=True) as caught:
        positioning.execute(controller,z,config,dict(axes={'x_mm':1.02}))
        assert not caught
        positioning.execute(controller,z,config,dict(axes={'z_um':51}))
        assert len(caught)==int(magnification==100)
    assert z.height==51


def test_resume_queue_and_faults(tmp_path):
    from flakefinder.workflows.single_scan import simulation, scan
    from threading import Event
    source=simulation()
    source.sites=source.sites[:6]
    cancel=Event()
    saved=source.land
    visits=[]
    def finish(ctx,z):
        visits.append(ctx[0])
        cancel.set()
        return saved(ctx,z)
    source.land=finish
    interrupted=scan(source,tmp_path,stop=cancel.is_set)
    assert interrupted['status']=='cancelled'
    previous=visits[:]
    source.land=saved
    summary=scan(source,tmp_path)
    assert summary['completed']==6 and summary['assessed']==4
    records=Results(tmp_path)
    assert list(records.fields)==list(range(6))
    assert not records.fields[1]['focus']['usable']
    assert not records.fields[2]['focus']['accepted']
    assert records.fields[0]['focus']['attempted']>5
    assert previous
    with pytest.raises(ValueError):
        scan(source,tmp_path,step=.1)


def test_mask_connectivity_and_conflicting_cores():
    from flakefinder.detection.overlap import union_masks
    bar={(x,1) for x in range(25)}|{(1,y) for y in range(5)}
    def fragment(field,pts,layer='A'):
        return dict(field=field,reasons=[],method='rgb',layer=layer,score=4,confidence=.5,
                    _mask=pts,_core=pts,_component=0)
    parts=[fragment(0,bar),fragment(0,{(x,1) for x in range(27,36)}),
           fragment(1,{(x,1) for x in range(10,36)})]
    result=union_masks(parts,.5)
    assert len(result)==1 and result[0]['pieces']==3 and result[0]['union_um2']==10
    opposed=union_masks([fragment(1,bar),fragment(2,bar,'B')],1)
    assert len(opposed)==2 and all(r['conflict'] and r['review_only'] for r in opposed)
    assert len(union_masks([fragment(1,bar),fragment(1,bar)],1))==2


def test_recorded_controller_does_not_invent_frames():
    from flakefinder.analysis.recovery import trial
    data={z:(50.-abs(z-2),None) for z in range(-5,6)}
    r=trial(data,'recorded',2.,0,1)
    assert r['recovery'] and r['images']==9
    for z in (0,-1,-2):
        del data[z]
    r=trial(data,'recorded',2.,0,1)
    assert not r['accepted'] and r['missing']>0
