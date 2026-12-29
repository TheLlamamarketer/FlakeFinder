"""Viewer checks with explicit fixture frames; never opens camera or motion COM."""

from contextlib import contextmanager, redirect_stdout
import io
import json
import multiprocessing as mp
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from flakefinder.hardware.camera import Frame
from flakefinder.imaging.images import read_image
from flakefinder.ui import live_view as live


def fixture_frame(value=100):
    return Frame(np.full((12,16,3),value,np.uint16),
                 {"frame_number":value,"width":16,"height":12,"color_format":"RGB48",
                  "exposure_us":5000,"exposure_mode":2,"gain":794})


def publish_fixture(slot):
    slot.publish(fixture_frame(),{"fixture":True})


def qt_app():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(["viewer-fixture", "-platform", "offscreen"])


class LiveViewTests(unittest.TestCase):
    def test_viewer_writes_and_revises_perimeter_survey(self):
        from flakefinder.ui import live_qt_view as qt

        frame = fixture_frame()
        pose = dict(xy_native=[3.,4.], z_um=600., rotation_native=2., rotary_dim_code=2,
                    objective_magnification=50,optics={"observation_mode":1})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = SimpleNamespace(stage=SimpleNamespace(snapshot=lambda:pose),args=SimpleNamespace(z_bounds=[590,610]),
                                      frame=frame,paused=False,directory=root,message=Mock())
            with patch.object(qt.QInputDialog,"getItem",return_value=("left",True)), \
                    patch.object(qt.QInputDialog,"getText",return_value=("new-chip",True)):
                qt.Viewer.record_perimeter(fixture)
            survey = json.loads((root/"surface-survey.json").read_bytes())
            point, = survey["points"]
            self.assertEqual(point["xy_mm"],[3.,4.])
            np.testing.assert_array_equal(read_image(root/point["image"]),frame.pixels)
            with patch.object(qt.QInputDialog,"getItem",side_effect=lambda *a:(a[3][0],True)):
                qt.Viewer.review_perimeter(fixture)
            self.assertFalse(json.loads((root/"surface-survey.json").read_bytes())["points"])
            self.assertTrue((root/point["image"]).is_file())

    def test_manual_camera_settings_use_delivered_readback(self):
        metadata = {"gain": 314, "sdk_image_info_hex": (bytes(124) + bytes.fromhex("4201620000006400")).hex()}
        self.assertEqual(live.setting_readback("gain", metadata, 314), (True, "gain code 314"))
        self.assertFalse(live.setting_readback("gain", metadata, 300)[0])
        self.assertEqual(live.setting_readback("manual_white_balance", metadata, (322, 98)),
                         (True, "white balance R/G/B 322/100/98"))

    def test_qt_startup_failure_uses_opencv_before_opening_hardware(self):
        args = SimpleNamespace(timeout=10,roi_size=256,backend="auto")
        qt = SimpleNamespace(create_application=Mock(side_effect=RuntimeError("fixture Qt failure")),
                             run=Mock())
        with (
            patch.dict(sys.modules, {"flakefinder.ui.live_qt_view": qt}),
            patch("flakefinder.ui.live_cv_view.run", return_value=0) as fallback,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(live.run(args),0)
            fallback.assert_called_once_with(args)
            with self.assertRaisesRegex(RuntimeError, "fixture Qt failure"):
                live.run(SimpleNamespace(timeout=10, roi_size=256, backend="qt"))
        qt.run.assert_not_called()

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
                self.assertFalse(list(out.glob("*.png")))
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
            path = Path(folder)/"snapshot.png"
            frame = fixture_frame(32100)
            frame.pixels[0, 0] = [123, 32100, 59999]
            live.save_snapshot(path,frame,{"paused":True,"roi_xyxy":[0,0,5,5]})
            np.testing.assert_array_equal(read_image(path),frame.pixels)
            with Image.open(path) as png:
                self.assertTrue(json.loads(png.info["Description"])["viewer_snapshot"]["paused"])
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
            self.assertFalse(list(Path(folder).glob("*.png")))

    def test_opencv_loop_pause_snapshot_and_cleanup_without_camera(self):
        from flakefinder.ui import live_cv_view as cv_live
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
            # Simulated viewers must never join the workstation's live ownership database.
            directory = Path(folder) / "ownership"
            state = patch("flakefinder.ownership.state_dir", return_value=directory)
            self.addCleanup(state.stop)
            state.start()
            args=SimpleNamespace(output=Path(folder)/"view",dll=None,index=None,timeout=1,
                                 metric="tenengrad",roi_size=256)
            with patch.object(cv_live.mp,"get_context",return_value=Context()),patch.object(cv_live.cv2,"namedWindow"),patch.object(cv_live.cv2,"imshow"),patch.object(cv_live.cv2,"setMouseCallback"),patch.object(cv_live.cv2,"getWindowProperty",return_value=1),patch.object(cv_live.cv2,"destroyWindow"),patch.object(cv_live.cv2,"waitKey",side_effect=[32,ord("s"),32,ord("m"),ord("z"),ord("c"),ord("q")]):
                self.assertEqual(cv_live.run(args),0)
            self.assertTrue((directory / "instrument.sqlite3").is_file())
            images=list(args.output.glob("*.png"))
            self.assertEqual(len(images),1)
            np.testing.assert_array_equal(read_image(images[0]),fixture_frame(32100).pixels)
            self.assertFalse(list(args.output.glob("*.tif*")))
            self.assertFalse(json.loads((args.output/"viewer.json").read_text())["automatic_image_saving"])

    def test_z_setup_suggests_bounds_around_live_height(self):
        from flakefinder.diagnostics.cli import parser
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        with tempfile.TemporaryDirectory() as folder:
            viewer = qt.Viewer(parser().parse_args(["view"]), Path(folder))
            for objective, expected in ((None,"666.1 670.1"), (5,"658.1 678.1"),
                                        (50,"658.1 678.1"), (100,"666.1 670.1")):
                with self.subTest(objective=objective):
                    viewer.stage = SimpleNamespace(
                        snapshot=lambda: {"z_um": 668.1, "objective_magnification": objective},
                        latest=None, queued_jog=None, pending=None,
                    )
                    with patch.object(qt.QInputDialog, "getText", return_value=("", False)) as dialog:
                        viewer.configure_z()
                    self.assertEqual(dialog.call_args.kwargs["text"], expected)
            viewer.close()
            app.processEvents()

    def test_z_slider_range_leaves_motion_bounds_and_stage_unchanged(self):
        from flakefinder.diagnostics.cli import parser
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        args = parser().parse_args(["view", "--z-bounds", "0", "10000"])
        with tempfile.TemporaryDirectory() as folder:
            viewer = qt.Viewer(args, Path(folder))
            stage = Mock(latest={"z": 3100.0, "motion_fault": None}, queued_jog=None, pending=None)
            stage.snapshot.return_value = {"z_um": 3100.0}
            viewer.stage = stage
            try:
                for value, expected in (("3090 3110", (3090, 3110)),
                                        ("-1 3110", (3090, 3110)), ("", None)):
                    with patch.object(qt.QInputDialog, "getText", return_value=(value, True)):
                        viewer.configure_z_slider()
                    self.assertEqual(viewer.z_slider_bounds, expected)
                    self.assertEqual(viewer.z_origin, expected[0] if expected else 0)
                    self.assertEqual(viewer.args.z_bounds, [0, 10000])
                stage.close.assert_not_called()
            finally:
                viewer.close()
                app.processEvents()

    def test_objective_dropdown_activates_immediately_in_default_viewer(self):
        from flakefinder.diagnostics.cli import parser
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        with tempfile.TemporaryDirectory() as folder:
            viewer = qt.Viewer(parser().parse_args(["view"]), Path(folder))
            stage = Mock(latest={"objective_slot":4, "objective_slots":{1:5, 4:50}, "z":625.},
                         queued_jog=None, pending=None)
            viewer.stage = stage
            self.assertEqual(viewer.rotation_button.text(), "Rotate stage…")
            with patch.object(viewer, "camera_live", return_value=True), patch.object(
                qt.QMessageBox, "question", side_effect=AssertionError("Unexpected objective dialog")
            ):
                viewer.update_objective_controls(True)
                viewer.objective_selector.activated.emit(viewer.objective_selector.findData(1))
            stage.select_objective.assert_called_once_with(4, 1, 625., True)
            viewer.close()
            app.processEvents()

    def test_measured_exposure_applies_only_on_confirmed_objective_switch(self):
        from flakefinder.diagnostics.cli import parser
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        with tempfile.TemporaryDirectory() as folder:
            viewer = qt.Viewer(parser().parse_args(["view"]), Path(folder))
            payload = bytearray(256)
            for offset, value in ((124, 322), (126, 79), (130, 100)):
                payload[offset:offset+2] = value.to_bytes(2, "little")
            metadata = dict(exposure_mode=2, exposure_us=58600, gain=200, color=1,
                            width=2880, height=2048, trigger_mode=0, sdk_image_info_hex=payload.hex())
            viewer.frame = SimpleNamespace(metadata=metadata)
            move = dict(axis="objective", start=4, target=3, actual=3)
            reading = dict(objective_slot=3, objective_slots={3:20, 4:50})
            with patch.object(viewer, "camera_live", return_value=True), patch.object(
                viewer, "request_camera_control"
            ) as control:
                viewer.match_switch_exposure(move, reading)
                viewer.match_brightness.setChecked(True)
                viewer.match_switch_exposure(dict(move, error="failed"), reading)
                viewer.match_switch_exposure(move, dict(reading, objective_slot=4))
                control.assert_not_called()
                viewer.match_switch_exposure(move, reading)
                control.assert_called_once_with("exposure", 12500)
                control.reset_mock()
                metadata["gain"] = 100
                viewer.match_switch_exposure(move, reading)
                control.assert_not_called()
            viewer.frame = None
            viewer.close()
            app.processEvents()

    def test_objective_exposure_preset_after_two_manual_readbacks(self):
        from flakefinder.diagnostics.cli import parser
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        with tempfile.TemporaryDirectory() as folder:
            args = parser().parse_args(["view", "--objective-exposure", "20", "16"])
            viewer = qt.Viewer(args, Path(folder))
            viewer.frame = SimpleNamespace(metadata={"gain": 100})
            reading = dict(objective_slot=3, objective_slots={3: 20, 4: 50})
            viewer.observe_objective(dict(reading, objective_slot=4))
            viewer.observe_objective(dict(reading, objective_slot=4))
            viewer.observe_objective(reading)
            self.assertIsNone(viewer.pending_switch)
            viewer.observe_objective(reading)
            with patch.object(viewer, "camera_live", return_value=True), patch.object(
                viewer, "request_camera_control"
            ) as control:
                viewer.match_switch_exposure(viewer.pending_switch, reading)
                control.assert_called_once_with("exposure", 16000)
            viewer.frame = None
            viewer.close()
            app.processEvents()

    def test_preview_rotation_maps_clicked_position_to_sensor(self):
        from PyQt6.QtCore import QPointF, Qt
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        preview = qt.Preview()
        preview.resize(780, 500)
        pixels = np.zeros((900, 1200, 3), dtype=np.uint8)
        preview.set_frame(pixels, (200, 300, 240, 340), False)
        preview.set_angle(32)
        source, target, scale = preview.image_rects()
        point = QPointF(target.x() + (220.5-source.x())*scale, target.y() + (320.5-source.y())*scale)
        displayed = preview.display_transform(target).map(point)
        selected = Mock()
        preview.selected.connect(selected)
        preview.mousePressEvent(SimpleNamespace(button=lambda:Qt.MouseButton.LeftButton, position=lambda:displayed))
        selected.assert_called_once_with(220, 320)
        self.assertIs(preview.pixels, pixels)
        preview.close()
        app.processEvents()

    def test_rotation_submits_native_target_without_second_dialog(self):
        from flakefinder.diagnostics.cli import parser
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        with tempfile.TemporaryDirectory() as folder:
            viewer = qt.Viewer(parser().parse_args(["view"]), Path(folder))
            stage = Mock(queued_jog=None, pending=None,
                         latest={"rotation_deg": None, "rotation_native": 71.5979,
                                 "rotary_dim_code": 2, "xy": [42., 28.], "z": 624.})
            stage.rotation_bounds.return_value = (71.5979, 161.6)
            viewer.stage = stage

            def turn_dial(dialog):
                self.assertEqual(dialog.target.text(), "71.5979")
                stage.queue_move.assert_not_called()
                dialog.dial.setValue(500)
                self.assertAlmostEqual(float(dialog.target.text()), 116.599, places=3)
                stage.queue_move.assert_not_called()
                dialog.target.setText("72")
                dialog.target.textEdited.emit("72")
                self.assertGreater(dialog.dial.value(), 0)
                self.assertEqual(dialog.target.text(), "72")
                return qt.QDialog.DialogCode.Accepted

            choose_target = Mock(return_value=qt.QDialog.DialogCode.Rejected)

            def run_dialog(dialog):
                return choose_target(dialog)

            with patch.object(viewer, "camera_live", return_value=True), patch.object(
                qt.RotationDialog, "exec", run_dialog
            ), patch.object(qt.QMessageBox, "information") as info:
                stage.rotation_notice.return_value = "Tango R 71.5979 native (dim 2)"
                viewer.request_rotation()
                choose_target.assert_not_called()
                stage.queue_move.assert_not_called()
                self.assertIn("dim 2", info.call_args.args[-1])

                stage.rotation_notice.return_value = None
                viewer.request_rotation()
                stage.queue_move.assert_not_called()
                choose_target.side_effect = turn_dial
                viewer.request_rotation()
                stage.queue_move.assert_called_once_with("rotation", (72., [42., 28., 71.5979], 624., 2), True)
            viewer.close()
            app.processEvents()

    def test_qt_viewer_pause_roi_and_snapshot(self):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest
        from flakefinder.ui import live_qt_view as qt
        from flakefinder.diagnostics.cli import parser

        app = qt_app()

        class Process:
            def is_alive(self):
                return True

        def reconnect(viewer):
            viewer.slot = live.LatestFrame(viewer.context,4096)
            viewer.stop = viewer.context.Event()
            viewer.process = Process()
            viewer.open_started = time.monotonic()

        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            args = parser().parse_args(["view", "--timeout", "1"])
            viewer = qt.Viewer(args, Path(folder))
            with patch.object(qt.Viewer, "reconnect", reconnect), patch.object(qt, "open_stage", return_value=None):
                viewer.start()
            try:
                viewer.show()
                viewer.timer.stop()
                app.processEvents()
                stats = {"fps":15,"acquired":1,"skipped":0,"recovered_errors":0,
                         "published_monotonic_s":time.monotonic()}
                first = fixture_frame(100)
                first.pixels[..., 1] = 32768
                first.pixels[..., 2] = 65535
                viewer.slot.publish(first, stats)
                viewer.tick()
                self.assertEqual(viewer.state, "Live")
                _, rect, _ = viewer.preview.image_rects()
                QTest.mouseClick(viewer.preview, Qt.MouseButton.LeftButton,
                                 pos=QPoint(int(rect.x())+3, int(rect.y())+4))
                self.assertEqual(viewer.center, (3, 4))
                # Draw both the image and overlay through the real Qt paint path.
                preview = viewer.preview.grab()
                dpr = preview.devicePixelRatio()
                location = (int((rect.x()+3)*dpr), int((rect.y()+4)*dpr))
                color = preview.toImage().pixelColor(*location)
                self.assertEqual(color.getRgb()[:3], (0, 78, 255))
                viewer.preview_color.setCurrentIndex(1)
                color = viewer.preview.grab().toImage().pixelColor(*location)
                self.assertEqual(color.getRgb()[:3], (0, 128, 255))
                viewer.preview_color.setCurrentIndex(0)
                viewer.pause_button.click()
                viewer.slot.publish(fixture_frame(200),stats)
                viewer.tick()
                self.assertEqual(viewer.state, "Paused")
                self.assertEqual(viewer.frame.pixels[0,0,0],100)
                viewer.save_button.click()
                viewer.save_thread.join(5)
                self.assertFalse(viewer.save_thread.is_alive())
                viewer.snapshot()
                self.assertEqual(viewer.snapshot_number, 1)
                viewer.tick()
                np.testing.assert_array_equal(read_image(Path(folder)/"snapshot_0001.png"), first.pixels)
                self.assertFalse(list(Path(folder).glob("*.tif*")))
                viewer.zoom.setChecked(True)
                self.assertAlmostEqual(viewer.preview.image_rects()[2]*viewer.preview.devicePixelRatioF(), 1.)
                viewer.pause_button.click()
                viewer.tick()
                self.assertEqual(viewer.frame.pixels[0,0,0],200)
                self.assertFalse(viewer.graph.grab().isNull())
            finally:
                viewer.timer.stop()
                viewer.process = None
                viewer.close()

    def test_stage_overview_reports_optics_and_measured_z_move(self):
        from flakefinder.diagnostics.cli import parser
        from flakefinder.ui import live_qt_view as qt

        app = qt_app()
        args = parser().parse_args(["view", "--z-bounds", "620", "640"])
        with tempfile.TemporaryDirectory() as folder:
            viewer = qt.Viewer(args, Path(folder))
            reading = dict(
                xy=[42.0, 28.5], z=623.0, rotation_native=71.5,
                optics=dict(observation_mode=2, aperture_mm=8.5, cassette_position=2),
                objective_slot=None, objective_slots={}, motion_fault=False,
            )
            stage = Mock(latest=reading, queued_jog=None, pending=("z_target", 624.0))
            stage.tick.return_value = "Jog in progress"
            stage.rotation_notice.return_value = None
            stage.ready.return_value = True
            viewer.stage = stage
            try:
                viewer.update_stage(True)
                self.assertEqual(viewer.coordinates["X"].text(), "42.0000")
                self.assertEqual(viewer.coordinates["Y"].text(), "28.5000")
                self.assertEqual(viewer.coordinates["Z"].text(), "623.000")
                self.assertEqual(viewer.coordinates["R"].text(), "71.500 native")
                self.assertIn("Darkfield", viewer.optics_text.text())
                self.assertIn("8.5 mm", viewer.optics_text.text())
                self.assertIn("Moving to 624.000", viewer.z_label.text())

                def settle(*args, **kwargs):
                    stage.pending = None
                    stage.latest = dict(reading, z=624.01,
                                        move=dict(axis="z_target", target=624.0, actual=624.01))
                    return "Jog armed"

                stage.tick.side_effect = settle
                viewer.update_stage(True)
                self.assertEqual(viewer.coordinates["Z"].text(), "624.010")
                self.assertIn("624.010", viewer.z_label.text())
                self.assertIn("(measured)", viewer.z_label.text())
            finally:
                viewer.close()
                app.processEvents()

    def test_qt_z_target_requires_a_changed_live_drag(self):
        from flakefinder.ui import live_qt_view as qt
        from flakefinder.diagnostics.cli import parser

        app = qt_app()
        args = parser().parse_args(["view", "--z-bounds", "77.5", "78.8", "--z-command-units-per-um", "20"])
        with tempfile.TemporaryDirectory() as folder:
            viewer = qt.Viewer(args, Path(folder))
            viewer.stage = Mock(latest={"z": 78.0}, queued_jog=None, pending=None)
            viewer.camera_live = Mock(return_value=True)
            try:
                viewer.z_slider.setEnabled(True)
                viewer.z_slider.setValue(10)
                viewer.begin_z_drag()
                viewer.commit_z_drag(10)
                viewer.stage.jog_to_z.assert_not_called()
                viewer.begin_z_drag()
                viewer.camera_live.return_value = False
                viewer.commit_z_drag(11)
                viewer.stage.jog_to_z.assert_not_called()
                viewer.camera_live.return_value = True
                viewer.begin_z_drag()
                viewer.commit_z_drag(11)
                viewer.stage.jog_to_z.assert_called_once_with(78.05, True)
            finally:
                viewer.close()
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
