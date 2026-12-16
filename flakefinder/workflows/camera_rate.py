"""Measure delivered full-frame rate across manual exposures. Stationary camera only."""
import argparse
import socket
from pathlib import Path
from time import perf_counter

import numpy as np

from flakefinder.hardware.camera import NikonCamera, manual_exposure_us, valid_manual_exposure, verified_exposure
from flakefinder.imaging.images import write_json
from flakefinder.storage.local_output import local_run_path
from flakefinder.runtime import checkpoint


def measure(camera, exposure, seconds, *, initial=None):
    first = verified_exposure(camera, exposure, initial=initial).metadata
    times = [perf_counter()]
    ids = [first["frame_number"]]
    next_checkpoint = times[0] + .5
    while times[-1]-times[0] < seconds:
        if times[-1] >= next_checkpoint:
            checkpoint("measuring camera rate")
            next_checkpoint = times[-1] + .5
        m = camera.next_frame().metadata
        times.append(perf_counter())
        if any(m[k] != first[k] for k in ("exposure_us","exposure_mode","gain","mode","width","height","color")):
            raise RuntimeError("Camera settings changed during measurement")
        ids.append(m["frame_number"])
    dt = np.diff(times)
    gaps = np.diff(ids)
    return dict(exposure_us=exposure, metadata=first, intervals=len(dt),
                delivered_fps=len(dt)/(times[-1]-times[0]), median_ms=1000*np.median(dt),
                p95_ms=1000*np.percentile(dt,95), skipped_numbers=int(np.maximum(gaps-1,0).sum()),
                nonincreasing_numbers=int((gaps<=0).sum()), frame_numbers=ids,
                arrival_ms=(1000*(np.array(times)-times[0])).tolist())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ms", type=float, nargs="+", default=[40,20,10,5,2,80,40])
    p.add_argument("--seconds", type=float, default=10)
    p.add_argument("--output-root", type=Path)
    args = p.parse_args(argv)
    if not 1 <= args.seconds <= 300:
        p.error("Use a measurement duration of 1..300 seconds")
    try:
        exposures = [manual_exposure_us(ms) for ms in args.ms]
    except ValueError as exc:
        p.error(str(exc))
    out = local_run_path("camera_rate",args.output_root)
    out.mkdir(parents=True,exist_ok=False)
    result = dict(host=socket.gethostname(),status="started",runs=[])
    path = out/"rate.json"
    print(path,flush=True)
    try:
        with NikonCamera() as camera:
            initial = camera.next_frame()
            original = initial.metadata
            result["initial"] = original
            if (original["exposure_mode"] != 2 or original["trigger_mode"] != 0
                    or not valid_manual_exposure(original["exposure_us"])):
                raise ValueError("Set manual exposure and trigger off in the project viewer first")
            try:
                for ms, exposure in zip(args.ms, exposures, strict=True):
                    checkpoint("before camera exposure change")
                    row = measure(camera, exposure, args.seconds, initial=initial)
                    initial = None
                    result["runs"].append(row)
                    write_json(path,result)
                    print(f"{ms:g} ms: {row['delivered_fps']:.2f} delivered fps, "
                          f"p95 interval {row['p95_ms']:.1f} ms, {row['skipped_numbers']} skipped numbers",flush=True)
            finally:
                verified_exposure(camera, original["exposure_us"])
        result["status"] = "complete"
    except BaseException as exc:
        result.update(status="failed",error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        write_json(path,result)


if __name__ == "__main__":
    main()
