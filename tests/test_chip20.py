"""Small artificial controls for the offline scene-16 chip experiment."""
import hashlib

import numpy as np
import pandas as pd
import pytest

from tools.lab import chip20


def test_local_oxide_and_false_background():
    y, x = np.mgrid[:128, :180]
    gain = (1 + .04 * ((x-90)/90)**2 + .02*((y-64)/64)**2)[..., None]
    gain = (gain*np.ones(3)).astype(np.float32)
    image = np.array([96,91,81], np.float32)*gain
    image[52:72,78:90] *= [.92,1.04,1.04]
    image[10:20,10:20] = 250
    delta, support = chip20.detail(image, gain)
    np.testing.assert_allclose(delta[64,85], [-8,4,4], atol=.05)
    np.testing.assert_allclose(delta[48,40], 0, atol=.05)
    assert support[15,15] < support[48,40]
    assert not chip20.oxide(image)[15,15]


def test_region_labels_retain_unknown():
    a = np.zeros((128,128,3),np.float32)
    a[20:64,20:64]=[-7,4,4]
    a[64:110,20:64]=[-1,9,2]
    a[20:70,80:110]=100
    models=np.float32([[0,0,0],[-7,4,4],[-1,9,2]])
    mask,_=chip20.patch_labels(a,models)
    assert (mask[30,30],mask[80,40],mask[50,95],mask[2,2])==(1,2,0,0)


def test_alignment_preserves_rank_and_withholds_labels(tmp_path,monkeypatch):
    folder=tmp_path
    frame=pd.DataFrame(dict(tile=[0,1,1],x=[114,14,500],y=[20,21,30],
                            score=[2,1.6,.5],R=[-7,-7,-7],G=[4,4,4],B=[4,4,4],
                            reason=['review','review','narrow']))
    path=folder/'candidates.csv'
    frame.to_csv(path,index=False,lineterminator=chr(10))
    frozen=hashlib.sha256(path.read_bytes()).hexdigest()
    (folder/'frozen.sha256').write_text(frozen)
    monkeypatch.setattr(chip20,'registered',lambda *_:(np.zeros((2,2)),np.array([[0,0],[100,0]])))
    sites,visits=chip20.reconcile(folder,np.eye(2),folder,None)
    assert sites.site.tolist()==[1,1,3]
    assert visits.visit_rank.tolist()==[1]
    assert hashlib.sha256(path.read_bytes()).hexdigest()==frozen
    path.write_text('altered')
    with pytest.raises(ValueError):
        chip20.reconcile(folder,np.eye(2),folder,None)
