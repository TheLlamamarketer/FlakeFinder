"""Viewer checks with explicit fixture frames; never opens camera or motion COM."""

from contextlib import contextmanager, redirect_stdout
import io
import json
import multiprocessing as mp
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import tifffile

from Nikon_test.calibration.camera import Frame
from Nikon_test.calibration import live_view as live


def fixture_frame(value=100):
    return Frame(np.full((12,16,3),value,np.uint16),
                 {"frame_number":value,"width":16,"height":12,"color_format":"RGB48",
                  "exposure_us":5000,"exposure_mode":2,"gain":794})


def publish_fixture(slot):
    slot.publish(fixture_frame(),{"fixture":True})


class LiveViewTests(unittest.TestCase):
    def test_tk_startup_failure_uses_opencv_before_opening_hardware(self):
        import tkinter as tk
        args = SimpleNamespace(timeout=10,roi_size=256,backend="auto")
        with patch.object(tk,"Tk",side_effect=tk.TclError("explicit fixture Tk failure")),patch("Nikon_test.calibration.live_cv_view.run",return_value=0) as fallback,patch.object(live,"NikonCamera",side_effect=AssertionError("Camera opened before GUI")),redirect_stdout(io.StringIO()):
            self.assertEqual(live.run(args),0)
        fallback.assert_called_once_with(args)

    def test_latest_slot_replaces_frames_and_reader_owns_its_copy(self):
        slot = live.LatestFrame(mp.get_context("spawn"),capacity=4096)
        self.assertIsNone(slot.read(0))
        a = fixture_frame(100)
        slot.publish(a,{"fixture":True})
        sequence,frame,stats = slot.read(0)
        a.pixels[:] = 0
        self.assertEqual(frame.pixels[0,0,0],100)
        self.assertIsNone(slot.read(sequence))
        slot.publish(fixture_frame(200),{})
        slot.publish(fixture_frame(300),{})
        latest = slot.read(sequence)
        self.assertEqual(latest[1].pixels[0,0,0],300)
        self.assertEqual(frame.pixels[0,0,0],100)

    def test_locked_slot_does_not_block_ui_and_oversize_frame_is_rejected(self):
        slot = live.LatestFrame(mp.get_context("spawn"),capacity=8)
        with slot.lock:
            self.assertIsNone(slot.read(0))
        with self.assertRaisesRegex(ValueError,"bounded"):
            slot.publish(fixture_frame(),{})

    def test_shared_frame_works_across_spawned_process(self):
        context = mp.get_context("spawn")
        slot = live.LatestFrame(context,capacity=4096)
        process = context.Process(target=publish_fixture,args=(slot,))
        process.start()
        try:
            process.join(10)
            self.assertFalse(process.is_alive())
            self.assertEqual(process.exitcode,0)
            np.testing.assert_array_equal(slot.read(0)[1].pixels,fixture_frame().pixels)
        finally:
            if process.is_alive():
                process.terminate()
                process.join()
            process.close()

    def test_spawned_camera_worker_reports_missing_dll_without_opening_hardware(self):
        context = mp.get_context("spawn")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)/"worker"
            missing = Path(folder)/"explicitly_missing_fixture.dll"
            self.assertFalse(missing.exists())
            process = context.Process(target=live.acquire,args=(live.LatestFrame(context,4096),
                       context.Event(),{"dll":missing,"index":None,"timeout":1},out))
            process.start()
            try:
                process.join(10)
                self.assertFalse(process.is_alive())
                result = json.loads((out/"result.json").read_text())
                self.assertEqual(result["status"],"failed")
                self.assertIn("SDK DLL missing",result["error"]["message"])
                self.assertFalse(list(out.glob("*.tif")))
            finally:
                if process.is_alive():
                    process.terminate()
                    process.join()
                process.close()

    def test_preview_uses_fixed_16bit_scale_and_does_not_modify_pixels(self):
        original = np.array([[0,257,32768,65535]],dtype=np.uint16)
        before = original.copy()
        np.testing.assert_array_equal(live.preview_pixels(original),[[0,1,128,255]])
        np.testing.assert_array_equal(original,before)

    def test_roi_stays_in_frame_at_edges_and_for_small_images(self):
        self.assertEqual(live.roi_bounds((2048,2880,3),(-50,-50),256),(0,0,256,256))
        self.assertEqual(live.roi_bounds((12,16,3),(999,999),256),(0,0,16,12))
        self.assertEqual(live.roi_bounds((2048,2880,3),(9999,9999),256),(2624,1792,2880,2048))

    def test_snapshot_preserves_original_16bit_pixels_and_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"snapshot.tif"
            frame = fixture_frame(32100)
            live.save_snapshot(path,frame,{"paused":True,"roi_xyxy":[0,0,5,5]})
            with tifffile.TiffFile(path) as tif:
                np.testing.assert_array_equal(tif.asarray(),frame.pixels)
                self.assertEqual(tif.pages[0].compression,1)
                self.assertTrue(json.loads(tif.pages[0].description)["viewer_snapshot"]["paused"])
            self.assertNotIn("viewer_snapshot",frame.metadata)
            with self.assertRaises(FileExistsError):
                live.save_snapshot(path,frame,{})

    def test_camera_failure_is_recorded_and_cleanup_runs_without_automatic_images(self):
        closed = []
        class Camera:
            def next_frame(self,timeout):
                raise RuntimeError("explicit fixture acquisition failure")
            def snapshot(self):
                return {"fixture":True}
        @contextmanager
        def camera(*args,**kwargs):
            try:
                yield Camera()
            finally:
                closed.append(True)
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            context = mp.get_context("spawn")
            with patch.object(live,"NikonCamera",camera):
                live.acquire(live.LatestFrame(context,4096),context.Event(),
                             {"dll":None,"index":None,"timeout":1},Path(folder))
            self.assertEqual(closed,[True])
            self.assertEqual(json.loads((Path(folder)/"result.json").read_text())["status"],"failed")
            self.assertFalse(list(Path(folder).glob("*.tif")))

    def test_opencv_loop_pause_snapshot_and_cleanup_without_camera(self):
        from Nikon_test.calibration import live_cv_view as cv_live
        actual = mp.get_context("spawn")
        class Process:
            def __init__(self,target,args):
                self.slot,self.stop,options,directory = args
                self.running=True
            def start(self):
                self.slot.publish(fixture_frame(32100),{"fps":15,"skipped":0,"recovered_errors":0,
                                  "published_monotonic_s":time.monotonic()})
            def is_alive(self):
                return self.running
            def join(self,timeout):
                if self.stop.is_set():
                    self.running=False
            def terminate(self):
                self.running=False
            def close(self):
                pass
        class Context:
            def __getattr__(self,name):
                return getattr(actual,name)
        Context.Process = Process
        with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
            args=SimpleNamespace(output=Path(folder)/"view",dll=None,index=None,timeout=1,
                                 metric="tenengrad",roi_size=256)
            with patch.object(cv_live.mp,"get_context",return_value=Context()),patch.object(cv_live.cv2,"namedWindow"),patch.object(cv_live.cv2,"imshow"),patch.object(cv_live.cv2,"setMouseCallback"),patch.object(cv_live.cv2,"getWindowProperty",return_value=1),patch.object(cv_live.cv2,"destroyWindow"),patch.object(cv_live.cv2,"waitKey",side_effect=[32,ord("s"),32,ord("m"),ord("z"),ord("c"),ord("q")]):
                self.assertEqual(cv_live.run(args),0)
            images=list(args.output.glob("*.tif"))
            self.assertEqual(len(images),1)
            np.testing.assert_array_equal(tifffile.imread(images[0]),fixture_frame(32100).pixels)
            self.assertFalse(json.loads((args.output/"viewer.json").read_text())["automatic_image_saving"])

    def test_z_setup_suggests_bounds_around_live_height(self):
        viewer = SimpleNamespace(
            args=SimpleNamespace(z_bounds=None, z_command_units_per_um=None),
            stage=SimpleNamespace(snapshot=lambda: {"z_um":668.1}),
            root=None,
        )
        with patch("tkinter.simpledialog.askstring", return_value=None) as dialog:
            live.Viewer.configure_z(viewer)
        self.assertEqual(dialog.call_args.kwargs["initialvalue"], "666.1 670.1 20")

    def test_hidden_tk_viewer_pause_roi_and_snapshot(self):
        import tkinter as tk
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display in this test host: {exc}")
        class Process:
            def is_alive(self):
                return True
        def reconnect(viewer):
            viewer.slot = live.LatestFrame(viewer.context,4096)
            viewer.stop = viewer.context.Event()
            viewer.process = Process()
            viewer.open_started = time.monotonic()
        viewer = None
        try:
            with tempfile.TemporaryDirectory() as folder,redirect_stdout(io.StringIO()):
                from Nikon_test.calibration.cli import parser
                args = parser().parse_args(["view", "--timeout", "1"])
                with patch.object(live.Viewer,"reconnect",reconnect), patch.object(live,"open_stage",return_value=None):
                    viewer = live.Viewer(root,args,Path(folder))
                root.update_idletasks()
                stats = {"fps":15,"acquired":1,"skipped":0,"recovered_errors":0,
                         "published_monotonic_s":time.monotonic()}
                viewer.slot.publish(fixture_frame(100),stats)
                viewer.tick()
                self.assertIsNotNone(viewer.image_ref)
                viewer.toggle_pause()
                viewer.slot.publish(fixture_frame(200),stats)
                viewer.tick()
                self.assertEqual(viewer.frame.pixels[0,0,0],100)
                viewer.snapshot()
                viewer.save_thread.join(5)
                self.assertFalse(viewer.save_thread.is_alive())
                viewer.tick()
                np.testing.assert_array_equal(tifffile.imread(Path(folder)/"snapshot_0001.tif"),fixture_frame(100).pixels)
                viewer.zoom.set(True)
                viewer.render()
                self.assertIsNotNone(viewer.mapping)
                viewer.toggle_pause()
                viewer.tick()
                self.assertEqual(viewer.frame.pixels[0,0,0],200)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
