import json
from types import SimpleNamespace

import numpy as np
import pytest

from flakefinder.imaging.images import write_tiff
from flakefinder.optics.calibration import edge_basis,edge_intensity
from flakefinder.optics.camera_response import CameraResponse
from flakefinder.optics.datasets import wavelength
from flakefinder.optics.defocus_estimation import EmpiricalModel
from flakefinder.optics.diffraction import Pupil,broadband,disk_source,monochrome,reflection_map
from flakefinder.optics.edge_profiles import Edge,cross_edges,sample
from flakefinder.optics.fresnel import measured_pair,reflection
from flakefinder.optics.scene import simulate_labels
from flakefinder.optics.same_cross import consensus_outline
from flakefinder.optics.directional import (CARDINAL, DirectionalModel, angular_weights,
                                       camera_normal_geometry, components, direction_bins)
from flakefinder.optics.directional_physics import predict as directional_prediction
from flakefinder.optics.directional_replay import original as directional_original


def test_run_specific_wavelength_correction():
    bad_journal = {"illumination":"Manual optical filter 580 nm"}
    corrected = wavelength("C:/archive/2026-11-30/filter-cross50/560-nm/164821161/stack/stack.json",bad_journal)
    genuine = wavelength("C:/archive/2026-11-30/filter-cross50/580-nm/165217248/stack/stack.json",bad_journal)
    legacy = wavelength("C:/archive/560(1).zip/stack.json",bad_journal)
    assert (corrected["journal_nm"],corrected["wavelength_nm"]) == (580,560)
    assert genuine["wavelength_nm"] == 580
    assert legacy["wavelength_nm"] == 560


def test_fresnel_interface_zero_film_and_quarter_wave():
    bare = reflection(.56,[1,1.5])
    assert bare == pytest.approx(-.2)
    assert reflection(.56,[1,2.4+.2j,1.5],[0]) == pytest.approx(bare)
    n = np.sqrt(1.5)
    assert abs(reflection(.56,[1,n,1.5],[.56/(4*n)])) < 1e-14
    assert reflection(.56,[1,1.5],polarization="p") == pytest.approx(bare)
    assert abs(reflection(.56,[1,1.5],transverse_na=np.sin(np.arctan(1.5)),polarization="p")) < 1e-14


def test_uniform_partial_coherence_and_rgb_spectral_normalization():
    source = disk_source(.24)
    assert source[:,2].sum() == pytest.approx(1.)
    a = np.full((32,40),.31+.25j)
    p = Pupil(.55)
    image = monochrome(a,.06,.56,2,p,source,samples_per_pixel=2)
    assert image.shape == (16,20)
    assert np.allclose(image,abs(a[0,0])**2)
    result = broadband(lambda w:a*w,.06,[.45,.60],[[0.,1.,3.],[1.,0.,1.]],1.,p,source)
    expected = abs(a[0,0])**2*np.array([.60**2,.45**2,(3*.45**2+.60**2)/4])
    assert np.allclose(result,expected)
    assert np.array_equal(CameraResponse()(image),image)


def test_pupil_scaling_energy_and_reciprocal_defocus():
    p = Pupil(.55)
    assert abs(p.transfer(.95,0,.50,0)) == 1
    assert abs(p.transfer(.95,0,.65,0)) == 0
    obj = np.random.default_rng(42).uniform(.5,1.0,size=(32,32))
    for z in (-2.,2.):
        image = monochrome(obj,1.,.50,z,p,disk_source(0))
        assert image.sum() == pytest.approx(np.sum(obj**2))
    source = disk_source(.20)
    assert np.allclose(monochrome(obj,.1,.56,2.,p,source),monochrome(obj,.1,.56,-2.,p,source))


def test_rectangular_camera_sampling_maps_frequency_into_physical_pupil():
    axis = 1+.2*np.cos(2*np.pi*np.arange(32)/8)
    stripes = np.repeat(axis[None,:],32,axis=0)
    matrix = np.diag([.09,.18])
    p = Pupil(.60)
    assert np.allclose(monochrome(stripes,matrix,.60,0.,p,disk_source(0)),1)
    assert np.allclose(monochrome(stripes.T,matrix,.60,0.,p,disk_source(0)),stripes.T**2)


def test_same_cross_consensus_fills_brightness_holes():
    y,x = np.indices((192,192))
    gold = ((abs(x-95)<13)&(abs(y-96)<58))|((abs(y-96)<13)&(abs(x-95)<57))
    image = np.where(gold,160.,45.)
    image[(x-96)**2+(y-130)**2<6**2] = 45.
    _, mask, fine = consensus_outline([image,image*1.1,image*.9],2)
    assert mask[130,96]
    assert fine[260,192]
    assert not mask[110,111]


def test_material_map_and_step_propagation():
    labels = np.zeros((40,48),int)
    labels[10:30,14:32] = 1
    intensities = simulate_labels(labels,.1,[.56],[1],[[1.,.5]],Pupil(.6),.2,0.)
    assert intensities.shape == labels.shape
    assert intensities[20,23] < intensities[3,3]
    with pytest.raises(ValueError):
        reflection_map(labels,[1.])
    basis = edge_basis(.56,[0.,1.],.6,.5,.1,np.array([-3.5,0,3.5]))
    assert np.allclose(edge_intensity(basis,1,0),1.)
    assert measured_pair(.25,0)==(1+0j,.5+0j)
    result = edge_intensity(basis,.25,0)
    assert np.allclose(result[:,0],.25,atol=.025)
    assert np.allclose(result[:,-1],1.,atol=.025)


def test_slanted_edge_sampling_and_irregular_z_recovery():
    yy,xx = np.indices((64,64))
    angle = .18
    normal = np.array([np.cos(angle),np.sin(angle)])
    tangent = (-normal[1],normal[0])
    x = np.linspace(-6,6,61)
    edges = [Edge("slanted",(31.5,31.5),tangent,tuple(normal),15.)]

    def profile(z):
        distance = (xx-31.5)*normal[0]+(yy-31.5)*normal[1]
        f = 75+30*np.tanh(distance/(1+z))
        pixels = np.repeat(f[...,None],3,axis=-1).astype(np.uint8)
        return np.stack([sample(pixels,e,x)[0] for e in edges])

    z = [0.,.3,.8,1.5,2.6]
    estimator = EmpiricalModel(x,z,np.array([profile(t) for t in z]))
    best = estimator.estimate(profile(1.15),shift_limit_px=0)
    assert best["accepted"]
    assert best["z_um"] == pytest.approx(1.15,abs=.12)
    transformed = estimator.estimate(profile(1.15)*1.3+6,allow_affine=True,shift_limit_px=0)
    assert transformed["z_um"] == pytest.approx(best["z_um"],abs=.12)


def test_shifted_cross_finds_opposite_sides_of_each_arm():
    yy,xx = np.indices((256,256))
    # The upper arm and both of its boundaries are left of the ROI center.
    cross = ((abs(xx-102)<=10)&(abs(yy-132)<71)) | ((abs(yy-132)<=10)&(abs(xx-102)<67))
    image = np.repeat(np.where(cross,178,65)[...,None],3,axis=-1).astype(np.uint8)
    edges = {e.name:e for e in cross_edges(image,channel=1)}
    left = edges["vertical_-1_-1"].center_xy[0]
    right = edges["vertical_-1_+1"].center_xy[0]
    assert left == pytest.approx(91.5,abs=.75)
    assert right == pytest.approx(112.5,abs=.75)


def test_symmetric_library_flags_ambiguous_defocus():
    x = np.linspace(-5,5,45)
    z = np.arange(-3,4)*.5
    data = np.array([np.tanh(x/(1+abs(t))) for t in z])[:,None,:,None]
    m = EmpiricalModel(x,z,data)
    result = m.estimate(data[1],shift_limit_px=0)
    assert not result["accepted"]
    assert "competing_minimum" in result["flags"]


def test_angular_components_reconstruct_cardinal_profiles_and_share_one_z():
    x = np.linspace(-1,1,65)
    z = np.array([-.8,-.4,.15,.6,1.1])
    alpha = np.arctan2(CARDINAL[:,1],CARDINAL[:,0])
    truth = np.stack([np.broadcast_to(z[:,None],(len(z),len(x)))+x*.2,
                      np.broadcast_to(np.exp(-8*x*x),(len(z),len(x))),
                      np.broadcast_to(x*.12,(len(z),len(x))),
                      np.broadcast_to(x*x*.14,(len(z),len(x)))],axis=1)[...,None]
    samples = np.einsum("zkxc,ek->zexc",truth,angular_weights(alpha))
    bins = direction_bins(CARDINAL)
    assert np.allclose(components(samples,bins),truth)
    library = DirectionalModel(x,z,samples,bins)
    assert np.allclose(library.predict(z,alpha),samples)
    observed = library.predict(.37,alpha)
    result = library.estimate(observed,alpha)
    assert result["accepted"]
    assert result["z_um"] == pytest.approx(.37,abs=.03)


def test_physical_normals_and_odd_source_reversal():
    matrix = np.array([[-.10,.01],[.004,.11]])
    normals,pitch = camera_normal_geometry(matrix,CARDINAL)
    assert np.allclose(normals@matrix,CARDINAL*pitch[:,None])
    x = np.linspace(-1.3,1.3,65)
    base = dict(na=.60,fill=.5,z0_um=0.,phase_rad=-1.25,outline_um=0.,dx_camera_px=0.,dy_camera_px=0.)
    a = directional_prediction(base,.560,[.35],x,matrix,CARDINAL[:2],1.7)
    plus = directional_prediction(dict(base,source_x=.5),.560,[.35],x,matrix,CARDINAL[:2],1.7)
    minus = directional_prediction(dict(base,source_x=-.5),.560,[.35],x,matrix,CARDINAL[:2],1.7)
    assert np.allclose(a[:,0],a[:,1],atol=1e-6)
    assert np.allclose(plus[:,0],minus[:,1],atol=1e-6)
    assert np.max(abs(plus[:,0]-plus[:,1]))>.01


def test_joint_match_uses_one_camera_translation_and_one_z():
    x = np.linspace(-1,1,81)
    z = np.array([-.8,-.4,.15,.6,1.1])
    alpha = np.arctan2(CARDINAL[:,1],CARDINAL[:,0])
    pitch = np.full(4,.10)

    def profile(h,q):
        return 2+np.tanh(q*5)+.6*h*np.exp(-((q-.38)/.21)**2)

    training = np.array([[profile(h,x)]*4 for h in z])[...,None]
    model = DirectionalModel(x,z,training,direction_bins(CARDINAL))
    dx,dy = .45,-.45
    observed = np.array([profile(.34,x-n@[dx,dy]*.10) for n in CARDINAL])[...,None]
    result = model.joint_matcher(alpha,pitch)(observed)
    assert result["xy_correction_px"] == [dx,dy]
    assert result["z_um"] == pytest.approx(.34,abs=.03)


def test_native_roi_verification_rejects_altered_pixels(tmp_path):
    raw = np.arange(32*32*3,dtype=np.uint16).reshape(32,32,3).astype(np.uint8)
    roi = raw[8:24,10:22].copy()
    full,crop = tmp_path/"full.tif",tmp_path/"crop.tif"
    write_tiff(full,raw)
    write_tiff(crop,roi)
    (tmp_path/"stack.json").write_text(json.dumps(dict(objective=50,roi_xywh=[10,8,12,16],
        frames=[dict(path=crop.name,full_frame_path=full.name,metadata=dict(width=32,height=32,mode=1))])),
        encoding="utf-8")
    sweep = SimpleNamespace(record=dict(manifest="stack.json"),data=dict(source_image=[crop.name]))
    pixels,evidence = directional_original(tmp_path,sweep,1)
    assert np.array_equal(pixels[0],roi[...,1])
    assert evidence["full_frame_companions_checked"]==1
    wrong = tmp_path/"wrong.tif"
    roi[3,3] ^= 16
    write_tiff(wrong,roi)
    manifest = json.loads((tmp_path/"stack.json").read_text())
    manifest["frames"][0]["path"] = wrong.name
    (tmp_path/"stack.json").write_text(json.dumps(manifest),encoding="utf-8")
    sweep.data["source_image"] = [wrong.name]
    with pytest.raises(ValueError,match="sensor pixels"):
        directional_original(tmp_path,sweep,1)

def test_off_axis_fit_and_holdouts_use_camera_angles():
    from flakefinder.optics.directional import angular_design, angular_holdout

    alpha = np.linspace(0, 2*np.pi, 16, endpoint=False)
    z = np.array([-.4, 0., .4])
    distance = np.linspace(-2, 2, 9)
    values = np.asarray([np.sin(2*alpha)[:, None] * distance + offset for offset in z])
    model = DirectionalModel.from_angles(distance, z, values[..., None], alpha, basis="quadrature")
    query = np.array([np.pi/8, np.pi/5])
    expected = angular_design(query, "quadrature")[:, -1, None] * distance + .1
    np.testing.assert_allclose(model.predict(.1, query)[..., 0], expected)
    evidence = angular_holdout(alpha, values[1], np.tile(np.arange(8), 2))
    assert evidence["quadrature"]["rms"] < 1e-12
    assert evidence["cardinal"]["rms"] > .1
def test_reflectance_integrates_intensity_before_forming_ratios():
    from flakefinder.optics.fresnel import integrated_reflectance

    def pair(wave, angle, polarization):
        scale = .8 if polarization == "s" else .4
        return scale * wave, scale * (wave + angle) * 1j

    result = integrated_reflectance(pair, [.5,.6], [[1.,0.],[1.,2.]], [[0.,0.,1.],[.2,0.,1.]], [.5,.5])
    assert np.allclose(result, .4 * np.array([[.305,.36],[.435,.5]]))
