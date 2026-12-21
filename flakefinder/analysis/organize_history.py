"""Put completed Hematite sessions into physical collections and compact their administrative records."""

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
import zipfile

from flakefinder.analysis.history_browser import DATE, IMAGE, classify, collect, write_index
from flakefinder.history import PATH_MAP


COLLECTIONS = {
    "Mosaics and maps": "Mosaics", "Spectra and filters": "Spectra",
    "Calibration and references": "Calibration", "Layers and aperture": "Layers and aperture",
    "Focus and surface": "Focus and surface", "Diagnostics and setup": "Camera and setup",
    "Other acquisitions and reviews": "Studies", "Transfer bundles": "Reviews",
}
DESTINATIONS = set(COLLECTIONS.values()) | {"Reviews", "Snapshots"}
WRAPPERS = {
    "2026-11-20": {"take_home"},
    "2026-11-23": {"lab_results"},
    "2026-11-25": {"FlakeFinder_2026-11-25_lab_results", "lab_results"},
    "2026-12-01": {"FlakeFinder_2026-12-01_native-maps"},
    "2026-12-04": {"flakefinder"},
    "2026-12-07": {"earlier-runs"},
    "2026-12-16": {"research", "winter-2026"},
    "2026-12-17": {"local", "network", "research", "winter-2026"},
}
DEC17_SPECTRA = {
    "151031": "WSe2 terraces 50x 2.4 mm - 151031",
    "153524": "WSe2 terraces 540 nm 50x 2.4 mm - 153524",
    "154859": "WSe2 monolayer 50x 2.4 mm - 154859",
    "161144": "Gold cross spectrum 50x 2.4 mm - 161144",
    "163628": "Gold cross 440 nm 50x 2.4 mm - 163628",
}
VIEWER_LOGS = {"events.jsonl", "viewer.json", "result.json", "startup_stability.csv", "startup_stability.json"}
AUDIT_NAMES = {"PNG_CONVERSION", "TRANSFER_VERIFICATION.json", "_file-verification.jsonl",
               "full-export-manifest.json"}


def safe_path(root, relative):
    path = root / relative
    if (relative.is_absolute() or not path.is_relative_to(root) or path.resolve() != path):
        raise ValueError(f"Unsafe archive path: {path}")
    return path


def read(path):
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def move_destination(relative, path):
    day, name = relative.parts[0], path.name
    lower = name.lower()
    if name in AUDIT_NAMES or lower.startswith("lossless-tiff-"):
        return Path("_Browse/Original audits") / day / name
    date = Path(day)
    category = None
    if day == "2026-12-11" and relative.parts[1:] == ("research", day):
        return date / "Studies/Objective and aperture campaign"
    if name == "dec04-candidate":
        return date / "Studies/Linear and darkfield qualification"
    if name == "flake-session-20261202":
        return date / "Studies/Chip A imaging campaign"
    dec01 = {
        "FlakeFinder_2026-12-01_original-tiffs.zip": "Mosaics/Original tile frames",
        "FlakeFinder_2026-12-01_results": "Studies/Chip edge and flake survey",
        "FlakeFinder_2026-12-01_quick-review": "Reviews/Survey and speed review",
        "FlakeFinder_2026-12-01_sharp-mosaics": "Mosaics/Sharp full-chip mosaics",
    }
    if name in dec01:
        return date / dec01[name]
    if name.startswith("filter_reflectance_"):
        category = "Spectra"
        if day == "2026-12-17":
            name = DEC17_SPECTRA.get(name.split("_")[4], name)
    elif lower.startswith(("oxide-", "stationary-ref", "high-snr", "linear-dark", "camera-rate")):
        category = "Calibration"
    elif lower.startswith(("440nm-", "filter-", "spectr", "unfiltered")):
        category = "Spectra"
    elif lower.startswith(("layers", "mono-", "three-fields")):
        category = "Layers and aperture"
    elif (any(token in lower for token in ("mosaic", "map", "raster", "full_9x9", "sparse_9x9", "rotated_2x2", ".ome.tif"))
          or any(part in {"FlakeFinder_2026-12-01_native-maps", "FlakeFinder_2026-12-01_sharp-mosaics"} for part in relative.parts)):
        category = "Mosaics"
    elif lower.startswith(("report", "review", "index", "runs.", "runs-portable", "quick-review")):
        category = "Reviews"
    elif lower.startswith(("aperture", "viewer", "dec17-live", "dec17-exposure", "camera_", "camera-series",
                           "tango-status", "optics", "com_", "motion_", "latency-", "writer-rate")):
        category = "Camera and setup"
    if not category:
        category = COLLECTIONS[classify(Path(day) / name, (), {})]
    category_path = date / category
    if category_path.as_posix().casefold() == relative.as_posix().casefold():
        return relative
    return category_path / name


def map_relative(relative, moves):
    for parent in (relative, *relative.parents):
        if parent in moves:
            return moves[parent] / relative.relative_to(parent)
    return relative


def is_service_log(path):
    if path.name != "events.jsonl":
        return False
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        try:
            first = json.loads(stream.readline())
        except ValueError:
            return False
    return isinstance(first, dict) and first.get("schema_version") == 1 and first.get("event") == "starting"


def removable_record(path, paths, viewer):
    if viewer and path.name in VIEWER_LOGS:
        return "viewer log"
    if path.name == "aperture.json" and all(p.name in {"aperture.json", "events.jsonl"} for p in paths):
        return "standalone aperture check"
    if is_service_log(path) and (
        len(paths) == 1 or any(p.name in {"aperture.json", "tango-status.json", "frame_0001.json"} for p in paths)
    ):
        return "service dispatch log"
    if path.name == "tile.json" and len(paths) == 1 and path.parent.parent.name == "tiles":
        images = read(path).get("images")
        base = path.parent.parent.parent
        if isinstance(images, list) and images and all(
            isinstance(name, str) and not Path(name).is_absolute() and ".." not in Path(name).parts
            and not (base / name).exists() and not (base / name).with_suffix(".png").exists()
            and not (base / name).with_suffix(".source.png").exists() for name in images
        ):
            return "tile metadata without image payload in this run"
    if path.suffix in {".log", ".tmp"} and path.stat().st_size == 0:
        return "empty log or temporary file"
    return None


def plan_day(root, date):
    moves = {}
    directory = root / date

    def visit(path):
        relative = path.relative_to(root)
        safe_path(root, relative)
        if path.name in WRAPPERS.get(date, ()) and path.is_dir():
            for child in sorted(path.iterdir()):
                visit(child)
            return
        moves[relative] = move_destination(relative, path)

    for path in sorted(directory.iterdir()):
        if path.name in DESTINATIONS:
            # A folder already in its final location can still be cleaned.
            continue
        if date == "2026-12-11" and path.name == "research":
            campaign = path / date
            if list(path.iterdir()) == [campaign]:
                relative = campaign.relative_to(root)
                moves[relative] = move_destination(relative, campaign)
                continue
        visit(path)

    removed = {}
    extracted = {}
    all_files = []
    initial_dirs = []
    for folder in (directory, *sorted(directory.rglob("*"))):
        if not folder.is_dir():
            continue
        relative = folder.relative_to(root)
        safe_path(root, relative)
        initial_dirs.append(relative)
        paths = sorted(folder.iterdir())
        # Older recovery trees contain checksum manifests and preserved copies.
        if "PNG_CONVERSION" in relative.parts:
            all_files.extend(p.relative_to(root) for p in paths if p.is_file())
            continue
        viewer = next((name for name in relative.parts if name.startswith("viewer_")), None)
        survey = False
        if viewer:
            prefix = Path(*relative.parts[:relative.parts.index(viewer) + 1])
            survey = (root / prefix / "surface-survey.json").is_file()
            if survey:
                moves[prefix] = Path(date) / "Focus and surface" / "Saved perimeter survey"
        for path in paths:
            if not path.is_file():
                continue
            source = path.relative_to(root)
            safe_path(root, source)
            all_files.append(source)
            reason = removable_record(path, paths, viewer)
            if reason:
                removed[source] = reason
            elif viewer and not survey and path.suffix.lower() in IMAGE:
                stamp = viewer.split("_")[2]
                extracted[source] = Path(date) / "Snapshots" / f"{stamp}-{viewer.split('_')[-1]}-{path.name}"

    # Pull nested surveys out before their enclosing experiment moves.
    relocations = {**moves, **extracted}
    for source, target in relocations.items():
        if target.as_posix().casefold().startswith(source.as_posix().casefold() + "/"):
            raise ValueError(f"Cannot move {source} below itself: {target}")
    destinations = {}
    for original in all_files:
        if original in removed:
            continue
        target = map_relative(original, relocations)
        safe_path(root, target)
        previous = destinations.setdefault(str(target).casefold(), original)
        if previous != original:
            raise ValueError(f"Archive collision: {previous} and {original} both map to {target}")
    return moves, extracted, removed, initial_dirs, all_files


def archive_records(root, records, output):
    rows = []
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for relative, reason in records.items():
            raw = safe_path(root, relative).read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            archive.writestr(relative.as_posix(), raw)
            rows.append({"original_path": relative.as_posix(), "reason": reason, "sha256": sha, "bytes": len(raw)})
        archive.writestr("_inventory.json", json.dumps(rows, indent=2))
    with zipfile.ZipFile(output) as archive:
        for row in rows:
            original = safe_path(root, Path(row["original_path"]))
            contents = archive.read(row["original_path"])
            if contents != original.read_bytes() or hashlib.sha256(contents).hexdigest() != row["sha256"]:
                raise ValueError(f"Recovery archive verification failed: {original}")
    return rows


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def write_apertures(root, removed, destination):
    with destination.open("w", encoding="utf-8-sig", newline="") as stream:
        fields = ("source", "requested_mm", "before_mm", "after_mm", "objective_x", "status")
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for path, reason in removed.items():
            if reason != "standalone aperture check":
                continue
            data = read(root / path)
            before, after = data.get("before") or {}, data.get("after") or {}
            objective = after.get("objective")
            writer.writerow(dict(source=path.as_posix(), requested_mm=data.get("target_mm"),
                                 before_mm=before.get("aperture_mm"), after_mm=after.get("aperture_mm"),
                                 objective_x=objective[-1] if isinstance(objective, list) and objective else None,
                                 status=data.get("status")))


def execute(root, date, plan):
    moves, extracted, removed, directories, original_files = plan
    index = root / PATH_MAP
    state = json.loads(index.read_bytes()) if index.exists() else {"moves": {}, "sessions": {}}
    if date in state["sessions"]:
        raise ValueError(f"Session already organized: {date}")
    backup = root / "_Browse/Removed records"
    backup.mkdir(parents=True, exist_ok=True)
    bundle = backup / f"{date}.zip"
    inventory = archive_records(root, removed, bundle)
    if any(reason == "standalone aperture check" for reason in removed.values()):
        write_apertures(root, removed, backup / f"{date} aperture readings.csv")
    relocations = {**moves, **extracted}
    state["moves"].update({old.as_posix(): new.as_posix() for old, new in relocations.items()})
    state["sessions"][date] = {"original_files": len(original_files), "packed_files": len(inventory),
                               "original_directories": len(directories), "status": "in_progress"}
    write_json(index, state)
    finish_day(root, date, state)
    for relative in original_files:
        if relative not in removed and not safe_path(root, map_relative(relative, relocations)).is_file():
            raise FileNotFoundError(f"Relocated source missing: {relative}")
    complete_day(root, date, state)


def finish_day(root, date, state):
    bundle = root / "_Browse/Removed records" / f"{date}.zip"
    relocations = {Path(old): Path(new) for old, new in state["moves"].items() if Path(old).parts[0] == date}
    with zipfile.ZipFile(bundle) as archive:
        inventory = json.loads(archive.read("_inventory.json"))
        for entry in inventory:
            relative = Path(entry["original_path"])
            path = safe_path(root, relative)
            if not path.exists():
                continue
            if path.read_bytes() != archive.read(relative.as_posix()):
                raise ValueError(f"Source changed before packing: {path}")
            path.unlink()
    for old, new in sorted(relocations.items(), key=lambda item: -len(item[0].parts)):
        source, target = safe_path(root, old), safe_path(root, new)
        if source == target or not source.exists() or (source.is_dir() and not any(source.iterdir())):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError(target)
        source.rename(target)
    folders = [p.relative_to(root) for p in (root / date).rglob("*") if p.is_dir()]
    for relative in sorted(folders, key=lambda p: -len(p.parts)):
        path = safe_path(root, relative)
        if not any(path.iterdir()):
            path.rmdir()


def complete_day(root, date, state):
    session = state["sessions"][date]
    moved = sum(p.is_file() for p in (root / date).rglob("*"))
    audits = sum(p.is_file() for p in (root / "_Browse/Original audits" / date).rglob("*"))
    if moved + audits + session["packed_files"] != session["original_files"]:
        raise ValueError(f"Session file total changed unexpectedly: {date}")
    state["sessions"][date]["status"] = "complete"
    state["sessions"][date]["remaining_directories"] = sum(p.is_dir() for p in (root / date).rglob("*")) + 1
    write_json(root / PATH_MAP, state)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--date", action="append", help="Organize selected dates, otherwise all unorganized dates")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    root = args.archive.resolve(strict=True)
    index = root / PATH_MAP
    if index.exists():
        state = json.loads(index.read_bytes())
        sessions = state["sessions"]
        for date, value in sessions.items():
            if value["status"] == "in_progress":
                if not args.apply:
                    parser.error(f"Migration of {date} is in progress. Use --apply to resume it.")
                print(f"Resuming {date}", flush=True)
                finish_day(root, date, state)
                complete_day(root, date, state)
    else:
        sessions = {}
    dates = args.date or sorted(p.name for p in root.iterdir() if p.is_dir() and DATE.fullmatch(p.name))
    for date in dates:
        if not DATE.fullmatch(date) or not (root / date).is_dir():
            parser.error(f"Invalid session date: {date}")
        if date in sessions:
            continue
        plan = plan_day(root, date)
        moves, extracted, removed, dirs, files = plan
        print(f"{date}: {len(moves)} moves, {len(extracted)} individual images, "
              f"{len(removed)} records to pack, {len(files)} source files. {dict(Counter(removed.values()))}", flush=True)
        if args.apply:
            execute(root, date, plan)
        elif args.date:
            for old, new in moves.items():
                print(f"  {old} -> {new}")
    if args.apply:
        write_index(root, root, collect(root))


if __name__ == "__main__":
    main()
