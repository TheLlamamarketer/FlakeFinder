from contextlib import contextmanager
import csv
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from Nikon_test.calibration.cli import main
from Nikon_test.calibration.diagnostics import acquisition_phase, bundle, disk_phase, lab_tests, session_summary
from Nikon_test.tests.fixtures import FakeCamera, FakeZ


class DiagnosticTests(unittest.TestCase):
    def test_ram_burst_exports_after_acquisition_and_preserves_pixels(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"ram"
            result = acquisition_phase(FakeCamera(FakeZ()),path,3,ram_frames=3)
            self.assertEqual(result["ram_retained_frames"],3)
            self.assertEqual(result["ram_retained_pixel_bytes"],3*192*192)
            self.assertEqual(len(list(path.glob("ram_*.tif"))),3)
            with (path/"frames.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows),3)
            self.assertTrue(all(r["saved_path"] == "" for r in rows))
            self.assertGreater(result["ram_drain_s"],0)
            self.assertGreater(result["sampled_peak_rss_bytes"],0)

    def test_failure_preserves_prior_csv_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"failed"
            with self.assertRaises(TimeoutError):
                acquisition_phase(FakeCamera(FakeZ(),fail_at=4),path,5)
            report = json.loads((path/"failure.json").read_text())
            self.assertEqual(report["completed_frames"],2)
            self.assertIn("Test camera timeout",report["traceback"])
            with (path/"frames.csv").open() as stream:
                self.assertEqual(len(list(csv.DictReader(stream))),2)

    def test_stability_and_selective_saving(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"stable"
            result = acquisition_phase(FakeCamera(FakeZ()),path,5,save_every=2,stability=True)
            self.assertEqual(len(list(path.glob("frame_*.tif"))),3)
            self.assertIsNone(result["constant_settings_issue"])
            with (path/"frames.csv").open() as stream:
                row = next(csv.DictReader(stream))
            self.assertGreater(float(row["roi_tenengrad"]),0)
            session_summary(Path(folder))
            self.assertTrue((path/"telemetry.png").is_file())

    def test_disk_roundtrip_and_fsync(self):
        with tempfile.TemporaryDirectory() as folder:
            frame = FakeCamera(FakeZ()).next_frame()
            with patch("Nikon_test.calibration.diagnostics.os.fsync") as flush:
                result = disk_phase(frame,Path(folder)/"disk",3,True)
            self.assertEqual(flush.call_count,3)
            self.assertTrue(result["readback_identical"])
            self.assertIn("ONE real",result["note"])

    def test_runtime_ram_budget_is_enforced(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(MemoryError):
                acquisition_phase(FakeCamera(FakeZ()),Path(folder)/"ram",3,ram_frames=3,ram_limit_bytes=50000)

    def test_bundle_default_excludes_tiffs_full_includes_and_hashes_match(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root/"session"
            source.mkdir()
            (source/"image.tif").write_bytes(b"fixture bytes")
            (source/"failure.json").write_text('{"error":"fixture failure"}')
            (source/"console.txt").write_text("console")
            bundle(source,root/"reports.zip")
            with zipfile.ZipFile(root/"reports.zip") as archive:
                self.assertNotIn("image.tif",archive.namelist())
                self.assertIn("console.txt",archive.namelist())
                self.assertIn("fixture failure",archive.read("SESSION_SUMMARY.md").decode())
            bundle(source,root/"complete.zip",True)
            with zipfile.ZipFile(root/"complete.zip") as archive:
                inventory = json.loads(archive.read("BUNDLE_INVENTORY.json"))
                for item in inventory["files"]:
                    self.assertEqual(hashlib.sha256(archive.read(item["path"])).hexdigest(),item["sha256"])
                self.assertIn("image.tif",archive.namelist())
            self.assertTrue((source/"image.tif").exists())
            with self.assertRaises(FileExistsError):
                bundle(source,root/"reports.zip")
            with self.assertRaises(ValueError):
                bundle(source,source/"self.zip")

    def test_suite_continues_after_phase_error_without_motion(self):
        @contextmanager
        def camera(*args):
            yield FakeCamera(FakeZ())
        from Nikon_test.calibration import diagnostics
        real_phase = diagnostics.acquisition_phase
        def phase(cam,path,*args,**kwargs):
            if Path(path).name == "save_all":
                raise RuntimeError("fixture disk failure")
            return real_phase(cam,path,*args,**kwargs)
        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(output=Path(folder)/"suite",frames=3,save_frames=2,ram_frames=2,
                                   ram_budget_mb=1,timeout=1,dll=None,index=None,fsync=False)
            with patch.object(diagnostics,"NikonCamera",camera),patch.object(diagnostics,"acquisition_phase",phase):
                result = lab_tests(args)
            self.assertEqual(result["status"],"completed_with_failures")
            self.assertEqual(result["phases"]["save_all"]["status"],"failed")
            self.assertEqual(result["phases"]["ram_burst"]["status"],"complete")
            self.assertFalse(result["hardware_motion"])
            self.assertIn("fixture disk failure",(args.output/"SESSION_SUMMARY.md").read_text())

    def test_cli_existing_output_is_not_modified_on_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            with self.assertRaises(FileExistsError):
                main(["lab-tests","--output",str(path)])
            self.assertEqual(list(path.iterdir()),[])
