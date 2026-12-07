"""End-to-end CLI dry run with an explicitly synthetic microscope."""

from contextlib import contextmanager
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from flakefinder.workflows import color_test, friday, sample_surface
from flakefinder.workflows import focus_experiment, friday_route, recover_scan
from flakefinder.calibration import map_recipe
from flakefinder.hardware import motion
from flakefinder.ui import viewer_stage
from flakefinder.hardware.camera import Frame
from flakefinder.calibration.crosses import cross_template
from flakefinder.imaging.images import write_json
from flakefinder.analysis import rgb_focus
from flakefinder.workflows.run_focus_stack import parser as stack_parser


class SyntheticMicroscope:
    width = 193
    rotation = 80.
    scales = {20: .8, 50: .4}
    heights = {20: 602., 50: 600.}
    slots = {20: 3, 50: 4}
    origin = np.array([3., 3.])
    offsets = {20: np.array([.012, -.008]), 50: np.zeros(2)}

    def __init__(self, features):
        self.features = features
        self.frame_number = 0
        self.kernel = cross_template(23)
        self.mag = 50
        self.place(50, self.origin)

    def place(self, mag, xy):
        self.mag = mag
        self.xy = np.asarray(xy, float).copy()
        self.height = self.heights[mag]

    @property
    def owner(self):
        lens = SimpleNamespace(Position=self.slots[self.mag], Magnification=self.mag)
        return SimpleNamespace(Nosepiece=SimpleNamespace(IsMounted=1, Position=lens.Position, Objectives=[lens]))

    def position_native(self):
        return self.xy.tolist()

    def rotation_status(self):
        return "@"

    def rotation_unit_code(self):
        return 2

    def axes_native(self, count):
        return [*self.xy, self.rotation][:count]

    def position(self):
        return self.height

    def check(self, z):
        assert self.bounds[0] <= z <= self.bounds[1]

    def move(self, z, *, expected_z=None):
        self.check(z)
        if expected_z is not None:
            assert self.height == pytest.approx(expected_z)
        self.height = z
        return z

    def move_from_feedback(self, z, *, feedback, expected_z):
        assert feedback[0] == pytest.approx(self.height)
        return self.move(z, expected_z=expected_z)

    def abort(self):
        pass

    def checkpoint(self):
        pass

    def next_frame(self, timeout=10):
        self.frame_number += 1
        pixels = np.full((self.width, self.width), 30, dtype=np.uint8)
        mid = self.width//2
        radius = self.kernel.shape[0]//2
        signal = 180 / (1 + ((self.height - self.heights[self.mag])/(1.8 if self.mag == 20 else .65))**2)
        patch = pixels[0, 0]+np.rint(self.kernel.astype(float)*signal/255).astype(np.uint8)
        for xy in self.features:
            x, y = np.rint(mid+1000*(xy+self.offsets[self.mag]-self.xy)/self.scales[self.mag]).astype(int)
            if radius <= x < self.width-radius and radius <= y < self.width-radius:
                pixels[y-radius:y+radius+1, x-radius:x+radius+1] = patch
        n = self.frame_number
        data = dict(width=self.width, height=self.width, color=1, color_format="RGB24", exposure_mode=2,
                    trigger_mode=0, shutter_delay_us=22933, exposure_us=60000, gain=200, mode=1,
                    roi_left=0, roi_top=0, sdk_image_info_hex="00"*256, frame_number=n,
                    sdk_end_time64=n*1000, received_monotonic_s=n*.1, source="synthetic fixture")
        return Frame(np.repeat(pixels[..., None], 3, axis=2), data)

    fresh_frame = next_frame

    @contextmanager
    def devices(self, cfg, dll, moving, live=True):
        assert cfg["objective"] == self.mag
        self.bounds = cfg["z_bounds_um"]
        yield self, self, self, self.checkpoint, self.slots[self.mag]

    def jog(self, xy, axis, delta, limits, settle, *, start):
        assert xy is self
        self.xy[axis] += delta
        lo, hi = limits[2*axis:2*axis+2]
        assert lo <= self.xy[axis] <= hi
        return start, self.xy.copy(), self.xy.tolist()


def ff(*args):
    assert friday.main([str(arg) for arg in args]) == 0


@pytest.mark.parametrize("stationary", [False, True])
def test_standalone_stack_selects_verified_path(tmp_path, monkeypatch, stationary):
    scope = SyntheticMicroscope([SyntheticMicroscope.origin])
    scope.bounds = (599., 601.)

    class HardwareFixture:
        def __init__(self, _):
            pass

        def __getattr__(self, name):
            return getattr(scope, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

    @contextmanager
    def z_context(args, **kwargs):
        yield scope

    monkeypatch.setattr(focus_experiment, "real_z", z_context)
    monkeypatch.setattr(focus_experiment, "MapPreview", HardwareFixture)
    monkeypatch.setattr(motion, "TangoXY", HardwareFixture)
    monkeypatch.setattr(viewer_stage, "verify_tango_port", lambda port: None)
    monkeypatch.setitem(recover_scan.CONTINUOUS_CAMERA, "width", scope.width)
    monkeypatch.setitem(recover_scan.CONTINUOUS_CAMERA, "height", scope.width)
    args = stack_parser().parse_args([
        "--half-range", ".6", "--step", ".2", "--z-min", "599", "--z-max", "601",
        "--allow-motion", "--output-root", str(tmp_path), *(["--stationary"] if stationary else []),
    ])
    assert focus_experiment.main(args) == 0
    run = map_recipe.read_recipe(next(tmp_path.glob("*/stack.json")))
    assert run["sweep_frame_selection"] == ("stationary_pair" if stationary else "continuous_pair")
    fast = [row for row in run["frames"] if row["fast_block"] is not None]
    assert len(fast) == (0 if stationary else 24)


def test_friday_cli_workflow_acquires_and_revisits(tmp_path, monkeypatch):
    sites = dict(zip((*sample_surface.SPARSE_TRAINING, *sample_surface.SPARSE_HOLDOUTS, "center"),
                     [(1, 1), (5, 1), (5, 5), (1, 5), (1.7, 3), (4.3, 3), (3, 1.7), (3, 4.3),
                      (2, 2), (4, 2), (4, 4), (2, 4), (2.7, 3.5), (3, 3)]))
    survey_features = np.array([[2.1, 2.1], [2.19, 2.1]])
    scope = SyntheticMicroscope(np.array([*sites.values(), *survey_features]))
    monkeypatch.setattr(focus_experiment, "MapPreview", SyntheticMicroscope)
    for module in (friday, sample_surface, friday_route):
        monkeypatch.setattr(module, "devices", scope.devices)
        monkeypatch.setattr(module, "example",
                            lambda mag: dict(map_recipe.example(mag), frame_wh=[scope.width, scope.width]))
    for mode in (sample_surface.CAMERA, recover_scan.CONTINUOUS_CAMERA):
        monkeypatch.setitem(mode, "width", scope.width)
        monkeypatch.setitem(mode, "height", scope.width)
    monkeypatch.setattr(sample_surface.socket, "gethostname", lambda: "BOLOTIN18")
    monkeypatch.setattr(recover_scan, "jog_xy", scope.jog)
    limits = (0, 6, 0, 6)
    zrange = (590, 610)
    taught = tmp_path/"optical"

    def point(mag, out, feature, *mark, mounting="synthetic A"):
        ff("point", mag, out, "--mounting", mounting, "--feature", feature,
           "--illumination", "synthetic fixed", "--exclusive", *mark)

    optics = tmp_path/"optics"
    setup = tmp_path/"synthetic-LVSetup.xml"
    setup.write_bytes(b'<?xml version="1.0" encoding="Shift_JIS"?>'
                      b'<LVSetup><NOSEPIECE><SAFETY LOCK="ON"/></NOSEPIECE></LVSetup>')
    ff("lvsetup", setup, tmp_path/"archived-lvsetup.json")
    assert "NOSEPIECE/SAFETY" in map_recipe.read_recipe(tmp_path/"archived-lvsetup.json")["raw"]
    for mag in (50, 20):
        folder = taught/str(mag)
        template = folder/"A0/template.png"
        envelope = tmp_path/f"local-{mag}.json"
        xy = scope.origin+scope.offsets[mag]
        for label, delta in (("A0", (0., 0.)), ("AX", (.016, 0.)), ("AY", (0., .016)), ("A1", (0., 0.))):
            scope.place(mag, xy+delta)
            mark = ("--box", 76, 76, 41, 41) if label == "A0" else ("--template", template)
            point(mag, folder/label, "center", *mark)
            if label == "A0":
                ff("envelope", folder/label, envelope, "--approved-by", "synthetic operator",
                   "--local-xy", *limits, "--local-z", *zrange)
            if label in ("A0", "A1"):
                stack = folder/f"{label}_stack"
                if mag == 20:
                    if label == "A0":
                        with monkeypatch.context() as no_motion:
                            no_motion.setattr(scope, "move", lambda *_a, **_kw: pytest.fail("Unexpected Z motion"))
                            with pytest.raises(RuntimeError, match="objective_not_qualified"):
                                ff("stack", folder/label, folder/"rejected_stack", "--half", 1.2,
                                   "--step", .2, "--envelope", envelope, "--approve-motion")
                    # Replay a synthetic archived 20× stack for the downstream calibration.
                    observed = map_recipe.read_recipe(folder/label/"observation.json")
                    context = {key: observed[key] for key in ("mounting_id", "stage_mm", "stage_rotation_deg",
                                                              "stage_rotation_unit_code")}
                    synthetic_options = stack_parser().parse_args([
                        "--half-range", "4", "--step", ".5", "--sigma", str(map_recipe.FRIDAY_LOG_SIGMA_PX),
                        "--z-min", str(zrange[0]), "--z-max", str(zrange[1]), "--allow-motion",
                    ])
                    synthetic_options.objective = mag
                    synthetic_options.objective_slot = observed["slot"]
                    scope.bounds = zrange
                    stack.mkdir()
                    archived = focus_experiment.collect(scope, scope, synthetic_options, stack, context=context)
                    assert archived["status"] == "complete"
                    continue
                ff("stack", folder/label, stack, "--half", 1.2, "--step", .2,
                   "--envelope", envelope, "--approve-motion",
                   *(("--refine",) if label == "A0" else ()))
                if label == "A0":
                    adaptive = map_recipe.read_recipe(stack/"adaptive-focus.json")
                    assert adaptive["action"] == "refine"
                    assert adaptive["followup_status"] == "complete"
                    assert (stack/adaptive["followup_stack"]).is_file()
                else:
                    adaptive = map_recipe.read_recipe(stack/"adaptive-focus.json")
                    assert adaptive["reason"] == "focus_accepted"
                assert (stack/"best_sample.png").exists()
                assert not list(stack.glob("full_*")) and list(stack.glob("roi_*.tif"))
                recorded = map_recipe.read_recipe(stack/"stack.json")
                assert recorded["sweep_frame_selection"] == "continuous_pair"
                assert all(row["fast_block"] is not None for row in recorded["frames"])
                assert len(recorded["frames"]) == len(list(stack.glob("roi_*.tif"))) == 26
                for row in recorded["frames"]:
                    assert row["metadata"]["pixel_processing"] == "mean_rgb_pixels"
                    assert len(row["metadata"]["source_frames"]) == 2
    scope.place(20, scope.origin+scope.offsets[20])
    point(20, taught/"20/stationary-point", "explicit stationary reference", "--box", 76, 76, 41, 41)
    output = taught/"20/stationary-reference"
    ff("stack", taught/"20/stationary-point", output, "--half", 1., "--step", .5,
       "--envelope", tmp_path/"local-20.json", "--stationary", "--approve-motion")
    assert map_recipe.read_recipe(output/"stack.json")["sweep_frame_selection"] == "stationary_pair"
    ff("objectives", taught, optics, "--magnifications", 50, 20)
    optical_json = optics/"objectives.json"
    optical = map_recipe.read_recipe(optical_json)
    assert all(lens["ready"] for lens in optical["objectives"].values())
    assert optical["objectives"]["20"]["parcentric_vs_50_um"] == pytest.approx([12, -8])
    assert optical["objectives"]["20"]["parfocal_vs_50_um"] == pytest.approx(2)

    surface_points = tmp_path/"surface-points"
    tmpl50 = taught/"50/A0/template.png"
    for name, xy in sites.items():
        scope.place(50, xy)
        point(50, surface_points/name, name, "--template", tmpl50)
    scan50 = tmp_path/"scan50.json"
    ff("envelope", surface_points/"center", scan50, "--approved-by", "synthetic operator",
       "--scan-xy", *limits, "--scan-z", *zrange)
    plan = tmp_path/"surface-plan.json"
    ff("surface-plan", surface_points, optical_json, tmpl50, plan, "--pitch", .09, "--envelope", scan50)
    assert sample_surface.main(["capture", str(plan), "--approve-motion", "--output-root", str(tmp_path)]) == 0
    source, = tmp_path.glob("sample_surface_*")
    comparison, = source.glob("*/comparison.json")
    metrics = map_recipe.read_recipe(comparison)
    assert metrics["models"]["drift_plane"]["ready"], metrics
    assert len(metrics["training"]) == 8 and len(metrics["holdouts"]) == 5
    assert (comparison.parent/"focus_pair_and_curve.pdf").is_file()
    dataset = tmp_path/"synthetic-focus.json"
    measured_rows = {key: metrics[key] for key in ("training", "holdouts", "references")}
    write_json(dataset, dict(data_kind="synthetic fixture", **measured_rows))
    replay_comparison = tmp_path/"offline-comparison.json"
    assert sample_surface.main(["compare", str(dataset), str(replay_comparison)]) == 0
    assert map_recipe.read_recipe(replay_comparison)["models"]["piecewise_linear"]["covered"] == 5

    # Survey and revisit consume the actual preceding CLI output files.
    survey = tmp_path/"survey"
    start20 = tmp_path/"start20"
    scope.place(20, survey_features[0]+scope.offsets[20])
    point(20, start20, "survey_start")
    scan20 = tmp_path/"scan20.json"
    ff("envelope", start20, scan20, "--approved-by", "synthetic operator",
       "--scan-xy", *limits, "--scan-z", *zrange)
    tiles = survey_features+scope.offsets[20]
    survey_plan = tmp_path/"survey-plan.json"
    common = ("--pitch", .09, "--model", "drift_plane")
    ref = ("--reference", taught/"50/A0_stack")
    ff("route-plan", start20, optical_json, comparison, taught/"20/A0/template.png", survey_plan,
       *common, *ref, "--envelope", scan20, "--tile", *tiles[0], "--tile", *tiles[1])
    ff("route-show", survey_plan)
    ff("route-run", survey_plan, survey, "--approve-motion")
    saved = map_recipe.read_recipe(survey/"run.json")
    assert saved["status"] == "complete"
    candidates = [record["id"] for record in saved["candidates"]]
    assert len(candidates) == 2
    assert (survey/"events.jsonl").read_text(encoding="utf8")
    assert all(site["status"] == "recorded" and len(site["pair"]) == 2 for site in saved["sites"])

    revisit = tmp_path/"revisit"
    start50 = tmp_path/"start50"
    scope.place(50, scope.origin)
    point(50, start50, "revisit_start")
    revisit_plan = tmp_path/"revisit-plan.json"
    ff("route-plan", start50, optical_json, comparison, tmpl50, revisit_plan, *common, *ref,
       "--envelope", scan50, "--survey", survey, "--ids", *candidates)
    ff("route-run", revisit_plan, revisit, "--approve-motion")
    result = map_recipe.read_recipe(revisit/"run.json")
    assert result["status"] == "complete"
    assert result["sweep_frame_selection"] == "continuous_pair"
    events = [json.loads(line) for line in (revisit/"events.jsonl").read_text().splitlines()]
    for site in result["sites"]:
        fast = [event for event in events if event["kind"] == "continuous_height" and event["site"] == site["id"]]
        assert {event["phase"] for event in fast} >= {"coarse", "forward", "reverse"}
        assert all(event["frames"] == 2 for event in fast)
    assert [site["status"] for site in result["sites"]] == ["verified", "verified"]
    assert all(site["sharpness_ratio"] >= .9 and (revisit/site["image"]).is_file() for site in result["sites"])
    pairs = {}
    for row in map_recipe.read_recipe(revisit/"cross_crops.json"):
        pairs.setdefault(row["group"], []).append(row)
        assert (revisit/row["path"]).is_file()
    assert pairs and all({r["repeat"] for r in pair} == {0, 1} for pair in pairs.values())
    for folder in (survey, revisit):
        out = folder.with_name(folder.name+"-figures")
        ff("route-evidence", folder, out)
        assert (out/"recorded_scan.gif").stat().st_size > 0
        assert (out/"presentation_manifest.json").is_file()
        assert (out/"recorded_fields.pdf").is_file()
    assert (tmp_path/"survey-figures/mosaic.png").is_file()

    # Exercise the Monday exports with preserved A–B–A and edge observations.
    marks = tmp_path/"edges"
    corners = {"x_low": [(1, 2), (1, 4)], "y_low": [(2, 1), (4, 1)],
               "x_high": [(5, 2), (5, 4)], "y_high": [(2, 5), (4, 5)]}
    for side, positions in corners.items():
        for index, xy in enumerate(positions, 1):
            feature = f"{side}_{index}"
            scope.place(50, xy)
            point(50, marks/feature, feature, "--pixel", 96, 96)
    edges = tmp_path/"edge-evidence"
    ff("edges", marks, optical_json, edges, "--objective", 50)
    assert len(map_recipe.read_recipe(edges/"edges.json")["inferred_corners_xy_at_50_mm"]) == 4
    ff("overview", optical_json, tmp_path/"overview", start50, surface_points/"center")
    assert (tmp_path/"overview/mosaic.png").is_file()
    chip_b = tmp_path/"chip-B"
    scope.place(50, sites["holdout_1"])
    point(50, chip_b, "center", "--template", tmpl50, mounting="synthetic B")
    envelope_b = tmp_path/"chip-B-local.json"
    ff("envelope", chip_b, envelope_b, "--approved-by", "synthetic operator",
       "--local-xy", *limits, "--local-z", *zrange)
    with pytest.raises(ValueError, match="different mount"):
        friday.main(["stack", str(chip_b), str(tmp_path/"rejected"), "--half", ".8", "--step", ".2",
                     "--envelope", str(scan50), "--approve-motion"])
    ff("stack", chip_b, tmp_path/"chip-B_stack", "--half", .8, "--step", .2,
       "--envelope", envelope_b, "--approve-motion")
    transfer = tmp_path/"transfer.json"
    ff("transfer-review", optical_json, transfer, taught/"50/A0", chip_b, taught/"50/A1")
    assert map_recipe.read_recipe(transfer)["A_return_z_um"] == pytest.approx(0.)

    replay_args = ["replay-stack", str(taught/"50/A0_stack/stack.json"), "--output-root", str(tmp_path)]
    color_test.main(replay_args + ["--log-sigmas", "1", "2"])
    replay, = tmp_path.glob("replay-stack_*/results.json")
    assert set(map_recipe.read_recipe(replay)["frames"][0]["offline_log_energy"]) == {"1.0", "2.0"}

    rgb_out = tmp_path/"rgb-objectives"
    rgb_focus.main(["--stack", str(taught/"50/A0_stack/stack.json"), str(taught/"20/A0_stack/stack.json"),
                    "--output", str(rgb_out)])
    curves = map_recipe.read_recipe(rgb_out/"curves.json")
    assert {(r["objective"], r["direction"], r["band"]) for r in curves} == {
        (mag, direction, band) for mag in (20, 50) for direction in ("forward", "reverse") for band in rgb_focus.BANDS
    }
    for mag in (20, 50):
        assert (rgb_out/f"curves_{mag}x_sigma2.pdf").is_file()
        assert (rgb_out/f"original_{mag}x_reverse_G_sample_max.png").is_file()


def test_camera_stability_and_references_cli(tmp_path, monkeypatch):
    scope = SyntheticMicroscope([SyntheticMicroscope.origin])
    state = SimpleNamespace(change_after=None, clock=0.)
    original = scope.next_frame

    def frame(timeout=10):
        state.clock += .01
        data = original(timeout)
        header = bytearray.fromhex(data.metadata["sdk_image_info_hex"])
        header[64], header[99] = 3, 80  # Synthetic DS-Fi3 in Linear
        data.metadata["sdk_image_info_hex"] = header.hex()
        if state.change_after is not None and scope.frame_number >= state.change_after:
            data.metadata["gain"] = 201
        return data

    scope.fresh_frame = scope.next_frame = frame

    @contextmanager
    def camera():
        yield scope

    monkeypatch.setattr(color_test, "NikonCamera", camera)
    monkeypatch.setattr(color_test.socket, "gethostname", lambda: "BOLOTIN18")
    monkeypatch.setattr(color_test, "perf_counter", lambda: state.clock)
    shared = ["--objective", "50", "--stats-roi", "60", "60", "70", "70",
              "--confirm-exclusive-control", "--output-root", str(tmp_path)]
    color_test.main(["noise-burst", *shared, "--frames", "20"])
    burst, = tmp_path.glob("noise-burst_*/results.json")
    burst_data = map_recipe.read_recipe(burst)
    stats = burst_data["noise_burst"]
    assert {p.name for p in burst.parent.glob("*.tif")} == {r["image"] for r in burst_data["settings"][0]["frames"]}
    assert len(burst_data["settings"][0]["frames"]) == 20
    assert [row["lag_frames"] for row in stats["lags"]] == [1,2,4,8]
    assert stats["averaging"][-1]["noise_dn"] == [0.,0.,0.]
    color_test.main(["stability", *shared, "--frames", "100", "--reopen"])
    first, = tmp_path.glob("stability_*/results.json")
    data = map_recipe.read_recipe(first)
    assert data["reopened_profile_matches"]
    assert [stream["frame_count"] for stream in data["settings"]] == [100, 100]
    stream = data["settings"][0]
    assert stream["settings_consistent"]
    assert stream["temporal_pair_noise_dn"] == [0., 0., 0.]
    assert sum("image" in row for row in stream["frames"]) == 5
    color_test.main(["review", str(first), "--output-root", str(tmp_path)])
    assert list(tmp_path.glob("color_figures_*/camera_response.pdf"))

    duration_root = tmp_path/"duration"
    duration_args = shared[:-1] + [str(duration_root)]
    color_test.main(["stability", *duration_args, "--duration", ".05"])
    duration, = duration_root.glob("stability_*/results.json")
    assert map_recipe.read_recipe(duration)["settings"][0]["frame_count"] in (5, 6)
    for mode in ("dark", "flat"):
        color_test.main([mode, *shared])
        output, = tmp_path.glob(f"{mode}_*/results.json")
        data = map_recipe.read_recipe(output)
        assert data["status"] == "complete"
        assert np.shape(data["mean_tile_rgb_dn"]) == (5, 5, 3)

    state.change_after = scope.frame_number + 3
    failed_root = tmp_path/"changed"
    with pytest.raises(RuntimeError, match="settings changed"):
        color_test.main(["stability", *shared[:-1], str(failed_root), "--frames", "100"])
    failed, = failed_root.glob("stability_*/results.json")
    data = map_recipe.read_recipe(failed)
    assert data["status"] == "failed"
    assert data["settings"][0]["rejected_frame"]["gain"] == 201
