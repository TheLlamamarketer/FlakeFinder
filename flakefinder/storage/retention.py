"""Explicit cleanup of historical diagnostic TIFFs, preserving measurement logs."""

import hashlib
from pathlib import Path

from flakefinder.imaging.images import write_json


DISPOSABLE_PHASES = {"save_all","save_selected","ram_burst","fresh_latency","disk_cached","disk_fsync"}


def prune_benchmarks(source, apply=False):
    source = Path(source).resolve()
    allowed = Path(__file__).resolve().parents[2]/"results/calibration"
    if source != allowed.resolve() and allowed.resolve() not in source.parents:
        raise ValueError("Cleanup is restricted to this repository's results/calibration tree")
    if not source.is_dir():
        raise ValueError("Source directory does not exist")
    candidates = []
    for suite in source.rglob("suite.json"):
        if not (suite.parent/"arguments.json").exists():
            continue
        for name in sorted(DISPOSABLE_PHASES):
            phase = suite.parent/name
            # Require a successful completed measurement before deleting images.
            report = phase/"summary.json"
            if not report.exists():
                continue
            import json
            if json.loads(report.read_text())["status"] != "complete":
                continue
            for path in sorted(phase.glob("*.tif")):
                resolved = path.resolve()
                if source not in resolved.parents or path.is_symlink() or any(p.is_symlink() for p in path.parents):
                    raise ValueError(f"Unsafe cleanup path: {path}")
                candidates.append(path)
    total = sum(p.stat().st_size for p in candidates)
    print(f"{'DELETE' if apply else 'PREVIEW'}: {len(candidates)} completed benchmark TIFFs, {total/1e9:.3f} GB",flush=True)
    print("Preserve: raw/first capture, references, stability/anomaly images, stacks, all reports/telemetry, and unrelated results.",flush=True)
    if apply:
        log = source/"BENCHMARK_IMAGE_CLEANUP.json"
        if log.exists():
            raise FileExistsError(f"Cleanup manifest already exists: {log}; choose a specific new visit folder")
        rows = []
        for path in candidates:
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                while chunk:=stream.read(1024*1024):
                    digest.update(chunk)
            rows.append({"path":path.relative_to(source).as_posix(),"bytes":path.stat().st_size,
                         "sha256":digest.hexdigest()})
        # Write the inventory before deletion, including original file hashes.
        manifest = {"status":"deleting","policy":"completed benchmark TIFFs only", "files":rows,
                    "bytes_to_remove":total,"removed_files":0}
        write_json(log,manifest)
        for path in candidates:
            path.unlink()
            manifest["removed_files"] += 1
        manifest["status"] = "complete"
        write_json(log,manifest)
    return {"files":len(candidates),"bytes":total,"applied":apply}
