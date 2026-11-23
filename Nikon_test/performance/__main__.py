"""Measure DS-Fi3/Nikon LV latency offline or in an explicitly supervised session."""

import argparse
import csv
import json
from hashlib import sha256
from pathlib import Path
import socket
import subprocess
import sys
from datetime import datetime, timezone
from time import get_clock_info

from Nikon_test.calibration.images import write_json
from Nikon_test.calibration.latency_trace import Trace
from Nikon_test.calibration.local_output import local_run_path
from . import replay
from .statistics import trace_summary


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    for name in ("software", "replay", "com", "camera", "prepare", "plan", "motion", "trace-report"):
        cmd = sub.add_parser(name)
        if name not in ("plan", "trace-report"):
            cmd.add_argument("--output-root", type=Path, required=True)
        if name in ("com", "camera", "prepare", "motion"):
            cmd.add_argument("--confirm-exclusive-control", action="store_true",
                             help="Operator confirms exclusive controller and SDK ownership")
        if name in ("plan", "motion"):
            cmd.add_argument("recipe", type=Path)
        if name == "motion":
            approval = cmd.add_mutually_exclusive_group()
            approval.add_argument("--approve-motion", help="Review code printed by plan for these exact parameters")
            approval.add_argument("--review", action="store_true", help="Review this route and confirm interactively")
            cmd.add_argument("--sequence", choices=("commission", "motion", "first-in-range", "frame-selection", "paired", "pipeline"),
                             default="commission")
        if name == "plan":
            cmd.add_argument("--sequence", choices=("commission", "motion", "first-in-range", "frame-selection", "paired", "pipeline"),
                             default="commission")
        if name == "software":
            cmd.add_argument("image", type=Path)
            cmd.add_argument("--repeats", type=int, default=24)
        if name == "replay":
            cmd.add_argument("archive", type=Path)
        if name == "com":
            cmd.add_argument("--repeats", type=int, default=40)
        if name == "camera":
            cmd.add_argument("--dll", type=Path)
            cmd.add_argument("--frames", type=int, default=120, help="Frames per stationary block")
        if name == "trace-report":
            cmd.add_argument("events", type=Path)
    return p


def git_info():
    root = Path(__file__).resolve().parents[2]
    def read(*args):
        try:
            result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
        except FileNotFoundError:
            return None
        return result.stdout.strip() if result.returncode == 0 else None
    paths = [*(root/"Nikon_test/performance").glob("*.py"),
             *(root/"Nikon_test/calibration").glob("*.py"),
             root/"Nikon_test/recover_map.py", root/"Nikon_test/probing.py",
             root/"Nikon_test/DSCam.dll", root/"2d-finder/shared/hardware/NikonLV.py"]
    return {"commit": read("rev-parse", "HEAD"), "worktree": read("status", "--porcelain"),
            "acquisition_sha256": {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
                                   for p in sorted(paths) if p.is_file()}}


def csv_rows(path, rows):
    if rows:
        with path.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, rows[0])
            writer.writeheader()
            writer.writerows(rows)


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if args.mode == "plan":
        from .lab import motion_plan
        try:
            plan = motion_plan(args.recipe, args.sequence)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            p.error(str(exc))
        print(json.dumps(plan, indent=2, allow_nan=False))
        return
    if args.mode == "trace-report":
        with args.events.open(encoding="utf-8") as stream:
            print(json.dumps(trace_summary([json.loads(line) for line in stream]), indent=2, allow_nan=False))
        return
    if args.mode in ("com", "camera", "prepare", "motion"):
        from . import lab
        try:
            if args.mode == "motion" and args.review:
                plan = lab.motion_plan(args.recipe, args.sequence)
                print(json.dumps(plan, indent=2, allow_nan=False), flush=True)
                if input("Confirm clearance for this exact route, then type YES to move: ") != "YES":
                    p.error("Motion approval was not given")
                args.approve_motion = plan["approval_code"]
            lab.require_host(args)
        except (OSError, ValueError, EOFError) as exc:
            p.error(str(exc))
    if not 4 <= getattr(args, "repeats", 4) <= 200 or not 20 <= getattr(args, "frames", 20) <= 600:
        p.error("Use 4–200 repeats or 20–600 frames per block")
    out = local_run_path(args.mode, args.output_root)
    out.mkdir(parents=True, exist_ok=False)
    print(out, flush=True)
    meta = dict(mode=args.mode, host=socket.gethostname(), started_utc=datetime.now(timezone.utc).isoformat(),
                python=sys.version, git=git_info(), arguments={k: str(v) for k, v in vars(args).items()},
                clock=str(get_clock_info("perf_counter")), status="incomplete")
    write_json(out / "run.json", meta)
    trace = Trace()
    try:
        with trace.activate():
            if args.mode == "replay":
                result = replay.archived(args.archive)
                for name in ("bursts", "candidates", "short_cycles", "short_pairs"):
                    csv_rows(out / (name + ".csv"), result.pop(name))
            elif args.mode == "software":
                result = replay.software(args.image, out, args.repeats)
            elif args.mode == "com":
                result = lab.com_queries(args.repeats)
            elif args.mode == "camera":
                result = lab.camera_stream(args)
            elif args.mode == "prepare":
                result = lab.capture_recipe()
                write_json(out / "recipe.json", result)
                print(out / "recipe.json", flush=True)
            else:
                result = lab.run_motion(args, out)
        write_json(out / "results.json", result)
        meta["status"] = "complete"
    except BaseException as exc:
        meta.update(status="stopped", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if trace.events:
            with (out / "trace.jsonl").open("x", encoding="utf-8") as stream:
                for event in sorted(trace.events, key=lambda e: e["start_ns"]):
                    stream.write(json.dumps(event, allow_nan=False)+"\n")
            write_json(out / "trace_summary.json", trace_summary(trace.events))
        write_json(out / "run.json", meta)


if __name__ == "__main__":
    main()
