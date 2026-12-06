"""Exportable lab experiments. Never opens a motion controller.

Images always originate from the selected physical camera. Repeated disk writes
are labelled as copies of one acquired frame, not independent exposures.
"""

import csv
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import time
import traceback
import zipfile

import numpy as np
import psutil

from .camera import ConstantSettings, NikonCamera
from .focus import score
from .images import gray, new_run_directory, read_image, write_json, write_tiff


def environment():
    versions = {}
    for package in ("numpy", "opencv-python", "tifffile", "psutil", "pywin32", "pyserial"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    root = Path(__file__).resolve().parents[1]
    fingerprints = {}
    for path in [*sorted((root/"calibration").glob("*.py")),root/"probing.py",root/"DSCam.dll",
                 *sorted((root.parent/"flakefinder").rglob("*.py"))]:
        if path.is_file():
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                while chunk := stream.read(1024*1024):
                    digest.update(chunk)
            fingerprints[path.relative_to(root.parent).as_posix()] = digest.hexdigest()
    return {"utc": datetime.now(timezone.utc).isoformat(), "python": sys.version,
            "executable": sys.executable, "platform": platform.platform(),
            "logical_cpus": psutil.cpu_count(), "physical_cpus": psutil.cpu_count(logical=False),
            "total_ram_bytes": psutil.virtual_memory().total, "packages": versions,
            "source_and_default_dll_sha256": fingerprints}


def resources():
    process = psutil.Process()
    cpu = process.cpu_times()
    return {"rss_bytes": process.memory_info().rss, "process_cpu_s": cpu.user+cpu.system,
            "available_ram_bytes": psutil.virtual_memory().available}


def percentile(values, p):
    return float(np.percentile(values, p)) if values else None


def acquisition_phase(camera, directory, count, save_every=0, stability=False,
                      ram_frames=0, fresh=False, durable=False, timeout=15, ram_limit_bytes=256_000_000):
    directory = new_run_directory(directory)
    memory_before = resources()
    held = []
    timings = []
    guard = ConstantSettings()
    settings_error = None
    reference = previous_image = None
    previous_number = None
    previous_received = None
    skipped = 0
    camera.next_frame(timeout)  # Warm-up not included in delivered FPS.
    start = time.perf_counter()
    try:
        with (directory/"frames.csv").open("x", newline="", encoding="utf-8") as stream:
            writer = None
            for i in range(count):
                before = time.perf_counter()
                frame = camera.fresh_frame(timeout) if fresh else camera.next_frame(timeout)
                received = time.perf_counter()
                try:
                    guard.check(frame)
                except RuntimeError as exc:
                    settings_error = str(exc)
                m = frame.metadata
                gap = None if previous_number is None else (m["frame_number"]-previous_number) % 65536
                if gap is not None:
                    if gap == 0 or gap > 32768:
                        raise RuntimeError("Unexpected frame-number discontinuity")
                    skipped += gap-1
                previous_number = m["frame_number"]
                metrics = {}
                processing_start = time.perf_counter()
                if stability:
                    h, w = frame.pixels.shape[:2]
                    roi = frame.pixels[max(0,h//2-128):h//2+128, max(0,w//2-128):w//2+128]
                    g = gray(roi)
                    reference = g.copy() if reference is None else reference
                    metrics = {"roi_mean": float(g.mean()), "roi_std": float(g.std()),
                               "roi_tenengrad": score(roi),
                               "roi_saturated_fraction": float(np.mean(roi == np.iinfo(roi.dtype).max)),
                               "roi_mean_abs_difference_reference": float(np.mean(abs(g-reference))),
                               "roi_mean_abs_difference_previous": float(np.mean(abs(g-previous_image))) if previous_image is not None else 0.0}
                    previous_image = g
                processing_s = time.perf_counter()-processing_start
                # Retain decoded pixels only: SDK raw buffers are not queued.
                if ram_frames:
                    if sum(p.nbytes for p,_ in held)+frame.pixels.nbytes > ram_limit_bytes:
                        raise MemoryError("Decoded RAM burst exceeds configured budget")
                    held.append((frame.pixels, dict(m)))
                write_start = time.perf_counter()
                saved = ""
                if save_every and i % save_every == 0:
                    saved = f"frame_{i:05d}.tif"
                    write_tiff(directory/saved, frame.pixels, m)
                    if durable:
                        with (directory/saved).open("r+b") as file:
                            os.fsync(file.fileno())
                write_s = time.perf_counter()-write_start
                stats = resources()
                row = {"index": i, "elapsed_s": time.perf_counter()-start,
                       "frame_number": m["frame_number"], "sdk_end_time64": m.get("sdk_end_time64"),
                       "get_decode_s": received-before,
                       "delivery_interval_s": received-previous_received if previous_received is not None else None,
                       "processing_s": processing_s, "write_s": write_s,
                       "gap_frames": gap-1 if gap is not None else 0,
                       "exposure_us": m["exposure_us"], "gain": m["gain"],
                       "exposure_mode": m.get("exposure_mode"), "saved_path": saved,
                       **stats, **metrics}
                previous_received = received
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()  # Preserve evidence if a later acquisition fails.
                timings.append(row)
                if i == 0:
                    write_json(directory/"first_frame_metadata.json", m)
        elapsed = time.perf_counter()-start
        after_acquisition = resources()
        # RAM burst images are deliberately written AFTER timing acquisition.
        drain_start = time.perf_counter()
        if held:
            for i, (pixels, metadata) in enumerate(held):
                write_tiff(directory/f"ram_{i:05d}.tif", pixels, metadata)
            # Verify one exported frame against the retained original.
            if not np.array_equal(read_image(directory/"ram_00000.tif"), held[0][0]):
                raise RuntimeError("RAM burst TIFF readback differs from original pixels")
        drain_s = time.perf_counter()-drain_start
        result = {"status": "complete", "frames": count, "elapsed_acquisition_s": elapsed,
                  "delivered_fps": count/elapsed, "skipped_frame_numbers": skipped,
                  "get_decode_p50_s": percentile([r["get_decode_s"] for r in timings],50),
                  "get_decode_p95_s": percentile([r["get_decode_s"] for r in timings],95),
                  "write_p95_s": percentile([r["write_s"] for r in timings],95),
                  "memory_before": memory_before, "memory_after_acquisition": after_acquisition,
                  "sampled_peak_rss_bytes": max(r["rss_bytes"] for r in timings),
                  "cpu_seconds_per_wall_second": (after_acquisition["process_cpu_s"]-memory_before["process_cpu_s"])/elapsed,
                  "save_every": save_every, "durable_fsync": durable, "fresh_frame_flush": fresh,
                  "ram_retained_frames": len(held), "ram_retained_pixel_bytes": sum(p.nbytes for p,_ in held),
                  "ram_drain_s": drain_s, "constant_settings_issue": settings_error,
                  "memory_model": "One SDK application buffer + transient raw/decoded copies; bounded decoded RAM burst only when requested. Three driver buffers. OS file cache is separate.",
                  "timing_note": "Includes CSV telemetry, resource sampling and selected processing/writes. Host timing; not exposure timestamps. RAM drain excluded from delivered FPS."}
        write_json(directory/"summary.json",result)
        return result
    except BaseException as exc:
        write_json(directory/"failure.json", {"error": str(exc), "traceback": traceback.format_exc(), "completed_frames": len(timings)})
        raise


def disk_phase(frame, directory, count, durable):
    directory = new_run_directory(directory)
    rows = []
    for i in range(count):
        start = time.perf_counter()
        path = directory/f"copy_{i:03d}.tif"
        write_tiff(path,frame.pixels,{**frame.metadata,"diagnostic_repeated_copy":True})
        if durable:
            with path.open("r+b") as stream:
                os.fsync(stream.fileno())
        rows.append(time.perf_counter()-start)
    pixels = read_image(directory/"copy_000.tif")
    result = {"status":"complete", "copies":count,"durable_fsync":durable,
              "write_p50_s":percentile(rows,50),"write_p95_s":percentile(rows,95),
              "pixel_MB_per_s":frame.pixels.nbytes*count/sum(rows)/1e6,
              "readback_identical":bool(np.array_equal(pixels,frame.pixels)),
              "note":"Repeated copies of ONE real acquired frame, not new camera exposures. Non-fsync writes may finish in OS cache."}
    write_json(directory/"summary.json",result)
    return result


def lab_tests(args):
    if not 2 <= args.frames <= 100000 or not 2 <= args.save_frames <= 10000:
        raise ValueError("frames must be 2..100000; save-frames 2..10000")
    if not 0 <= args.ram_frames <= 128 or not np.isfinite(args.ram_budget_mb) or not 1 <= args.ram_budget_mb <= 4096:
        raise ValueError("RAM frames must be 0..128 and budget 1..4096 MB")
    if not np.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError("Timeout must be positive")
    directory = new_run_directory(args.output)
    write_json(directory/"environment.json",environment())
    write_json(directory/"arguments.json",{k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items()})
    results = {"status":"incomplete","phases":{},"hardware_motion":False}
    write_json(directory/"suite.json",results)
    with NikonCamera(args.dll,args.index) as camera:
        first = camera.next_frame(args.timeout)
        write_tiff(directory/"reference.tif",first.pixels,first.metadata)
        write_json(directory/"reference.json",first.metadata)
        estimated_bytes = first.pixels.nbytes*args.ram_frames
        # Budget covers retained pixels; additionally reserve free memory for copies/SDK.
        if estimated_bytes > args.ram_budget_mb*1e6 or estimated_bytes > psutil.virtual_memory().available*0.25:
            raise ValueError("RAM burst exceeds budget or 25% of available RAM; reduce --ram-frames")
        required = first.pixels.nbytes*(2*args.save_frames + args.ram_frames + 20)
        if shutil.disk_usage(directory).free < required+512*1024**2:
            raise ValueError(f"Insufficient disk space: reserve at least {required/1e9+0.54:.2f} GB")
    # Reopen for each phase to measure stability across independent sessions and
    # give cleanup failures a clear phase boundary. No controller is imported.
    phases = [("stream",args.frames,0,False,0,False),
              ("save_all",args.save_frames,1,False,0,False),
              ("save_selected",args.frames,15,False,0,False),
              ("stability",args.frames,max(1,args.frames//5),True,0,False),
              ("fresh_latency",10,1,False,0,True)]
    if args.ram_frames:
        phases.append(("ram_burst",args.ram_frames,0,False,args.ram_frames,False))
    for name,count,save,stability,ram,fresh in phases:
        print(f"Lab phase: {name} ({count} frames)",flush=True)
        try:
            with NikonCamera(args.dll,args.index) as camera:
                result = acquisition_phase(camera,directory/name,count,save,stability,ram,fresh,args.fsync,args.timeout,
                                           args.ram_budget_mb*1e6)
            results["phases"][name] = result
        except Exception as exc:
            results["phases"][name] = {"status":"failed","error":str(exc),"traceback":traceback.format_exc()}
        write_json(directory/"suite.json",results)
    for name,durable in (("disk_cached",False),("disk_fsync",True)):
        try:
            results["phases"][name] = disk_phase(first,directory/name,5,durable)
        except Exception as exc:
            results["phases"][name] = {"status":"failed","error":str(exc),"traceback":traceback.format_exc()}
        write_json(directory/"suite.json",results)
    # Historical throughput experiments still remain available, but their
    # successful bulk TIFFs are disposable by default. Reference/stability and
    # failed-phase images survive. Opt in explicitly to retaining bulk outputs.
    if not getattr(args,"keep_benchmark_images",False):
        from .retention import prune_benchmarks
        try:
            results["image_cleanup"] = prune_benchmarks(directory,apply=True)
        except ValueError:
            # prune-benchmarks deliberately restricts historical cleanup to the
            # repository. New lab outputs can live anywhere; select only exact
            # files created by this invocation's completed diagnostic phases.
            from .retention import DISPOSABLE_PHASES
            removed = []
            for name in DISPOSABLE_PHASES:
                if results["phases"].get(name,{}).get("status") != "complete":
                    continue
                for path in (directory/name).glob("*.tif"):
                    if path.is_symlink() or directory.resolve() not in path.resolve().parents:
                        raise ValueError(f"Unsafe diagnostic cleanup target {path}")
                    removed.append({"path":path.relative_to(directory).as_posix(),"bytes":path.stat().st_size})
                    path.unlink()
            write_json(directory/"BENCHMARK_IMAGE_CLEANUP.json",{"files":removed,"status":"complete"})
            results["image_cleanup"] = {"files":len(removed),"bytes":sum(r["bytes"] for r in removed)}
        print(f"Discarded {results['image_cleanup']['files']} successful bulk benchmark TIFFs; reference/stability and failed evidence retained.",flush=True)
    results["status"] = "complete" if all(p["status"] == "complete" for p in results["phases"].values()) else "completed_with_failures"
    write_json(directory/"suite.json",results)
    session_summary(directory)
    print(f"Results: {directory/'SESSION_SUMMARY.md'}",flush=True)
    return results


def session_summary(directory):
    directory = Path(directory).resolve()
    lines = ["# Microscope session results", "", "Generated offline from saved reports. Hardware not accessed.", "",
             "| Report | Status | Delivered FPS | Detail |", "| --- | --- | --- | --- |"]
    for path in sorted(directory.rglob("*.json")):
        if path.name not in ("suite.json","summary.json","benchmark.json","site.json","run.json","failure.json","suite_failure.json","stack.json","result.json","z_report.json","manual_stack.json","followup.json"):
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8-sig"))
            detail = report.get("error") or report.get("reason") or report.get("constant_settings_issue") or ""
            lines.append(f"| {path.relative_to(directory).as_posix()} | {report.get('status','recorded')} | {report.get('delivered_fps','')} | {str(detail).replace('|','/').replace(chr(10),' ')} |")
            for name, phase in report.get("phases",{}).items():
                detail = phase.get("error") or phase.get("constant_settings_issue") or ""
                label = path.relative_to(directory).as_posix()+" / "+name
                lines.append(f"| {label} | {phase.get('status','unknown')} | {phase.get('delivered_fps','')} | {str(detail).replace('|','/').replace(chr(10),' ')} |")
        except (OSError,ValueError) as exc:
            lines.append(f"| {path.relative_to(directory).as_posix()} | unreadable | | {exc} |")
    lines += ["", "Compare stream/save throughput; memory growth in frames.csv; stability curves and settings; stack position/timing metadata and focus residuals.",
              "", "A completed report is not proof of correct image colors, controller units, exposure freshness or metrology accuracy. Retain original images and notes."]
    (directory/"SESSION_SUMMARY.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for path in directory.rglob("frames.csv"):
        plot_telemetry(path)


def plot_telemetry(path):
    from .report import pyplot
    with Path(path).open(newline="",encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        return
    plt = pyplot()
    fig, axes = plt.subplots(2,2,figsize=(12,8))
    elapsed = [float(r["elapsed_s"]) for r in rows]
    for name in ("get_decode_s","write_s","processing_s"):
        if name in rows[0]:
            axes[0,0].plot(elapsed,[float(r[name]) for r in rows],label=name)
    axes[0,0].set(ylabel="Seconds / frame",xlabel="Elapsed [s]")
    axes[0,0].legend()
    axes[0,1].plot(elapsed,[float(r["rss_bytes"])/1e6 for r in rows])
    axes[0,1].set(ylabel="Process resident RAM [MB]",xlabel="Elapsed [s]")
    for name in ("roi_mean","roi_tenengrad"):
        if name in rows[0]:
            values = np.array([float(r[name]) for r in rows])
            axes[1,0].plot(elapsed,values/max(abs(values[0]),1e-20),label=name+" / initial")
    axes[1,0].set(xlabel="Elapsed [s]",ylabel="Relative brightness / sharpness")
    if "roi_mean" in rows[0]:
        axes[1,0].legend()
    axes[1,1].plot(elapsed,np.cumsum([int(r["gap_frames"]) for r in rows]))
    axes[1,1].set(xlabel="Elapsed [s]",ylabel="Cumulative skipped frame numbers")
    fig.tight_layout()
    fig.savefig(Path(path).with_name("telemetry.png"),dpi=130)
    plt.close(fig)


def bundle(source, output, include_images=False):
    source, output = Path(source).resolve(),Path(output).resolve()
    if not source.is_dir():
        raise ValueError("Session source must be a directory")
    if output == source or source in output.parents:
        raise ValueError("Place the archive outside the session directory")
    session_summary(source)
    selected = []
    for path in sorted(source.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if include_images or path.suffix.lower() in (".json",".jsonl",".csv",".md",".txt",".log",".png",".zip"):
            selected.append(path)
    inventory = []
    output.parent.mkdir(parents=True,exist_ok=True)
    # STORE avoids expensive recompression of camera TIFFs. All originals remain.
    with zipfile.ZipFile(output,"x",compression=zipfile.ZIP_STORED,allowZip64=True) as archive:
        for path in selected:
            digest = hashlib.sha256()
            with path.open("rb") as stream, archive.open(path.relative_to(source).as_posix(),"w",force_zip64=True) as dest:
                while chunk := stream.read(1024*1024):
                    digest.update(chunk)
                    dest.write(chunk)
            inventory.append({"path":path.relative_to(source).as_posix(),"bytes":path.stat().st_size,"sha256":digest.hexdigest()})
        archive.writestr("BUNDLE_INVENTORY.json",json.dumps({"include_images":include_images,"files":inventory},indent=2))
    return inventory
