"""Artificial grid and motion fixtures only. No serial ports or microscope access."""
import csv
from contextlib import nullcontext
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from Nikon_test.calibration.camera import Frame
from Nikon_test.calibration.crosses import cross_template
from Nikon_test.calibration.focus_experiment import save_png
from Nikon_test.calibration.map_products import mosaic, render
from Nikon_test.calibration.map_preview import MapPreview
from Nikon_test.calibration.map_recipe import example, measured_matrix, prepare, window
from Nikon_test.calibration.recover_scan import Scan, collect
from Nikon_test.tests.fixtures import grid_image
from Nikon_test.recover_map import main


class Stage:
    def __init__(self):
        self.xy = [0.,0.]
        self.height = 0.
        self.aborted = False

    def position_native(self):
        return list(self.xy)

    def position(self):
        return self.height

    def check(self, target):
        if not -6 <= target <= 6:
            raise AssertionError("Out of bounds")

    def move(self, target, *, expected_z=None, dwell_s=None):
        self.check(target)
        if expected_z is not None and self.height != expected_z:
            raise RuntimeError("Unexpected mock Z")
        if dwell_s is not None and dwell_s != 0:
            raise AssertionError("Expected the in-range dwell")
        self.height = target
        return target

    def move_from_feedback(self, target, *, feedback, expected_z):
        return self.move(target, expected_z=expected_z)

    def abort(self):
        self.aborted = True


def jog(stage,axis,delta,bounds,settle=.2,*,start=None):
    start = stage.position_native()
    stage.xy[axis] += delta
    return start, stage.position_native(), stage.position_native()


class Camera:
    def __init__(self,stage,sites):
        self.stage = stage
        self.features = np.array([[s["x_um"]+4,s["y_um"]-3] for s in sites
                                  if s["id"] != "r001_c001"])
        self.count = 0

    def fresh_frame(self, timeout=10):
        stage = np.array(self.stage.xy)*1000
        delta = self.features-stage
        i = np.argmin(np.linalg.norm(delta,axis=1))
        img = np.full((128,128),30,np.uint8)
        if max(abs(delta[i])) < 40:
            x,y = self.features[i]
            height = .25+.002*x-.001*y
            centre = np.rint(np.array([64,64])+delta[i]).astype(int)
            img = grid_image(self.stage.height,[centre],[height],shape=img.shape)
        self.count += 1
        meta = dict(source="Artificial test grid",exposure_mode=2,trigger_mode=0,frame_number=self.count, sdk_end_time64=self.count,
                    sdk_image_info_hex=bytes(256).hex())
        return Frame(cv2.cvtColor(img,cv2.COLOR_GRAY2RGB),meta)

    next_frame = fresh_frame


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        save_png(self.out/"cross.png",cross_template(21))
        self.cfg = dict(example(20), template="cross.png",rows=2,columns=3, frame_wh=[128,128],
                        pixel_to_stage_um=[[1,0],[0,1]], origin_mm=[0,0], column_neighbor_mm=[.2,.01],
                        row_neighbor_mm=[-.01,.2], xy_bounds_mm=[[-.05,.5],[-.05,.3]],
                        z_bounds_um=[-6,6],seed_z_um=0,repeats=1)
        self.obj,self.sites,self.radius = prepare(self.cfg,self.out)
        self.stage = Stage()
        self.camera = Camera(self.stage,self.sites)

    def collect(self,sites=None,pilot=False):
        return collect(self.cfg,self.obj,sites or self.sites,self.radius,self.out,self.camera,
                       self.stage,self.stage,lambda: None,3,pilot)

    def test_headless_preview_keeps_the_continuous_camera_reader(self):
        with patch("Nikon_test.calibration.map_preview.NikonCamera", return_value=nullcontext(self.camera)), (
            patch.object(MapPreview, "display", side_effect=AssertionError("unexpected preview window"))
        ) as display:
            with MapPreview(show=False) as stream:
                self.assertEqual(len(stream.threads), 1)
                first = stream.next_frame(2)
                second = stream.next_frame(2)
            display.assert_not_called()
        self.assertGreater(second.metadata["frame_number"], first.metadata["frame_number"])

    def test_tilt_missing_cell_and_mosaic(self):
        with patch("Nikon_test.calibration.recover_scan.jog_xy",jog):
            run = self.collect()
        self.assertEqual([s["column"] for s in run["sites"]], [0,1,2,2,1,0])
        good = [s for s in run["sites"] if s["status"] == "accepted"]
        self.assertEqual(len(good),5,[(s["id"],s.get("reason")) for s in run["sites"]])
        for s in good:
            x,y = s["cross_xy_um"]
            self.assertAlmostEqual(s["height_um"], .25+.002*x-.001*y,delta=.15)
            self.assertGreater(s["error_um"],0)
        self.assertNotEqual(good[0]["seed_z_um"],good[1]["seed_z_um"])
        self.assertEqual({p.name for p in self.out.glob("r*.tif")},{s["image"] for s in good})
        summary = render(self.out,run,self.out/"products")
        self.assertEqual(summary["plane"]["status"],"fit")
        self.assertTrue(0 < summary["mosaic"]["covered_fraction"] < 1)
        self.assertIn("xy_settled",summary["timing_s"])

    def test_frozen_plane_uses_one_pair_at_the_commanded_z(self):
        site = dict(self.sites[0], fixed_z_um=.25, reference=dict(
            score=1., height_um=.30, cross_xy_um=[4., -3.]))
        with patch("Nikon_test.calibration.recover_scan.Scan.sweep",
                   side_effect=AssertionError("A frozen plane must not autofocus")):
            run = self.collect([site])
        measured = run["sites"][0]
        self.assertEqual(measured["status"], "measured")
        self.assertEqual(measured["image_z_um"], .25)
        self.assertEqual(self.camera.count, 3)  # preflight frame plus scored pair
        self.assertAlmostEqual(measured["actual_minus_reference_um"], -.05)
        self.assertGreater(measured["score_ratio"], 0)

    def test_operator_stop_compiles_partial_map(self):
        from Nikon_test.calibration.map_preview import OperatorStop
        class Controls:
            label = ""
            def checkpoint(self):
                if "r000_c001" in self.label:
                    raise OperatorStop()
        with patch("Nikon_test.calibration.recover_scan.jog_xy",jog):
            run = collect(self.cfg,self.obj,self.sites,self.radius,self.out,self.camera,
                          self.stage,self.stage,lambda: None,3,preview=Controls())
        self.assertEqual(run["status"],"stopped")
        with (self.out/"events.jsonl").open("a", encoding="utf8") as journal:
            journal.write('{"kind":"frame","seconds":')
        summary = render(self.out,run,self.out/"products")
        self.assertEqual(summary["accepted"],1)
        self.assertEqual(run["sites"][-1]["status"],"stopped")
        self.assertTrue((self.out/"products/mosaic.png").exists())

    def test_live_sweep_pairs_and_exports_combined_scores(self):
        self.cfg.update(objective=50, settle_s=.1, rough_single_frame=True)
        self.camera.checkpoint = lambda: None
        with patch("Nikon_test.calibration.recover_scan.jog_xy", jog), patch(
            "Nikon_test.calibration.recover_scan.continuous_camera", return_value=True
        ):
            run = collect(self.cfg, self.obj, self.sites[:1], self.radius, self.out,
                          self.camera, self.stage, self.stage, lambda: None, 4, preview=self.camera)
        self.assertEqual(run["sites"][0]["status"], "accepted")
        self.assertEqual(run["recipe"]["repeats"], 2)
        self.assertEqual(run["sweep_frame_selection"], "continuous_pair")
        rows = [json.loads(line) for line in (self.out/"events.jsonl").read_text().splitlines()]
        scores = [e for e in rows if e["kind"] == "score"]
        self.assertTrue(any(e["phase"] == "coarse" for e in scores))
        self.assertTrue(any(e["phase"] == "forward" for e in scores))
        for e in scores:
            self.assertEqual(len(set(e["frame_numbers"])), 1 if e["phase"].startswith("coarse") else 2)
        self.assertEqual(len(run["sites"][0]["image_metadata"]["pixel_average_sources"]), 2)
        summary = render(self.out, run, self.out/"products")
        self.assertIn("continuous_frame_wait", summary["timing_s"])
        with (self.out/"products/focus_scores.csv").open(newline="", encoding="utf8") as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), len(scores))

    def test_continuous_sweep_checks_each_six_move_block(self):
        stream=io.StringIO()
        count=[]
        scan=Scan(self.cfg,self.obj,self.radius,self.out,self.camera,
                  self.stage,self.stage,lambda: count.append(self.stage.height),stream)
        scan.continuous_sweep=True
        scan.preview=self.camera
        self.camera.checkpoint=lambda: None
        self.stage.move_from_feedback=lambda target, **kw: self.stage.move(target,expected_z=kw["expected_z"])
        frame=self.camera.next_frame
        def acquire(timeout=10):
            incoming=frame(timeout)
            incoming.metadata["sdk_end_time64"]=incoming.metadata["frame_number"]
            incoming.metadata.update(width=2880, height=2048, color=1, shutter_delay_us=22933,
                                     exposure_us=60000, gain=200)
            return incoming
        self.camera.next_frame=acquire
        targets=[i/5 for i in range(1,9)]
        with patch.object(scan,"sample_group",side_effect=lambda tracker,phase,target,obs: (target,obs[0][2])), (
            patch("Nikon_test.calibration.recover_scan.estimate_focus",return_value={"accepted":True})
        ):
            scan.sweep(None,"forward",targets)
        self.assertEqual(count,[0.,1.2,1.6])
        events=[json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([e["moves"] for e in events if e["kind"]=="continuous_block_end"],[6,2])
        self.assertEqual(len([e for e in events if e.get("capture")=="continuous_first_in_range"]),8)

    def test_pilot_return(self):
        _,sites,_ = prepare(self.cfg,self.out,pilot=True)
        with patch("Nikon_test.calibration.recover_scan.jog_xy",jog):
            run = self.collect(sites,pilot=True)
        s = render(self.out,run,self.out/"products")
        self.assertTrue(s["return_check"]["within_one_fine_step"])
        self.assertEqual(s["plane"]["status"],"need_at_least_four_points")

    def test_uncertain_motion_stops_without_retry_or_return(self):
        def failed(stage,axis,delta,bounds,settle=.2,*,start=None):
            stage.xy[axis] += delta
            raise TimeoutError("uncertain XY result")
        with patch("Nikon_test.calibration.recover_scan.jog_xy", side_effect=failed) as move:
            with self.assertRaisesRegex(TimeoutError,"uncertain XY"):
                self.collect()
        self.assertEqual(move.call_count,1)
        self.assertTrue(self.stage.aborted)
        run = json.loads((self.out/"run.json").read_text())
        self.assertEqual(run["status"],"failed")
        self.assertEqual(len(run["sites"]),1)

    def test_preflight_limits_and_unrepresentable_steps(self):
        with self.assertRaisesRegex(ValueError,"outside approved"):
            prepare(dict(self.cfg,xy_bounds_mm=[[-.1,.1],[-.1,.1]]),self.out)
        with self.assertRaisesRegex(ValueError,"multiple"):
            window(.3,.8,.12,[-1,1])
        self.assertEqual(window(0,.2,.05,[0,1]),[0,.05,.1,.15,.2])

    def test_stride_keeps_grid_indices_and_reverses_selected_rows(self):
        cfg=dict(self.cfg,rows=9,columns=9,stride=2,sigma_px=2.,
                 xy_bounds_mm=[[-.5,2],[-.5,2]])
        _, sites, _ = prepare(cfg,self.out)
        self.assertEqual(len(sites),25)
        self.assertEqual([(s["row"],s["column"]) for s in sites[:10]],
                         [(0,i) for i in (0,2,4,6,8)] + [(2,i) for i in (8,6,4,2,0)])
        self.assertEqual(sites[-1]["id"],"r008_c008")
        with self.assertRaisesRegex(ValueError,"positive integer"):
            prepare(dict(cfg,stride=0),self.out)

    def test_grid_sigma_applies_to_scoring(self):
        cfg=dict(self.cfg,sigma_px=2.)
        scan=Scan(cfg,self.obj,self.radius,self.out,self.camera,self.stage,self.stage,lambda: None,io.StringIO())
        pixels=self.camera.next_frame().pixels
        roi=pixels[:20,:20]
        class Tracker:
            def extract(self, image):
                yield None, roi, .9, (0,0)
        observation=(self.camera.next_frame(),np.zeros(2),0.)
        with patch("Nikon_test.calibration.recover_scan.log_energy",return_value=3.) as score:
            scan.sample(Tracker(),"forward",0.,observation)
        score.assert_called_once_with(roi,2.)

    def test_matrix_sign_and_orientation(self):
        m = np.array([[.1,-.2],[-.3,-.05]])
        pix = np.array([[100,90],[125,60],[130,110]])
        stage = np.array([2,3])-(pix-pix[0])@m.T/1000
        np.testing.assert_allclose(measured_matrix(stage,pix),m)
        with self.assertRaisesRegex(ValueError,"independent"):
            measured_matrix(stage,[[1,1],[2,2],[3,3]])

    def test_mosaic_preserves_reflection_and_channel_order(self):
        image = np.zeros((3,5,3),np.uint8)
        image[0,0] = [245,150,90]
        save_png(self.out/"marker.png",image)
        dest = self.out/"products"
        dest.mkdir()
        site = dict(stage_xy_um=[10,20],cross_xy_um=[10,20],image="marker.png")
        cfg = dict(frame_wh=[5,3],pixel_to_stage_um=[[0,1],[1,0]])
        meta = mosaic(self.out,dest,[site],cfg)
        px = cv2.imread(str(dest/"mosaic.png"),cv2.IMREAD_UNCHANGED)
        self.assertEqual(meta["top_left_xy_um"],[9,22])
        self.assertEqual(px[4,0].tolist(),[90,150,245,255])
        layout = mosaic(self.out,dest,[site],cfg,tile_size=2)
        assembled = np.zeros_like(px)
        for item in layout["files"]:
            left,top = item["left_px"],item["top_px"]
            tile = cv2.imread(str(dest/item["file"]),cv2.IMREAD_UNCHANGED)
            h,w = tile.shape[:2]
            assembled[top:top+h,left:left+w] = tile
        np.testing.assert_array_equal(px,assembled)

    def test_objective_offsets_require_corresponding_cells(self):
        import csv
        paths = [self.out/"ref",self.out/"next"]
        for path,mag,shift in zip(paths,(50,100),(0,.35)):
            path.mkdir()
            sites = [dict(id="A",status="accepted",cross_xy_um=[0,0],height_um=12+shift,error_um=.1),
                     dict(id="B",status="accepted",cross_xy_um=[200,mag*2],height_um=13+shift,error_um=.2)]
            (path/"run.json").write_text(json.dumps(dict(recipe=dict(self.cfg,objective=mag,grid_id="mount-a"),
                                                        sites=sites)))
        output = self.out/"offset.csv"
        main(["compare",*(str(p) for p in paths),str(output)])
        with output.open() as f:
            a,b = csv.DictReader(f)
        self.assertAlmostEqual(float(a["delta_z_um"]),.35)
        self.assertEqual(b["status"],"check_grid_registration")
        self.assertEqual(b["delta_z_um"],"")

    def test_shifted_search_and_boundaries(self):
        # First peak is just beyond the initial interval. The shift still lies inside approved travel.
        self.cfg.update(coarse_half_um=1.,coarse_step_um=.25,fine_half_um=.5,fine_step_um=.1,
                        seed_z_um=-1.)
        with patch("Nikon_test.calibration.recover_scan.jog_xy",jog):
            run = self.collect(self.sites[:1])
        site = run["sites"][0]
        self.assertEqual(site["coarse"]["flags"],["peak_at_stack_boundary"])
        self.assertTrue(site["coarse_shifted"]["accepted"])
        self.assertEqual(site["status"],"accepted")

    def test_optical_peak_at_travel_limit_is_unmeasured(self):
        self.cfg.update(coarse_half_um=1.,coarse_step_um=.25,fine_half_um=.5,fine_step_um=.1,
                        seed_z_um=-1.,z_bounds_um=[-3,0])
        with patch("Nikon_test.calibration.recover_scan.jog_xy",jog):
            run = self.collect(self.sites[:1])
        self.assertEqual(run["sites"][0]["status"],"skipped")
        self.assertNotIn("height_um",run["sites"][0])
        self.assertFalse(list(self.out.glob("r*.png")))
        self.assertLessEqual(self.stage.height,0)
