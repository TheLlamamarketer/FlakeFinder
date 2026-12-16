"""Targeted follow-up experiments, isolated in subprocesses with time limits."""

import argparse
from collections import deque
import csv
import faulthandler
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np
import psutil

from flakefinder.hardware.camera import (
    MAX_EXPOSURE_US, ConstantSettings, NikonCamera, exposure_timeout, fresh_frame_timeout,
)
from flakefinder.diagnostics.diagnostics import environment, resources
from flakefinder.imaging.focus import score
from flakefinder.imaging.images import gray, new_run_directory, read_image, write_json, write_tiff
from flakefinder.diagnostics.lab_support import Evidence, error_detail


def camera_open(args, evidence):
    return NikonCamera(args.dll,args.index,access_retries=3,diagnostic_sink=evidence.log)


def camera_soak(args, evidence):
    """All numeric telemetry streams to disk. Only a bounded pixel history lives in RAM."""
    out = Path(args.output)
    samples = deque(maxlen=2048)
    anomalies = skipped = count = settings_issues = 0
    baseline = previous = last_frame = None
    guard = ConstantSettings()
    with camera_open(args,evidence) as camera:
        try:
            first = camera.next_frame(args.timeout)
            last_frame = first
            evidence.log("CAMERA IDENTITY",metadata=first.metadata)
            write_tiff(out/"reference.tif",first.pixels,first.metadata)
            write_json(out/"reference.json",first.metadata)
            start = time.monotonic()
            progress = start
            with (out/"frames.csv").open("x",newline="",encoding="utf-8") as stream:
                writer = None
                while time.monotonic()-start < args.seconds:
                    before = time.monotonic()
                    frame = camera.next_frame(args.timeout)
                    received = time.monotonic()
                    try:
                        guard.check(frame)
                    except RuntimeError as exc:
                        settings_issues += 1
                        if settings_issues <= 3:
                            evidence.log("SETTINGS ISSUE",error=str(exc),metadata=frame.metadata)
                    h,w = frame.pixels.shape[:2]
                    roi = frame.pixels[max(0,h//2-128):h//2+128,max(0,w//2-128):w//2+128]
                    g = gray(roi)
                    mean = float(g.mean())
                    sharp = score(roi)
                    baseline = mean if baseline is None else baseline
                    gap = 0 if previous is None else (frame.metadata["frame_number"]-previous)%65536-1
                    if gap < 0 or gap > 32768:
                        raise RuntimeError(f"Frame counter discontinuity: previous={previous}, current={frame.metadata['frame_number']}")
                    skipped += gap
                    previous = frame.metadata["frame_number"]
                    if abs(mean-baseline) > max(2,0.04*abs(baseline)) and anomalies < 2:
                        if last_frame is not None:
                            write_tiff(out/f"anomaly_{anomalies}_before.tif",last_frame.pixels,last_frame.metadata)
                        write_tiff(out/f"anomaly_{anomalies}_after.tif",frame.pixels,frame.metadata)
                        evidence.log("BRIGHTNESS ANOMALY",baseline=baseline,mean=mean,metadata=frame.metadata,
                                     snapshot=camera.snapshot())
                        anomalies += 1
                        baseline = mean
                    last_frame = frame
                    count += 1
                    samples.append(received-before)
                    row = {"index":count,"elapsed_s":received-start,"get_decode_s":received-before,
                           "frame_number":previous,"gap_frames":gap,"sdk_end_time64":frame.metadata["sdk_end_time64"],
                           "exposure_us":frame.metadata["exposure_us"],"gain":frame.metadata["gain"],
                           "exposure_mode":frame.metadata["exposure_mode"],"roi_mean":mean,"roi_tenengrad":sharp,
                           "roi_saturated_fraction":float(np.mean(roi==np.iinfo(roi.dtype).max)),
                           "access_errors_recovered":camera.recovered_access_errors,**resources()}
                    if writer is None:
                        writer = csv.DictWriter(stream,fieldnames=list(row))
                        writer.writeheader()
                    writer.writerow(row)
                    if received-progress >= 5:
                        stream.flush()
                        evidence.log("CAMERA PROGRESS",frames=count,elapsed_s=received-start,
                                     delivered_fps=count/(received-start),skipped=skipped,roi_mean=mean,
                                     rss_MB=row["rss_bytes"]/1e6,recovered_access_errors=camera.recovered_access_errors)
                        progress = received
            elapsed = time.monotonic()-start
            result = {"status":"complete" if not (camera.recovered_access_errors or settings_issues or anomalies) else "needs_review",
                      "frames":count,"elapsed_s":elapsed,"delivered_fps":count/elapsed,
                      "skipped_frame_numbers":skipped,"recovered_access_errors":camera.recovered_access_errors,
                      "settings_issue_frames":settings_issues,"retained_anomaly_pairs":anomalies,
                      "recent_get_decode_p95_s":float(np.percentile(samples,95)),
                      "snapshot":camera.snapshot(),"saved_TIFF_limit":6,
                      "scope":"Acquisition reliability and central-ROI metrics; not full-field detection or automated Z synchronization.",
                      "note":"Live ROI metrics; one reference, up to two anomaly pairs and one pre-error image. Full history is not retained in RAM."}
        except BaseException as exc:
            if last_frame is not None:
                evidence.attempt("Preserve last image before failure",
                                 lambda: write_tiff(out/"last_before_error.tif",last_frame.pixels,last_frame.metadata))
            write_json(out/"camera_failure.json",{"error":error_detail(exc),"snapshot":camera.snapshot(),"frames":count})
            raise
    return result


FRESH_LATENCY_SAMPLES = 20


def fresh_latency(args,evidence):
    times = []
    with camera_open(args,evidence) as camera:
        camera.next_frame(args.timeout)
        for i in range(FRESH_LATENCY_SAMPLES):
            start = time.monotonic()
            frame = camera.fresh_frame(args.timeout)
            dt = time.monotonic()-start
            times.append(dt)
            evidence.log("FRESH FRAME",index=i,seconds=dt,metadata=frame.metadata)
        return {"status":"complete" if not camera.recovered_access_errors else "needs_review",
                "median_s":float(np.median(times)),"p95_s":float(np.percentile(times,95)),
                "recovered_access_errors":camera.recovered_access_errors,
                "note":"No TIFF writes or movement. Optical freshness after manual change is tested by manual-stack."}


def storage(args,evidence):
    with camera_open(args,evidence) as camera:
        frame = camera.next_frame(args.timeout)
    targets = [("local_temp",Path(tempfile.gettempdir()))]
    if args.compare_path:
        targets.append(("comparison",Path(args.compare_path).resolve()))
    results = {}
    for label,target in targets:
        target.mkdir(parents=True,exist_ok=True)
        # A single scratch TIFF exists at a time; verification and cleanup are
        # outside write timing. TemporaryDirectory handles exceptions as well.
        with tempfile.TemporaryDirectory(prefix="flakefinder_disk_",dir=target) as scratch:
            path = Path(scratch)/"scratch.tif"
            rows = []
            for durable in (False,True):
                for i in range(3):
                    try:
                        start = time.perf_counter()
                        write_tiff(path,frame.pixels,frame.metadata)
                        if durable:
                            with path.open("r+b") as stream:
                                os.fsync(stream.fileno())
                        dt = time.perf_counter()-start
                        identical = bool(np.array_equal(read_image(path),frame.pixels))
                        evidence.log("STORAGE",label=label,path=str(target),fsync=durable,seconds=dt,
                                     MB_per_s=frame.pixels.nbytes/dt/1e6 if dt > 0 else None,
                                     readback_identical=identical)
                        rows.append({"fsync":durable,"seconds":dt,"identical":identical})
                        if not identical:
                            raise RuntimeError("Storage TIFF readback differs from the acquired pixels")
                    finally:
                        path.unlink(missing_ok=True)
            results[label] = {"target":str(target),"writes":rows}
    return {"status":"complete","targets":results,"retained_test_TIFFs":0}


def xy_status(args,evidence):
    from serial.tools import list_ports
    from flakefinder.calibration.config import MotionSettings
    from flakefinder.hardware.motion import TangoXY
    ports = [{"device":p.device,"description":p.description,"hwid":p.hwid} for p in list_ports.comports()]
    evidence.log("SERIAL PORTS",ports=ports)
    with TangoXY(MotionSettings(xy_port=args.xy_port,xy_baud=args.xy_baud)) as xy:
        result = evidence.attempt("TANGO ?pos (independent of Nikon Z)",xy.position_native)
    return {"status":"complete" if result["ok"] else "failed","position_native":result,"ports":ports,
            "note":"Native units only. No move, home, origin reset or unit change sent."}


def processes(evidence):
    rows = []
    for proc in psutil.process_iter(["pid","name"]):
        try:
            if any(s in (proc.info["name"] or "").lower() for s in ("nis","nikon","camera","dscam")):
                rows.append(proc.info)
        except (psutil.NoSuchProcess,psutil.AccessDenied):
            pass
    evidence.log("POSSIBLE CAMERA/CONTROLLER PROCESSES",processes=rows,
                 note="Names are clues only; no process is closed by this suite.")


def worker(args):
    out = new_run_directory(args.output)
    evidence = Evidence(out)
    result = {"status":"failed"}
    with (out/"hang_trace.txt").open("w") as trace:
        faulthandler.enable(trace)
        # The parent enforces the deadline. Keep crash-only logging here because
        # the periodic traceback sampler faulted in lab runs on Python 3.11.5.
        try:
            processes(evidence)
            if args.worker == "z":
                from flakefinder.hardware.z_diagnostics import diagnose
                code = diagnose(args)
                result = {"status":"complete" if code==0 else "failed","report":"z_report.json"}
            elif args.worker == "watch":
                from flakefinder.hardware.z_diagnostics import watch
                code = watch(args)
                result = {"status":"complete" if code==0 else "failed","report":"z_watch.json"}
            else:
                result = {"camera":camera_soak,"fresh":fresh_latency,"storage":storage,"xy":xy_status}[args.worker](args,evidence)
            evidence.log("PHASE RESULT",**result)
        except BaseException as exc:
            result = {"status":"failed","error":error_detail(exc)}
            evidence.log("PHASE FAILED",**result)
        finally:
            faulthandler.disable()
            write_json(out/"result.json",result)
    return 0 if result["status"]=="complete" else 2


def lab_check(args):
    out = new_run_directory(args.output).resolve()
    evidence = Evidence(out)
    write_json(out/"environment.json",environment())
    write_json(out/"arguments.json",{k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items()})
    # Capture the exact deployed Python source as well as hashes; this avoids
    # another unreproducible working laboratory edit.
    import zipfile
    with zipfile.ZipFile(out/"deployed_source.zip","x",compression=zipfile.ZIP_DEFLATED) as archive:
        for p in Path(__file__).parent.glob("*.py"):
            archive.write(p,"calibration/"+p.name)
        root = Path(__file__).resolve().parents[2]
        for p in (root/"flakefinder").rglob("*.py"):
            archive.write(p,p.relative_to(root))
    results = {}
    z_phases = [("z_direct", "z", "direct", 60)]
    phases = z_phases if args.only=="z" else [] if args.only in ("camera","xy") else z_phases
    if args.only in ("all","xy"):
        phases += [("xy_status","xy",None,20)]
    if args.only in ("all","camera"):
        read_budget = exposure_timeout(args.timeout, MAX_EXPOSURE_US)
        flush_budget = fresh_frame_timeout(args.timeout, MAX_EXPOSURE_US)
        soak_overhead = max(60, 2 * read_budget + 15)
        phases += [("camera_soak","camera",None,args.seconds + soak_overhead),
                   ("camera_reopen_1","camera",None,5 + soak_overhead),
                   ("camera_reopen_2","camera",None,5 + soak_overhead),
                   ("fresh_without_saving","fresh",None,read_budget + FRESH_LATENCY_SAMPLES * flush_budget + 30),
                   ("storage_compare","storage",None,120 + read_budget)]
    for name,kind,backend,deadline in phases:
        directory = out/name
        cmd = [sys.executable,"-u","-m","flakefinder.diagnostics.lab_commission","--worker",kind,
               "--output",str(directory),"--seconds",str(args.seconds if name=="camera_soak" else 5),
               "--timeout",str(args.timeout),"--xy-port",args.xy_port,"--xy-baud",str(args.xy_baud)]
        if backend:
            cmd += ["--backend",backend]
        if args.connect and kind=="z":
            cmd += ["--connect"]
        if getattr(args,"device_index",None) is not None and kind=="z":
            cmd += ["--device-index",str(args.device_index)]
        if args.dll:
            cmd += ["--dll",str(Path(args.dll).resolve())]
        if args.index is not None:
            cmd += ["--index",str(args.index)]
        if args.compare_path:
            cmd += ["--compare-path",str(Path(args.compare_path).resolve())]
        evidence.log("START PHASE",name=name,deadline_s=deadline)
        try:
            child = subprocess.run(cmd,timeout=deadline,cwd=Path(__file__).resolve().parents[2])
            result_path = directory/"result.json"
            results[name] = json.loads(result_path.read_text()) if result_path.exists() else {
                "status":"failed","returncode":child.returncode,"error":"Worker ended without result.json; inspect events.jsonl and hang_trace.txt."}
        except subprocess.TimeoutExpired:
            results[name] = {"status":"timed_out","deadline_s":deadline,
                             "error":"Native call exceeded worker deadline; child terminated. See last START entry and hang_trace.txt. Camera/controller cleanup could not complete."}
        except Exception as exc:
            results[name] = {"status":"failed","error":error_detail(exc)}
        write_json(out/"followup.json",{"phases":results})
        evidence.log("END PHASE",name=name,result=results[name])
    lines = ["# Follow-up laboratory results","", "| Phase | Result |", "| --- | --- |"]
    lines += [f"| {name} | {result['status']} |" for name,result in results.items()]
    lines += ["", "Inspect each phase's result.json and events.jsonl. Z details: z_report.json.",
              "needs_review includes recovered camera errors, settings changes or brightness anomalies; it is not a clean pass.",
              "No automated motion was issued. Failed Z does not prevent independent XY/camera tests."]
    (out/"FOLLOWUP.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    evidence.log("LAB CHECK FINISHED",results={n:r["status"] for n,r in results.items()},output=str(out))
    return 0 if all(r["status"]=="complete" for r in results.values()) else 2


def worker_parser():
    p = argparse.ArgumentParser()
    p.add_argument("--worker",choices=("z","xy","watch","camera","fresh","storage"),required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--backend",default="direct")
    p.add_argument("--connect",action="store_true")
    p.add_argument("--device-index",type=int)
    p.add_argument("--seconds",type=float,default=300)
    p.add_argument("--timeout",type=float,default=10)
    p.add_argument("--dll",type=Path)
    p.add_argument("--index",type=int)
    p.add_argument("--compare-path",type=Path)
    p.add_argument("--xy-port",default="COM7")
    p.add_argument("--xy-baud",type=int,default=9600)
    return p


if __name__ == "__main__":
    raise SystemExit(worker(worker_parser().parse_args()))
