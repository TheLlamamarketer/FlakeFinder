import numpy as np

from flakefinder.optics.fresnel import reflection
from flakefinder.optics.unified import (Instrument, Radiometry, SpectralCalibration, Specimen, contrast, film_rt,
                                      edge_profile, hybrid_scales, image_power, plateau)
from tools.lab.unified_detector import ColorEvidence


def test_oblique_reflection_and_transmission_conserve_lossless_flux():
    for pol in ("s","p"):
        r,t,R,T=film_rt(.57,[1,1.48,1.65],[.11],.43,pol)
        np.testing.assert_allclose(r,reflection(.57,[1,1.48,1.65],[.11],transverse_na=.43,polarization=pol))
        np.testing.assert_allclose(R+T,1.,atol=1e-12)
        assert abs(t)>0


def test_uniform_image_matches_plateau_and_hybrid_broadband():
    waves=np.array([.48,.55,.63])
    weights=np.array([[.1,.3,.7],[.3,.5,.2],[.6,.2,.1]])
    sample=Specimen("wse2",90)
    optics=Instrument(.52,.62)
    target=np.array([[-3,4,5],[-5,7,9]])
    physical=plateau(sample,optics,2.4,waves,weights,radial=2)
    scales=hybrid_scales(physical,target)
    np.testing.assert_allclose(contrast(physical*scales**2),target,atol=1e-12)
    for layer in (0,1,2):
        image=image_power(np.full((24,32),layer),sample,optics,2.4,1.1,np.eye(2)*.1,waves,weights,scales)
        np.testing.assert_allclose(image,np.broadcast_to((physical*scales**2)[layer],image.shape),atol=1e-9)


def test_camera_render_and_repeat_noise_units():
    camera=Radiometry(np.array([1.,2.,3.]),np.ones(3),np.ones(3)*.1)
    np.testing.assert_allclose(camera.render(np.ones(3)*2,20,2,np.array([1.,.5,4.])),[81,42,255])
    np.testing.assert_allclose(camera.sigma(np.array([11.,12.,13.]),4),np.sqrt(.5))


def test_edge_material_order_agrees_with_predicted_plateaus():
    sample=Specimen("gold",280)
    optics=Instrument(.52,.62)
    weight=np.ones((1,1))
    expected=contrast(plateau(sample,optics,2.4,[.55],weight))[0,0]
    profile=edge_profile(sample,optics,2.4,[0.],[-37.,37.],np.eye(2)*.10,[[1.,0.]],
                         (0,1),[.55],weight)[0,0,:,0]
    assert abs(profile[0])<2
    np.testing.assert_allclose(profile[1],expected,atol=10.)


def test_statistical_detector_suppresses_achromatic_signal():
    noise=np.random.default_rng(42).normal(0,.01,(5000,3))
    scorer=ColorEvidence(noise,np.array([[-.05,.08,.08],[.01,.07,.02]]))
    score=scorer.score(np.array([[.08,.08,.08],[.01,.07,.02]]))
    assert score[0]<scorer.cutoff<score[1]


def test_spectral_pedestal_matches_broadband_image_normalization():
    fitted=SpectralCalibration(-12.,.30,.64,20.,16.)
    instrument=fitted.instrument(.75,2.)
    wave=np.array([.49,.53,.58])
    weights=np.ones((3,1))/3
    specimen=fitted.specimen("wse2")
    levels=plateau(specimen,instrument,2.,wave,weights)
    expected=100*(fitted.relative_image(levels,levels[0])[1:]-1)
    np.testing.assert_allclose(fitted.predict(specimen,instrument,2.,wave,weights),expected)
    assert fitted.instrument(.52,2.4).cone(2.4) < fitted.cone_na
