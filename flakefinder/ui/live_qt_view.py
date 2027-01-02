"""PyQt6 desktop window for the isolated DS-Fi3 acquisition worker."""

from collections import deque
from copy import copy
from datetime import datetime
import json
import math
import multiprocessing as mp
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import traceback

import numpy as np
from PyQt6.QtCore import QRect, QRectF, QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QShortcut, QTransform
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDial, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider,
    QVBoxLayout, QWidget,
)

from flakefinder.calibration.config import NIKON_Z_UNITS_PER_UM
from flakefinder.imaging.focus import METRICS, score
from flakefinder.hardware.camera import EXPOSURE_RANGE_MS, exposure_timeout, manual_exposure_us, white_balance_codes
from flakefinder.imaging.images import new_run_directory, write_json, write_tiff
from flakefinder.calibration.imaging_profile import matched_objective_exposure
from flakefinder.diagnostics.lab_support import Evidence, error_detail
from flakefinder.imaging.frame_display import FrameDisplay, viewer_display
from flakefinder.ui.live_view import (
    LatestFrame, acquire, camera_options, camera_wait, exposure_label, open_stage, preview_pixels,
    preview_ready, recent_fps, roi_bounds, save_snapshot, stability_text,
)
from flakefinder.storage.local_output import local_run_path
from flakefinder.ui.viewer_stage import options as stage_options


# Match the displayed 8.5 mm substrate RGB (78, 56, 81) from its native
# reference (70, 92, 69). These are display gains, independent of Nikon codes.
WSE2_PREVIEW_RGB = np.clip(np.rint(np.arange(256)[:, None] * [1.114, .613, 1.172]),
                          0, 255).astype(np.uint8)


STYLE = """
QWidget { color: #e7eef3; font-size: 13px; }
QWidget#viewer, QWidget#sidebar, QWidget#sidebarViewport, QScrollArea, QDialog { background: #10181f; }
QFrame[panel="true"] { background: #19242c; border: 1px solid #2b3c47; border-radius: 10px; }
QLabel[muted="true"] { color: #a8bbc7; }
QLabel[heading="true"] { font-size: 15px; font-weight: 650; }
QLabel[coordinate="true"] { font-size: 15px; font-weight: 650; color: #b7f0e5; }
QLabel#title { font-size: 26px; font-weight: 700; }
QPushButton, QComboBox, QLineEdit, QDoubleSpinBox {
    background: #22313b; border: 1px solid #3b505c; border-radius: 6px;
    padding: 5px 9px; min-height: 20px;
}
QPushButton:hover, QComboBox:hover { background: #30434e; }
QPushButton:pressed { background: #3c515e; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border-color: #6ce0cf; }
QPushButton#save { background: #7ce3d2; color: #102923; font-weight: 700; }
QPushButton#save:hover { background: #a0f1e4; }
QPushButton:disabled, QPushButton#save:disabled, QComboBox:disabled, QLineEdit:disabled {
    color: #8397a3; background: #1c2830; border-color: #2b3c47;
}
QComboBox QAbstractItemView { background: #22313b; selection-background-color: #3c515e; }
QScrollBar:vertical { background: #10181f; width: 10px; }
QScrollBar::handle:vertical { background: #435965; min-height: 24px; border-radius: 5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QSlider::groove:horizontal { background: #3b505c; height: 4px; border-radius: 2px; }
QSlider::handle:horizontal { background: #7ce3d2; width: 14px; margin: -5px 0; border-radius: 7px; }
QSlider::handle:horizontal:disabled { background: #657987; }
"""


def create_application():
    app = QApplication.instance()
    if app is not None:
        return app
    # Qt can abort on platform plugin failure. Probe in an isolated process so
    # the launcher can report the problem or fall back before opening hardware.
    probe = subprocess.run(
        [sys.executable, "-c",
         "from PyQt6.QtWidgets import QApplication, QWidget; "
         "app = QApplication([]); window = QWidget(); window.winId()"],
        capture_output=True, text=True, errors="replace", timeout=15,
    )
    if probe.returncode:
        raise RuntimeError(probe.stderr.strip() or f"Qt window probe exited with code {probe.returncode}")
    return QApplication([])


class Preview(QWidget):
    selected = pyqtSignal(int, int)

    def __init__(self):
        super().__init__()
        self.pixels = self.bounds = None
        self.native_pixels = False
        self.color_table = None
        self.loaded_table = None
        self.angle = 0.
        self.setMinimumSize(300, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName("Camera preview")
        self.setToolTip("Click the image to move the focus region")

    def set_frame(self, pixels, bounds, native_pixels):
        self.pixels, self.bounds, self.native_pixels = pixels, bounds, native_pixels
        self.repaint()

    def set_preview_color(self, preset):
        self.color_table = (None,WSE2_PREVIEW_RGB,self.loaded_table)[preset]
        self.update()

    def image_rects(self):
        height, width = self.pixels.shape[:2]
        source = QRect(0, 0, width, height)
        dpr = self.devicePixelRatioF()
        if self.native_pixels:
            x0, y0, x1, y1 = self.bounds
            w = min(width, max(1, int(self.width()*dpr)))
            h = min(height, max(1, int(self.height()*dpr)))
            x = max(0, min(width-w, (x0+x1)//2-w//2))
            y = max(0, min(height-h, (y0+y1)//2-h//2))
            source = QRect(x, y, w, h)
        if self.native_pixels:
            scale = 1 / dpr
        else:
            angle = math.radians(self.angle)
            c, s = abs(math.cos(angle)), abs(math.sin(angle))
            fit_width = c * source.width() + s * source.height()
            fit_height = s * source.width() + c * source.height()
            scale = min(self.width()/fit_width, self.height()/fit_height, 1/dpr)
        w, h = source.width()*scale, source.height()*scale
        # Align the image to physical pixels at 1:1, including on HiDPI displays.
        x = math.floor((self.width()-w)*dpr/2)/dpr
        y = math.floor((self.height()-h)*dpr/2)/dpr
        return source, QRectF(x, y, w, h), scale

    def set_angle(self, angle):
        self.angle = angle
        self.update()

    def display_transform(self, target):
        center = target.center()
        return QTransform().translate(center.x(), center.y()).rotate(self.angle).translate(-center.x(), -center.y())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#080e13"))
        if self.pixels is None:
            painter.setPen(QColor("#a8bbc7"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for a camera frame")
            return
        source, target, scale = self.image_rects()
        y, x = source.y(), source.x()
        pixels = preview_pixels(self.pixels[y:y+source.height(), x:x+source.width()])
        if self.color_table is not None and pixels.ndim == 3 and pixels.shape[-1] == 3:
            pixels = self.color_table[pixels, np.arange(3)]
        pixels = np.ascontiguousarray(pixels)
        image_format = QImage.Format.Format_RGB888 if pixels.ndim == 3 else QImage.Format.Format_Grayscale8
        # QImage borrows the array through drawImage, within this paint event.
        row_bytes = pixels.nbytes//source.height()
        image = QImage(pixels.data, source.width(), source.height(), row_bytes, image_format)
        painter.setWorldTransform(self.display_transform(target))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, not self.native_pixels)
        painter.drawImage(target, image)
        x0, y0, x1, y1 = self.bounds
        painter.setClipRect(target)
        painter.setPen(QPen(QColor("#68efe0"), 1.5))
        painter.drawRect(QRectF(target.x()+(x0-x)*scale, target.y()+(y0-y)*scale,
                                (x1-x0)*scale, (y1-y0)*scale))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.pixels is None:
            return
        source, target, scale = self.image_rects()
        inverse, _ = self.display_transform(target).inverted()
        point = inverse.map(event.position())
        if target.left() <= point.x() < target.right() and target.top() <= point.y() < target.bottom():
            x = source.x()+int((point.x()-target.x())/scale)
            y = source.y()+int((point.y()-target.y())/scale)
            self.selected.emit(x, y)


class FocusGraph(QWidget):
    def __init__(self, history):
        super().__init__()
        self.history = history
        self.setFixedHeight(86)
        self.setAccessibleName("Recent focus score history")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#121c24"))
        painter.setPen(QColor("#a8bbc7"))
        if not self.history:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for focus measurements")
            return
        lo, hi = min(self.history), max(self.history)
        painter.drawText(10, 18, f"Recent frames    Min {lo:,.1f}    Max {hi:,.1f}")
        bottom = self.height()-10
        painter.setPen(QColor("#2b3c47"))
        for y in (31, (31+bottom)//2, bottom):
            painter.drawLine(10, y, self.width()-10, y)
        if len(self.history) >= 2:
            span = max(hi-lo, abs(hi)*.02, 1e-9)
            step = (self.width()-20)/(len(self.history)-1)
            path = QPainterPath()
            path.moveTo(10, bottom-(self.history[0]-lo)*(bottom-31)/span)
            for i in range(1, len(self.history)):
                path.lineTo(10+i*step, bottom-(self.history[i]-lo)*(bottom-31)/span)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#68efe0"), 2))
            painter.drawPath(path)


class ZSlider(QSlider):
    """Submit one target on a left-button release after an enabled drag."""

    target_released = pyqtSignal(int)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        commit = event.button() == Qt.MouseButton.LeftButton and self.isSliderDown()
        super().mouseReleaseEvent(event)
        if commit and self.isEnabled():
            self.target_released.emit(self.value())

    def wheelEvent(self, event):
        event.ignore()


def label(text="", *, muted=False, heading=False, wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setProperty("muted", muted)
    widget.setProperty("heading", heading)
    widget.setWordWrap(wrap)
    return widget


def button(text, callback, *, enabled=True):
    widget = QPushButton(text)
    widget.setEnabled(enabled)
    widget.clicked.connect(callback)
    return widget


def panel(title):
    frame = QFrame()
    frame.setProperty("panel", True)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(12, 10, 12, 12)
    layout.setSpacing(7)
    layout.addWidget(label(title, heading=True))
    return frame, layout


class RotationDialog(QDialog):
    """Edit a single rotary target without moving the stage while turning the dial."""

    def __init__(self, parent, position, units, limits):
        super().__init__(parent)
        self.setWindowTitle("Rotate stage")
        layout = QVBoxLayout(self)
        layout.addWidget(label(f"Current R {position:.4f} {units}"))
        self.target = QLineEdit(f"{position:.4f}")
        self.target.setAccessibleName(f"Absolute rotation target in {units}")
        if limits:
            lo, hi = limits
            layout.addWidget(label(f"Range {lo:g} to {hi:g} {units}", muted=True))
            self.dial = QDial()
            self.dial.setAccessibleName(f"Rotation target dial in {units}")
            self.dial.setRange(0, 1000)
            self.dial.setNotchTarget(10)
            self.dial.setNotchesVisible(True)
            self.dial.setFixedSize(114, 114)

            def sync_dial(text):
                try:
                    value = float(text)
                except ValueError:
                    return
                if lo <= value <= hi:
                    with QSignalBlocker(self.dial):
                        self.dial.setValue(round(1000 * (value - lo) / (hi - lo)))

            sync_dial(self.target.text())
            self.target.textEdited.connect(sync_dial)
            self.dial.valueChanged.connect(
                lambda value: self.target.setText(f"{lo + value * (hi - lo) / 1000:.4f}")
            )
            layout.addWidget(self.dial, alignment=Qt.AlignmentFlag.AlignHCenter)
        else:
            layout.addWidget(label("Set rotary bounds to enable the dial.", muted=True))
        row = QHBoxLayout()
        row.addWidget(label("Target R"))
        row.addWidget(self.target, 1)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Move stage")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class Viewer(QWidget):
    def __init__(self, args, directory):
        super().__init__()
        self.args, self.directory = args, directory
        self.evidence = Evidence(directory)
        self.context = mp.get_context("spawn")
        self.stage = None
        self.jog_buttons = []
        self.z_drag_start = None
        self.last_z_move = None
        self.objective_slot = None
        self.observed_slot = self.stable_slot = self.pending_switch = None
        self.exposure_presets = {}
        for power, milliseconds in getattr(args, "objective_exposure", ()):
            if not math.isfinite(power) or power <= 0:
                raise ValueError("Objective presets require a positive finite magnification")
            self.exposure_presets[power] = manual_exposure_us(milliseconds)
        self.save_exposure_for = None
        self.objective_choices = {}
        self.objective_selector = None
        self.rotation_button = None
        self.flat_display = FrameDisplay()
        self.display_frame = None
        self.process = self.slot = self.stop = self.frame = None
        self.last_sequence = self.session = self.snapshot_number = self.saved_count = 0
        self.had_error = False
        self.paused = self.closing = self.error_seen = self.restarting = False
        self.center = None
        self.history = deque(maxlen=180)
        self.display_times = deque(maxlen=60)
        self.save_results = queue.Queue(maxsize=1)
        self.save_thread = None
        self.camera_controls = None
        self.control_id = 0
        self.control_pending = False
        self.state = None
        self.build_window()
        self.timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)

    def build_window(self):
        self.setObjectName("viewer")
        self.setWindowTitle("FlakeFinder | Nikon DS-Fi3")
        self.setStyleSheet(STYLE)
        self.resize(1280, 840)
        self.setMinimumSize(850, 580)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 12)
        outer.setSpacing(12)

        header = QHBoxLayout()
        heading = label("Nikon DS-Fi3")
        heading.setObjectName("title")
        header.addWidget(heading)
        header.addWidget(label("Live viewer", muted=True))
        header.addStretch()
        self.state_label = label()
        self.status = label(muted=True)
        header.addWidget(self.state_label)
        header.addWidget(self.status, 0)
        outer.addLayout(header)
        self.set_status("Opening", "Connecting to camera")

        body = QHBoxLayout()
        body.setSpacing(14)
        outer.addLayout(body, 1)
        left = QVBoxLayout()
        left.setSpacing(8)
        body.addLayout(left, 1)
        position_panel, position_layout = panel("Stage readback")
        position_row = QHBoxLayout()
        self.coordinates = {}
        for axis, unit in (("X", ""), ("Y", ""), ("Z", "µm"), ("R", "")):
            column = QVBoxLayout()
            column.setSpacing(2)
            column.addWidget(label(f"{axis}  {unit}".rstrip(), muted=True))
            self.coordinates[axis] = value = label("—")
            value.setProperty("coordinate", True)
            if axis in ("X", "Y"):
                value.setToolTip("Tango stage coordinates in native units")
            column.addWidget(value)
            position_row.addLayout(column, 1)
        position_layout.addLayout(position_row)
        left.addWidget(position_panel)
        self.preview = Preview()
        self.preview.selected.connect(self.select_roi)
        left.addWidget(self.preview, 1)
        self.information = label("Waiting for image metadata", muted=True, wrap=True)
        self.telemetry = label(muted=True, wrap=True)
        left.addWidget(self.information)
        left.addWidget(self.telemetry)
        self.focus_text = label("Focus score pending", wrap=True)
        left.addWidget(self.focus_text)
        self.graph = FocusGraph(self.history)
        left.addWidget(self.graph)

        sidebar = QScrollArea()
        sidebar.setWidgetResizable(True)
        sidebar.setFrameShape(QFrame.Shape.NoFrame)
        sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sidebar.setFixedWidth(320)
        sidebar.viewport().setObjectName("sidebarViewport")
        controls = QWidget()
        controls.setObjectName("sidebar")
        sidebar.setWidget(controls)
        stack = QVBoxLayout(controls)
        stack.setContentsMargins(0, 0, 3, 0)
        stack.setSpacing(10)
        body.addWidget(sidebar)

        self.build_stage_controls(stack)

        frame, layout = panel("Preview")
        stack.addWidget(frame)
        self.save_button = button("Save original PNG", self.snapshot, enabled=False)
        self.save_button.setObjectName("save")
        self.save_button.setToolTip("Save the displayed frame at its original resolution and bit depth (S)")
        layout.addWidget(self.save_button)
        layout.addWidget(button("Record perimeter point…", self.record_perimeter))
        layout.addWidget(button("Teach interior cross grid…", self.record_cross_grid))
        layout.addWidget(button("Review or remove perimeter point…", self.review_perimeter))
        actions = QHBoxLayout()
        self.pause_button = button("Pause preview", self.toggle_pause, enabled=False)
        self.pause_button.setToolTip("Pause or resume the preview (Space)")
        self.reconnect_button = button("Reconnect", self.reconnect)
        actions.addWidget(self.pause_button)
        actions.addWidget(self.reconnect_button)
        layout.addLayout(actions)
        self.zoom = QCheckBox("Focus region at 1:1")
        self.zoom.toggled.connect(self.render)
        layout.addWidget(self.zoom)
        self.preview_color = QComboBox()
        self.preview_color.addItems(["Native camera RGB", "WSe₂ on 90 nm oxide"])
        self.preview_color.setAccessibleName("Preview color")
        self.preview_color.setToolTip("Optional preset matches the 8.5 mm WSe₂ reference color in the preview. Saved images keep their camera RGB.")
        self.preview_color.currentIndexChanged.connect(self.preview.set_preview_color)
        layout.addWidget(self.preview_color)
        layout.addWidget(button("Load contrast preset…",self.load_contrast_preset))
        rotate_row = QHBoxLayout()
        angle = QDoubleSpinBox()
        angle.setRange(-180, 180)
        angle.setDecimals(1)
        angle.setSuffix("°")
        angle.setAccessibleName("Preview rotation")
        angle.setToolTip("Rotate the preview around its center. Saved images and the stage stay in their original coordinates.")
        angle.valueChanged.connect(self.preview.set_angle)
        rotate_row.addWidget(label("Preview rotation"))
        rotate_row.addWidget(angle, 1)
        rotate_row.addWidget(button("Reset", lambda: angle.setValue(0)))
        layout.addLayout(rotate_row)
        focus_row = QHBoxLayout()
        self.metric = QComboBox()
        self.metric.addItems(["log1", *METRICS])
        self.metric.setCurrentText(self.args.metric)
        self.metric.currentTextChanged.connect(self.reset_focus)
        self.metric.setAccessibleName("Focus metric")
        focus_row.addWidget(self.metric, 1)
        focus_row.addWidget(button("Reset graph", self.reset_focus))
        layout.addLayout(focus_row)

        frame, layout = panel("Camera settings")
        stack.addWidget(frame)
        exposure = QGridLayout()
        self.exposure_mode = QComboBox()
        self.exposure_mode.addItems(["Manual", "Auto"])
        self.exposure_mode.setAccessibleName("Exposure mode")
        self.exposure_ms = QLineEdit("40")
        self.exposure_ms.setAccessibleName("Manual exposure in milliseconds")
        self.exposure_mode.currentTextChanged.connect(
            lambda mode: self.exposure_ms.setEnabled(mode == "Manual")
        )
        exposure.addWidget(self.exposure_mode, 0, 0)
        exposure.addWidget(self.exposure_ms, 0, 1)
        exposure.addWidget(label("ms", muted=True), 0, 2)
        self.exposure_button = button("Apply exposure", self.apply_exposure, enabled=False)
        self.white_button = button("White balance once", lambda: self.request_camera_control("white_balance"),
                                   enabled=False)
        self.gain_button = button("Set gain code…", self.apply_gain, enabled=False)
        self.manual_white_button = button("Set white balance codes…", self.apply_white_balance, enabled=False)
        layout.addLayout(exposure)
        layout.addWidget(self.exposure_button)
        layout.addWidget(self.gain_button)
        layout.addWidget(self.manual_white_button)
        layout.addWidget(self.white_button)
        self.match_brightness = QCheckBox("Apply objective exposure on switch")
        self.match_brightness.setChecked(bool(self.exposure_presets))
        self.match_brightness.setToolTip(
            "Apply a verified preset for this objective or use the measured brightness ratios when settings match. "
            "With this enabled, Apply exposure remembers a verified manual setting for the current objective."
        )
        layout.addWidget(self.match_brightness)
        stack.addStretch()

        self.message = label("Click the preview to position the focus region.", wrap=True)
        outer.addWidget(self.message)
        output = label(f"Output  ·  {self.directory}", muted=True)
        output.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        output.setToolTip(str(self.directory))
        outer.addWidget(output)
        for key, callback in (("Space", self.pause_shortcut), ("S", self.snapshot), ("Escape", self.close)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(callback)

    def build_stage_controls(self, stack):
        frame, layout = panel("Focus and stage")
        stack.addWidget(frame)
        self.z_label = label("Waiting for Nikon Z", wrap=True)
        layout.addWidget(self.z_label)
        self.z_slider = ZSlider(Qt.Orientation.Horizontal)
        self.z_slider.setAccessibleName("Z target in micrometres")
        self.z_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.z_slider.setToolTip("Drag to choose a Z target. Release to move.")
        self.z_slider.sliderPressed.connect(self.begin_z_drag)
        self.z_slider.sliderMoved.connect(self.update_z_label)
        self.z_slider.target_released.connect(self.commit_z_drag)
        self.set_z_slider_range(self.args)
        layout.addWidget(self.z_slider)
        self.z_range = label(muted=True, wrap=True)
        layout.addWidget(self.z_range)
        jogs = QGridLayout()
        axes = "zxy" if getattr(self.args, "allow_jog", False) else "z"
        for row, axis in enumerate(axes):
            for col, sign in enumerate((-1, 1)):
                control = button(
                    axis.upper() + (" −" if sign < 0 else " +"),
                    lambda checked=False, a=axis, s=sign: self.stage.jog(a, s, self.camera_live()),
                    enabled=False,
                )
                if axis != "z":
                    control.setToolTip(f"Jog {axis.upper()} by {self.args.xy_step_mm:g} mm")
                jogs.addWidget(control, row, col)
                self.jog_buttons.append((axis, control))
        self.z_setup_button = button("Set Z bounds", self.configure_z, enabled=False)
        jogs.addWidget(self.z_setup_button, 0, 2)
        self.z_slider_setup_button = button("Set Z slider range", self.configure_z_slider, enabled=False)
        jogs.addWidget(self.z_slider_setup_button, 0, 3)
        layout.addLayout(jogs)
        stage_actions = QHBoxLayout()
        self.rotation_button = button("Rotate stage…", self.request_rotation, enabled=False)
        self.stage_reconnect_button = button("Reconnect stage", self.reconnect_stage, enabled=False)
        stage_actions.addWidget(self.rotation_button)
        stage_actions.addWidget(self.stage_reconnect_button)
        self.autofocus_button = button("Autofocus", self.request_focus)
        self.autofocus_button.setToolTip("Click a feature to focus its ROI, or use the full frame. An accepted peak stays in focus.")
        stage_actions.addWidget(self.autofocus_button)
        stage_actions.addWidget(button("Go / save", self.direct_position))
        stage_actions.addWidget(button("Stop", self.stop_direct))
        layout.addLayout(stage_actions)
        self.stage_text = label("Reading stage position", muted=True, wrap=True)
        layout.addWidget(self.stage_text)

        frame, layout = panel("Optics")
        stack.addWidget(frame)
        self.active_objective = label("Objective unavailable", wrap=True)
        self.objective_selector = QComboBox()
        self.objective_selector.setAccessibleName("Objective")
        self.objective_selector.setPlaceholderText("Select objective")
        self.objective_selector.setEnabled(False)
        self.objective_selector.activated.connect(self.select_objective)
        layout.addWidget(self.active_objective)
        layout.addWidget(self.objective_selector)
        self.optics_text = label("Waiting for optical readback", muted=True, wrap=True)
        self.optics_text.setToolTip(
            "Measured optical settings. Choose an iris opening below in 20x or 50x brightfield."
        )
        layout.addWidget(self.optics_text)
        self.iris = QComboBox()
        self.iris.setAccessibleName("Iris opening in mm")
        self.iris.setPlaceholderText("Iris (mm)")
        self.iris.setEnabled(False)
        self.iris.activated.connect(self.select_iris)
        layout.addWidget(self.iris)

    def start(self):
        self.reconnect()
        self.stage = open_stage(self.context, self.args, self.evidence, default_z=True)
        self.timer.start(25)

    def set_status(self, state, detail=""):
        if state != self.state:
            background, color = {
                "Live": ("#173d35", "#94eed9"),
                "Paused": ("#41341d", "#f7d990"),
                "Stale": ("#41341d", "#f7d990"),
                "Stopped": ("#492a2b", "#ffb7b3"),
            }.get(state, ("#243744", "#d5e7f1"))
            self.state_label.setStyleSheet(
                f"background: {background}; color: {color}; border-radius: 8px; "
                "padding: 4px 10px; font-weight: 700;"
            )
            self.state_label.setText(state)
            self.state = state
        self.status.setText(detail)

    def stop_direct(self):
        if self.stage:
            self.stage.queued_jog = None
            self.stage.cancel.set()
            self.stage_text.setText("Cancel requested after current increment. Use controller stop for active travel.")

    focus_roi = None
    focus_pending = False
    focus_after_move = False

    def request_focus(self):
        if (not self.camera_live() or not self.stage or not self.stage.ready('direct')
                or self.stage.queued_jog or isinstance(self.stage.pending,tuple) or self.control_pending):
            self.message.setText("Wait for live preview and idle stage with fresh feedback.")
            return
        if self.args.xy_port.upper()!='COM7' or self.args.xy_baud!=9600:
            self.message.setText("Use the standard microscope stage port for autofocus.")
            return
        self.focus_roi = None
        if self.center is not None:
            x,y,right,bottom = roi_bounds(self.frame.pixels.shape,self.center,self.args.roi_size)
            self.focus_roi = (x,y,right-x,bottom-y)
        self.focus_pending = True
        self.reconnect()

    def focus_between_sessions(self):
        # Both controller workers must release their handles before acquiring the stack.
        from flakefinder.workflows.autofocus import focus_here, mosaic
        self.focus_pending = False
        self.timer.stop()
        self.stage_automatic_limits = self.stage.config.get("auto_limits")
        self.stage.close()
        self.stage = None
        try:
            if self.process.exitcode:
                raise RuntimeError("Preview failed to shut down cleanly. Reconnect first.")
            with mosaic.research.instruments(None,with_camera=True,with_xy=True) as owned:
                bounds = None if self.stage_automatic_limits else self.args.z_bounds
                report = focus_here(*owned[:4],z_bounds=bounds,
                                    metric=self.metric.currentText(),roi=self.focus_roi)
            self.evidence.log("Autofocus", **report)
            self.message.setText(f"Focus {report['final_um']:.2f} um, {report['frames']} frames, "
                                 f"{report['elapsed_s']:.1f} s. {report['flags']}")
        except Exception as exc:
            self.message.setText(f"Autofocus stopped. Check position. {exc}")
        finally:
            if self.stage_automatic_limits:
                self.args.z_bounds = None
            self.stage = open_stage(self.context, self.args, self.evidence, default_z=True)
            self.timer.start(25)

    def direct_position(self):
        from flakefinder.positioning import named, catalogue, snapshot, mounting
        actions = ["Absolute","Relative","Copy","Save","Update","Return","Return + autofocus","List","Rename","Delete","New mounting"]
        action, ok = QInputDialog.getItem(self, "Position", "Action", actions, 0, False)
        if not ok:
            return
        try:
            if action == "List":
                QMessageBox.information(self,"Positions",str(catalogue()))
                return
            if action in ("Rename","Delete","New mounting"):
                name, ok = QInputDialog.getText(self,action,"Sample name" if action=="New mounting" else "Position name")
                if not ok:
                    return
                if action=="New mounting":
                    mounting(name)
                elif action=="Rename":
                    new,ok=QInputDialog.getText(self,action,"New name")
                    if ok:
                        named(name,action='rename',new=new)
                else:
                    named(name,action='delete')
                return
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,"Position",str(exc))
            return
        if not self.stage or not self.stage.ready('direct'):
            QMessageBox.warning(self, "Position", "Wait for fresh stage feedback or reconnect.")
            return
        r = self.stage.latest
        if r['xy'] is None or r['z'] is None or r.get('rotation_native') is None:
            QMessageBox.warning(self, "Position", "Check XY, Z and rotation readbacks.")
            return
        pose = dict(x_mm=r['xy'][0], y_mm=r['xy'][1], z_um=r['z'],
                    rotation=r['rotation_native'], rotation_unit=r['rotary_dim_code'])
        if action == "Copy":
            QApplication.clipboard().setText(str(pose))
            return
        try:
            if action in ("Save", "Update", "Return", "Return + autofocus"):
                name, ok = QInputDialog.getText(self, action, "Position name")
                if not ok:
                    return
                if action in ("Save","Update"):
                    named(name,snapshot(r),action='update' if action=='Update' else None)
                    return
                only,ok=QInputDialog.getItem(self,"Return","Axes",["xyz","xy","z"],0,False)
                if not ok:
                    return
                request = dict(return_name=name,only=only)
            else:
                relative = action == "Relative"
                line, ok = QInputDialog.getText(self, action, "X, Y, Z (blank keeps axis). " +
                                                 ("Offsets in um" if relative else "mm, mm, um"))
                if not ok:
                    return
                x,y,z = line.split(',')
                axes = {k:float(v)/(1000 if relative and k!='z_um' else 1)
                        for k,v in zip(('x_mm','y_mm','z_um'),(x,y,z)) if v.strip()}
                if not axes:
                    raise ValueError("Enter at least one axis")
                request = dict(axes=axes,relative=relative)
            if not self.stage.queue_move('direct', request, self.camera_live()):
                raise ValueError("Wait for a live camera and idle stage with fresh feedback")
            self.focus_after_move = action == "Return + autofocus"
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Position", str(exc))

    def select_iris(self, index):
        reading = self.stage.latest
        mm = self.iris.itemData(index)
        self.iris.setCurrentIndex(-1)
        if mm is None or not reading or not self.stage.ready('iris'):
            self.message.setText("Wait for stable brightfield and XYZ feedback at 20x or 50x.")
            return
        pose = dict(stage_mm=reading['xy'],z_um=reading['z'],
                    stage_rotation_deg=reading['rotation_native'],
                    stage_rotation_unit_code=reading['rotary_dim_code'])
        folder = self.directory / f"iris-{time.monotonic_ns()}"
        if self.stage.queue_move('iris',(mm,pose,reading['objective_slot'],folder),self.camera_live()):
            self.iris.setEnabled(False)
            self.message.setText(f"Setting iris to {mm:g} mm")
        else:
            self.message.setText("Wait for an idle stage and live preview.")

    def request_rotation(self):
        if not self.camera_live() or self.stage.queued_jog or isinstance(self.stage.pending, tuple):
            return
        notice = self.stage.rotation_notice()
        if notice:
            QMessageBox.information(self, "Stage rotation", notice)
            return
        reading = self.stage.latest
        code = reading["rotary_dim_code"]
        position = reading["rotation_deg"] if code == 3 else reading["rotation_native"]
        units = "degrees" if code == 3 else "native Tango units"
        limits = self.stage.rotation_bounds()
        dialog = RotationDialog(self, position, units, limits)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            target = float(dialog.target.text())
            if not math.isfinite(target):
                raise ValueError
        except ValueError:
            self.message.setText(f"Enter one finite target in {units}.")
            return
        if abs(target-position) <= .02:
            self.message.setText("The target is already at the current position.")
            return
        if limits and not limits[0] <= target <= limits[1]:
            self.message.setText(f"Target is outside {limits[0]:g} to {limits[1]:g} {units}.")
            return
        expected = [*reading["xy"], position]
        if not self.stage.queue_move("rotation", (target, expected, reading["z"], code), self.camera_live()):
            self.message.setText("Rotation request expired. Check the current position and live preview.")

    def select_objective(self, index):
        if not self.camera_live() or not self.stage or not self.stage.ready("objective"):
            return
        latest = self.stage.latest
        target = self.objective_selector.itemData(index)
        if target in latest["objective_slots"] and target != latest["objective_slot"]:
            self.stage.select_objective(latest["objective_slot"], target, latest["z"], self.camera_live())

    def update_objective_controls(self, live):
        latest = self.stage.latest or {}
        slot, slots = latest.get("objective_slot"), latest.get("objective_slots", {})
        if slot in slots:
            self.active_objective.setText(f"Objective {slots[slot]:g}× (slot {slot})")
            if self.objective_slot is not None and self.objective_slot != slot:
                self.history.clear()
                self.graph.update()
            self.objective_slot = slot
        else:
            self.active_objective.setText("Objective unavailable")
        choices = dict(sorted(slots.items()))
        if choices != self.objective_choices:
            self.objective_choices = choices
            self.objective_selector.clear()
            for index, power in choices.items():
                self.objective_selector.addItem(f"{power:g}× (slot {index})", index)
        self.objective_selector.setCurrentIndex(self.objective_selector.findData(slot))
        ready = live and self.stage.ready("objective") and not (
            self.stage.queued_jog or isinstance(self.stage.pending, tuple)
        )
        self.objective_selector.setEnabled(ready)

    def apply_exposure(self):
        try:
            value = (None if self.exposure_mode.currentText() == "Auto"
                     else manual_exposure_us(float(self.exposure_ms.text())))
        except (ValueError, OverflowError):
            self.message.setText(f"Enter a manual exposure from {EXPOSURE_RANGE_MS}.")
            return
        if self.request_camera_control("exposure", value) and value is not None and self.match_brightness.isChecked():
            reading = self.stage.latest if self.stage else None
            if reading and self.stable_slot == reading.get("objective_slot"):
                self.save_exposure_for = reading["objective_slots"].get(self.stable_slot)

    def apply_gain(self):
        if not self.camera_live(allow_long=True):
            return
        code, accepted = QInputDialog.getInt(self, "Gain", "Nikon gain code",
                                             self.frame.metadata["gain"], 100, 6400)
        if accepted:
            self.request_camera_control("gain", code)

    def apply_white_balance(self):
        if not self.camera_live(allow_long=True):
            return
        red, _, blue = white_balance_codes(self.frame.metadata)
        red, accepted = QInputDialog.getInt(self, "White balance", "Red code", red, 0, 799)
        if not accepted:
            return
        blue, accepted = QInputDialog.getInt(self, "White balance", "Blue code", blue, 0, 799)
        if accepted:
            self.request_camera_control("manual_white_balance", (red, blue))

    def request_camera_control(self, action, value=None):
        if self.control_pending or not self.camera_live(allow_long=True):
            return False
        self.control_id += 1
        try:
            self.camera_controls.put_nowait((self.control_id, action, value))
        except queue.Full:
            return False
        self.control_pending = True
        self.save_exposure_for = None
        self.message.setText("Applying camera setting…")
        return True

    def configure_z(self):
        if not self.z_setup_available():
            return
        current = self.args.z_bounds
        readback = self.stage.snapshot()
        height = readback["z_um"] if readback else None
        if current is None and height is not None:
            magnification = readback.get("objective_magnification")
            half_range = 10. if magnification is not None and 5 <= magnification <= 50 else 2.
            current = (height-half_range, height+half_range)
        initial = "" if current is None else f"{current[0]:g} {current[1]:g}"
        value, accepted = QInputDialog.getText(
            self, "Z jog settings",
            "Enter minimum and maximum Z (µm).\n"
            "Confirm the bounds for the current sample and objective.",
            text=initial,
        )
        if not accepted or self.closing or not self.z_setup_available():
            return
        new_args = copy(self.args)
        try:
            lo, hi = map(float, value.split())
            new_args.z_bounds = [lo, hi]
            stage_options(new_args, default_z=True)
            from flakefinder.stage_settings import context, store
            r = self.stage.latest
            scope = context(self.stage.config,r['objective_slot'],r['rotation_native'],r['rotary_dim_code'])
            store(scope, new_args.z_bounds)
            self.set_z_slider_range(new_args)
        except ValueError as exc:
            self.message.setText(f"Z bounds not set: {exc}")
            return
        # Reload by measured slot and rotation on the next stage read.
        new_args.z_bounds = None
        self.args = new_args
        self.reconnect_stage()

    def configure_z_slider(self):
        bounds = self.args.z_bounds
        if not bounds or not self.z_setup_available() or self.closing:
            return
        pose = self.stage.snapshot()
        height = pose.get("z_um") if pose else None
        if height is None:
            return
        lo, hi = bounds
        suggested = (max(lo, height - 10), min(hi, height + 10))
        if self.z_slider_bounds:
            suggested = self.z_slider_bounds
        elif suggested[0] >= suggested[1]:
            suggested = bounds
        value, accepted = QInputDialog.getText(
            self, "Z slider range",
            "Enter a slider range in µm, or leave blank for the full Z bounds.",
            text=f"{suggested[0]:g} {suggested[1]:g}",
        )
        if not accepted or self.closing or not self.z_setup_available():
            return
        try:
            slider_bounds = None
            if value.strip():
                minimum, maximum = map(float, value.split())
                if not lo <= minimum < maximum <= hi:
                    raise ValueError(f"Enter an increasing range within {lo:g} to {hi:g} µm")
                slider_bounds = (minimum, maximum)
            self.set_z_slider_range(self.args, slider_bounds)
        except ValueError as exc:
            self.message.setText(f"Z slider range not set: {exc}")

    def reconnect_stage(self):
        if self.closing or not self.z_setup_available():
            return
        self.stage.close()
        self.last_z_move = None
        self.stage = open_stage(self.context, self.args, self.evidence, default_z=True)
        self.message.setText("Reading Nikon and Tango positions.")

    def set_z_slider_range(self, args, slider_bounds=None):
        lo, hi = slider_bounds or args.z_bounds or (0, 1)
        scale = NIKON_Z_UNITS_PER_UM if args.z_bounds else 1
        count = (hi-lo)*scale
        if not 0 <= count <= 2_147_483_647:
            raise ValueError("Z bounds exceed the slider range at the configured command scale")
        self.z_slider_bounds = slider_bounds
        self.z_origin, self.z_scale = lo, scale
        self.z_drag_start = None
        self.z_slider.setEnabled(False)
        self.z_slider.setRange(0, math.floor(count + 1e-9))

    def z_setup_available(self):
        stage = self.stage
        return bool(stage and not stage.queued_jog and not isinstance(stage.pending, tuple)
                    and not (stage.latest and stage.latest["motion_fault"]))

    def begin_z_drag(self):
        self.z_drag_start = self.z_slider.value() if self.z_slider.isEnabled() else None

    def update_z_label(self, value):
        target = self.z_origin + value / self.z_scale
        actual = self.stage.latest.get("z")
        change = f" ({target - actual:+.3f} µm)" if actual is not None else ""
        self.z_label.setText(f"Z target  {target:.3f} µm{change}")

    def commit_z_drag(self, value):
        start, self.z_drag_start = self.z_drag_start, None
        if start is None or start == value or not self.camera_live() or not self.stage.ready("z"):
            return
        lo, hi = self.args.z_bounds
        target = min(hi, max(lo, self.z_origin+value/self.z_scale))
        if abs(target-self.stage.latest["z"]) >= .5/self.z_scale:
            self.stage.jog_to_z(target, self.camera_live())

    def camera_live(self, *, allow_long=False):
        exposure = self.frame.metadata["exposure_us"] if allow_long and self.frame is not None else 0
        return (self.frame is not None and not (self.paused or self.closing or self.restarting)
                and self.process.is_alive() and preview_ready(self.statistics, exposure))

    def reconnect(self):
        if self.closing or self.restarting:
            return
        if self.process is not None and self.process.is_alive():
            self.restarting = True
            self.restart_started = time.monotonic()
            self.stop.set()
            self.reconnect_button.setEnabled(False)
            self.set_status("Reconnecting", "Waiting for camera session to close")
            return
        if self.process is not None:
            self.process.join(0)
            self.process.close()
            self.process = None
        self.session += 1
        self.session_dir = self.directory/f"camera_{self.session:02d}"
        self.slot = LatestFrame(self.context)
        self.stop = self.context.Event()
        self.last_sequence = 0
        self.error_seen = self.paused = False
        self.frame = self.display_frame = None
        self.history.clear()
        self.graph.update()
        self.render()
        self.display_times.clear()
        self.focus_text.setText("Focus score pending")
        self.information.setText("Waiting for image metadata")
        self.telemetry.clear()
        self.save_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.pause_button.setText("Pause preview")
        self.reconnect_button.setEnabled(True)
        self.set_status("Opening", "Connecting to camera")
        self.open_started = time.monotonic()
        if self.camera_controls is not None:
            self.camera_controls.close()
        self.camera_controls = self.context.Queue(maxsize=1)
        self.control_pending = False
        self.save_exposure_for = None
        process = self.context.Process(
            target=acquire, args=(self.slot, self.stop, camera_options(self.args), self.session_dir,
                                  self.camera_controls)
        )
        process.start()
        self.process = process
        self.evidence.log("Live camera process started", session=self.session, pid=process.pid)

    def reset_focus(self):
        self.history.clear()
        if self.frame is not None:
            self.measure()
        self.graph.update()

    def pause_shortcut(self):
        if QApplication.focusWidget() is not self.exposure_ms:
            self.toggle_pause()

    def toggle_pause(self):
        if self.frame is None or self.closing or self.restarting:
            return
        self.paused = not self.paused
        self.z_drag_start = None
        self.pause_button.setText("Resume preview" if self.paused else "Pause preview")
        self.message.setText("Preview paused. Save captures the displayed frame." if self.paused
                             else "Live preview resumed.")
        self.display_times.clear()

    def measure(self):
        x0, y0, x1, y1 = roi_bounds(self.frame.pixels.shape, self.center, self.args.roi_size)
        roi = self.frame.pixels[y0:y1, x0:x1]
        metric = self.metric.currentText()
        value = score(roi, metric)
        self.history.append(value)
        saturated = float(np.mean(roi == np.iinfo(roi.dtype).max))*100
        self.focus_text.setText(
            f"{metric.capitalize()}  {value:,.2f}   ·   ROI {x1-x0} × {y1-y0} px   ·   Saturated {saturated:.2f}%"
        )
        self.graph.update()

    def render(self):
        pixels = None if self.frame is None else self.display_frame.pixels
        bounds = None if pixels is None else roi_bounds(pixels.shape, self.center, self.args.roi_size)
        self.preview.set_frame(pixels, bounds, self.zoom.isChecked())

    def load_contrast_preset(self):
        from flakefinder.imaging.display_contrast import display_table
        name, _ = QFileDialog.getOpenFileName(self,"Load display-only contrast preset","","JSON (*.json)")
        if not name:
            return
        try:
            self.preview.loaded_table = display_table(json.loads(Path(name).read_bytes()))
        except (OSError,ValueError,TypeError,KeyError) as exc:
            self.message.setText(f"Could not load contrast preset: {exc}")
            return
        if self.preview_color.count()==2:
            self.preview_color.addItem("Loaded substrate-relative contrast")
        self.preview_color.setCurrentIndex(2)
        self.preview.set_preview_color(2)

    def select_roi(self, x, y):
        self.center = (x, y)
        self.reset_focus()
        self.render()

    def record_cross_grid(self):
        pose = self.stage.snapshot() if self.stage else None
        bounds = self.args.z_bounds
        if (not pose or not bounds or pose.get("objective_magnification") != 50
                or pose.get("optics",{}).get("observation_mode") != 1 or pose.get("rotary_dim_code") not in (2,3)
                or pose.get("xy_native") is None or pose.get("z_um") is None
                or not bounds[0] <= pose["z_um"] <= bounds[1]):
            self.message.setText("Center a cross at 50× brightfield with verified Z clearance and a fresh stage readback.")
            return
        labels = {"Origin cross":"origin", "Far cross in same row":"column", "Far cross in same column":"row"}
        label, accepted = QInputDialog.getItem(self,"Teach interior cross grid","Centered cross",list(labels),0,False)
        if not accepted:
            return
        path = self.directory/"interior-grid.json"
        grid = json.loads(path.read_bytes()) if path.is_file() else {}
        rotation = [pose["rotation_native"],pose["rotary_dim_code"]]
        if grid and (grid["rotation"] != rotation or grid["z_bounds_um"] != list(bounds)):
            self.message.setText("Rotation or clearance changed. Teach all three crosses in a fresh viewer session.")
            return
        grid.update(rotation=rotation,z_bounds_um=list(bounds))
        grid[labels[label]] = dict(xy_mm=pose["xy_native"],z_um=pose["z_um"])
        write_json(path,grid)
        self.message.setText(f"Recorded {label}. Grid file: {path}")

    def record_perimeter(self):
        pose = self.stage.snapshot() if self.stage else None
        bounds = self.args.z_bounds
        if (self.frame is None or self.paused or pose is None or not bounds or pose.get("z_um") is None
                or not bounds[0] <= pose["z_um"] <= bounds[1] or pose.get("xy_native") is None
                or pose.get("objective_magnification") != 50 or pose.get("optics",{}).get("observation_mode") != 1
                or pose.get("rotary_dim_code") not in (2,3) or pose.get("rotation_native") is None):
            self.message.setText("Use live 50× brightfield with verified Z clearance and a fresh stage readback.")
            return
        frame = self.frame
        path = self.directory/"surface-survey.json"
        survey = json.loads(path.read_bytes()) if path.is_file() else None
        side, accepted = QInputDialog.getItem(self, "Perimeter point", "Edge side", ["left","right","top","bottom"], 0, False)
        if not accepted:
            return
        if survey is None:
            mounting, accepted = QInputDialog.getText(self, "Surface survey", "Physical mounting ID or specimen label")
            if not accepted or not mounting.strip():
                return
            survey = dict(method="perimeter", mounting_label=mounting.strip(), points=[], z_bounds_um=list(bounds),
                          stage_rotation_deg=pose["rotation_native"], stage_rotation_unit_code=pose["rotary_dim_code"])
        if (survey["stage_rotation_unit_code"] != pose["rotary_dim_code"] or
                abs(survey["stage_rotation_deg"]-pose["rotation_native"]) > .02 or survey["z_bounds_um"] != list(bounds)):
            self.message.setText("Rotation or Z clearance differs from the saved survey. Start a new viewer survey.")
            return
        from uuid import uuid4
        image = f"perimeter-{side}-{uuid4().hex[:8]}.tif"
        entry = dict(side=side,xy_mm=pose["xy_native"],z_um=pose["z_um"],stage=pose,
                     image=image,timestamp=datetime.now().astimezone().isoformat())
        try:
            write_tiff(self.directory/image, frame.pixels, dict(camera=frame.metadata, point=entry), zstd_level=1)
            survey["points"].append(entry)
            write_json(path,survey)
        except (OSError,ValueError) as exc:
            self.message.setText(f"Surface point save failed: {exc}")
            return
        self.message.setText(f"Recorded {side} point {len(survey['points'])}. Survey: {path}")

    def review_perimeter(self):
        path = self.directory/"surface-survey.json"
        if not path.is_file():
            self.message.setText("No perimeter points recorded in this viewer session.")
            return
        survey = json.loads(path.read_bytes())
        labels = [f"{i+1}: {p['side']} at {p['xy_mm']}, Z {p['z_um']:.2f} µm"
                  for i,p in enumerate(survey["points"])]
        if not labels:
            return
        chosen, accepted = QInputDialog.getItem(self, "Review perimeter", "Select a point to remove from the fit, or Cancel", labels, 0, False)
        if accepted:
            point = survey["points"].pop(labels.index(chosen))
            survey.setdefault("removed_points", []).append(point)
            write_json(path,survey)
            self.message.setText("Point removed from the survey. Its native image is preserved.")

    def snapshot(self):
        if self.frame is None or self.closing or self.restarting or self.save_thread is not None:
            return
        self.snapshot_number += 1
        path = self.directory/f"snapshot_{self.snapshot_number:04d}.png"
        frame = self.frame
        display = self.display_frame
        context = {"paused": self.paused, "metric": self.metric.currentText(),
                   "preview_rotation_deg": self.preview.angle,
                   "roi_xyxy": roi_bounds(frame.pixels.shape, self.center, self.args.roi_size),
                   "saved_at": datetime.now().astimezone().isoformat()}
        if self.stage:
            context["stage_at_snapshot_request"] = self.stage.snapshot()
        self.save_button.setEnabled(False)
        self.message.setText("Saving full-resolution PNG…")

        def save():
            try:
                result = {"ok": True, **save_snapshot(path, frame, context, display=display)}
            except Exception as exc:
                result = {"ok": False, "error": error_detail(exc)}
            self.save_results.put(result)

        self.save_thread = threading.Thread(target=save, name="viewer-snapshot")
        self.save_thread.start()

    def collect_snapshot(self):
        try:
            saved = self.save_results.get_nowait()
        except queue.Empty:
            return
        self.save_thread = None
        self.evidence.log("SNAPSHOT RESULT", **saved)
        self.saved_count += int(saved["ok"])
        self.had_error |= not saved["ok"]
        self.message.setText("Raw saved. Preview failed: "+saved["display_error"] if "display_error" in saved else
                             f"Saved in {saved['write_s']:.3f} s to {saved['path']}" if saved["ok"]
                             else "Snapshot failed: "+saved["error"]["message"])

    def update_frame_status(self, now, alive):
        if self.frame is not None:
            m, s = self.frame.metadata, self.statistics
            age = max(0, now-s["published_monotonic_s"])
            displayed = recent_fps(self.display_times, time.monotonic())
            state = "Paused" if self.paused else "Stale" if age >= exposure_timeout(2, m["exposure_us"]) else "Live"
            if alive and not (self.closing or self.restarting):
                self.set_status(state, f"Frame {m['frame_number']}  ·  Age {age:.2f} s"+stability_text(s))
            self.information.setText(
                f"{m['width']} × {m['height']}  {m['color_format']}   ·   "
                f"Flat field: {self.display_frame.status}   |   Exposure {exposure_label(m)}   ·   Gain code {m['gain']}"
                f"   ·   WB {('/'.join(map(str, white_balance_codes(m))) if m.get('sdk_image_info_hex') else 'unavailable')}"
            )
            self.telemetry.setText(
                f"Camera {s['fps']:.1f} fps   ·   Display {displayed:.1f} fps   ·   "
                f"Skipped {s['skipped']}   ·   Recovered errors {s['recovered_errors']}"
            )
        last_publish = self.slot.heartbeat.value or self.open_started
        if alive and not (self.closing or self.restarting) and now-last_publish > camera_wait(self.args.timeout, self.frame, self.control_pending)+3:
            self.set_status("Stale", "Camera unresponsive. Reconnect or close the viewer.")
        if not alive and not self.error_seen:
            self.error_seen = True
            path = self.session_dir/"result.json"
            result = json.loads(path.read_text()) if path.exists() else {
                "status": "failed", "error": {"message": f"Camera process ended with code {self.process.exitcode}"}
            }
            self.had_error |= result["status"] != "complete"
            self.evidence.log("CAMERA PROCESS ENDED", result=result)
            reason = result.get("error", {}).get("message", result["status"])
            self.message.setText(f"Camera stopped: {reason}. See the camera log or click Reconnect.")
        if not alive and not (self.closing or self.restarting):
            self.set_status("Stopped", "Displayed frame is stale" if self.frame is not None else "Camera unavailable")

    def match_switch_exposure(self, move, reading):
        if (not self.match_brightness.isChecked() or not self.camera_live()
                or self.control_pending or self.frame is None or move.get("axis") != "objective"
                or "error" in move or move.get("target") != reading.get("objective_slot")
                or move.get("actual") != move.get("target")):
            return
        slots = reading["objective_slots"]
        target = slots.get(move["target"])
        value = self.exposure_presets.get(target)
        if value is None:
            value = matched_objective_exposure(slots.get(move.get("start")), target, self.frame.metadata)
        if value is None:
            self.message.setText("Set a manual exposure and click Apply to remember it for this objective.")
            return
        self.request_camera_control("exposure", value)

    def observe_objective(self, reading):
        slot = reading.get("objective_slot")
        if slot not in reading.get("objective_slots", {}) or reading.get("motion_fault"):
            self.observed_slot = self.pending_switch = None
            return
        move = reading.get("move") or {}
        if move.get("axis") == "objective" and move.get("actual") == move.get("target") == slot:
            self.stable_slot = slot
            self.pending_switch = move
        elif self.observed_slot == slot and self.stable_slot != slot:
            if self.stable_slot is not None:
                self.pending_switch = dict(axis="objective", start=self.stable_slot, target=slot, actual=slot)
            self.stable_slot = slot
        self.observed_slot = slot

    def update_stage(self, live):
        previous = self.stage.latest
        self.stage_text.setText(self.stage.tick(live, show_position=False))
        current = self.stage.latest
        if current is not previous and current:
            if getattr(self.stage,"config",{}).get('auto_limits') is True and current.get('active_bounds') != self.args.z_bounds:
                self.args.z_bounds = current.get('active_bounds')
                self.stage.config['z_bounds'] = self.args.z_bounds
                self.set_z_slider_range(self.args)
            self.observe_objective(current)
            move = current.get("move")
            if move and move["axis"]=="iris":
                if move.get('error'):
                    self.message.setText(f"Iris stopped: {move['error']}")
                else:
                    self.reset_focus()
                    self.message.setText(f"Iris verified at {move['actual']:g} mm")
            if move and move["axis"]=="direct" and self.focus_after_move is True:
                self.focus_after_move = False
                if move.get("actual") and not move.get("error") and not current.get('motion_fault'):
                    self.request_focus()
            if move and move["axis"] in ("z", "z_target"):
                self.last_z_move = move
        self.update_position_readback(current or {})
        if (self.pending_switch and current and live and not self.control_pending
                and current.get("objective_slot") == self.pending_switch["target"]
                and not (self.stage.queued_jog or isinstance(self.stage.pending, tuple))):
            self.match_switch_exposure(self.pending_switch, current)
            self.pending_switch = None
        stage_idle = self.z_setup_available()
        self.stage_reconnect_button.setEnabled(stage_idle)
        self.z_setup_button.setEnabled(stage_idle and self.stage.latest is not None
                                       and self.stage.latest["z"] is not None)
        self.z_slider_setup_button.setEnabled(self.z_setup_button.isEnabled() and bool(self.args.z_bounds))
        if self.objective_selector is not None:
            self.update_objective_controls(live)
        idle = not (self.stage.queued_jog or isinstance(self.stage.pending, tuple))
        notice = self.stage.rotation_notice()
        self.rotation_button.setEnabled(live and idle)
        self.rotation_button.setText("Rotation status…" if notice else "Rotate stage…")
        self.rotation_button.setToolTip(notice or "Set a rotary target with the dial or numeric entry")
        for axis, control in self.jog_buttons:
            control.setEnabled(live and idle and self.stage.ready(axis))
        ready = live and idle and self.stage.ready("z")
        if ready and self.z_slider_bounds:
            lo, hi = self.z_slider_bounds
            ready = lo <= self.stage.latest["z"] <= hi
        if not ready:
            self.z_drag_start = None
        self.z_slider.setEnabled(ready)
        if ready and self.z_drag_start is None:
            value = round((self.stage.latest["z"]-self.z_origin)*self.z_scale)
            self.z_slider.setValue(max(self.z_slider.minimum(), min(self.z_slider.maximum(), value)))
        self.update_z_feedback(live, current or {})

    def update_position_readback(self, reading):
        xy = reading.get("xy")
        z = reading.get("z")
        angle = reading.get("rotation_deg")
        native = reading.get("rotation_native")
        r_text = f"{angle:.3f}°" if angle is not None else f"{native:.3f} native" if native is not None else "—"
        values = (
            f"{xy[0]:.4f}" if xy is not None else "—",
            f"{xy[1]:.4f}" if xy is not None else "—",
            f"{z:.3f}" if z is not None else "—",
            r_text,
        )
        for field, value in zip(self.coordinates.values(), values):
            field.setText(value)
        optics = reading.get("optics")
        if optics:
            mode = {1: "Brightfield", 2: "Darkfield"}.get(optics["observation_mode"], "Mode unknown")
            text = f'{mode}  ·  {optics["aperture_mm"]:g} mm aperture  ·  Cassette {optics["cassette_position"]}'
        else:
            text = "Mode and aperture readback unavailable"
        self.optics_text.setText(text)
        limits = reading.get('iris_limits')
        if limits and limits != getattr(self,'iris_limits',None):
            self.iris_limits = limits
            self.iris.clear()
            for code in range(round(10*limits[0]),round(10*limits[1])+1):
                self.iris.addItem(f"{code/10:.1f} mm",code/10)
        if optics:
            self.iris.setCurrentIndex(self.iris.findData(optics['aperture_mm']))
        self.iris.setEnabled(bool(limits and self.stage.ready('iris') and self.camera_live()
                                  and not self.stage.queued_jog and not isinstance(self.stage.pending,tuple)))

    def update_z_feedback(self, live, reading):
        bounds = self.args.z_bounds
        if bounds:
            text = f"Z bounds {bounds[0]:g} to {bounds[1]:g} µm  ·  Step {self.args.z_step_um:g} µm"
            if self.z_slider_bounds:
                lo, hi = self.z_slider_bounds
                text += f"  ·  Slider {lo:g} to {hi:g} µm"
        else:
            text = "Set the Z bounds to enable focus movement."
        self.z_range.setText(text)
        if self.z_drag_start is not None:
            return
        action = self.stage.queued_jog or self.stage.pending
        if isinstance(action, tuple) and action[0] == "z_target":
            text = f"Moving to {action[1]:.3f} µm"
        elif isinstance(action, tuple) and action[0] == "z":
            text = "Z jog in progress"
        elif reading.get("z") is None:
            text = "Waiting for Nikon Z"
        elif reading.get("motion_fault"):
            text = "Z locked after a stage fault"
        elif bounds and not bounds[0] <= reading["z"] <= bounds[1]:
            text = "Current Z is outside the configured bounds"
        elif not live:
            text = "Z movement requires a live preview"
        elif self.last_z_move and "actual" in self.last_z_move:
            move = self.last_z_move
            text = f'Last move  {move["target"]:.3f} → {move["actual"]:.3f} µm (measured)'
        elif self.z_slider_bounds and not lo <= reading["z"] <= hi:
            text = "Current Z is outside the slider range. Adjust the range or jog Z."
        elif bounds and self.stage.ready("z"):
            text = "Drag to set target Z"
        else:
            text = "No Z move pending"
        self.z_label.setText(text)

    def tick(self):
        tick_started = time.perf_counter()
        now = time.monotonic()
        if not (self.paused or self.closing or self.restarting):
            update = self.slot.read(self.last_sequence)
            if update is not None:
                self.last_sequence, self.frame, self.statistics = update
                reply = self.statistics.get("control_result")
                if self.control_pending and reply and reply["id"] == self.control_id:
                    self.control_pending = False
                    self.message.setText(reply["message"])
                    self.history.clear()
                    if "verified_exposure_us" in reply:
                        value = reply["verified_exposure_us"]
                        self.exposure_mode.setCurrentText("Auto" if value is None else "Manual")
                        if value is not None:
                            self.exposure_ms.setText(f"{value/1000:g}")
                            if self.save_exposure_for is not None:
                                self.exposure_presets[self.save_exposure_for] = value
                                self.message.setText(f"Verified {value/1000:g} ms and remembered it for {self.save_exposure_for:g}×.")
                    self.save_exposure_for = None
                self.display_frame = viewer_display(self.frame, self.stage, self.flat_display, self.args)
                self.measure()
                self.render()
                self.display_times.append(time.monotonic())
        self.collect_snapshot()
        alive = self.process.is_alive()
        self.update_frame_status(now, alive)
        live = self.camera_live()
        controls_ready = self.camera_live(allow_long=True) and not self.control_pending
        self.exposure_button.setEnabled(controls_ready)
        self.white_button.setEnabled(controls_ready)
        self.gain_button.setEnabled(controls_ready)
        self.manual_white_button.setEnabled(controls_ready)
        self.pause_button.setEnabled(self.frame is not None and not (self.closing or self.restarting))
        self.save_button.setEnabled(self.pause_button.isEnabled() and self.save_thread is None)
        if self.stage and not self.closing:
            self.update_stage(live)
        if self.restarting and not self.closing:
            alive = self.stop_overdue_camera(alive, now, self.restart_started)
            if not alive:
                self.restarting = False
                if self.focus_pending:
                    self.focus_between_sessions()
                self.reconnect()
            else:
                self.set_status("Reconnecting", "Waiting for camera session to close")
        if self.closing:
            alive = self.stop_overdue_camera(alive, now, self.close_started)
            if not alive and self.save_thread is None:
                self.timer.stop()
                super().close()
                return
            self.set_status("Closing", "Finishing PNG write" if self.save_thread is not None else "Closing camera")
        spent_ms = round((time.perf_counter()-tick_started)*1000)
        self.timer.start(max(1, 25-spent_ms))

    def stop_overdue_camera(self, alive, now, started):
        if alive and now-started > camera_wait(2, self.frame, self.control_pending):
            self.evidence.log("Forced camera process termination; SDK cleanup could not finish")
            self.had_error = True
            self.process.terminate()
            self.process.join(.1)
            return self.process.is_alive()
        return alive

    def closeEvent(self, event):
        if self.process is None or (self.closing and not self.process.is_alive() and self.save_thread is None):
            event.accept()
            return
        event.ignore()
        if not self.closing:
            self.closing = True
            self.close_started = time.monotonic()
            self.stop.set()
            self.setEnabled(False)

    def callback_error(self, kind, exc, tb):
        detail = error_detail(exc)
        detail["traceback"] = "".join(traceback.format_exception(kind, exc, tb))
        self.evidence.log("VIEWER UI FAILED", error=detail)
        self.had_error = True
        QApplication.quit()

    def shutdown(self):
        self.timer.stop()
        if self.stop is not None:
            self.stop.set()
        if self.stage:
            self.stage.close()
        if self.process is not None:
            self.process.join(camera_wait(2, self.frame, self.control_pending))
            if self.process.is_alive():
                self.had_error = True
                self.process.terminate()
                self.process.join(1)
            self.process.close()
        if self.camera_controls is not None:
            self.camera_controls.close()
        if self.save_thread is not None:
            self.save_thread.join()
            self.collect_snapshot()


def run(args, app):
    from flakefinder.ownership import reservation
    with reservation():
        return _run(args, app)


def _run(args, app):
    output = args.output or local_run_path("viewer", getattr(args, "output_root", None))
    directory = new_run_directory(output).resolve()
    print(f"Live viewer output: {directory}\nClose NIS and other camera tests first. No images are saved automatically.",
          flush=True)
    viewer = Viewer(args, directory)
    old_hook = sys.excepthook
    try:
        sys.excepthook = viewer.callback_error
        viewer.start()
        viewer.show()
        app.exec()
    except BaseException:
        viewer.had_error = True
        raise
    finally:
        sys.excepthook = old_hook
        viewer.shutdown()
        write_json(directory/"viewer.json", {
            "status": "needs_review" if viewer.had_error else "complete",
            "camera_sessions": viewer.session, "requested_snapshots": viewer.snapshot_number,
            "completed_snapshots": viewer.saved_count, "automatic_image_saving": False,
        })
    return 2 if viewer.had_error else 0
