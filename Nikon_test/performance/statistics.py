"""Summaries for the shared host-clock traces and archived measurements."""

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


def trace_summary(events):
    """Partition each cycle using disjoint foreground spans.

    Background camera events retain their own distributions and can be joined
    to the consumer by frame identity. Adding them to foreground wait would
    count time twice.
    """
    groups = defaultdict(list)
    for event in events:
        if event["end_ns"] > event["start_ns"]:
            member = "." + event["member"] if "member" in event else ""
            groups[event["name"] + member].append(elapsed_ms(event))

    sections = {
        "cycle.pre_move_verification": "precheck_ms",
        "motion.initial_read": "initial_read_ms",
        "motion.relative_command": "command_ms",
        "motion.poll_read": "poll_read_ms",
        "motion.poll_sleep": "poll_sleep_ms",
        "preview.frame_wait": "frame_wait_ms",
        "camera.explicit_guard": "guard_ms",
        "cycle.frame_validation": "frame_validation_ms",
        "cycle.post_frame_verification": "postcheck_ms",
        "analysis.roi_track": "roi_ms",
        "analysis.log_energy": "metric_ms",
        "journal.serialize": "journal_ms",
        "journal.write": "journal_ms",
    }
    ledger = defaultdict(list)
    for cycle in (e for e in events if e["name"] == "cycle.height"):
        row = dict.fromkeys(sections.values(), 0.)
        for event in events:
            if (event["thread"] == cycle["thread"] and event["name"] in sections
                    and cycle["start_ns"] <= event["start_ns"] <= event["end_ns"] <= cycle["end_ns"]):
                row[sections[event["name"]]] += elapsed_ms(event)
        row["wall_ms"] = elapsed_ms(cycle)
        row["other_ms"] = row["wall_ms"] - sum(row[name] for name in set(sections.values()))
        row.update(target_um=cycle["target_um"], error=cycle.get("error"))
        ledger[cycle["phase"]].append(row)
    result = {}
    for phase, rows in ledger.items():
        valid = [r for r in rows if r["error"] is None]
        fields = sorted(set(sections.values()) | {"other_ms"})
        result[phase] = dict(rows=rows, shares_pct=shares(valid, "wall_ms", fields),
                             timing_ms={k: distribution([r[k] for r in valid]) for k in [*fields, "wall_ms"]})
    return dict(span_ms={k: distribution(v) for k, v in groups.items()}, cycles=result)
