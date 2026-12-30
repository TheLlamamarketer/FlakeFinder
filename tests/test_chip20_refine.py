"""Synthetic controls for oxide abstention, graded color and overlap fusion."""
import numpy as np
import pandas as pd

from tools.lab import chip20_refine as study


def test_segment_interior_is_only_a_request_to_split():
    base=pd.DataFrame([dict(site=8,width_um=7,length_um=12,core_um=4,oxide=.5,fill=.6,
                            spread=3,halo=.8,R=-4,G=6,B=3)])
    original=base.copy()
    result=study.annotate(base,np.array([[-8,4,4],[0,8,2]]))
    assert result.decision.iloc[0]=="subdivide"
    assert result.priority.iloc[0]>0
    pd.testing.assert_frame_equal(original,base)


def test_plateau_unknown_and_oxide_are_distinct():
    proto=study.chip20.legacy_profiles()
    data=np.zeros((140,180,3),np.float32)
    data[20:90,30:80]=proto[1]
    data[20:90,80:135]=proto[2]
    data[96:120,50:100]=[50,50,5]
    support=np.ones((140,180),np.float32)
    support[:5]=0
    cls,found=study.regions(data,support,proto,.48)
    assert (cls[60,50],cls[60,100],cls[110,60],cls[120,140],cls[0,0])==(1,2,255,0,255)
    assert {r['layer'] for r,_,_ in found}=={1,2}


def test_overlapping_opposite_cores_abstain():
    df=pd.DataFrame(dict(tile=[0,1,2],layer=[1,1,2],diameter_um=7,
                         halo=0,rms_pp=.3,R=-7,G=4,B=4))
    points=np.array([[x,y,1] for x in range(10) for y in range(10)])
    geometry={str(i):points for i in range(3)}
    union,pairs,*_=study.merge(df,geometry,np.zeros((3,2)))
    assert len(union)==2 and (union.area_cells==100).all()
    assert set(union.layer)=={'ambiguous'}
    assert pairs.conflict.sum()==2
    assert df.ambiguous.all()

