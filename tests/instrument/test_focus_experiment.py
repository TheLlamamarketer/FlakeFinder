"""Offline behavior tests only; no native libraries or COM objects are opened."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from flakefinder.hardware.camera import Frame
from flakefinder.diagnostics.cli import main
from flakefinder.calibration.cross_height import compare
from flakefinder.workflows.focus_experiment import RelativeZ, collect, log_energy, read_active_objective, report, save_png, validate
from flakefinder.workflows.run_focus_stack import parser as stack_parser


def options(**changes):
    data = dict(allow_motion=True, half_range=1., step=.5, command_units_per_um=20.,
                settle=.001, tolerance=.02, timeout=1., sigma=1., z_min=77., z_max=80.,
                repeats=2, roi=[0,0,64,64], objective=20)
    data.update(changes)
    return SimpleNamespace(**data)


class Drive:
    def __init__(self):
        self.Position = 78.15
        self.calls = []
        self.aborts = 0

    def MoveRelative(self, raw):
        self.calls.append(raw)
        self.Position += raw/20  # deliberately DIFFERENT command/readback units

    def AbortZ(self):
        self.aborts += 1


class Camera:
    def __init__(self, drive, auto=False):
        self.drive, self.auto, self.number = drive, auto, 0

    def next_frame(self, timeout):
        self.number += 1
        data = np.full((64,64,3),30,np.uint8)
        data[10:54,29:35] = 180
        data[29:35,10:54] = 180
        data = cv2.GaussianBlur(data,(0,0),.4+abs(self.drive.Position-78.15)*2)
        return Frame(data,dict(frame_number=self.number, exposure_mode=1 if self.auto else 2,
                              trigger_mode=0, sdk_image_info_hex='00'*256, exposure_us=40000))

    fresh_frame = next_frame


class FocusExperimentTests(unittest.TestCase):
    def test_objective_argument_is_optional_and_nikon_slot_sets_magnification(self):
        cli = stack_parser().parse_args([
            '--start-z','63','--end-z','67','--step','1','--allow-motion'
        ])
        self.assertIsNone(cli.objective)
        self.assertEqual(cli.settle, .1)
        validate(cli)
        nose = SimpleNamespace(IsMounted=1, Position=2,
                               Objectives=[SimpleNamespace(Position=1,Magnification=5),
                                           SimpleNamespace(Position=2,Magnification=10)])
        owner = SimpleNamespace(Nosepiece=nose)
        self.assertEqual(read_active_objective(owner), (2,10.))
        nose.Position = 3
        with self.assertRaisesRegex(RuntimeError, 'active magnification'):
            read_active_objective(owner)

    def test_asymmetric_units_match_reported_relative_motion(self):
        drive = Drive()
        z = RelativeZ(drive,options())
        self.assertAlmostEqual(z.position(),78.15)
        self.assertAlmostEqual(z.move(79.15),79.15)
        self.assertAlmostEqual(z.move(78.15),78.15)
        self.assertEqual(drive.calls,[20,-20])

    def test_short_move_checks_expected_z_before_sending_a_command(self):
        drive = Drive()
        z = RelativeZ(drive, options())
        with self.assertRaisesRegex(RuntimeError, "Unexpected Z before move"):
            z.move(78.20, expected_z=78.00, dwell_s=0.)
        self.assertEqual(drive.calls, [])
        self.assertAlmostEqual(z.move(78.20, expected_z=78.15, dwell_s=0.), 78.20)
        self.assertEqual(drive.calls, [1])

    def test_continuous_move_refreshes_stale_feedback_and_checks_position(self):
        drive = Drive()
        z = RelativeZ(drive, options())
        with patch("flakefinder.workflows.focus_experiment.time.perf_counter", return_value=10.):
            drive.Position = 78.00
            with self.assertRaisesRegex(RuntimeError, "Unexpected Z before move"):
                z.move_from_feedback(78.20, feedback=(78.15, 9.8), expected_z=78.15)
            self.assertEqual(drive.calls, [])
            drive.Position = 78.15
            self.assertAlmostEqual(z.move_from_feedback(78.20, feedback=(78.15, 9.8), expected_z=78.15), 78.20)
        self.assertEqual(drive.calls, [1])

    def test_wrong_command_scale_times_out_instead_of_continuing(self):
        drive = Drive()
        z = RelativeZ(drive,options(command_units_per_um=1,timeout=.04))
        with self.assertRaises(TimeoutError):
            z.move(79.15)
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            z.move(79.15)
        self.assertEqual(drive.calls,[1])

    def test_validation_rejects_motion_and_bad_sampling(self):
        for change in [dict(allow_motion=False),dict(step=.3),dict(tolerance=.25),dict(sigma=float('nan'))]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                validate(options(**change))

    def test_explicit_sweep_validates_wide_span(self):
        args = options(half_range=None, start_z=0., end_z=200., step=10., z_min=None, z_max=None)
        validate(args)
        self.assertEqual((args.z_min, args.z_max), (0., 200.))
        for changes in ({'end_z': None}, {'step': 9.}, {'z_max': 150.}, {'half_range': 10.}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(SimpleNamespace(**(vars(args) | changes)))

    def test_explicit_sweep_honors_order_and_returns_to_live_height(self):
        args = options(half_range=None, start_z=80., end_z=76., step=2., z_min=None, z_max=None,
                       repeats=1)
        validate(args)
        drive = Drive()
        with tempfile.TemporaryDirectory() as temp:
            result = collect(Camera(drive), RelativeZ(drive,args), args, Path(temp))
        self.assertEqual([frame['target_um'] for frame in result['frames']], [80.,78.,76.,76.,78.,80.])
        self.assertAlmostEqual(drive.Position, 78.15)

    def test_crop_only_keeps_best_sample_at_roi_size(self):
        args = options(half_range=None, start_z=77., end_z=79., step=1., repeats=1,
                       roi=[8,8,48,48], crop_only=True)
        validate(args)
        drive = Drive()
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            result = collect(Camera(drive), RelativeZ(drive,args), args, out)
            self.assertEqual(result["best_sample"]["image_region"], "roi")
            self.assertEqual(cv2.imread(str(out/"best_sample.png")).shape, (48,48,3))
            self.assertFalse(list(out.glob("full_*.tif")))
        self.assertAlmostEqual(drive.Position, 78.15)

    def test_explicit_sweep_rejects_live_start_outside_bounds(self):
        args = options(half_range=None, start_z=80., end_z=84., step=2., z_min=None, z_max=None)
        validate(args)
        drive = Drive()
        with tempfile.TemporaryDirectory() as temp, self.assertRaises(ValueError):
            collect(Camera(drive), RelativeZ(drive,args), args, Path(temp))
        self.assertEqual(drive.calls, [])

    def test_full_stack_retains_samples_and_returns_then_reports(self):
        args = options(full_frames=True)
        drive = Drive()
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            result = collect(Camera(drive),RelativeZ(drive,args),args,out)
            self.assertEqual(result['status'],'complete')
            self.assertEqual(len(result['frames']),20)
            self.assertAlmostEqual(drive.Position,78.15)
            self.assertEqual(len(list(out.glob('roi_*.tif'))),20)
            self.assertEqual(len(list(out.glob('full_*.tif'))),10)
            self.assertTrue((out/'best_sample.png').exists())
            self.assertTrue(result['focus']['log_energy']['forward']['accepted'])
            self.assertAlmostEqual(result['focus']['log_energy']['direction_difference_um'],0)
            comparison = compare([('cross A',out)])
            self.assertAlmostEqual(comparison['sites'][0]['height_um'],78.15)
            self.assertEqual(comparison['sites'][0]['relative_um'],0)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(['cross-height','--site','A',str(out),'--output',str(out/'heights')]),0)
            self.assertTrue((out/'heights'/'cross_heights.json').exists())
            report(out,result)
            self.assertTrue((out/'focus_curves.png').exists())

    def test_completed_stack_archives_images_and_keeps_measurement_metadata(self):
        from flakefinder.analysis.compact_tiff_archive import reconstruct, recovery
        import io as binary_io
        import tifffile

        args = options(full_frames=True, archive_png=True)
        drive = Drive()
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            result = collect(Camera(drive),RelativeZ(drive,args),args,out)
            self.assertEqual(result["background_processing"]["verified_pngs"], 30)
            self.assertFalse(list(out.glob("*.tif")))
            row = result["frames"][0]
            self.assertIn(row["path"], (out/"measurements.csv").read_text())
            png = (out/row["path"]).read_bytes()
            with tifffile.TiffFile(binary_io.BytesIO(reconstruct(png, recovery(png)))) as source:
                self.assertEqual(json.loads(source.pages[0].description), row["metadata"])

    def test_fast_pair_uses_verified_blocks_and_scores_the_pixel_mean(self):
        class Preview(Camera):
            def checkpoint(self):
                pass

            def next_frame(self, timeout):
                frame = super().next_frame(timeout)
                pixels = frame.pixels.copy()
                if self.number % 2:
                    pixels = np.roll(pixels, 2, axis=0)
                return Frame(pixels, dict(frame.metadata, sdk_end_time64=self.number))

            fresh_frame = next_frame

        drive = Drive()
        args = options(objective=50, half_range=.6, step=.2, continuous_requested=True, require_continuous=True,
                       full_frames=True)
        pose = dict(stage_mm=[43., 25.], stage_rotation_deg=0.)
        with tempfile.TemporaryDirectory() as temp, (
            patch("flakefinder.workflows.focus_experiment.MapPreview", Preview)
        ), patch("flakefinder.workflows.recover_scan.continuous_camera", return_value=True):
            out = Path(temp)
            result = collect(Preview(drive), RelativeZ(drive,args), args, out, verify_xy=lambda:pose)
            self.assertEqual(result["score_input"], "mean_rgb_pixels")
            fast = [r for r in result["frames"] if r["continuous_block"] is not None]
            self.assertEqual(len(fast), 28)
            self.assertTrue(all(r["pose_source"] == "in_range_before_capture" for r in fast))
            self.assertEqual(len(list(out.glob("full_*.tif"))), 14)
            self.assertEqual([p.name for p in out.glob("*.png")], ["best_sample.png"])
            first, second = fast[:2]
            pixels = [cv2.imread(str(out/r["path"])) for r in (first,second)]
            averaged = cv2.addWeighted(pixels[0], .5, pixels[1], .5, 0)
            self.assertAlmostEqual(first["combined_log_energy"], log_energy(averaged, args.sigma))
            self.assertEqual(first["combined_log_energy"], second["combined_log_energy"])
            self.assertNotAlmostEqual(first["combined_log_energy"], (first["log_energy"]+second["log_energy"])/2)
            self.assertAlmostEqual(result["final_z_um"], 78.15)

            averaged_out = out / "averaged"
            averaged_out.mkdir()
            averaged_drive = Drive()
            args.average_only = True
            args.full_frames = False
            result = collect(Preview(averaged_drive), RelativeZ(averaged_drive, args), args,
                             averaged_out, verify_xy=lambda:pose)
            self.assertEqual(len(result["frames"]), 14)
            self.assertEqual(len(list(averaged_out.glob("roi_*.tif"))), 14)
            row = result["frames"][0]
            np.testing.assert_array_equal(cv2.imread(str(averaged_out/row["path"])), averaged)
            self.assertAlmostEqual(row["log_energy"], first["combined_log_energy"])
            self.assertEqual([source["frame_number"] for source in row["metadata"]["source_frames"]],
                             [first["frame_number"], second["frame_number"]])

    def test_height_check_flags_disagreement_and_blocks_mixed_objectives(self):
        fit = dict(accepted=True, z_um=78., z_positions_um=[77.,77.5,78.,78.5,79.], flags=[])
        stack = dict(status='complete', objective=20, settings={'sigma':1.},
                     readback_units='um, no division by command scale',
                     focus={'log_energy':{'forward':fit,'reverse':dict(fit)}})
        with tempfile.TemporaryDirectory() as temp:
            a,b = Path(temp)/'a.json',Path(temp)/'b.json'
            a.write_text(json.dumps(stack),encoding='utf8')
            stack['focus']['log_energy']['reverse']['z_um'] = 78.75
            b.write_text(json.dumps(stack),encoding='utf8')
            result = compare([('A',a),('B',b)])['sites'][1]
            self.assertIsNone(result['height_um'])
            self.assertIn('direction_gap_exceeds_one_sample_spacing',result['flags'])
            stack['objective'] = 50
            stack['focus']['log_energy']['reverse']['z_um'] = 78.
            b.write_text(json.dumps(stack),encoding='utf8')
            result = compare([('A',a),('B',b)])['sites'][1]
            self.assertEqual(result['height_um'],78.)
            self.assertIsNone(result['relative_um'])
            self.assertIn('objective_or_sigma_differs_from_reference',result['flags'])

    def test_required_fast_path_rejects_unqualified_objective_before_motion(self):
        args = options(continuous_requested=True, require_continuous=True)
        drive = Drive()
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(RuntimeError, 'objective_not_qualified'):
                collect(Camera(drive), RelativeZ(drive, args), args, temp)
            journal = json.loads((Path(temp)/'stack.json').read_text(encoding='utf8'))
            self.assertEqual(journal['sweep_selection_reason'], 'objective_not_qualified')
        self.assertEqual(drive.calls, [])
        self.assertEqual(drive.aborts, 0)

    def test_invalid_roi_or_bounds_or_exposure_never_moves(self):
        for changes,auto in [(dict(roi=[40,40,40,40]),False),(dict(z_min=78),False),({},True)]:
            args = options(**changes)
            drive = Drive()
            with tempfile.TemporaryDirectory() as temp, self.assertRaises((ValueError,RuntimeError)):
                collect(Camera(drive,auto),RelativeZ(drive,args),args,temp)
            self.assertEqual(drive.calls,[])
            self.assertEqual(drive.aborts,0)

    def test_save_failure_aborts_without_return_or_more_moves(self):
        args,drive = options(),Drive()
        with tempfile.TemporaryDirectory() as temp:
            with patch('flakefinder.workflows.focus_experiment.write_tiff',side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    collect(Camera(drive),RelativeZ(drive,args),args,temp)
            self.assertEqual(drive.calls,[-20])
            self.assertEqual(drive.aborts,1)
            self.assertEqual(json.loads((Path(temp)/'stack.json').read_text())['status'],'failed')

    def test_png_preserves_rgb_16_bit_and_refuses_overwrite(self):
        data=np.arange(16*16*3,dtype=np.uint16).reshape(16,16,3)*70
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'test.png'
            save_png(p,data)
            read=cv2.cvtColor(cv2.imdecode(np.fromfile(p,np.uint8),cv2.IMREAD_UNCHANGED),cv2.COLOR_BGR2RGB)
            np.testing.assert_array_equal(data,read)
            with self.assertRaises(FileExistsError):save_png(p,data)

    def test_log_rejects_dc_and_scores_blur_lower(self):
        self.assertLess(log_energy(np.full((64,64),100,np.uint8),1),1e-8)
        image=Camera(Drive()).next_frame(1).pixels
        self.assertGreater(log_energy(image,1),log_energy(cv2.GaussianBlur(image,(0,0),3),1))

    def test_archive_preserves_an_existing_preview_and_checksum_manifest(self):
        from flakefinder.analysis.compact_tiff_archive import compact, reconstruct, recovery
        from flakefinder.imaging.images import read_image, write_png, write_tiff

        image = np.arange(120, dtype=np.uint8).reshape(5, 8, 3)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp).resolve()
            source = path/"field.tif"
            write_tiff(source, image, {"exposure_us": 40000})
            original = source.read_bytes()
            preview = path/"field.png"
            write_png(preview, np.zeros_like(image))
            journal = path/"run.json"
            journal.write_text('{"image": "field.tif"}', encoding="utf-8")
            manifest = path/"full-export-manifest.json"
            manifest.write_text(journal.read_text(encoding="utf-8"), encoding="utf-8")

            compact(path, [source], jobs=2, level=3, keep=False)

            self.assertFalse(source.exists())
            self.assertEqual(json.loads(journal.read_bytes())["image"], "field.source.png")
            self.assertEqual(json.loads(manifest.read_bytes())["image"], "field.tif")
            archived = (path/"field.source.png").read_bytes()
            self.assertEqual(reconstruct(archived, recovery(archived)), original)
            np.testing.assert_array_equal(read_image(source), image)
            np.testing.assert_array_equal(read_image(preview), np.zeros_like(image))
