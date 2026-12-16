"""Bounded stationary capture shared by the existing research and camera-series workflows."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
from shutil import disk_usage
from time import perf_counter, process_time, sleep

import numpy as np
import psutil

from flakefinder.imaging.images import require_scan_tiff, read_image, write_json, write_tiff
from flakefinder.imaging.flatfield import FlatFields, gain_view
from flakefinder.runtime import camera_preview_stream, checkpoint, observed, progress


class PixelMoments:
    """Welford moments in camera DN, masked at the digital floor and ceiling."""

    def __init__(self, shape, *, include_floor=False):
        self.mean = np.zeros(shape, np.float32)
        self.m2 = np.zeros_like(self.mean)
        self.count = np.zeros(shape, np.uint32)
        self.unconditional_mean = np.zeros_like(self.mean)
        self.unconditional_m2 = np.zeros_like(self.mean)
        self.samples = 0
        self.floor = np.zeros(3, np.int64)
        self.ceiling = np.zeros(3, np.int64)
        self.ceiling_mask = np.zeros(shape,bool)
        self.include_floor = include_floor

    def add(self, pixels):
        if pixels.dtype != np.uint8 or pixels.shape != self.mean.shape:
            raise ValueError("Burst requires a fixed native RGB24 frame shape")
        self.samples += 1
        for start in range(0, len(pixels), 64):
            sl = slice(start, start+64)
            chunk = pixels[sl]
            clipped = chunk==255
            valid = ~clipped if self.include_floor else (chunk > 0) & ~clipped
            self.floor += (chunk == 0).sum(axis=(0, 1))
            self.ceiling += clipped.sum(axis=(0, 1))
            self.ceiling_mask[sl] |= clipped
            count, mean = self.count[sl], self.mean[sl]
            count += valid
            delta = np.where(valid, chunk-mean, 0)
            mean += delta/np.maximum(count, 1)
            self.m2[sl] += delta*(chunk-mean)
            full = self.unconditional_mean[sl]
            delta = chunk-full
            full += delta/self.samples
            self.unconditional_m2[sl] += delta*(chunk-full)

    def write(self, output, gain=None):
        variance = np.full_like(self.m2, np.nan)
        for start in range(0, len(self.count), 64):
            sl = slice(start, start+64)
            count = self.count[sl]
            np.divide(self.m2[sl], np.maximum(count, 1)-1, out=variance[sl], where=count > 1)
        valid = self.count > 0
        self.mean[~valid] = np.nan
        full_variance = (self.unconditional_m2/(self.samples-1) if self.samples > 1
                         else np.full_like(self.unconditional_mean, np.nan))
        corrected = {}
        if gain is not None:
            if gain.ndim==2:
                gain = gain[...,None]
            squared = gain**2
            corrected = dict(measurement_mean_dn=self.mean*gain, measurement_variance_dn2=variance*squared,
                             measurement_unconditional_mean_dn=self.unconditional_mean*gain,
                             measurement_unconditional_variance_dn2=full_variance*squared)
        np.savez(output, mean_dn=self.mean, sample_variance_dn2=variance,
                 unconditional_mean_dn=self.unconditional_mean,
                 unconditional_sample_variance_dn2=full_variance, unconditional_samples=self.samples,
                 sample_std_dn=np.sqrt(variance), sample_count=self.count, valid=valid,
                 ceiling_mask_packed=np.packbits(self.ceiling_mask), **corrected)


def acquire_burst(camera, directory, first, guard, *, duration, limit=None, fps=2., retain=1,
                  roi=None, level=1, depth=2, verify=lambda: None, context=None, include_floor=False):
    """Never hold more than `depth` accepted frames plus the current camera frame."""
    if (duration is None and limit is None or duration is not None and duration <= 0
            or limit is not None and limit < 1 or fps < 0 or retain < 1 or depth < 1):
        raise ValueError("Specify a valid burst duration/count, rate and retention interval")
    require_scan_tiff(level)
    directory.mkdir(exist_ok=True)
    if (directory/"frames.jsonl").exists():
        raise FileExistsError("Burst already exists; preserve it and create a fresh attempt")
    if roi is not None:
        x, y, w, h = roi
        if min(x,y) < 0 or min(w,h) < 1 or y+h > first.pixels.shape[0] or x+w > first.pixels.shape[1]:
            raise ValueError("Burst ROI is outside the native sensor")
    else:
        x=y=0
        h,w=first.pixels.shape[:2]
    moments = PixelMoments((h,w,3), include_floor=include_floor)
    calibration = FlatFields().measurement([first.metadata],context or {})
    field = gain_view(calibration.field.gain,(h,w),(x,y)) if calibration.field is not None else None
    protected = (context or {}).get("exposure_roi",[])
    if any(min(u,v)<0 or min(a,b)<1 or u+a>first.pixels.shape[1] or v+b>first.pixels.shape[0]
           for u,v,a,b in protected):
        raise ValueError("A protected exposure ROI is outside the native sensor")
    result = dict(status="running", started_utc=datetime.now(timezone.utc).isoformat(), context=context or {},
                  flatfield=calibration.evidence(),
                  duration_s=duration, frame_limit=limit, rate_cap_fps=fps, retained_every=retain,
                  roi_xywh=roi, include_floor=include_floor, compression=dict(codec="zstd", level=level, predictor=2), queue_limit=depth,
                  received=0, analyzed=0, saved=0, intentionally_not_saved=0, missing_camera_ids=0,
                  dropped=0, failed=0, maximum_pending=0, backlog_wait_s=0., backlog_blocks=0, bytes=0, writer_s=0.)
    process = psutil.Process()
    start_rss = process.memory_info().rss
    result["rss_start_bytes"] = result["rss_sampled_peak_bytes"] = start_rss
    write_json(directory/"burst.json", result)
    pending = deque()
    start, cpu = perf_counter(), process_time()
    last_id, last_receipt = None, None
    frame = first

    def consume(row, pixels):
        tick = perf_counter()
        selected = pixels[y:y+h, x:x+w]
        if row.get("path"):
            image = directory/row["path"]
            if disk_usage(directory).free < selected.nbytes + 128*1024**2:
                raise RuntimeError("Insufficient space for the next burst image")
            write_tiff(image, selected, row["metadata"], zstd_level=level)
            row["bytes"] = image.stat().st_size
        moments.add(selected)
        row["mean_rgb_dn"] = selected.mean(axis=(0,1)).tolist()
        if field is not None:
            row["measurement_mean_rgb_dn"] = calibration.pixels(selected,origin=(x,y)).mean(axis=(0,1), dtype=np.float64).tolist()
        row["ceiling_fraction"] = (selected == 255).mean(axis=(0,1)).tolist()
        if protected:
            row["protected_ceiling_rgb_fraction"] = np.max([
                (pixels[v:v+b,u:u+a]==255).mean(axis=(0,1)) for u,v,a,b in protected],axis=0).tolist()
        row["consumer_s"] = perf_counter()-tick
        return row

    with (directory/"frames.jsonl").open("x", encoding="utf-8") as journal, ThreadPoolExecutor(max_workers=1) as writer:
        def finish():
            future, row = pending.popleft()
            try:
                row = future.result()
            except BaseException as exc:
                row["status"] = "failed"
                row["error"] = str(exc)
                result["failed"] += 1
                journal.write(json.dumps(row)+"\n")
                journal.flush()
                return exc
            row["status"] = "saved" if row.get("path") else "statistics_only"
            result["analyzed"] += 1
            result["saved" if row.get("path") else "intentionally_not_saved"] += 1
            result["bytes"] += row.get("bytes", 0)
            result["writer_s"] += row["consumer_s"]
            result["rss_sampled_peak_bytes"] = max(result["rss_sampled_peak_bytes"], process.memory_info().rss)
            journal.write(json.dumps(row)+"\n")
            journal.flush()
            return None

        error = None
        try:
            with camera_preview_stream():
                next_due = start
                while True:
                    checkpoint("Stationary high-SNR burst")
                    if result["received"] and ((limit is not None and result["received"] >= limit) or
                                              (duration is not None and perf_counter()-start >= duration)):
                        break
                    if len(pending) >= depth:
                        if not pending[0][0].done():
                            result["backlog_blocks"] += 1
                        before = perf_counter()
                        failure = finish()
                        result["backlog_wait_s"] += perf_counter()-before
                        if failure:
                            raise failure
                    while pending and pending[0][0].done():
                        failure = finish()
                        if failure:
                            raise failure
                    if fps:
                        wait = max(0., next_due-perf_counter())
                        if duration is not None:
                            wait = min(wait, max(0., start+duration-perf_counter()))
                        sleep(wait)
                    if result["received"] and duration is not None and perf_counter()-start >= duration:
                        break
                    if frame is None:
                        frame = camera.next_frame()
                    result["received"] += 1
                    number = result["received"]
                    metadata = frame.metadata
                    row = dict(index=number, metadata=metadata, elapsed_s=perf_counter()-start)
                    try:
                        guard.check(frame)
                        current_id = metadata["frame_number"]
                        receipt = metadata.get("received_monotonic_s", perf_counter())
                        if last_id is not None:
                            advance = (current_id-last_id) % 65536
                            if not 0 < advance < 32768 or receipt <= last_receipt:
                                raise RuntimeError("Repeated or reversed camera frame")
                            result["missing_camera_ids"] += advance-1
                        last_id, last_receipt = current_id, receipt
                    except BaseException as exc:
                        result["dropped"] += 1
                        row.update(status="rejected", error=str(exc))
                        journal.write(json.dumps(row)+"\n")
                        journal.flush()
                        raise
                    if (number-1) % retain == 0:
                        row["path"] = f"frame-{number:06d}.tif"
                    pending.append((writer.submit(consume, row, frame.pixels), row))
                    result["maximum_pending"] = max(len(pending), result["maximum_pending"])
                    frame = None
                    if fps:
                        next_due = perf_counter()+1/fps
                    if number == 1 or number % 8 == 0:
                        verify()
                        progress(f"High-SNR burst: {number} received, {result['saved']} saved, {len(pending)} pending")
                        observed("burst_storage", {k:result[k] for k in ("received","saved","missing_camera_ids","maximum_pending")})
                        write_json(directory/"burst.json",result)
                verify()
        except BaseException as exc:
            error = exc
        finally:
            capture_elapsed = perf_counter()-start
            while pending:
                failure = finish()
                if error is None:
                    error = failure
            result.update(status="complete" if error is None else "partial", capture_s=capture_elapsed,
                          elapsed_s=perf_counter()-start, process_cpu_s=process_time()-cpu,
                          floor_counts=moments.floor.tolist(), ceiling_counts=moments.ceiling.tolist())
            if result["received"] and capture_elapsed:
                result["accepted_fps"] = (result["received"]-result["dropped"])/capture_elapsed
                result["saved_fps"] = result["saved"]/result["elapsed_s"]
            if result["writer_s"]:
                result["consumer_fps"] = result["analyzed"]/result["writer_s"]
            if fps == 0 and result["status"] == "complete" and result["saved"] >= 5 and retain == 1:
                # The observed producer and consumer rates both bound the later run.
                limit_fps = .8 * min(result["accepted_fps"],result["consumer_fps"],30.)
                result["suggested_sustained_fps"] = max(.01, int(limit_fps*100)/100)
            if result["analyzed"]:
                try:
                    temporary = directory/"temporal-moments.partial.npz"
                    moments.write(temporary,field)
                    temporary.rename(directory/"temporal-moments.npz")
                    result["moments"] = "temporal-moments.npz"
                except OSError as exc:
                    error = error or exc
                    result.update(status="partial", moments_error=str(exc))
            result["error"] = str(error) if error else None
            write_json(directory/"burst.json", result)
    if error:
        raise error
    return result


def recorded_pixels(directory):
    import json
    directory = Path(directory)
    if not (directory/"frames.jsonl").is_file():
        old = json.loads((directory/"results.json").read_bytes())
        if old.get("test") != "noise-burst" or len(old.get("settings",[])) != 1:
            raise ValueError("Expected a native burst journal or a single historical noise stream")
        for row in old["settings"][0]["frames"]:
            path = directory/row["image"]
            yield read_image(path if path.is_file() else path.with_suffix(".png")), row["elapsed_s"]
        return
    with (directory/"frames.jsonl").open(encoding="utf-8") as journal:
        for line in journal:
            row = json.loads(line)
            if row["status"] == "saved":
                yield read_image(Path(directory)/row["path"]), row["elapsed_s"]
