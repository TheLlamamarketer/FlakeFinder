"""Failure-path tests with explicit fixtures. These never load a real SDK/COM server."""

from contextlib import redirect_stdout, contextmanager
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from Nikon_test.calibration.camera import NikonCamera, decode
from Nikon_test.calibration.lab_support import Evidence
from Nikon_test.calibration.z_diagnostics import inspect_owner, read_property
from Nikon_test.calibration import lab_commission as lab
from Nikon_test.tests.fixtures import FakeSDK, FakeCamera, FakeZ, raw_frame
from Nikon_test import probing as abi


class FollowupTests(unittest.TestCase):
    def test_documented_new_commands_parse(self):
        from Nikon_test.calibration.cli import parser
        cases = [
            ["lab-check","--output","example","--only","z","--connect","--device-index","0"],
            ["z-watch","--output","example","--seconds","60","--backend","generated"],
            ["manual-stack","--output","example","--objective","20","--positions","9"],
        ]
        for argv in cases:
            self.assertEqual(parser().parse_args(argv).command,argv[0])

    def test_zero_serial_accepted_but_wrong_camera_rejected(self):
        device = abi.Device()
        device.serial = 987
        raw,count = raw_frame(serial=0)
        self.assertEqual(decode(raw,count,len(raw),device).metadata["serial"],0)
        damaged = bytearray(raw)
        damaged[count+64] = 1
        with self.assertRaisesRegex(RuntimeError,"identity"):
            decode(damaged,count,len(raw),device)

    def test_one_access_denial_is_logged_and_next_frame_recovers(self):
        class Transient(FakeSDK):
            def CAM_GetImage(self,*args):
                code = super().CAM_GetImage(*args)
                return -10 if self.number==1 else code
        rows = []
        with NikonCamera(sdk=Transient(),access_retries=2,
                         diagnostic_sink=lambda action,**data: rows.append((action,data))) as camera:
            frame = camera.next_frame(1)
            self.assertEqual(frame.metadata["frame_number"],2)
            self.assertEqual(camera.recovered_access_errors,1)
            self.assertEqual(rows[0][1]["name"],"LX_ERR_ACCESSDENIED")
            self.assertTrue(camera.snapshot()["recent_events"])
        self.assertNotIn(42,abi.ACTIVE_CALLBACKS)

    def test_persistent_access_denial_has_bounded_retries(self):
        sdk = FakeSDK(fail={"get":-10})
        with self.assertRaisesRegex(RuntimeError,"LX_ERR_ACCESSDENIED"):
            with NikonCamera(sdk=sdk,access_retries=2) as camera:
                camera.next_frame(1)
        self.assertEqual(sdk.calls.count("get"),3)
        self.assertEqual(sdk.calls[-1],"close_devices")

    def test_unknown_mount_does_not_hide_position_in_diagnosis(self):
        owner = SimpleNamespace(ZDrive=SimpleNamespace(IsMounted=-1,Position=lambda: 1234),
                                Devices=[],Device=SimpleNamespace(Connected=0))
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            result = inspect_owner(owner,Evidence(folder))
        self.assertTrue(result["position_readable"])
        self.assertEqual(result["z"]["IsMounted"]["value"],-1)
        self.assertIn("despite mount flag",result["interpretation"])

    def test_connect_then_position_and_other_properties_survive_individual_failures(self):
        drive = SimpleNamespace(IsMounted=1)
        class Device:
            Connected = 0
            def Connect(self):
                self.Connected = 1
                drive.Position = 456
        owner = SimpleNamespace(Device=Device(),ZDrive=drive,Devices=[])
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            result = inspect_owner(owner,Evidence(folder),connect=True)
        self.assertTrue(result["position_readable"])
        self.assertTrue(result["connect"]["ok"])
        self.assertFalse(result["z"]["Unit"]["ok"])

    def test_failed_explicit_device_selection_never_connects_default(self):
        from unittest.mock import Mock
        device = SimpleNamespace(Connect=Mock())
        owner = SimpleNamespace(Device=device,Devices=[],ZDrive=SimpleNamespace(Position=123,IsMounted=1))
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            result = inspect_owner(owner,Evidence(folder),connect=True,device_index=9)
        device.Connect.assert_not_called()
        self.assertFalse(result["position_readable"])
        self.assertTrue(result["selection_failed"])

    def test_com_error_keeps_nested_details(self):
        class COMError(Exception):
            hresult = -2147352567
            excepinfo = (0,"Nikon.ZDrive","No available instruments",None,0,-1)
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            result = Evidence(folder).attempt("Position",lambda: (_ for _ in ()).throw(COMError("fault")))
        self.assertEqual(result["error"]["hresult_hex"],"0x80020009")
        self.assertIn("No available instruments",result["error"]["excepinfo"])

    def test_storage_verifies_then_removes_every_scratch_tiff(self):
        @contextmanager
        def camera(*args,**kwargs):
            yield FakeCamera(FakeZ())
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            args = SimpleNamespace(compare_path=Path(folder)/"comparison",timeout=1)
            with patch.object(lab,"camera_open",camera),patch.object(lab.tempfile,"gettempdir",return_value=folder):
                result = lab.storage(args,Evidence(Path(folder)/"evidence"))
            self.assertEqual(result["retained_test_TIFFs"],0)
            self.assertEqual(len(result["targets"]),2)
            self.assertFalse(list(Path(folder).rglob("*.tif")))

    def test_storage_failure_still_cleans_scratch(self):
        @contextmanager
        def camera(*args,**kwargs):
            yield FakeCamera(FakeZ())
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            args = SimpleNamespace(compare_path=None,timeout=1)
            with patch.object(lab,"camera_open",camera),patch.object(lab.tempfile,"gettempdir",return_value=folder),patch.object(lab,"read_image",side_effect=OSError("fixture read failure")):
                with self.assertRaises(OSError):
                    lab.storage(args,Evidence(Path(folder)/"evidence"))
            self.assertFalse(list(Path(folder).rglob("*.tif")))

    def test_soak_failure_keeps_numeric_history_and_bounded_anomaly_images(self):
        class Camera(FakeCamera):
            recovered_access_errors = 0
            def next_frame(self,timeout):
                frame = super().next_frame(timeout)
                frame.pixels[:] = 40 if self.count%2 else 90
                frame.metadata["sdk_end_time64"] = self.count
                return frame
            def snapshot(self):
                return {"fixture":True}
        cam = Camera(FakeZ(),fail_at=9)
        @contextmanager
        def camera(*args,**kwargs):
            yield cam
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            args = SimpleNamespace(output=Path(folder),seconds=100,timeout=1)
            with patch.object(lab,"camera_open",camera):
                with self.assertRaises(TimeoutError):
                    lab.camera_soak(args,Evidence(folder))
            self.assertLessEqual(len(list(Path(folder).glob("*.tif"))),6)
            report = json.loads((Path(folder)/"camera_failure.json").read_text())
            self.assertEqual(report["frames"],7)
            self.assertTrue((Path(folder)/"frames.csv").read_text().count("\n")>=8)

    def test_worker_failure_does_not_stop_remaining_z_paths(self):
        import subprocess
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            args = SimpleNamespace(output=Path(folder)/"suite",only="z",seconds=1,timeout=1,
                                   connect=False,compare_path=None,dll=None,index=None,xy_port="COM7",xy_baud=9600)
            calls = []
            def run(cmd,**kwargs):
                calls.append(cmd)
                if len(calls)==1:
                    raise subprocess.TimeoutExpired(cmd,60)
                return SimpleNamespace(returncode=1)
            with patch.object(lab.subprocess,"run",side_effect=run),patch.object(lab,"environment",return_value={"fixture":True}):
                code = lab.lab_check(args)
            self.assertEqual(code,2)
            self.assertEqual(len(calls),3)
            self.assertTrue((args.output/"deployed_source.zip").is_file())
            self.assertEqual(json.loads((args.output/"followup.json").read_text())["phases"]["z_generated"]["status"],"timed_out")

    def test_manual_stack_writes_one_image_per_position_and_preserves_partial_failure(self):
        from Nikon_test.calibration.manual_stack import collect
        @contextmanager
        def camera(*args,**kwargs):
            yield FakeCamera(FakeZ())
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            args = SimpleNamespace(output=Path(folder)/"stack",objective=20,positions=5,
                                   backend="generated",dll=None,index=None,timeout=1)
            with patch("Nikon_test.calibration.manual_stack.NikonCamera",camera),patch("Nikon_test.calibration.z_diagnostics.open_owner",side_effect=RuntimeError("fixture missing Z")),patch("builtins.input",side_effect=["0","1","2","3","4"]):
                code = collect(args)
            self.assertEqual(code,0)
            self.assertEqual(len(list(args.output.glob("*.tif"))),5)
            result = json.loads((args.output/"manual_stack.json").read_text())
            self.assertEqual(result["height_axis"],"operator_entered_um")
            self.assertEqual(len(result["metric_peaks"]),3)

    def test_cleanup_is_scoped_preserves_failures_and_records_hashes(self):
        from Nikon_test.calibration.retention import prune_benchmarks
        root = Path(__file__).resolve().parents[2]/"results/calibration"
        with tempfile.TemporaryDirectory(dir=root) as folder,redirect_stdout(io.StringIO()):
            visit = Path(folder)
            suite = visit/"suite"
            phase = suite/"save_all"
            phase.mkdir(parents=True)
            (suite/"suite.json").write_text('{}')
            (suite/"arguments.json").write_text('{}')
            (phase/"summary.json").write_text('{"status":"complete"}')
            (phase/"frame.tif").write_bytes(b"explicit disposable fixture")
            (suite/"reference.tif").write_bytes(b"retain fixture")
            self.assertEqual(prune_benchmarks(visit)["files"],1)
            self.assertTrue((phase/"frame.tif").exists())
            result = prune_benchmarks(visit,True)
            self.assertEqual(result["files"],1)
            self.assertFalse((phase/"frame.tif").exists())
            self.assertTrue((suite/"reference.tif").exists())
            self.assertEqual(len(json.loads((visit/"BENCHMARK_IMAGE_CLEANUP.json").read_text())["files"][0]["sha256"]),64)
        with tempfile.TemporaryDirectory() as outside:
            with self.assertRaises(ValueError):
                prune_benchmarks(outside,True)

    def test_followup_csv_and_deployed_sources_can_be_bundled(self):
        from Nikon_test.calibration.diagnostics import bundle
        import zipfile
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/"session"
            source.mkdir()
            (source/"events.jsonl").write_text('{"event":"fixture"}\n')
            (source/"deployed_source.zip").write_bytes(b"explicit fixture")
            (source/"frames.csv").write_text('elapsed_s,get_decode_s,rss_bytes,roi_mean,roi_tenengrad,gap_frames\n1,0.05,1000000,90,600,1\n')
            bundle(source,Path(folder)/"bundle.zip")
            with zipfile.ZipFile(Path(folder)/"bundle.zip") as archive:
                self.assertIn("events.jsonl",archive.namelist())
                self.assertIn("deployed_source.zip",archive.namelist())
                self.assertIn("telemetry.png",archive.namelist())


if __name__ == "__main__":
    unittest.main()
