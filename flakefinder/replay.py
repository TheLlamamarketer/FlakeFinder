"""Read recorded exposures in journal order, without a clock, simulator or device."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path

import cv2
import numpy as np

from flakefinder.datasets import read_journal, recorded_path, records
from flakefinder.imaging.images import native_image_path, read_image


@dataclass(frozen=True)
class Exposure:
    index: int
    pointer: str
    reference: str | None
    path: Path | None
    objective: int | None
    xy_mm: tuple | None
    z_um: float | None
    tile: str | None
    timing: dict
    metadata: dict
    record: dict


@dataclass(frozen=True)
class Capture:
    exposure: Exposure | None
    pixels: np.ndarray | None = None
    unavailable: str | None = None


def entries(doc):
    # A failed stack can retain readbacks without a saved ROI.
    if "tiles" in doc:
        key = "tiles"
    elif "frames" in doc and "images" not in doc:
        key = "frames"
    else:
        yield from records(doc)
        return
    for i, row in enumerate(doc[key]):
        exposures = list(records({key: [row]}))
        if not exposures and isinstance(row, dict):
            yield f"{key}/{i}", None, row, row.get("metadata") or {}
        for pointer, name, item, meta in exposures:
            yield pointer.replace(f"{key}/0", f"{key}/{i}", 1), name, item, meta


class Recording:
    """Immutable-order random access. Repeated poses retain distinct indices."""

    def __init__(self, journal):
        self.journal = Path(journal).resolve()
        self.document = doc = read_journal(self.journal)
        if not any(k in doc for k in ("frames", "tiles", "images", "sites", "samples", "status", "image_path")):
            raise ValueError("Expected a recorded acquisition journal")
        events = self.journal.with_name("events.jsonl")
        self.event_path = events if events.exists() and self.journal.name == "run.json" else None
        self.status = doc.get("status")
        self.error = doc.get("error")
        self.recipe = (doc.get("plan") or {}).get("recipe") or {}
        context = doc.get("context") or {}
        self.objective = doc.get("objective", self.recipe.get("objective", context.get("objective")))
        base = next((p.parent for p in self.journal.parents
                     if len(p.name) == 10 and p.name.replace("-", "").isdigit()), self.journal.parent)
        units = str(doc.get("readback_units", "um")).split(",")[0].strip()
        frames = []
        for pointer, ref, row, meta in entries(doc):
            actual = row.get("actual") or row.get("pose") or {}
            xy = actual.get("stage_mm", row.get("stage_mm"))
            if row.get("x_mm") is not None and row.get("y_mm") is not None:
                xy = row["x_mm"], row["y_mm"]
            is_tile = pointer.startswith("tiles/") or self.journal.name == "tile.json"
            z = actual.get("z_um") if is_tile else row.get("z_um", actual.get("z_um"))
            if units not in ("um", "\u00b5m"):
                z = None
            timing = {k: v for k, v in row.items() if k.endswith("_s") or k == "recorded_utc"}
            path = None
            if ref:
                try:
                    path = native_image_path(recorded_path(base, self.journal, ref))
                except ValueError:
                    pass  # Foreign workstation path without a unique local mapping.
            frames.append(Exposure(len(frames), pointer, ref, path,
                                   row.get("objective", self.objective),
                                   tuple(xy) if xy is not None else None, z,
                                   row.get("id") if is_tile else None, timing, meta, row))
        self.frames = tuple(frames)

    @property
    def events(self):
        """Raw acquisition events include discarded frames. Their indices differ from saved exposures."""
        return read_journal(self.event_path)["frames"] if self.event_path else []

    def select(self, *, xy_mm=None, z_um=None, objective=None, tile=None):
        """Exact readbacks only. Preserve every visit, including reverse sweeps."""
        return tuple(f for f in self.frames
                     if (xy_mm is None or f.xy_mm == tuple(xy_mm))
                     and (z_um is None or f.z_um == z_um)
                     and (objective is None or f.objective == objective)
                     and (tile is None or f.tile == tile))

    def capture(self, index=None, **pose):
        if index is None:
            matches = self.select(**pose)
            if len(matches) != 1:
                return Capture(None, unavailable="ambiguous" if matches else "unrecorded")
            frame = matches[0]
        elif not 0 <= index < len(self.frames):
            return Capture(None, unavailable="unrecorded")
        else:
            frame = self.frames[index]
            if pose and frame not in self.select(**pose):
                return Capture(None, unavailable="pose_mismatch")
        if frame.path is None:
            return Capture(frame, unavailable="unresolved" if frame.reference else "unsaved")
        if not frame.path.is_file():
            return Capture(frame, unavailable="missing")
        try:
            return Capture(frame, read_image(frame.path))
        except (OSError, ValueError, RuntimeError, cv2.error, EOFError) as exc:
            return Capture(frame, unavailable=f"unreadable: {exc}")

    def replay(self, **pose):
        for frame in self.select(**pose):
            yield self.capture(frame.index)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--frame", type=int, help="zero-based saved entry")
    parser.add_argument("--xy-mm", nargs=2, type=float)
    parser.add_argument("--z-um", type=float)
    parser.add_argument("--objective", type=int)
    parser.add_argument("--tile")
    parser.add_argument("--list", action="store_true", help="show matching readbacks without decoding")
    parser.add_argument("--verify", action="store_true", help="decode every matching image")
    parser.add_argument("--focus", action="store_true", help="run existing fixed-ROI stack analysis")
    args = parser.parse_args(argv)
    run = Recording(args.journal)
    pose = dict(xy_mm=args.xy_mm, z_um=args.z_um, objective=args.objective, tile=args.tile)
    rows = run.select(**pose)
    result = dict(status=run.status, error=run.error, objective=run.objective,
                  events_file=str(run.event_path) if run.event_path else None, entries=len(run.frames), matches=len(rows), tiles=len({r.tile for r in rows if r.tile}),
                  planned_sites=len((run.document.get("plan") or {}).get("sites") or []),
                  elapsed_s=run.document.get("elapsed_s"))
    if args.list:
        result["records"] = [dict(index=r.index, xy_mm=r.xy_mm, z_um=r.z_um, tile=r.tile,
                                  objective=r.objective, timing=r.timing, reference=r.reference) for r in rows]
    if args.verify:
        result["unavailable"] = {str(c.exposure.index): c.unavailable for c in run.replay(**pose)
                                 if c.unavailable}
    if args.frame is not None or (any(v is not None for v in pose.values()) and not args.list and not args.verify):
        c = run.capture(args.frame, **pose)
        result["capture"] = dict(unavailable=c.unavailable)
        if c.pixels is not None:
            result["capture"].update(index=c.exposure.index, path=str(c.exposure.path),
                                     shape=c.pixels.shape, dtype=str(c.pixels.dtype),
                                     timing=c.exposure.timing, frame_number=c.exposure.metadata.get("frame_number"))
    if args.focus:
        if run.status in ("failed", "aborted", "incomplete"):
            result["focus_unavailable"] = run.status
            print(json.dumps(result, indent=2))
            return 1
        from flakefinder.analysis.stack_replay import replay_stack
        if args.frame is not None or any(v is not None for v in pose.values()):
            parser.error("--focus requires the entire stack")
        try:
            result["focus"] = replay_stack(run.journal)
        except (ValueError, KeyError, OSError) as exc:
            result["focus_unavailable"] = str(exc)
    print(json.dumps(result, indent=2))
    failed = run.status in ("failed", "aborted", "incomplete")
    unavailable = result.get("unavailable") or result.get("capture", {}).get("unavailable")
    empty_query = not rows and any(v is not None for v in pose.values())
    return int(bool(failed or unavailable or "focus_unavailable" in result or empty_query))

