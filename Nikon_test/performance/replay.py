"""Recompute the November 20 latency evidence from original logs and pixels."""

from collections import defaultdict
from functools import cache
from pathlib import Path
from datetime import datetime
from time import perf_counter_ns
from types import SimpleNamespace
import ctypes
import json

import numpy as np

from Nikon_test import probing as abi
from Nikon_test.calibration.camera import ConstantSettings, decode
from Nikon_test.calibration.crosses import CrossTracker, detect_crosses
from Nikon_test.calibration.focus import estimate_focus
from Nikon_test.calibration.focus_experiment import log_energy, save_png
from Nikon_test.calibration.images import gray, read_image, write_json
from Nikon_test.calibration.latency_trace import span
from Nikon_test.calibration.map_recipe import Z_TOL, objective_for
from Nikon_test.calibration.z_diagnostics import read_property
from .statistics import distribution, shares


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def frame_key(frame):
    return frame["number"], frame["sdk_end_time64"]


def cadence(groups):
    host, ticks, skipped, invalid = [], [], 0, 0
    for frames in groups:
        for a, b in zip(frames, frames[1:]):
            dt = b["received_s"] - a["received_s"]
            step = (b["number"] - a["number"]) % 65536
            if dt <= 0 or not 0 < step < 32768:
                invalid += 1
                continue
            host.append(1000 * dt)
            ticks.append(b["sdk_end_time64"] - a["sdk_end_time64"])
            skipped += step - 1
    return dict(host_ms=distribution(host), sdk_ticks=distribution(ticks), skipped=skipped,
                duplicate_or_reordered=invalid, delivered_fps=1000 * len(host) / sum(host) if host else None)


def score_changes(pixels, reference_score):
    return 100 * (log_energy(pixels, 1.) / reference_score - 1)


def burst_replay(root):
    """Evaluate frame choices before/after independently timestamped Z polls."""
    record = read_json(root / "experiment.json")
    rows, cases, deliveries = [], [], []
    for trial in record["trials"]:
        if trial["status"] != "complete" or trial.get("direction") == "return":
            continue
        before, *polls = trial["polls"]
        first = next(p for p in polls if abs(p["z_um"] - trial["target_um"]) <= Z_TOL)
        start, band, settled = trial["move_started_s"], first["end_s"], trial["settled_s"]
        frames = sorted(trial["frames"], key=lambda f: f["received_s"])
        deliveries.append(frames)
        by_key = {frame_key(f): f for f in frames}
        refs = [by_key[tuple(k)] for k in trial["baseline_keys"]]

        @cache
        def pixels(file):
            return np.rint(gray(read_image(root / file))).astype(np.uint8)

        stable = [pixels(f["file"]) for f in refs]
        stable_scores = [log_energy(im, 1.) for im in stable]
        ref_score = np.median(stable_scores)
        stable_average = np.mean(stable[1:], axis=0)
        reference_t = refs[0]["received_s"]
        requested_guard = (2 * refs[0]["exposure_us"] + refs[0]["shutter_delay_us"]) / 1e6
        choices = {
            "old_height": [f for f in frames if f["received_s"] < start][-1],
            "buffered_at_in_range": [f for f in frames if f["received_s"] <= band][-1],
            "first_after_in_range": next(f for f in frames if f["received_s"] > band),
            "first_60ms_after_in_range": next(f for f in frames if f["received_s"] >= band + .060),
            "buffered_at_settle": [f for f in frames if f["received_s"] <= settled][-1],
            "first_after_settle": next(f for f in frames if f["received_s"] > settled),
            "guard_from_in_range": next(f for f in frames if f["received_s"] >= max(settled, band + requested_guard)),
            "standard_fresh": refs[0],
        }
        for strategy, frame in choices.items():
            image = pixels(frame["file"])
            timestamp = frame["received_s"]
            released = max(timestamp, settled if strategy.endswith("settle") or strategy == "guard_from_in_range" else band)
            cases.append(dict(dataset=root.name, trial=trial["index"], strategy=strategy, frame=frame["number"],
                              sdk_end_time64=frame["sdk_end_time64"], host_delivery_ms=(timestamp-start)*1000,
                              after_in_range_ms=(timestamp-band)*1000, after_settle_ms=(timestamp-settled)*1000,
                              saving_vs_fresh_ms=(reference_t-released)*1000,
                              abs_log_error_pct=abs(score_changes(image, ref_score)),
                              mae_dn=float(np.mean(abs(image - stable_average)))))
        rows.append(dict(dataset=root.name, trial=trial["index"], step_um=abs(trial["target_um"] - trial["from_um"]),
                         direction="up" if trial["target_um"] > trial["from_um"] else "down",
                         initial_getter_ms=1000*(before["end_s"]-before["start_s"]),
                         interval_containing_command_ms=1000*(polls[0]["start_s"]-before["end_s"]),
                         post_command_polls=len(polls), first_in_range_ms=1000*(band-start),
                         confirmed_settle_ms=1000*(settled-start), fresh_delivery_ms=1000*(reference_t-start),
                         settle_after_in_range_ms=1000*(settled-band),
                         stable_span_pct=float(100*np.ptp(stable_scores)/ref_score)))
    return rows, cases, deliveries


def short_replay(root, obj):
    record = read_json(root / "experiment.json")
    final = record["trials"][-1]
    first_late = next(f for f in final["frames"] if frame_key(f) == tuple(final["late_keys"][0]))
    reference = read_image(root / first_late["file"])
    expected = np.asarray(record["initial_cross_xy_px"]) - [1184, 768]
    distance = lambda c: np.linalg.norm([c.x - expected[0], c.y - expected[1]])
    cross = min(detect_crosses(reference, obj), key=distance)
    if distance(cross) > 15:
        raise RuntimeError(f"Reference cross moved in {root}")
    tracker = CrossTracker(reference, [cross], obj.tracking_radius_px, obj.tracking_threshold)
    rows, scores, deliveries = [], defaultdict(list), []
    for t in record["trials"]:
        if t["status"] != "complete" or t["sweep"] == "return":
            continue
        frames = sorted(t["frames"], key=lambda f: f["received_s"])
        deliveries.append(frames)
        by_key = {frame_key(f): f for f in frames}
        band = t["in_range_s"]  # End of move wrapper, includes dwell in control.
        early = [by_key[tuple(k)] for k in t["early_keys"]]
        late = [by_key[tuple(k)] for k in t["late_keys"]]
        buffered = [f for f in frames if f["received_s"] <= band][-1]
        guarded = [f for f in frames if f["received_s"] >= band + .060][:2]

        @cache
        def score(file):
            _, roi, _, _ = next(tracker.extract(read_image(root / file)))
            if roi is None:
                raise RuntimeError(f"Cross tracking lost in {file}")
            return log_energy(roi, 1.)

        reference_score = np.mean([score(f["file"]) for f in late])
        pair_ms = 1000*(early[-1]["received_s"]-band)
        rows.append(dict(dataset=root.name, sweep=t["sweep"], trial=t["index"], z_um=t["actual_z_um"],
                         target_um=t["target_um"], delta_um=t["target_um"]-t["from_um"], dwell_s=t["dwell_s"],
                         wall_ms=t["cycle_s"]*1000, move_ms=t["move_s"]*1000, through_second_delivery_ms=pair_ms,
                         unpartitioned_checks_ms=1000*(t["cycle_s"]-t["move_s"])-pair_ms,
                         delivery_gap_ms=1000*(early[-1]["received_s"]-early[0]["received_s"]),
                         readback_error_um=t["post_frames_z_um"]-t["target_um"]))
        strategies = {"measured_early_pair": early, "late_reference_pair": late,
                      "buffered_plus_early": [buffered, early[0]], "host_60ms_guard_pair": guarded}
        for name, selection in strategies.items():
            values = [score(frame["file"]) for frame in selection]
            if len(values) != 2:
                continue
            scores[t["sweep"], name].append(dict(dataset=root.name, sweep=t["sweep"], trial=t["index"], strategy=name,
                                                delta_um=t["target_um"]-t["from_um"],
                                                actual_um=t["actual_z_um"], target_um=t["target_um"], first=values[0],
                                                second=values[1], pair_abs_error_pct=float(100*abs(np.mean(values)/reference_score-1)),
                                                first_abs_error_pct=float(100*abs(values[0]/reference_score-1)),
                                                frame_a=selection[0]["number"], frame_b=selection[1]["number"],
                                                pair_delivery_ms=(max(selection[-1]["received_s"],band)-band)*1000))
    fits = {}
    for (sweep, strategy), group in scores.items():
        if len(group) != sum(r["sweep"] == sweep for r in rows):
            continue
        fit = estimate_focus([r["actual_um"] for r in group for _ in range(2)],
                             [r[k] for r in group for k in ("first", "second")],
                             sample_groups=[r["target_um"] for r in group for _ in range(2)])
        fits.setdefault(sweep, {})[strategy] = fit
    return rows, scores, fits, deliveries


def mapper_runs(archive):
    results = {}
    for path in archive.rglob("events.jsonl"):
        manifest = path.with_name("run.json")
        if not manifest.is_file() or "recipe" not in (run := read_json(manifest)):
            continue
        groups = defaultdict(list)
        for line in path.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if "seconds" in e:
                label = e.get("capture", "fresh" if e.get("fresh") else "repeat") if e["kind"] == "frame" else e["kind"]
                if e.get("shared_readback"):
                    label += "_inside_pair"
                groups[label].append(e["seconds"]*1000)
        elapsed = (datetime.fromisoformat(run["ended_utc"]) -
                   datetime.fromisoformat(run["started_utc"])).total_seconds()
        results[path.parent.name] = dict(source=path.relative_to(archive).as_posix(), status=run["status"],
                                         events_ms={label: distribution(v) for label,v in groups.items()},
                                         elapsed_s=elapsed,
                                         sites=[{k: s.get(k) for k in ("id", "status", "elapsed_s", "direction_gap_um",
                                                                      "verification_ratio")} for s in run["sites"]])
    return results


def archived(archive):
    root = archive / "take_home" / "05_z_timing"
    timings, candidates, deliveries = [], [], []
    for name in ("2um_and_0p3um_bursts", "0p1um_fine_curve"):
        a, b, c = burst_replay(root / name)
        timings.extend(a)
        candidates.extend(b)
        deliveries.extend(c)
    map_dir = archive / "take_home" / "03_fast_3x3"
    run = read_json(map_dir / "run.json")
    obj = objective_for({**run["recipe"], "template": run["template"]}, map_dir)
    short_rows, short_pairs, fit_results, mode_stats = [], [], {}, {}
    for name in ("short_0p1um", "short_0p2um", "short_0p3um"):
        rows, pairs, fits, frames = short_replay(root / name, obj)
        short_rows.extend(rows)
        short_pairs.extend(r for group in pairs.values() for r in group)
        fit_results[name] = fits
        deliveries.extend(frames)
        mode_stats[name] = {}
        for mode in ("control", "fast"):
            group = [r for r in rows if r["sweep"].startswith(mode)]
            fields = ("move_ms", "through_second_delivery_ms", "unpartitioned_checks_ms")
            mode_stats[name][mode] = dict(
                timing_ms={k: distribution([r[k] for r in group]) for k in (*fields, "wall_ms", "delivery_gap_ms")},
                shares_pct=shares(group, "wall_ms", fields),
                exact_steps_ms=distribution([r["wall_ms"] for r in group
                                             if np.isclose(abs(r["delta_um"]), float(name[6:9].replace("p",".")))]))
    burst_stats, candidate_stats = {}, {}
    for dataset in sorted({row["dataset"] for row in timings}):
        group = [row for row in timings if row["dataset"] == dataset]
        burst_stats[dataset] = {k: distribution([row[k] for row in group]) for k in (
            "initial_getter_ms", "interval_containing_command_ms", "post_command_polls",
            "first_in_range_ms", "confirmed_settle_ms", "fresh_delivery_ms", "settle_after_in_range_ms")}
        selected = [row for row in candidates if row["dataset"] == dataset]
        candidate_stats[dataset] = {
            name: {k: distribution([row[k] for row in selected if row["strategy"] == name])
                   for k in ("saving_vs_fresh_ms", "abs_log_error_pct", "mae_dn", "after_in_range_ms")}
            for name in sorted({row["strategy"] for row in selected})}
    return dict(archive=str(archive), cadence=cadence(deliveries), bursts=timings, candidates=candidates,
                burst_stats=burst_stats, candidate_stats=candidate_stats,
                short_cycles=short_rows, short_pairs=short_pairs, short_fits=fit_results, short_modes=mode_stats,
                mapper=mapper_runs(archive))


def software(image_path, out, repeats):
    # File timing uses original PNGs. The ABI buffers/GetImage tests are separate.
    frame = read_image(image_path)
    obj = objective_for({"template": None, "objective": 50, "rotation_range_deg": 0,
                         "rotation_step_deg": 5, "match_threshold": .65,
                         "pixel_to_stage_um": [[1, 0], [0, 1]]}, out)
    mid = (np.array(frame.shape[1::-1])-1)/2
    cross = min(detect_crosses(frame, obj), key=lambda c: np.linalg.norm([c.x,c.y]-mid))
    tracker = CrossTracker(frame, [cross], obj.tracking_radius_px, obj.tracking_threshold)
    # Repack measured RGB pixels with an artificial SDK header for a host-only copy/decode control.
    height, width = frame.shape[:2]
    if frame.dtype != np.uint8 or frame.ndim != 3:
        raise ValueError("Use a recorded RGB24 cross PNG for the software benchmark")
    info = abi.ImageInfo()
    info.camera_type, info.width, info.height, info.color = 3, width, height, 1
    info.frame_size = frame.nbytes + abi.INFO_SIZE
    device = abi.Device()
    buffer = ctypes.create_string_buffer(frame[..., ::-1].tobytes() + bytes(info), info.frame_size)
    png = out / "software_sample.png"
    meta = SimpleNamespace(Position=1.25)
    guard = ConstantSettings()
    mock = SimpleNamespace(metadata=dict(exposure_mode=2, trigger_mode=0, sdk_image_info_hex="00"*256))
    for _ in range(repeats):
        with span("software.read_png"):
            frame = read_image(image_path)
        with span("software.track_roi"):
            _, roi, _, _ = next(tracker.extract(frame))
            if roi is None:
                raise RuntimeError("Sample cross tracking failed")
        with span("software.log_energy"):
            log_energy(roi, 1.)
        with span("software.metadata_guard"):
            guard.check(mock)
        with span("software.mock_raw_copy"):
            raw = buffer.raw
        with span("software.mock_abi_decode"):
            converted = decode(raw, frame.nbytes, info.frame_size, device)
    if not np.array_equal(converted.pixels, frame):
        raise RuntimeError("Synthetic ABI wrapper changed the original RGB pixels")
    start = perf_counter_ns()
    for _ in range(10000):
        read_property(meta, "Position")
    traced_batch_ms = (perf_counter_ns()-start)/1e6
    save_png(png, frame)
    write_json(out / "software_sample.json", {"source": str(image_path), "repeats": repeats})
    return dict(source=str(image_path), frame_wh=frame.shape[1::-1], roi_wh=roi.shape[1::-1],
                mock_getter_calls=10000, traced_mock_getter_total_ms=traced_batch_ms)
