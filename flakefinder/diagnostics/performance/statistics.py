"""Summaries for the shared host-clock traces and archived measurements."""

from bisect import bisect_left, bisect_right
from collections import defaultdict

import numpy as np


def distribution(values):
    if not len(values):
        return {"n": 0}
    arr = np.asarray(values, dtype=float)
    median = np.median(arr)
    return dict(n=len(arr), min=float(arr.min()), median=float(median),
                p95=float(np.percentile(arr, 95)), max=float(arr.max()),
                mad=float(np.median(np.abs(arr - median))))


def elapsed_ms(event):
    return (event["end_ns"] - event["start_ns"]) / 1e6


def shares(rows, total, fields):
    wall = sum(r[total] for r in rows)
    return {field: 100 * sum(r[field] for r in rows) / wall for field in fields} if wall else {}


# Earlier buckets take precedence when spans overlap. The enclosing phases
# retain the time between their more specific spans.
SECTIONS = {
    "com.getter": "com_getter_ms",
    "motion.relative_command": "command_ms",
    "motion.poll_sleep": "poll_sleep_ms",
    "preview.frame_wait": "frame_wait_ms",
    "camera.event_wait": "frame_wait_ms",
    "camera.explicit_guard": "guard_ms",
    "camera.get_image": "camera_transfer_ms",
    "camera.raw_copy": "camera_processing_ms",
    "camera.decode_metadata": "camera_processing_ms",
    "camera.frame_metadata": "camera_processing_ms",
    "camera.frame_validation": "camera_processing_ms",
    "camera.pixel_conversion": "camera_processing_ms",
    "motion.initial_read": "initial_read_ms",
    "motion.poll_read": "poll_read_ms",
    "motion.poll_and_settle": "poll_ms",
    "motion.xy_read": "xy_read_ms",
    "motion.controller_checks": "controller_checks_ms",
    "cycle.pre_move_verification": "precheck_ms",
    "cycle.z_move": "move_overhead_ms",
    "cycle.frame_selection": "frame_selection_ms",
    "camera.flush_frame": "frame_selection_ms",
    "cycle.frame_validation": "frame_validation_ms",
    "cycle.post_frame_verification": "postcheck_ms",
    "analysis.roi_track": "roi_ms",
    "analysis.log_energy": "metric_ms",
    "journal.serialize": "journal_ms",
    "journal.write": "journal_ms",
}
FIELDS = tuple(dict.fromkeys([*SECTIONS.values(), "other_ms"]))


def _cycle_breakdown(cycle, spans, starts):
    """Assign each foreground wall-clock interval to one timing bucket."""
    start, end = cycle["start_ns"], cycle["end_ns"]
    boundaries = defaultdict(list, {start: [], end: []})
    first = bisect_left(starts, start)
    last = bisect_right(starts, end, lo=first)
    for event in spans[first:last]:
        if event["end_ns"] <= end:
            field = SECTIONS[event["name"]]
            boundaries[event["start_ns"]].append((field, 1))
            boundaries[event["end_ns"]].append((field, -1))

    totals = dict.fromkeys(FIELDS, 0)
    active = dict.fromkeys(FIELDS, 0)
    previous = start
    field = "other_ms"
    for timestamp, changes in sorted(boundaries.items()):
        totals[field] += timestamp - previous
        for name, delta in changes:
            active[name] += delta
        field = next((name for name in FIELDS if active[name]), "other_ms")
        previous = timestamp
    return {name: ns / 1e6 for name, ns in totals.items()}


def trace_summary(events):
    """Summarize inclusive spans and exclusive acquisition cycle timings.

    Cycle buckets use foreground spans. Synchronous COM getters and the move
    command have separate buckets. Poll reads, polling and frame selection
    record their own time after assigning the nested work. Untraced time goes
    to other_ms. Background camera events retain their inclusive distributions
    because they can overlap the consumer's wait.
    """
    groups = defaultdict(list)
    by_thread = defaultdict(list)
    cycles = []
    for event in events:
        name = event["name"]
        if name == "cycle.height":
            cycles.append(event)
        if event["end_ns"] > event["start_ns"]:
            member = "." + event["member"] if "member" in event else ""
            groups[name + member].append(elapsed_ms(event))
            if name in SECTIONS:
                by_thread[event["thread"]].append(event)

    starts_by_thread = {}
    for thread, spans in by_thread.items():
        spans.sort(key=lambda event: event["start_ns"])
        starts_by_thread[thread] = [event["start_ns"] for event in spans]

    ledger = defaultdict(list)
    for cycle in cycles:
        thread = cycle["thread"]
        row = _cycle_breakdown(cycle, by_thread[thread], starts_by_thread.get(thread, ()))
        row.update(wall_ms=elapsed_ms(cycle), target_um=cycle["target_um"], error=cycle.get("error"))
        ledger[cycle["phase"]].append(row)
    result = {}
    for phase, rows in ledger.items():
        valid = [r for r in rows if r["error"] is None]
        result[phase] = dict(rows=rows, shares_pct=shares(valid, "wall_ms", FIELDS),
                             timing_ms={k: distribution([r[k] for r in valid]) for k in [*FIELDS, "wall_ms"]})
    return dict(span_ms={k: distribution(v) for k, v in groups.items()}, cycles=result)
