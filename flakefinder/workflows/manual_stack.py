"""Small manually positioned stacks for use even when Nikon COM is unavailable."""

from pathlib import Path
import time

import numpy as np

from flakefinder.hardware.camera import ConstantSettings, NikonCamera, acquire_frames
from flakefinder.imaging.focus import METRICS, score
from flakefinder.imaging.images import new_run_directory, write_json, write_tiff
from flakefinder.diagnostics.lab_support import Evidence, error_detail


def collect(args):
    if not 5 <= args.positions <= 15:
        raise ValueError("Use 5..15 positions; one full TIFF per position (about 89..265 MB in RGB24)")
    out = new_run_directory(args.output)
    evidence = Evidence(out)
    manifest = {"status":"incomplete","objective":args.objective,"frames":[],
                "note":"Manual focus controls; entered micrometre heights must come from an independently calibrated display. Raw COM values are logged separately."}
    write_json(out/"manual_stack.json",manifest)
    owner = drive = com = None
    try:
        try:
            if getattr(args,"no_z",False):
                raise RuntimeError("COM skipped explicitly with --no-z; use entered heights or position indices")
            import pythoncom
            from flakefinder.hardware.z_diagnostics import open_owner
            pythoncom.CoInitialize()
            com = pythoncom
            owner = open_owner(args.backend)
            drive = owner.ZDrive
        except Exception as exc:
            evidence.log("Z unavailable: manual stack still supported",error=error_detail(exc))
        guard = ConstantSettings()
        with NikonCamera(args.dll,args.index,diagnostic_sink=evidence.log) as camera:
            camera.next_frame(args.timeout)
            print("Center a real cross. Sweep manually from visibly blurred through sharp to blurred.",flush=True)
            print("Enter the measured height in micrometres at each stopped position, or leave blank to use an uncalibrated index. Type q to stop.",flush=True)
            for i in range(args.positions):
                answer = input(f"Position {i+1}/{args.positions}: use hand control, stop and settle, then enter height [um] or Enter: ").strip()
                if answer.lower()=="q":
                    break
                z = float(answer) if answer else None
                if z is not None and not np.isfinite(z):
                    raise ValueError("Height must be finite")
                native = None
                if drive is not None:
                    from flakefinder.hardware.z_diagnostics import read_property
                    native = evidence.attempt("Manual Z readback",lambda: read_property(drive,"Position"))
                before = time.monotonic()
                frames = list(acquire_frames(camera,3,mode="fresh",timeout=args.timeout))
                wait = time.monotonic()-before
                metrics = {name:[] for name in METRICS}
                for frame in frames:
                    guard.check(frame)
                    h,w = frame.pixels.shape[:2]
                    roi = frame.pixels[max(0,h//2-128):h//2+128,max(0,w//2-128):w//2+128]
                    for name in METRICS:
                        metrics[name].append(score(roi,name))
                saved = frames[1]
                filename = f"position_{i:02d}.tif"
                write_tiff(out/filename,saved.pixels,saved.metadata)
                row = {"index":i,"entered_z_um":z,"raw_COM_readback":native,"path":filename,
                       "metrics":metrics,"three_fresh_frames_s":wait,"metadata":saved.metadata}
                manifest["frames"].append(row)
                write_json(out/"manual_stack.json",manifest)
                evidence.log("MANUAL POSITION SAVED",**row)
        manifest["status"] = "complete" if len(manifest["frames"])==args.positions else "partial"
        rows = manifest["frames"]
        calibrated = bool(rows) and all(r["entered_z_um"] is not None for r in rows)
        manifest["height_axis"] = "operator_entered_um" if calibrated else "uncalibrated_position_index"
        manifest["metric_peaks"] = {}
        for name in METRICS:
            if not rows:
                break
            values = [float(np.median(r["metrics"][name])) for r in rows]
            peak = int(np.argmax(values))
            manifest["metric_peaks"][name] = {"index":peak,"entered_z_um":rows[peak]["entered_z_um"],
                                                   "at_boundary":peak in (0,len(rows)-1),"scores":values}
        write_json(out/"manual_stack.json",manifest)
        if rows:
            from flakefinder.analysis.report import pyplot
            plt = pyplot()
            fig,axes = plt.subplots(1,2,figsize=(12,4))
            axis = [r["entered_z_um"] if calibrated else r["index"] for r in rows]
            for name in METRICS:
                values = np.array(manifest["metric_peaks"][name]["scores"])
                axes[0].plot(axis,values/max(values.max(),1e-20),"o-",label=name)
            axes[0].set(xlabel="Entered Z [um]" if calibrated else "Position index",ylabel="Score / maximum")
            axes[0].legend()
            axes[1].plot(axis,[r["three_fresh_frames_s"] for r in rows],"o-")
            axes[1].set(xlabel=axes[0].get_xlabel(),ylabel="Three fresh samples [s]")
            fig.tight_layout()
            fig.savefig(out/"focus_metrics.png")
            plt.close(fig)
        evidence.log("MANUAL STACK RESULT",status=manifest["status"],height_axis=manifest["height_axis"],peaks=manifest["metric_peaks"])
        return 0 if manifest["status"]=="complete" else 2
    except BaseException as exc:
        evidence.log("MANUAL STACK FAILED",error=error_detail(exc))
        raise
    finally:
        drive = owner = None
        if com is not None:
            com.CoUninitialize()
