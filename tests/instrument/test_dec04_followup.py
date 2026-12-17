import hashlib
from types import SimpleNamespace

import numpy as np
from PIL import Image

from flakefinder.workflows import filter_reflectance
from flakefinder.imaging.images import write_json
from flakefinder.imaging.flatfield import FlatFields, apply_gain
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.calibration.objective_review import profile
from flakefinder.analysis import dec04_followup, stationary_response


def test_high_exposure_keeps_gain_and_limits_clipping(monkeypatch):
    settings = []

    def apply(exposure, wb, gain):
        settings.append((exposure, wb, gain))
        channel = np.minimum([exposure / 100, exposure / 200, exposure / 250], 255)
        return SimpleNamespace(pixels=np.tile(channel.astype(np.uint8), (32, 32, 1)))

    monkeypatch.setattr(filter_reflectance, "locate", lambda ref, rgb, rois, channel: (rois, {}))
    gain, ladder, usable, probes = filter_reflectance.select_high_exposure(
        SimpleNamespace(apply=apply), None, [[0, 0, 8, 8]] * 3, (322, 100, 98), 200, 100_000)
    assert gain == 200 and all(usable)
    assert ladder == [5000,10000,15000,20000]
    assert all(wb == (322, 100, 98) and code == 200 for _, wb, code in settings)
    assert probes[0]["max_roi_clip"] == 1
    assert any(probe["accepted"] for probe in probes)


def test_native_zero_spectrum_matches_a_zero_dark_ladder():
    def group(exposure, values):
        mean = [[values*1.1]*3, [values]*3, [values]*3]
        return dict(exposure_us=exposure, frames=[dict(mean_dn=mean, clip=[[0]*3]*3)]*3)

    lights = [group(i*1000,i*20) for i in range(1,5)]
    darks = [group(g["exposure_us"],0) for g in lights]
    names = ("A","oxide_left","oxide_right")
    native = filter_reflectance.analyze_fixed_band(lights,None,lights[-1],names)
    matched = filter_reflectance.analyze_fixed_band(lights,darks,lights[-1],names)
    for row,reference in zip(native,matched,strict=True):
        assert row["max_dark_dn"] is None
        assert row["A_pct"]==reference["A_pct"]
        assert row["quality"]==reference["quality"]=="passes"
    quick = filter_reflectance.analyze_fixed_band(lights[-1:],None,lights[-1],names)
    assert quick[0]["exposure_levels"]==1 and quick[0]["max_fit_residual_dn"] is None


def test_quick_exposure_verifies_scaled_probe(monkeypatch):
    settings = []
    def apply(exposure, wb, gain):
        settings.append(exposure)
        level = min(255,exposure//5000)
        return SimpleNamespace(pixels=np.full((24,24,3),level,np.uint8),metadata={"exposure_us":exposure})
    boxes = [[0,0,4,4],[5,0,4,4],[10,0,4,4]]
    monkeypatch.setattr(filter_reflectance,"locate",lambda ref,pixels,rois,channel:(rois,{}))
    frame, selected, _, _, probes = filter_reflectance.quick_exposure(
        SimpleNamespace(apply=apply),None,boxes,(246,100,195),200,5_000_000)
    assert settings == [100_000,900_000]
    assert frame.metadata["exposure_us"]==900_000 and selected==boxes and probes[-1]["accepted"]


def test_quick_probe_rounds_long_exposures_down_to_presets():
    assert filter_reflectance.quick_probe_step(900_000) == 900_000
    assert filter_reflectance.quick_probe_step(1_286_000) == 1_000_000
    assert filter_reflectance.quick_probe_step(5_500_000) == 5_000_000


def test_exposure_only_change_uses_verified_frame(monkeypatch):
    profile = dict(width=32,height=32,roi_left=1,roi_top=1,mode=1,color=1,gain=200,
                   exposure_mode=2,trigger_mode=0,exposure_us=100_000,sdk_image_info_hex="00"*256)
    initial = SimpleNamespace(metadata=profile)
    delivered = SimpleNamespace(metadata=dict(profile,exposure_us=5_000_000))
    calls = []

    def verified(camera, exposure, *, initial):
        calls.append((exposure,initial.metadata["exposure_us"]))
        return delivered

    monkeypatch.setattr(filter_reflectance,"verified_exposure",verified)
    camera = SimpleNamespace(next_frame=lambda timeout: delivered)
    stationary = filter_reflectance.StationaryCamera(camera,initial)
    assert stationary.apply(5_000_000,(0,0,0),200) is delivered
    assert stationary.apply(5_000_000,(0,0,0),200) is delivered
    assert calls==[(5_000_000,100_000)]


def stationary_fixture(path, exposures, wb, *, dark=False):
    groups = []
    for group, ms in enumerate(exposures):
        info = bytearray(132)
        info[99] = 80
        for offset, code in zip((124, 130, 126), wb, strict=True):
            info[offset:offset+2] = int(code).to_bytes(2, "little")
        metadata = dict(exposure_us=ms*1000, gain=200, mode=1, color=1, width=48,
                        height=48, roi_left=1, roi_top=1, exposure_mode=2,
                        trigger_mode=0, sdk_image_info_hex=info.hex())
        frames = []
        for i in range(8):
            field = np.zeros((48, 48, 3), dtype=np.uint8)
            field[:] = 3 if dark else ms * 6 + 3
            if not dark:
                field[2:12, 2:12] = ms * 4 + 3
                field[2:12, 20:30] = ms * 3 + 3
                field[20:30, 2:12] = ms * 4 + 3
            field[30:38, 30:38] += (np.indices((8, 8)).sum(axis=0) % (2+i%2))[..., None].astype(np.uint8)
            image = f"{group}-{i}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.fromarray(field).save(path.parent/image)
            frames.append(dict(metadata=metadata, white_balance_rgb=wb, processing=dict(scene=80), image=image))
        groups.append(dict(frames=frames))
    write_json(path, dict(status="complete", settings=groups, objective_operator_selected=50,
                          xyzr_operator_recorded=[40, 23, 626, 52.6464], rotation_unit_code=2,
                          illumination_operator_recorded="fixed lamp", initial_scene_code=80,
                          initial_camera=metadata, initial_white_balance_rgb=wb))


def test_default_flatfield_requires_matching_optics_and_keeps_native_clip(tmp_path):
    source = tmp_path/"captures"/"results.json"
    stationary_fixture(source,[10],(246,100,195))
    metadata = read_recipe(source)["initial_camera"]
    directory = tmp_path/"50x-560nm"
    directory.mkdir()
    gain = np.ones((48,48),np.float32)
    gain[9:11,6:8] = 1.5
    path = directory/"gain.npy"
    np.save(path,gain)
    optics = dict(aperture_mm=2.4,observation_mode=1,cassette_position=1)
    camera = profile(dict(metadata=metadata,illumination="560 nm"))
    write_json(directory/"profile.json",dict(
        objective=50,frame_wh=[48,48],camera=camera,optics=optics,band="560nm",
        filter_placement="illumination holder",gain_file=path.name,independent_validation="repeat scan",
        exposure_range_us=[8000,16000],sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    fields = FlatFields(tmp_path)
    field = fields.match(dict(metadata,exposure_us=12000),50,optics,"560nm","illumination holder")
    assert fields.match(metadata,50,optics,"560nm") is None
    assert fields.match(metadata,50,optics,"540nm","illumination holder") is None
    assert fields.match(metadata,50,dict(optics,aperture_mm=8.5),"560nm","illumination holder") is None
    assert fields.match(dict(metadata,exposure_us=20000),50,optics,"560nm","illumination holder") is None
    image = np.full((48,48,3),200,np.uint8)
    image[9,6,0] = 255
    stats = filter_reflectance.box_stats(image,[(6,9,2,2)],shading=field.gain)
    np.testing.assert_array_equal(stats["clip"],[[.25,0,0]])
    np.testing.assert_allclose(stats["mean_dn"],[[320.625,300,300]])
    assert apply_gain(image[9:11,6:8],field.gain,origin=(6,9)).max() == 382.5
    assert image[10,7,0] == 200
    native = directory/"native.png"
    Image.fromarray(image).save(native)
    group = dict(rois=[(6,9,2,2)],frames=[dict(metadata=metadata,file=native.name,clip=[[.25,0,0]])])
    match = filter_reflectance.correct_band_frames(directory,[group],fields,optics,"560nm","illumination holder")
    assert match == dict(status="applied",sha256=field.digest)
    np.testing.assert_allclose(group["frames"][0]["mean_dn"],stats["mean_dn"])
    assert group["frames"][0]["clip"] == [[.25,0,0]]
    np.testing.assert_array_equal(np.asarray(Image.open(native)),image)


def test_light_dark_outputs_feed_wb_and_matched_integration(tmp_path):
    boxes = [[2, 2, 8, 8], [20, 2, 8, 8], [2, 20, 8, 8], [30, 30, 8, 8]]
    reviews = []
    for i, wb in enumerate(((322, 100, 98), (365, 100, 98), (322, 100, 125))):
        root = tmp_path/str(i)
        light, dark = [root/phase/"results.json" for phase in ("light", "dark")]
        stationary_fixture(light, [8, 12, 16], wb)
        stationary_fixture(dark, [8, 12, 16], wb, dark=True)
        review = root/"review"
        stationary_response.summarize(light, dark, ["A", "B", "C", "oxide"], boxes, review)
        reviews.append(review)
    wb_csv = tmp_path/"wb.csv"
    dec04_followup.white_balance(reviews, wb_csv)
    assert "blue-only,322/100/125" in wb_csv.read_text()
    short, long = [tmp_path/phase/"results.json" for phase in ("short", "long")]
    stationary_fixture(short, [8], (322, 100, 98))
    stationary_fixture(long, [32], (322, 100, 98))
    csv = tmp_path/"compare.csv"
    dec04_followup.integration(short, long, [boxes[0], boxes[-1]], 4, csv)
    assert "long_single,R,1,2,32000" in csv.read_text()


def test_frozen_detector_registration_preserves_masks_and_unknowns(tmp_path, monkeypatch):
    fixed = tmp_path/"baseline"/"results.json"
    changed = tmp_path/"comparison"/"results.json"
    stationary_fixture(fixed, [16], (322, 100, 98))
    stationary_fixture(changed, [16], (322, 100, 98))
    gain = tmp_path/"shared-gain.npy"
    np.save(gain, np.ones((48, 48), dtype=np.float32), allow_pickle=False)
    camera = profile(dict(metadata=read_recipe(fixed)["initial_camera"], illumination="fixed lamp"))
    flat = tmp_path/"profile.json"
    write_json(flat, dict(objective=50, camera=camera, frame_wh=[48, 48], gain_file=gain.name,
                          sha256=hashlib.sha256(gain.read_bytes()).hexdigest()))
    model = tmp_path/"model.json"
    write_json(model, dict(objective=50, matrix_um_per_px=[[.2, 0], [0, -.2]],
                          substrate_anchor_dn=[99] * 3, centers_pct=[[0, 0, 0]], inverse_covariance=[[1]]))
    candidate = dict(x0=4, y0=4, width=8, height=8, area_um2=2.56, distance2=.42,
                     label="1L-like", status="candidate", method="pixel_covariance",
                     bitmap=np.ones((2, 2), dtype=bool))
    unknown = dict(candidate, status="unknown", label="unknown", distance2=12.)
    monkeypatch.setattr(dec04_followup, "detect", lambda *args: ([candidate, unknown], None, {}, np.ones(1)))
    output = tmp_path/"detector-output"
    dec04_followup.placement_or_scenes([fixed, changed], [flat, flat], model,
                                     [[4, 4, 4, 4], [30, 30, 8, 8], [0, 0, 16, 16]], output)
    import json
    rows = json.loads((output/"detector-comparison.json").read_text())
    assert rows[1]["mask_iou_to_first"] == 1
    assert rows[0]["components"][1]["status"] == "unknown"
    assert rows[0]["first_frame"]["components"][0]["distance2"] == .42
