"""Opt-in bounded movement through the installed Nikon and Tango interfaces."""

import math
import re
import time
import warnings
from types import SimpleNamespace

import numpy as np

from flakefinder.trace import active_trace, span


def wait_at(read, target, tolerance, timeout, settle):
    """Require readback inside tolerance continuously for the settling time."""
    deadline, stable_since = time.monotonic()+timeout, None
    target = np.asarray(target, float)
    trace = active_trace.get()
    hit = False
    while time.monotonic() < deadline:
        with span("motion.poll_read") as timing:
            actual = np.asarray(read(), float)
            timing["readback"] = actual.tolist() if trace else None
        if actual.shape != target.shape or not np.isfinite(actual).all():
            raise RuntimeError("Invalid position readback")
        if np.max(abs(actual-target)) <= tolerance:
            if trace and not hit:
                trace.mark("motion.first_in_tolerance", target=target.tolist(), readback=actual.tolist())
                hit = True
            stable_since = stable_since if stable_since is not None else time.monotonic()
            if time.monotonic()-stable_since >= settle:
                if trace:
                    trace.mark("motion.confirmed_in_tolerance", required_dwell_s=settle,
                               target=target.tolist(), readback=actual.tolist())
                return actual.tolist()
        else:
            stable_since = None
        with span("motion.poll_sleep"):
            time.sleep(0.02)
    raise TimeoutError(f"Motion did not settle at {target.tolist()}")


class NikonZ:
    def __init__(self, settings, allow_motion=False, drive=None):
        self.settings, self.allow_motion = settings, allow_motion
        self.drive, self.owner, self.com = drive, None, None
        self.native = None
        self.uncertain = False

    def __enter__(self):
        if self.drive is None:
            import pythoncom
            from flakefinder.hardware.z_diagnostics import open_owner
            self.com = pythoncom
            self.com.CoInitialize()
            try:
                self.owner = open_owner(self.settings.z_backend)
                self.drive = self.owner.ZDrive
            except BaseException:
                self.com.CoUninitialize()
                self.com = None
                raise
        try:
            # Nikon EnumStatus: True=1, False=0, Unknown=-1. Unknown is truthy
            # in Python and must never be mistaken for a mounted controller.
            from flakefinder.hardware.z_diagnostics import read_property
            mounted = read_property(self.drive,"IsMounted")
            if mounted != 1:
                raise RuntimeError(f"Nikon Z drive is not confirmed mounted: raw IsMounted={mounted!r}, "
                                   f"backend={self.settings.z_backend}. Run lab-check --only z for "
                                   "Position readback, available devices, connection states and full COM errors.")
            from flakefinder.workflows.focus_experiment import verify_z_readback_unit
            verify_z_readback_unit(self.drive)
            if self.owner is not None and self.allow_motion:
                from flakefinder.hardware.nikon_dispatch import FocusDispatch
                self.native = FocusDispatch(self.drive)
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def status(self):
        values = {}
        for name in ("IsMounted", "Position", "Unit", "ValuePerUnit", "LowerLimit", "UpperLimit",
                     "SoftwareLowerLimit", "SoftwareUpperLimit", "Tolerance", "Speed"):
            from flakefinder.hardware.z_diagnostics import read_property
            try:
                values[name] = read_property(self.drive, name)
            except Exception as exc:
                values[name] = {"error":str(exc),"type":type(exc).__name__}
        values["configured_relative_command_units_per_um"] = self.settings.z_units_per_um
        values["configured_units_per_um"] = self.settings.z_units_per_um
        return values

    def position_um(self):
        return self.relative().position()

    def relative(self):
        from flakefinder.workflows.focus_experiment import RelativeZ
        settings = self.settings
        return RelativeZ(self.drive, SimpleNamespace(
            z_min=settings.z_min_um, z_max=settings.z_max_um,
            command_units_per_um=settings.z_units_per_um, tolerance=settings.z_tolerance_um,
            settle=settings.settle_s, timeout=settings.timeout_s), native=self.native)

    def check_target(self, z):
        self.settings.validate()
        if not math.isfinite(z) or not self.settings.z_min_um <= z <= self.settings.z_max_um:
            raise ValueError(f"Z target {z} outside configured travel limits")
        # Sweep planning uses the tick grid to reject duplicate or illegal heights.
        scale = self.settings.z_units_per_um
        tick = round(z*scale)
        quantized = tick/scale
        if not self.settings.z_min_um <= quantized <= self.settings.z_max_um:
            raise ValueError("Quantized Z target outside configured travel limits")
        return tick, quantized

    def move_um(self, z):
        if not self.allow_motion:
            raise PermissionError("Movement requires --allow-motion")
        if self.uncertain:
            raise RuntimeError("Previous Z movement is uncertain; inspect the instrument before another move")
        self.check_target(z)
        relative = self.relative()
        try:
            return relative.move(z)
        except BaseException:
            self.uncertain = relative.uncertain
            if self.uncertain:
                try:
                    relative.abort()
                except Exception as exc:
                    warnings.warn(f"Z abort failed: {exc}", RuntimeWarning)
            raise

    def abort(self):
        self.relative().abort()

    def __exit__(self, exc_type, exc, traceback):
        self.drive = self.owner = None
        self.native = None
        if self.com:
            self.com.CoUninitialize()
            self.com = None


def verify_tango_port(port):
    from serial.tools.list_ports import comports
    if not any(p.device.casefold() == port.casefold() and
               'tango' in ((p.description or '')+(p.hwid or '')).casefold() for p in comports()):
        raise RuntimeError('Selected port does not identify as Tango USB')


class TangoXY:
    """Existing Tango commands: ?pos readback and moa x y absolute move.

    No guessed stop command is sent. On an XY timeout the run stops issuing
    commands; the operator must use the controller stop if motion continues.
    """

    def __init__(self, settings, allow_motion=False, serial_port=None):
        self.settings, self.allow_motion = settings, allow_motion
        self.serial = serial_port

    def __enter__(self):
        if self.serial is None:
            import serial
            from flakefinder.ownership import join
            join()
            self.serial = serial.Serial(self.settings.xy_port, self.settings.xy_baud,
                                        timeout=1, write_timeout=1)
        return self

    def position_native(self):
        return self.axes_native()[:2]

    def axes_native(self, count=2):
        self.serial.reset_input_buffer()
        self.serial.write(b"?pos\r\n")
        reply = self.serial.read_until(b"\r")
        # Tango autostatus can send a successful move completion ahead of ?pos.
        # Wait for the outstanding query's reply without sending another command.
        if re.fullmatch(rb"[@J]{2}[@J-]{2}\.\r", reply.lstrip(b"\n")):
            reply = self.serial.read_until(b"\r")
        response = reply.decode("ascii").strip()
        parts = response.split()
        if not reply.endswith(b"\r") or len(parts) < count:
            raise RuntimeError(f"Invalid Tango position response: {response!r}")
        try:
            position = [float(part) for part in parts[:count]]
        except ValueError:
            raise RuntimeError(f"Invalid Tango position response: {response!r}") from None
        if not np.isfinite(position).all():
            raise RuntimeError("Nonfinite Tango position")
        from flakefinder.telemetry import observed
        observed('tango_native_position',position)
        return position

    def rotation_deg(self):
        return self.rotation_position()[2]

    def rotation_position(self):
        if self.rotation_unit_code() != 3:
            raise RuntimeError("Tango axis 3 did not report degree units (dim 3)")
        return self.axes_native(3)

    def _read_status_reply(self, command):
        """Issue only one of the documented read-only status queries."""
        if command not in (b"?version", b"?dim", b"?statusaxis"):
            raise ValueError("Unsupported status query")
        self.serial.reset_input_buffer()
        self.serial.write(command+b"\r\n")
        raw = self.serial.read_until(b"\r")
        if raw.endswith(b"\r") and re.fullmatch(rb"[@J]{2}[@J-]{2}\.\r", raw.lstrip(b"\n")):
            raw = self.serial.read_until(b"\r")
        if not raw.endswith(b"\r") or not raw.strip():
            raise RuntimeError(f"Incomplete Tango status reply to {command!r}")
        return raw.decode("ascii").strip()

    def axis_unit_codes(self):
        units = self._read_status_reply(b"?dim").split()
        if len(units) < 3 or not all(unit.isascii() and unit.isdigit() for unit in units):
            raise RuntimeError(f"Invalid Tango unit response: {units!r}")
        return [int(unit) for unit in units]

    def rotation_unit_code(self):
        units = self.axis_unit_codes()
        if any(unit not in (2, 9) for unit in units[:2]):
            raise RuntimeError("Tango XY did not report millimetre units")
        return units[2]

    def status_snapshot(self):
        """Record native units and readbacks even when the rotary scale is unknown."""
        identity = self._read_status_reply(b"?version")
        if not re.match(r"^TANGO[-\w]*,\s*Version\s+\d",identity,re.IGNORECASE):
            raise RuntimeError(f"Unexpected Tango version reply: {identity!r}")
        units = self.axis_unit_codes()
        state = self._read_status_reply(b"?statusaxis")
        position = self.axes_native(3)
        return dict(controller_version_reply=identity, axis_unit_codes=units, axis_state_reply=state,
                    xyz_native=position, rotary_interpretation="degrees" if units[2]==3 else "controller native")

    def rotation_status(self):
        self.serial.reset_input_buffer()
        self.serial.write(b"?statusaxis\r\n")
        status = self.serial.read_until(b"\r").decode("ascii").strip()
        if len(status) != 6 or not status.endswith(".-") or any(c not in "@J" for c in status[:2]):
            raise RuntimeError(f"Tango XY is not confirmed stationary: {status!r}")
        if status[2] not in "@JM":
            raise RuntimeError(f"Tango rotation axis is unavailable or faulted: {status!r}")
        return status[2]

    def rotate_deg(self, target, bounds, *, expected=None):
        return self._rotate(target, bounds, self.rotation_position, expected)

    def rotate_native(self, target, bounds, *, expected):
        def position():
            if self.rotation_unit_code() != 2:
                raise RuntimeError("Tango axis 3 no longer reports native dim 2")
            return self.axes_native(3)

        return self._rotate(target, bounds, position, expected)

    def _rotate(self, target, bounds, read_start, expected):
        if not self.allow_motion:
            raise PermissionError("Rotation requires explicit motion authorization")
        lo, hi = bounds
        if not all(map(math.isfinite, (lo, hi, target))) or not lo < hi or not lo <= target <= hi:
            raise ValueError("Rotation target must be within the configured bounds")
        start = read_start()
        if not lo <= start[2] <= hi or self.rotation_status() == "M":
            raise RuntimeError("Rotation must start stationary and within the approved bounds")
        if expected is not None and (max(abs(a-b) for a,b in zip(start[:2], expected[:2])) > .0005
                                     or abs(start[2]-expected[2]) > .02):
            raise RuntimeError("Stage position changed since the target was entered")
        if abs(start[2]-target) <= .02:
            return start, start
        deadline = time.monotonic()+30.
        try:
            command = f"moa z {target:.9f}\r\n".encode("ascii")
            if self.serial.write(command) != len(command):
                raise OSError("Incomplete Tango rotation command")
            while time.monotonic() < deadline:
                state = self.rotation_status()
                actual = self.axes_native(3)
                if (max(abs(a-b) for a,b in zip(actual[:2], start[:2])) > .0005
                        or not lo <= actual[2] <= hi):
                    raise RuntimeError("Unexpected XY movement or rotation outside approved bounds")
                if state != "M" and abs(actual[2]-target) <= .02:
                    return start, actual
                time.sleep(.05)
            raise TimeoutError("Tango rotation target was not confirmed")
        except BaseException as exc:
            try:
                self.serial.write(b"a z\r\n")
            except Exception as stop_error:
                exc.add_note(f"Tango rotary abort failed: {stop_error}. Check the physical stage.")
            raise

    def position_um(self):
        factor = self.settings.xy_units_per_um
        if factor is None or not math.isfinite(factor) or factor <= 0:
            raise ValueError("Verify xy_units_per_um before interpreting XY readback")
        return (np.asarray(self.position_native())/factor).tolist()

    def check_target(self, xy):
        self.settings.validate(xy=True)
        xy = np.asarray(xy, float)
        limits = np.asarray(self.settings.xy_limits_um)
        if xy.shape != (2,) or not np.isfinite(xy).all() or (xy < limits[:, 0]).any() or (xy > limits[:, 1]).any():
            raise ValueError(f"XY target outside configured travel limits: {xy}")

    def move_um(self, xy):
        if not self.allow_motion:
            raise PermissionError("Movement requires --allow-motion")
        self.check_target(xy)
        x, y = np.asarray(xy)*self.settings.xy_units_per_um
        write_planar_move(self.serial, (x, y), relative=False)
        return wait_at(self.position_um, xy, self.settings.xy_tolerance_um,
                       self.settings.timeout_s, self.settings.settle_s)

    def __exit__(self, exc_type, exc, traceback):
        if self.serial:
            self.serial.close()


def write_planar_move(port, native_xy, *, relative):
    """Send one checked Tango XY write. The caller verifies bounds and settling."""
    x,y = native_xy
    if not all(map(math.isfinite,(x,y))):
        raise ValueError("Tango movement coordinates must be finite")
    verb = "mor" if relative else "moa"
    command = f"{verb} {x:.9f} {y:.9f}\r\n".encode("ascii")
    if port.write(command) != len(command):
        raise OSError("Incomplete Tango planar write")


def jog_xy(xy, axis, delta, bounds, settle=.2, *, start=None, verified_manual=False):
    from flakefinder.runtime import checkpoint
    checkpoint('before XY movement')
    if bounds is None and not verified_manual:
        raise ValueError('Missing XY travel bounds')
    intervals = (bounds[:2], bounds[2:]) if bounds else None

    def check(point):
        if len(point)!=2 or not all(map(math.isfinite,point)):
            raise ValueError('Nonfinite XY readback or target')
        if intervals is not None and not all(lo <= value <= hi for value, (lo, hi) in zip(point, intervals)):
            raise ValueError('XY position or target outside approved bounds')
        return point

    start = check(xy.position_native() if start is None else list(start))
    target = start.copy()
    target[axis] += delta
    check(target)
    # Same two-argument relative command as TangoStage.MoveXYRelative.
    increments = [0., 0.]
    increments[axis] = delta
    write_planar_move(xy.serial, increments, relative=True)
    actual = wait_at(lambda: check(xy.position_native()), target, .0005, 4., settle)
    return start, target, actual


def make_plan(origin, column, row, rows, columns, z_seed, *, stride=1):
    origin, column, row = map(lambda a: np.asarray(a, float), (origin, column, row))
    if any(a.shape != (2,) or not np.isfinite(a).all() for a in (origin, column, row)):
        raise ValueError("Plan vectors must be finite XY pairs in micrometres")
    if abs(np.linalg.det(np.column_stack((column, row)))) < 1e-9:
        raise ValueError("Row and column vectors must span a plane")
    if not 1 <= rows <= 1000 or not 1 <= columns <= 1000 or rows*columns > 10000 or not math.isfinite(z_seed):
        raise ValueError("Invalid plan dimensions or Z seed")
    if type(stride) is not int or stride < 1:
        raise ValueError("Grid stride must be a positive integer")
    sites = []
    selected_columns = range(0, columns, stride)
    for visit_row, j in enumerate(range(0, rows, stride)):
        for i in (selected_columns if visit_row % 2 == 0 else reversed(selected_columns)):
            x, y = origin+i*column+j*row
            sites.append({"id": f"r{j:03d}_c{i:03d}", "row": j, "column": i,
                          "x_um": float(x), "y_um": float(y), "z_seed_um": z_seed})
    return {"units": "um", "sites": sites,
            "note": "Measured stage vectors; local IDs, no OCR or inferred 200 um pitch"}
