"""Nikon LV connection diagnosis using the checked-in generated interface.

Only documented getters and optional Device.Connect are used. No stage/focus
move, homing, reset, limit write or microscope setting is issued here.
"""

import importlib.util
import math
from pathlib import Path
import time

from .images import write_json
from .lab_support import Evidence
from .latency_trace import span


GENERATED = Path(__file__).resolve().parents[2] / "2d-finder/shared/hardware/NikonLV.py"
PROGID = "Nikon.LvMic.NikonLv.1"
Z_FIELDS = ("IsMounted", "_IsMounted", "Position", "_Position", "Name", "Type",
            "ZDriveType", "Unit", "ValuePerUnit", "LowerLimit", "UpperLimit",
            "SoftwareLowerLimit", "SoftwareUpperLimit", "Tolerance", "Speed")
DEVICE_FIELDS = ("Address", "Connected", "IsAvailable", "IsSimulation", "Index",
                 "DeviceIndex", "LvDeviceType", "LastResponse")


def generated_module():
    spec = importlib.util.spec_from_file_location("flakefinder_nikon_generated", GENERATED)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_property(obj, name):
    with span("com.getter", member=name):
        value = getattr(obj, name)
        # These names are explicitly scalar readbacks, never controller objects.
        # The old NikonFocus code calls IsMounted()/Position(); exercise that path
        # when a late-bound getter or a callable scalar wrapper is returned.
        if callable(value):
            value = value()
        return value


def open_owner(backend):
    if backend == "generated":
        return generated_module().NikonLv()  # Exact construction in NikonFocus.py.
    if backend == "dispatch":
        from win32com.client import Dispatch
        return Dispatch(PROGID)
    if backend == "active":
        from win32com.client import GetActiveObject
        return GetActiveObject(PROGID)
    raise ValueError(f"Unknown Nikon backend {backend}")


def inspect_owner(owner, evidence, connect=False, device_index=None):
    result = {"owner": {}, "devices": [], "z": {}}
    for name in ("VersionOfSDK", "SystemName", "IsLocked"):
        result["owner"][name] = evidence.attempt("NikonLv." + name, lambda n=name: read_property(owner, n))
    # Read the available-device collection even if the default device/Z fails.
    devices = None
    try:
        devices = owner.Devices
        if connect:
            evidence.attempt("Devices.Refresh (no move)",devices.Refresh)
        count = int(read_property(devices, "Count"))
        evidence.log("Devices.Count", value=count)
        if not 0 <= count <= 32:
            raise RuntimeError(f"Unexpected Nikon device count {count}")
        try:
            import itertools
            items = list(itertools.islice(iter(devices),32))
        except Exception as exc:
            evidence.log("Device enumeration unavailable; trying Item(0..Count)", error=str(exc))
            items = []
            for i in range(count + 1):
                try:
                    items.append(devices.Item(i))
                except Exception as item_exc:
                    evidence.log(f"Devices.Item({i}) FAILED", error=str(item_exc))
        for i, device in enumerate(items):
            fields = {n: evidence.attempt(f"Devices[{i}].{n}", lambda n=n,d=device: read_property(d,n))
                      for n in DEVICE_FIELDS}
            result["devices"].append(fields)
        if device_index is not None:
            if not 0 <= device_index < len(items):
                raise ValueError(f"device-index {device_index} outside enumerated list of {len(items)} entries")
            chosen = items[device_index]
            simulation = read_property(chosen,"IsSimulation")
            if simulation != 0:
                raise RuntimeError(f"Refusing selected Nikon device with IsSimulation={simulation!r}")
            def select():
                owner.Device = chosen
                return {"enumerated_index":device_index}
            result["selection"] = evidence.attempt("Select explicitly requested Nikon Device",select)
    except Exception as exc:
        result["devices_error"] = evidence.attempt("Devices access", lambda: (_ for _ in ()).throw(exc))
    selection_failed = device_index is not None and not result.get("selection",{}).get("ok")
    if selection_failed:
        evidence.log("EXPLICIT DEVICE SELECTION FAILED: no Connect will be sent",requested_index=device_index)
        connect = False
    device = None
    try:
        device = owner.Device
        result["default_device"] = {n: evidence.attempt("Device."+n,lambda n=n: read_property(device,n))
                                    for n in DEVICE_FIELDS}
        if connect:
            result["connect"] = evidence.attempt("Device.Connect (no move)", device.Connect)
            for n in ("Connected", "IsAvailable", "LastResponse"):
                result["default_device"]["after_connect_"+n] = evidence.attempt(
                    "Device after Connect."+n,lambda n=n: read_property(device,n))
    except Exception as exc:
        evidence.attempt("Default Device access", lambda: (_ for _ in ()).throw(exc))
    try:
        drive = owner.ZDrive
        for name in Z_FIELDS:
            result["z"][name] = evidence.attempt("ZDrive."+name,lambda n=name: read_property(drive,n))
        try:
            backing = drive._Device
            result["z_backing_device"] = {n: evidence.attempt("ZDrive._Device."+n,
                                         lambda n=n: read_property(backing,n)) for n in ("Address","Connected","LastResponse")}
        except Exception as exc:
            evidence.attempt("ZDrive._Device access",lambda: (_ for _ in ()).throw(exc))
    except Exception as exc:
        evidence.attempt("ZDrive access",lambda: (_ for _ in ()).throw(exc))
    position_source = "Position"
    pos = result["z"].get(position_source,{})
    if not (pos.get("ok") and isinstance(pos.get("value"),(int,float)) and math.isfinite(pos["value"])):
        position_source = "_Position"
        pos = result["z"].get(position_source,{})
    result["position_readable"] = bool(pos.get("ok") and isinstance(pos.get("value"),(int,float))
                                        and math.isfinite(pos["value"]))
    result["position_source"] = position_source if result["position_readable"] else None
    if selection_failed:
        result["position_readable"] = False
        result["selection_failed"] = True
    mounted = result["z"].get("IsMounted",{}).get("value")
    result["interpretation"] = (
        "Position readable. Verify it follows a manual height change before trusting units or freshness."
        if result["position_readable"] else
        "Position unavailable. Compare Devices.Count, Device.Connected/IsAvailable and HRESULT/EXCEPINFO; compare generated and dispatch paths.")
    if selection_failed:
        result["interpretation"] = "Explicit device selection failed. Default-device readbacks are informational; no connection was attempted."
    if result["position_readable"] and mounted != 1:
        result["interpretation"] += " Position works despite mount flag; automated movement remains gated."
    evidence.log("Z DIAGNOSIS", position_readable=result["position_readable"], mounted=mounted,
                 interpretation=result["interpretation"])
    return result


def registry_report(evidence):
    import winreg
    result = {}
    for label, flag in (("64bit", winreg.KEY_WOW64_64KEY),("32bit",winreg.KEY_WOW64_32KEY)):
        def read():
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, PROGID+"\\CLSID",0,winreg.KEY_READ|flag) as key:
                clsid = winreg.QueryValue(key,None)
            values = {"CLSID":clsid}
            for server in ("InprocServer32","LocalServer32"):
                try:
                    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,"CLSID\\"+clsid+"\\"+server,
                                        0,winreg.KEY_READ|flag) as key:
                        values[server] = winreg.QueryValue(key,None)
                except OSError:
                    pass
            return values
        result[label] = evidence.attempt("COM registry "+label,read)
    return result


def diagnose(args):
    evidence = Evidence(args.output)
    import pythoncom
    pythoncom.CoInitialize()
    owner = None
    try:
        evidence.log("Z backend", backend=args.backend, generated_file=str(GENERATED), connect=args.connect)
        registry_report(evidence)
        owner = open_owner(args.backend)
        result = inspect_owner(owner,evidence,args.connect,getattr(args,"device_index",None))
        write_json(Path(args.output)/"z_report.json",result)
        return 0 if result["position_readable"] else 2
    finally:
        owner = None
        pythoncom.CoUninitialize()


def watch(args):
    evidence = Evidence(args.output)
    import pythoncom
    pythoncom.CoInitialize()
    owner = drive = None
    try:
        owner = open_owner(args.backend)
        drive = owner.ZDrive
        start = time.monotonic()
        evidence.log("Z WATCH: use hand control only if desired; software sends no movement",
                     seconds=args.seconds, backend=args.backend)
        readings = []
        while time.monotonic()-start < args.seconds:
            row = {n:evidence.attempt("watch."+n,lambda n=n: read_property(drive,n))
                   for n in ("IsMounted","Position","_Position")}
            readings.append(row)
            time.sleep(0.5)
        positions = []
        for row in readings:
            for field in ("Position","_Position"):
                reading = row[field]
                if reading.get("ok") and isinstance(reading.get("value"),(int,float)) and math.isfinite(reading["value"]):
                    positions.append(reading["value"])
                    break
        result = {"readings":readings,"status":"complete" if positions else "failed",
                  "position_range_native":max(positions)-min(positions) if positions else None,
                  "units":"native; no conversion assumed"}
        write_json(Path(args.output)/"z_watch.json",result)
        return 0 if positions else 2
    finally:
        drive = owner = None
        pythoncom.CoUninitialize()
