"""Summarize and bundle saved diagnostics with environment provenance."""

import csv
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import sys
import zipfile

import numpy as np
import psutil


def environment():
    versions = {}
    for package in ("numpy", "opencv-python", "tifffile", "psutil", "pywin32", "pyserial"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    root = Path(__file__).resolve().parents[1]
    fingerprints = {}
    for path in [root/"hardware/DSCam.dll", *sorted(root.rglob("*.py"))]:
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
    from flakefinder.analysis.report import pyplot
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
