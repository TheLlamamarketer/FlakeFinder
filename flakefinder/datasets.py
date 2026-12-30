"""Read-only evidence discovery. SQLite stores references, never pixel arrays."""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
import os
import struct
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import sys
import zipfile

from PIL import Image
import tifffile

from .catalogue import JOURNALS, describe_readbacks, raise_error
from .history import PATH_MAP, history_path
from .imaging.images import native_image_path
from .workspace import ROOT, roots

IMAGES = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp", ".nd2", ".krz"}
JOURNALS_USED = JOURNALS | {
    "tile.json", "manifest.json", "burst.json", "capture.json", "frames.jsonl",
    "frames.json", "focus-search.json", "result.json", "exposure.json",
    "exposure-group.json", "site.json", "setup.json", "experiment.json",
    "first_frame_metadata.json", "pose.json", "observation.json", "measurements.json",
    "aperture.json", "series.json", "calibration.json", "profile.json",
}
LOCAL_EVIDENCE = {"dec11-review","terrace-edge-physics","gold-cross-linear",
                  "dec17-terrace-verified","dec17-manual-geometry","wse2-interior",
                  "unified-optics-averages","offline-fringe-averages"}
DEFAULT = ROOT / ".local" / "datasets.sqlite3"
SCHEMA = """
CREATE TABLE image_headers(root,path,stored_width,stored_height,mode,PRIMARY KEY(root,path));
CREATE TABLE exposures(dataset, path, optics, camera, PRIMARY KEY(dataset,path));
CREATE TABLE legacy_links(dataset,source,original,scope,PRIMARY KEY(dataset,source,original));
CREATE TABLE copies(root,path,container,entry,role,UNIQUE(root,path,container,entry));
CREATE TABLE roots(name PRIMARY KEY, location, available);
CREATE TABLE files(root, path, original, bytes, role, PRIMARY KEY(root,path));
CREATE TABLE notes(root,path,category,detail,PRIMARY KEY(root,path,category));
CREATE TABLE references_by_field(dataset,role,root,path,evidence);
CREATE TABLE settings(dataset,source,scope,value,PRIMARY KEY(dataset,source,scope));
CREATE TABLE checks(root, expected, resolved, status, source, UNIQUE(root,expected,source));
CREATE TABLE issues(root, path, reason);
CREATE TABLE datasets(id TEXT PRIMARY KEY, root, folder, original, date, kind, material,
 substrate, oxide_nm REAL, specimen, mounting, site, objective REAL, na REAL,
 aperture_mm REAL, illumination, nominal_nm REAL, physical_nm REAL, band, filter_placement,
 pixel_um, stage_mm, z_um REAL, rotation, rotation_unit, averaging, status, annotation,
 quality, calibration, evidence, UNIQUE(root,folder));
CREATE TABLE frames(dataset, path, source, pointer, role, scene INTEGER, exposure_us REAL,
 gain REAL, wb, width, height, frame_number, x_mm, y_mm, z_um, rotation, target_um,
 direction, repeat, clipped, quality, evidence, PRIMARY KEY(dataset,path));
CREATE TABLE profiles(dataset, reference, objective, camera, optics, band, placement, policy, gain_path, verified);
CREATE TABLE links(dataset, role, path, evidence);
CREATE TABLE focus(dataset PRIMARY KEY, positions, sweeps, z_min_um, z_max_um, metric, flags, candidate);
CREATE TABLE inventories(source, original, resolved, state, detail);
CREATE INDEX frame_modes ON frames(scene,dataset);
CREATE INDEX source_locations ON files(root,original);
CREATE VIEW stored_images AS SELECT f.*,h.stored_width,h.stored_height,h.mode
 FROM frames f JOIN datasets d ON d.id=f.dataset
 LEFT JOIN image_headers h ON d.root=h.root AND h.path=f.path;
CREATE VIEW sweeps AS
 SELECT root,date,mounting,site,objective,stage_mm,rotation,rotation_unit,
 count(DISTINCT aperture_mm) AS stops,group_concat(DISTINCT aperture_mm) AS settings,
 count(DISTINCT d.id) AS visits, sum(linear) AS linear_frames
 FROM datasets d JOIN coverage c ON d.id=c.dataset
 WHERE site IS NOT NULL AND mounting IS NOT NULL AND stage_mm IS NOT NULL
 AND objective IS NOT NULL AND aperture_mm IS NOT NULL AND c.known>0
 GROUP BY root,date,mounting,site,objective,stage_mm,rotation,rotation_unit
 HAVING count(DISTINCT aperture_mm)>1;
CREATE VIEW measurements AS SELECT d.*, f.path, f.source, f.pointer, f.role, f.scene,
 f.exposure_us,f.gain,f.wb,f.width,f.height,f.frame_number,f.x_mm,f.y_mm,
 f.z_um AS frame_z_um,f.rotation AS frame_rotation,f.target_um,f.direction,f.repeat,
 f.clipped,f.quality AS frame_quality,f.evidence AS frame_evidence
 FROM datasets d JOIN frames f ON d.id=f.dataset;
CREATE VIEW coverage AS SELECT dataset,count(*) AS images,count(scene) AS known,
 sum(CASE WHEN scene=80 THEN 1 ELSE 0 END) AS linear,
 CASE WHEN count(DISTINCT scene)>1 THEN 'mixed'
 WHEN count(scene)=0 THEN 'unknown' WHEN count(scene)<count(*) THEN 'partial'
 WHEN min(scene)=80 THEN 'linear' ELSE 'other' END AS scene_scope FROM frames GROUP BY dataset;
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def scalar(value):
    return encode(value) if isinstance(value, (list, tuple, dict)) else value


def insert(db, table, row):
    columns = ",".join('"' + k + '"' for k in row)
    db.execute(f"INSERT INTO {table} ({columns}) VALUES ({','.join('?' for _ in row)})",
               tuple(map(scalar, row.values())))


def rows(path):
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            yield from csv.DictReader(stream)


def relative(name):
    win = PureWindowsPath(name)
    if win.drive or win.root or ".." in win.parts or not win.parts:
        raise ValueError(f"Unresolved non-local reference: {name}")
    return Path(*win.parts)


def role(path):
    suffix = path.suffix.lower()
    if suffix in IMAGES:
        if suffix==".krz" or any("mask" in part.lower() for part in path.parts[:-1]):
            return "annotation"
        return "annotation" if re.search(r"mask|annotat|roi[s.-]|manual-edge",path.name,re.I) else "image"
    if suffix in (".npy", ".npz") or re.search("mask|annotat|roi[s.-]|manual-edge", path.name, re.I):
        return "annotation" if re.search("mask|annotat|roi[s.-]|manual-edge", path.name, re.I) else "array"
    if suffix in (".json", ".jsonl"):
        return "journal"
    return "file"


def image_shape(image):
    """Read only stored dimensions. Large mosaics must never be expanded here."""
    if image.suffix.lower() in (".tif", ".tiff"):
        with tifffile.TiffFile(image) as tif:
            page = tif.pages[0]
            return page.imagewidth, page.imagelength, str(page.dtype)
    if image.suffix.lower()==".png":
        with image.open("rb") as stream:
            header = stream.read(26)
        if len(header)!=26 or header[:8]!=b"\x89PNG\r\n\x1a\n" or header[12:16]!=b"IHDR":
            raise ValueError("Invalid PNG header")
        return (*struct.unpack(">II", header[16:24]), "PNG depth "+str(header[24]))
    with Image.open(image) as header:
        return header.width, header.height, header.mode


def camera(meta):
    """Only decode camera records linked to this image. Reference profiles stay separate."""
    meta = meta or {}
    profile = meta.get("recorded_camera_profile") or {}
    processing = profile.get("processing") or {}
    data = describe_readbacks({"metadata": meta}) if meta else {}
    sdk = data.get("sdk_scene_code")
    reported = processing.get("scene", meta.get("scene_code"))
    scene = sdk if sdk is not None else reported
    problem = data.get("sdk_metadata_error")
    if sdk is not None and reported is not None and sdk != reported:
        problem = "scene_conflict"
    if problem:
        scene = None
    if isinstance(scene, str) and scene.isdigit():
        scene = int(scene)
    return dict(scene=scene, exposure_us=meta.get("exposure_us", profile.get("exposure_us")),
                gain=meta.get("gain", profile.get("gain")),
                wb=meta.get("white_balance_rgb") or profile.get("white_balance_rgb") or data.get("white_balance_rgb"),
                width=meta.get("width"), height=meta.get("height"),
                frame_number=meta.get("frame_number"), quality=problem)


def records(doc):
    """Yield the actual journal field location and each explicitly named exposure."""
    for key in ("tiles", "frames", "samples", "sites", "rows", "measurements", "captures", "images_saved"):
        seq = doc.get(key)
        if not isinstance(seq, list):
            continue
        for i, item in enumerate(seq):
            if isinstance(item, str):
                yield f"{key}/{i}", item, {}, {}
                continue
            if not isinstance(item, dict):
                continue
            prefix = f"{key}/{i}"
            for field in ("path", "file", "crop", "full_frame_path", "full_path", "full_image", "image_path"):
                name = item.get(field)
                if isinstance(name, str) and Path(name).suffix.lower() in IMAGES:
                    yield prefix, name, item, item.get("metadata") or {}
            if item.get("images") and isinstance(item["images"], list):
                yield from members(item, prefix)
            if isinstance(item.get("samples"), list):
                for n, sample in enumerate(item["samples"]):
                    if isinstance(sample, dict):
                        yield from members(sample, f"{prefix}/samples/{n}")
    if isinstance(doc.get("images"), list):
        yield from members(doc, "")
    for key in ("image_path","full_frame_path","reference_image","saved_path","full_image"):
        if isinstance(doc.get(key),str) and Path(doc[key]).suffix.lower() in IMAGES:
            yield key, doc[key], doc, doc.get("metadata") or {}


def members(item, prefix):
    images = item["images"]
    metadata = item.get("frames", [])
    for i, name in enumerate(images):
        if not isinstance(name, str):
            continue
        # A dither site header belongs only to its first numbered image.
        meta = {}
        if isinstance(metadata, list) and len(metadata) == len(images):
            meta = metadata[i].get("metadata", metadata[i]) if isinstance(metadata[i], dict) else {}
        elif i == 0 and item.get("metadata") and (len(images) == 1 or
                (item.get("frame_numbers") or [None])[0] == item["metadata"].get("frame_number") is not None):
            meta = item["metadata"]
        yield f"{prefix}/images/{i}", name, item, meta


def metadata(doc):
    """Recorded fields only. Keep nominal settings and camera readback scopes distinct."""
    opt = doc.get("optics") or {}
    oxide = doc.get("oxide") or {}
    config = doc.get("configuration") or {}
    if not isinstance(config, dict):
        config = {}
    if not isinstance(opt, dict):
        opt = {}
    if not isinstance(oxide, dict):
        oxide = {}
    return dict(
        objective=doc.get("objective") or doc.get("objective_operator_confirmed") or doc.get("objective_operator_selected"),
        na=doc.get("numerical_aperture", doc.get("na")), aperture_mm=opt.get("aperture_mm", doc.get("aperture_mm")),
        specimen=doc.get("specimen") or doc.get("chip_id") or config.get("specimen"),
        material=doc.get("material"), substrate=doc.get("substrate"),
        oxide_nm=doc.get("oxide_nm", doc.get("oxide_thickness_nm", oxide.get("thickness_nm"))),
        mounting=doc.get("mounting_id") or doc.get("mounting_label"), site=doc.get("site") or doc.get("feature_id"),
        illumination=doc.get("illumination") or doc.get("illumination_operator_recorded"),
        filter_placement=doc.get("filter_placement"), nominal_nm=doc.get("filter_nm"),
        pixel_um=doc.get("pixel_to_stage_um", doc.get("um_per_pixel", doc.get("pixel_size_um"))),
        stage_mm=doc.get("stage_mm", doc.get("xy_mm")), z_um=doc.get("z_um"),
        rotation=doc.get("stage_rotation_deg", doc.get("stage_rotation_native")),
        rotation_unit=doc.get("stage_rotation_unit_code", doc.get("rotation_unit_code")),
        averaging=doc.get("averaging", doc.get("frames_averaged", doc.get("average_count"))),
        status=doc.get("status"), calibration=doc.get("calibration_path") or doc.get("calibration_id"),
        date=doc.get("started_utc") or doc.get("created_utc") or doc.get("recorded_utc") or doc.get("utc"))


def read_journal(file):
    if file.suffix == ".jsonl":
        return {"frames": [json.loads(line) for line in file.read_bytes().splitlines() if line.strip()]}
    doc = json.loads(file.read_text(encoding="utf-8-sig"))
    if isinstance(doc, list):
        return {"frames": doc}
    if not isinstance(doc, dict):
        raise ValueError("Expected journal object or frame list")
    return doc


def describe(folder, ancestors, root, original, annotations):
    values, evidence, flags = {}, {}, []
    def put(key, value, source, provenance="recorded"):
        if value is None or value=="":
            return
        if key in values and values[key]!=value and key in ("material","substrate","objective","aperture_mm","mounting","specimen","oxide_nm"):
            if not isinstance(value,dict) and provenance=="recorded":
                flags.append("check_context:"+key)
        if key not in values:
            values[key] = value
            evidence[key] = [provenance, source]

    kind = "images"
    name = original
    for path, doc in ancestors:
        # Keep provenance portable, including on machines with different drive letters.
        location = path.as_posix()
        if path.parent == folder and kind == "images":
            kind = path.stem
        if path.parent != folder and path.name not in (
                "run.json", "manifest.json", "observation.json", "burst.json", "capture.json",
                "context.json", "setup.json", "experiment.json", "pose.json", "tile.json"):
            continue
        for scope in ("", "context", "measured_pose", "site_pose", "actual", "configuration"):
            item = doc.get(scope) if scope else doc
            if not isinstance(item, dict):
                continue
            for key, value in metadata(item).items():
                if key == "date" and value:
                    value = str(value)[:10]
                if key == "status" and path.parent != folder:
                    continue
                if scope == "configuration" and key not in ("specimen", "mounting", "objective"):
                    continue
                put(key, value, location + ("#"+scope if scope else ""))
        if isinstance(doc.get("sites"), list) and doc.get("pixel_to_stage_um"):
            put("calibration", location, location)
            kind = "dither"
        for band in doc.get("bands") or []:
            if not isinstance(band, dict) or not band.get("attempt") or band["attempt"] not in folder.parts:
                continue
            label = str(band.get("label", ""))
            put("band", label, location)
            found = re.fullmatch(r"(\d+)nm", label)
            if found:
                put("nominal_nm", int(found[1]), location)
            if band.get("status") != "complete":
                flags.append("band_status:" + str(band.get("status")))
        if path.name == "run.json" and isinstance(doc.get("bands"), list):
            kind = "spectral"
            if doc.get("status") != "complete":
                flags.append("run_status:" + str(doc.get("status")))
            if values.get("nominal_nm") == 540 and "20261216_175452" in path.parent.name:
                for note in path.parent.glob("*.txt"):
                    if re.search(r"540\s*nm.*560\s*nm", note.read_text(errors="replace"), re.I | re.S):
                        put("physical_nm", 560, note.as_posix(), "documented")
            if values.get("nominal_nm") and "physical_nm" not in values:
                flags.append("physical_filter_unconfirmed")
        if path.name == "profile.json" and "gain_file" in doc:
            kind = "flatfield"
    if re.match(r"\d{4}-\d\d-\d\d/", original):
        put("date", original[:10], "archive date folder", "inferred")
    specimen = str(values.get("specimen", "")).lower()
    for label in ("WSe2", "MoS2", "WS2", "hBN"):
        if label.lower() in specimen:
            put("material", label, evidence["specimen"][1])
        elif re.search(rf"(?<![a-z]){label}(?![a-z])", name, re.I):
            put("material", label, "directory label", "inferred")
    if values.get("material") == "WSe2" and specimen in ("annotated-wse2", "wse2-chip"):
        if original.startswith(("2026-12-15/", "2026-12-16/", "2026-12-17/")) and root=="history":
            put("substrate", "SiO2/Si", "docs/lab/2026-12-15_INVENTORY.md:25", "documented")
            put("oxide_nm", 90, "docs/lab/2026-12-15_INVENTORY.md:25 (nominal)", "documented")
    if root=="archive" and ("PDMS" in folder.parts or "SiO2" in folder.parts):
        put("substrate", "PDMS" if "PDMS" in folder.parts else "SiO2", "folder label", "inferred")
    if "Dataset" in folder.parts and root == "archive":
        kind = "legacy_examples"
        flags.append("external_prototype_labels_only")
        if "mono" in folder.parts:
            put("annotation", "folder_mono", "directory label", "inferred")
    if isinstance(values.get("site"),dict):
        values["site"] = values["site"].get("id")
    site = values.get("site")
    if isinstance(site, str) and site in annotations and values.get("specimen") == "wse2-chip" and values.get("objective")==20:
        put("annotation", "independent_1L_field", annotations[site], "documented")
        flags.append("field_label_only_register_roi")
    if isinstance(site,str) and site.startswith("annotated-") and values.get("material")=="WSe2":
        put("annotation", "provisional_terraces", evidence["site"][1], "inferred")
        flags.append("provisional_layers")
    if values.get("nominal_nm") in (540,580) and "2026-12-17/" in original and specimen == "wse2-chip":
        flags.append("verify_filter_identity")
    if (root=="history" and original.startswith("2026-12-17/") and "WSe2 monolayer 50x" in folder.as_posix()
            and values.get("specimen")=="wse2-chip" and values.get("mounting")=="wse2-20261217-150207"
            and (ROOT/"results/offline-optics-followup/README.md").is_file() and values.get("nominal_nm")):
        put("annotation","reported_1L_spectral_roi","results/offline-optics-followup/README.md:9","documented")
        flags.append("spectral_roi_only_no_native_mask_transfer")
    if "oxide_nm" in values:
        for path, doc in ancestors:
            if isinstance(doc.get("oxide"),dict) and doc["oxide"].get("evidence"):
                flags.append("oxide_evidence:"+str(doc["oxide"]["evidence"]))
                break
    if values.get("specimen")=="wse2-chip" and values.get("oxide_nm")==90:
        flags.append("nominal_oxide_only")
    if values.get("status") in ("failed", "aborted","running"):
        flags.append("incomplete_or_rejected")
    if not values.get("specimen") and kind == "images":
        flags.append("context_unresolved")
    if "rotation" in values and "rotation_unit" not in values:
        flags.append("rotation_scale_unverified")
    for path, doc in ancestors:
        if path.parent==folder and path.name=="run.json" and isinstance(doc.get("bands"),list):
            kind="spectral_run"
        if path.parent==folder and path.name=="manifest.json" and doc.get("sites") and doc.get("pixel_to_stage_um"):
            kind="dither"
        if path.name == "stack.json" and path.parent == folder:
            kind="focus"
        if path.name=="manifest.json" and path.parent == folder and doc.get("aperture_limits_mm"):
            kind="campaign"
        if path.parent==folder and path.name=="calibration.json" and doc.get("pixel_to_stage_um"):
            put("calibration",path.as_posix(),path.as_posix())
            kind="scale_calibration"
        if path.name == "burst.json" and path.parent == folder:
            put("averaging", {key: doc[key] for key in ("saved", "analyzed", "retained_every",
                "moments", "intentionally_not_saved", "missed_camera_ids", "dropped", "failed")
                if key in doc}, path.as_posix())
            if doc.get("dropped") or doc.get("missed_camera_ids") or doc.get("failed"):
                flags.append("incomplete_burst")
    for prop in ("date","material","substrate","oxide_nm","annotation","site","na","pixel_um","objective",
                 "aperture_mm","illumination","mounting","calibration","nominal_nm","physical_nm"):
        evidence.setdefault(prop,["unknown",None])
    return dict(id=hashlib.sha256(f"{root}/{original}".encode()).hexdigest()[:20],
                root=root, folder=folder.as_posix(), original=original, kind=kind,
                quality=flags, evidence=evidence, **values)


def focus_record(doc, frames):
    rows = doc.get("frames", [])
    positions = {x.get("target_um") for x in rows if isinstance(x, dict)} - {None}
    measured = [x.get("z_um") for x in rows if isinstance(x, dict) and isinstance(x.get("z_um"), (float, int))]
    flags = []
    if not doc.get("objective"):
        flags.append("missing_objective")
    if not doc.get("roi_xywh"):
        flags.append("unknown_crop")
    if any(not isinstance(row,dict) or not row.get("direction") or row.get("target_um") is None
           for row in rows):
        flags.append("unresolved_sweep")
    if doc.get("status") != "complete":
        flags.append("not_complete")
    if len(positions) < 5:
        flags.append("fewer_than_five_targets")
    if not rows or len(measured) != len(rows) or not all(map(math.isfinite, measured)):
        flags.append("missing_readback")
    if not str(doc.get("readback_units", "")).startswith(("um,", "um ", "\u00b5m,")) and doc.get("readback_units") != "um":
        flags.append("unverified_units")
    if len(frames) != len(rows) or any(row["role"] == "missing" for row in frames):
        flags.append("check_frame_coverage")
    if any(row["quality"] for row in frames):
        flags.append("frame_review")
    if len({(row["scene"], row["exposure_us"], row["gain"], scalar(row["wb"])) for row in frames}) > 1:
        flags.append("mixed_profile")
    if any(any(row[key] is None for key in ("exposure_us","gain","wb","width","height")) for row in frames):
        flags.append("incomplete_camera_settings")
    if any(row["scene"] is None for row in frames):
        flags.append("unknown_scene")
    return dict(positions=len(positions), sweeps=sorted({str(r.get("direction", "")) for r in rows}),
                z_min_um=min(measured, default=None), z_max_um=max(measured, default=None),
                metric=doc.get("selected_focus_curve"), flags=flags, candidate=int(not flags))


def frame_row(name, journal, pointer, record, meta, missing):
    data = camera(meta)
    xy = record.get("stage_mm") or (record.get("actual") or {}).get("stage_mm") or [None, None]
    return dict(path=name, source=journal, pointer=pointer, role="missing" if missing else "frame",
                x_mm=record.get("x_mm", xy[0]), y_mm=record.get("y_mm", xy[1]),
                z_um=record.get("z_um", record.get("readback_z_um")),
                rotation=record.get("rotation_readback", record.get("stage_rotation_deg")),
                target_um=record.get("target_um"), direction=record.get("direction"),
                repeat=record.get("repeat",record.get("index")),
                clipped=record.get("clipped_channel_fraction",record.get("clip",record.get("ceiling_fraction"))),
                evidence={"camera":"recorded" if meta else "unknown", "position":"recorded" if record else "unknown"},
                **data)


def recorded_path(base, file, ref):
    """Resolve journal references using the same archive layout for indexing and replay."""
    win = PureWindowsPath(ref)
    if win.is_absolute() and ".." not in win.parts:
        # Never probe a foreign workstation path. Map by a matching parent context.
        indexes = [i for i, part in enumerate(win.parts[:-1]) if part == file.parent.name]
        if len(indexes) != 1:
            raise ValueError("unresolved workstation path: "+ref)
        ref = Path(*win.parts[indexes[0]+1:]).as_posix()
    rel = relative(ref)
    local = file.parent / rel
    # Camera journals use both run-relative and capture-relative names.
    if len(rel.parts)>1 and rel.parts[0] == file.parent.name:
        local = file.parent.parent / rel
    elif file.name == "tile.json" and rel.parts[0] == file.parent.parent.name:
        local = file.parent.parent.parent / rel
    if file.name in ("run.json","tile.json") and not native_image_path(local).is_file():
        # Some tile folders were split out of the scan for restoration.
        session = file.relative_to(base).parts[0]
        for ancestor in (local.parent, *local.parent.parents):
            if ancestor == base or ancestor.name == session:
                break
            if re.search(r"20[0-9]{6}$",ancestor.name):
                candidate = base/session/"Mosaics"/"Original tile frames"/ancestor.name/local.relative_to(ancestor)
                if native_image_path(candidate).is_file():
                    local = candidate
                break
    return local


def collect_frame(db, root, base, file, pointer, ref, item, meta, frames):
    try:
        local = recorded_path(base, file, ref)
    except ValueError as exc:
        db.execute("INSERT INTO issues VALUES(?,?,?)", (root, str(file), str(exc)))
        return
    actual = native_image_path(local)
    found = actual.is_file()
    expected = local.relative_to(base).as_posix()
    name = actual.relative_to(base).as_posix()
    journal = file.relative_to(base).as_posix()
    if name != expected or not found:
        db.execute("INSERT OR IGNORE INTO checks VALUES(?,?,?,?,?)",
                   (root, expected, name if found else None, "companion" if found else "missing", journal))
    row = frame_row(name, journal, pointer, item, meta, not found)
    row["profile"] = (meta or {}).get("recorded_camera_profile")
    if meta and meta.get("sdk_image_info_hex") and row["scene"] is not None:
        from .hardware.camera import recorded_profile

        decoded=json.loads(encode(recorded_profile(meta)))
        if not row["profile"]:
            row["profile"]=decoded
        elif decoded != row["profile"]:
            row.update(scene=None,quality="sdk_profile_disagreement",profile=None)
    if row["profile"]:
        row["profile"] = dict(row["profile"])
        for key in ("width","height","exposure_mode","exposure_us","gain","mode","color",
                    "trigger_mode","roi_left","roi_top"):
            if key in meta:
                row["profile"][key] = meta[key]
    row["evidence"]["declared"] = ref
    for key in ("combined_samples","combined_count","average_count","frames_averaged",
                "repetitions","sequence_number","cycle","exposure_index","repeat_index",
                "analyzed_only","aperture_mm","actual_exposure_us","measurement_id","band",
                "z_before_um","z_after_um","pose_source","direction","clip","color_order"):
        if key in item:
            row["evidence"][key]=item[key]
    if item.get("roi_xywh") is not None:
        row["evidence"]["roi_xywh"] = item["roi_xywh"]
    if isinstance(item.get("metadata"),dict) and item["metadata"].get("recorded_camera_profile") and row["scene"] is not None:
        row["evidence"]["scene"]=["recorded", journal+"#"+pointer]
    if item.get("status") is not None:
        row["evidence"]["status"] = item["status"]
    if isinstance(item.get("metadata"),dict) and len(item.get("images") or [])>1 and not meta:
        row["evidence"]["scope"] = "site or group metadata only"
    row["evidence"]["dimensions_scope"] = "delivered_sensor" if row["width"] else "unknown"
    row["evidence"]["camera"] = "recorded" if meta else "unknown"
    if "stage_mm" in item or "actual" in item:
        row["evidence"]["stage"] = "recorded"
    if item.get("clipped_channel_fraction") is not None:
        row["evidence"]["clipping"] = "clipped_channel_fraction"
    if item.get("ceiling_fraction") is not None:
        row["evidence"]["clipping"] = "ceiling_fraction"
    if item.get("clip") is not None:
        row["evidence"]["clipping"] = "clip"
    if isinstance(item.get("pose"),dict):
        pose = item["pose"]
        if row["z_um"] is None:
            row["z_um"] = pose.get("z_um")
        if pose.get("stage_mm") and row["x_mm"] is None:
            row["x_mm"],row["y_mm"] = pose["stage_mm"]
        if row["rotation"] is None:
            row["rotation"] = pose.get("stage_rotation_deg")
        row["evidence"]["stage"] = "recorded:pose"
    existing = frames.get(actual)
    if existing is None or (existing["scene"] is None and not existing["quality"] and row["scene"] is not None):
        frames[actual] = row
    elif row["scene"] is not None and existing["scene"] is not None and row["scene"] != existing["scene"]:
        existing.update(scene=None, quality="conflicting_frame_records")
        db.execute("INSERT INTO issues VALUES(?,?,?)", (root, name, "conflicting frame records"))


def zip_names(path):
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            yield relative(member)


def link_annotations(db, identity, data, base, repo, labels, masks):
    """Link by reference field. Layers are never assigned to the whole frame."""
    def link(role, key, evidence):
        db.execute("INSERT INTO links VALUES(?,?,?,?)",(identity,role,key,evidence))

    site = data.get("site")
    if data.get("root") != "history":
        return
    if data.get("annotation")=="reported_1L_spectral_roi":
        db.execute("INSERT INTO references_by_field VALUES(?,?,?,?,?)",
                   (identity,"field_report","results","offline-optics-followup/README.md",
                    "December 17 field identity only; use run.json and capture.json for pixel bounds"))
    if data.get("annotation")=="provisional_terraces":
        if str(site).endswith("20261215-185319"):
            for box in base.glob("2026-12-15/**/annotated-chain-20261215-185319/verified-boxes.json"):
                link("provisional_roi", box.relative_to(base).as_posix(), "operator boxes; registration required")
        elif str(site).startswith("annotated-intermediate-20261216-"):
            ref = repo/"results/2026-12-16/session-field-registration.json"
            if ref.is_file() and any(row.get("site")==site for row in json.loads(ref.read_bytes())):
                db.execute("INSERT INTO references_by_field VALUES(?,?,?,?,?)",
                           (identity,"registration","results",ref.relative_to(repo/"results").as_posix(),
                            "select same site and attempt, inspect registration quality"))
    if data.get("annotation")!="independent_1L_field":
        return
    link("operator_roi", labels[site], "documented")
    if site=="verified-mono-20261216-124602":
        for mask in masks:
            link("reference_mask",mask.relative_to(base).as_posix(),
                 "20x 2.4 mm, registration required")
        review = repo/"results/2026-12-16"
        for item in review.glob("*monolayer*.json"):
            if read_journal(item).get("site")==site:
                db.execute("INSERT INTO references_by_field VALUES(?,?,?,?,?)",
                           (identity,"registration","results",item.relative_to(repo/"results").as_posix(),
                            "same site, check transform and image support"))


def index_root(db, root, base, repo, moves):
    """Discover first, then resolve references, including references into siblings."""
    folders = defaultdict(list)
    journals = defaultdict(list)
    frames, labels = {}, {}
    campaign_roots = set()
    for folder, dirs, names in os.walk(base, onerror=raise_error):
        dirs[:] = sorted(n for n in dirs if n not in (".git", "__pycache__", "_Browse", ".venv"))
        parent = Path(folder)
        rel = parent.relative_to(base)
        if root=="derived" and parent==base:
            dirs[:] = [d for d in dirs if d in LOCAL_EVIDENCE]
        original = original_address(rel, moves)
        present = set(names)
        for name in sorted(names):
            p = parent/name
            if root=="derived" and not rel.parts:
                continue
            kind = role(p)
            key = p.relative_to(base).as_posix()
            db.execute("INSERT INTO files VALUES(?,?,?,?,?)", (root,key,(original/name).as_posix(),p.stat().st_size,kind))
            if root=="history" and name.endswith(".txt") and "spectral" in name.lower():
                db.execute("INSERT INTO notes VALUES(?,?,?,?)",(root,key,"operator_note",p.read_text(errors="replace")[:2000]))
            if kind in ("image", "annotation", "array"):
                folders[parent].append(p)
            if name.endswith("-rois.json") or name == "verified-boxes.json":
                try:
                    record = read_journal(p)
                    if record.get("site") and record.get("monolayer_xywh") and name.startswith("verified-mono-"):
                        labels[record["site"]] = key
                except ValueError as exc:
                    db.execute("INSERT INTO issues VALUES(?,?,?)",(root,key,str(exc)))
            if p.suffix in (".json", ".jsonl") and root in ("history","data","archive","reference","calibration") and (
                    name in JOURNALS_USED or re.fullmatch(r"frame[_-]?\d+\.json",name)
                    or p.with_suffix(".tif").name in present or p.with_suffix(".png").name in present):
                try:
                    doc = read_journal(p)
                    if name in JOURNALS_USED:
                        journals[parent].append((p,doc))
                        if name == "manifest.json" and "plan" in doc:
                            campaign_roots.add(parent)
                    for pointer, ref, item, meta in records(doc):
                        collect_frame(db, root, base, p, pointer, ref, item, meta, frames)
                    for field, key_name in (("reference_metadata","reference_path"),("metadata","path")):
                        if isinstance(doc.get(field), dict) and isinstance(doc.get(key_name), str):
                            ref = doc[key_name]
                            if Path(ref).suffix.lower() in IMAGES:
                                collect_frame(db,root,base,p,field,ref,doc,doc[field],frames)
                    if name in ("observation.json","run.json") and doc.get("reference_metadata"):
                        ref = "observation.tif" if name=="observation.json" else "reference.tif"
                        if native_image_path(parent/ref).is_file():
                            collect_frame(db,root,base,p,"reference_metadata",ref,doc,doc["reference_metadata"],frames)
                    if p.with_suffix(".tif").name in present or p.with_suffix(".png").name in present:
                        meta = doc.get("metadata") or (doc if "frame_number" in doc else None)
                        if meta:
                            collect_frame(db,root,base,p,"sidecar",p.with_suffix(".tif").name,doc,meta,frames)
                except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
                    db.execute("INSERT INTO issues VALUES(?,?,?)",(root,key,str(exc)))
    if root=="history":
        packed = {}
        for file in (base/"_Browse").glob("*recompression.jsonl"):
            for line in file.read_bytes().splitlines():
                entry = json.loads(line)
                packed[relative(entry["path"])] = (entry["original_bytes"],entry["compressed_bytes"])
        stored = {item.as_posix(): (f.relative_to(base).as_posix(),item.as_posix())
                  for f in (base/"_Browse/Removed records").glob("*.zip")
                  for item in zip_names(f)}
        for file in (base/"_Browse/Removed records").glob("*aperture readings.csv"):
            for index,record in enumerate(rows(file)):
                stored[relative(record["source"]).as_posix()] = (file.relative_to(base).as_posix(),str(index+2))
        forward = {old:new for new,old in moves.items()}
        for path in base.glob("*/**/copy-manifest.csv"):
            for row in rows(path):
                try:
                    expected = path.parent/relative(row["path"])
                    if not expected.exists():
                        old = Path(path.relative_to(base).parts[0])/relative(row["path"])
                        expected = resolve_move(base,old,forward)
                    old = Path(path.relative_to(base).parts[0])/relative(row["path"])
                    evidence = path.relative_to(base).as_posix()
                    if old.as_posix() in stored and not expected.is_file():
                        container, member = stored[old.as_posix()]
                        db.execute("INSERT OR IGNORE INTO checks VALUES(?,?,?,?,?)",
                                   (root,old.as_posix(),container+"#"+member,"retained_record",evidence))
                    elif old in packed and expected.is_file() and packed[old]==(int(row["bytes"]),expected.stat().st_size):
                        db.execute("INSERT OR IGNORE INTO checks VALUES(?,?,?,?,?)",
                                   (root,old.as_posix(),expected.relative_to(base).as_posix(),"recompressed",evidence))
                    else:
                        check(db,root,base,expected,evidence,row.get("bytes"))
                except ValueError as exc:
                    db.execute("INSERT INTO issues VALUES(?,?,?)",(root,str(path),str(exc)))
    for path in frames:
        folders[path.parent].append(path)
    if root=="history":
        for r in rows(base/"_Browse/datasets.csv"):
            path = base/relative(r["path"])
            db.execute("INSERT INTO inventories VALUES(?,?,?,?,?)",
                       ("browser",r["path"],r["path"],"present" if path.exists() else "missing",encode(r)))
            if path.is_dir():
                folders[path]
    masks = list(base.glob("2026-12-16/**/independent-mask.npy")) if labels else []
    for folder in sorted(folders.keys() | journals.keys()):
        rel = folder.relative_to(base)
        if root in ("results", "data") and folder not in journals and not any(
                role(f) in ("annotation","array") for f in folders[folder]):
            continue
        if root=="reference" and folder not in journals:
            continue
        docs = []
        for ancestor in (folder, *folder.parents):
            docs.extend(sorted(journals.get(ancestor, []), key=lambda x: (
                x[0].name not in ("stack.json","observation.json","run.json","tile.json","manifest.json","burst.json"),
                x[0].name)))
            if ancestor == base or ancestor in campaign_roots:
                break
        original=original_address(rel, moves).as_posix()
        data = describe(folder, docs, root, original, labels if root=="history" else {})
        data["folder"] = rel.as_posix()
        if root in ("history","archive") and not docs:
            data["quality"].append("no_local_acquisition_record")
        if root == "history" and re.match(r"20\d\d-\d\d-\d\d/",data["folder"]) and "date" not in data:
            data["date"] = data["folder"][:10]
            data["evidence"]["date"] = ["inferred","archive date folder"]
        if root in ("data","results","derived"):
            data["kind"]="analysis"
        if root=="calibration":
            data["kind"]="calibration_asset"
        identity=data["id"]
        attached = []
        for p, doc in docs:
            local = p.parent==folder
            loc = p.relative_to(base).as_posix()
            db.execute("INSERT INTO links VALUES(?,?,?,?)",(identity,"journal" if local else "context",loc,"recorded"))
            if not local:
                continue
            for key in ("imaging_profile","camera_signature","initial_camera","reference_metadata",
                        "optics","illumination","calibration","reference_path","pose","measured_pose",
                        "pixel_to_stage_um","rois","roi_xywh","readback_units","settings","focus",
                        "selected_focus_curve","nominal_filter_fwhm_nm","readback","correction",
                        "averaging","frame_count","repeat_count","source","mask","roi_tags",
                        "oxide_source","objective_operator_confirmed","illumination_operator_recorded",
                        "site_pose","reported_pose","measured_pose","calibration_reference","batch",
                        "filter_label","status","nominal_bandwidth_nm",
                        "focus_metric","independent_validation","camera_model","matrix_um_per_px"):
                if doc.get(key) is not None:
                    db.execute("INSERT OR IGNORE INTO settings VALUES(?,?,?,?)",
                               (identity,loc,key,encode(doc[key])))
            if p.name=="stack.json":
                db.execute("INSERT INTO links VALUES(?,?,?,?)",(identity,"focus_decision",loc,
                           encode({"status":doc.get("status"),"roi":doc.get("roi_xywh"),
                                   "focus":doc.get("focus"),"readback_units":doc.get("readback_units")})))
            if p.name == "manifest.json" and doc.get("pixel_to_stage_um"):
                db.execute("INSERT INTO links VALUES(?,?,?,?)",(identity,"stage_matrix",loc,
                            encode({"pixel_to_stage_um":doc["pixel_to_stage_um"],
                                    "origin":doc.get("provenance")})))
            if p.name=="manifest.json" and "plan" in doc:
                db.execute("INSERT INTO links VALUES(?,?,?,?)",(identity,"campaign_steps",loc,
                            encode(doc.get("plan"))))
            if doc.get("reference_metadata") or doc.get("initial_camera") or doc.get("imaging_profile"):
                ref = doc.get("reference_metadata") or doc.get("initial_camera") or doc.get("imaging_profile")
                db.execute("INSERT INTO links VALUES(?,?,?,?)",(identity,"settings_only",loc,encode(camera(ref))))
            if p.name=="profile.json" and doc.get("gain_file"):
                gain = p.parent / relative(doc["gain_file"])
                ok = gain.is_file() and hashlib.sha256(gain.read_bytes()).hexdigest()==doc.get("sha256")
                db.execute("INSERT INTO profiles VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (identity,loc,doc.get("objective"),encode(doc.get("camera")),encode(doc.get("optics")),
                            doc.get("band"),doc.get("filter_placement"),doc.get("policy"),
                            gain.relative_to(base).as_posix(),int(ok and bool(doc.get("independent_validation")))))
                check(db,root,base,gain,loc)
        link_annotations(db,identity,data,base,repo,labels,masks)
        for image in sorted(set(folders[folder])):
            key=image.relative_to(base).as_posix()
            if role(image)=="annotation":
                db.execute("INSERT INTO links VALUES(?,?,?,?)",(identity,"annotation",key,"file label; inspect contents"))
            if image.suffix.lower() not in IMAGES or image.suffix.lower()==".krz":
                continue
            if image.is_file() and image.suffix.lower()!=".nd2":
                try:
                    db.execute("INSERT INTO image_headers VALUES(?,?,?,?,?)",
                               (root,key,*image_shape(image)))
                except (OSError,ValueError,Image.DecompressionBombError) as exc:
                    db.execute("INSERT INTO issues VALUES(?,?,?)",(root,key,"header: "+str(exc)))
            row = frames.get(image)
            if row is None:
                row=frame_row(key,None,None,{},None,False)
                row["role"]="unlinked"
            profile = row.pop("profile",None)
            if profile and row["scene"] is not None:
                optics = next((v.get("optics") or (v.get("context") or {}).get("optics")
                               for _, v in docs if v.get("optics") or isinstance(v.get("context"),dict)
                               and v["context"].get("optics")),None)
                db.execute("INSERT INTO exposures VALUES(?,?,?,?)",(identity,key,encode(optics),encode(profile)))
            insert(db,"frames",dict(dataset=identity,**row))
            attached.append(row)
        if data["kind"]=="focus":
            stack = next(doc for p,doc in docs if p.parent==folder and p.name=="stack.json")
            primary = [r for r in attached if r["source"] and r["source"].endswith("stack.json")
                       and not Path(r["path"]).name.startswith("full_")]
            insert(db,"focus",dict(dataset=identity,**focus_record(stack,primary)))
        if attached and any(row["clipped"] is not None for row in attached):
            data["quality"].append("clipping_statistics_available")
        if attached and any(row["role"]=="missing" for row in attached):
            data["quality"].append("missing_image")
        if attached and any(row["quality"] for row in attached):
            data["quality"].append("review_camera_metadata")
        if attached and len({row["scene"] for row in attached if row["scene"] is not None})>1:
            data["quality"].append("mixed_scene")
        if data.get("status") in ("failed", "aborted", "running", "incomplete"):
            data["quality"].append("review_status")
        insert(db,"datasets",data)


def resolve_move(base, old, inverse):
    for prefix in (old, *old.parents):
        if prefix in inverse:
            return base/inverse[prefix]/old.relative_to(prefix)
    return base/old


def original_address(path, inverse):
    for ancestor in (path, *path.parents):
        if ancestor in inverse:
            return inverse[ancestor] / path.relative_to(ancestor)
    return path


def check(db, root, base, file, source, size=None):
    target = native_image_path(file)
    state = "missing"
    if target.is_file():
        state = "companion" if target != file else "present"
        if state=="present" and size and target.stat().st_size!=int(size):
            state="size_changed"
    db.execute("INSERT OR IGNORE INTO checks VALUES(?,?,?,?,?)",
               (root,file.relative_to(base).as_posix(),target.relative_to(base).as_posix() if target.is_file() else None,
                state,source))
    return state


def reconcile(db, directories, repo):
    history=directories["history"]
    for row in rows(repo/"docs/inventory/datasets.csv"):
        key=row["journal"]
        path=history_path(history,relative(key))
        state=check(db,"history",history,path,"docs/inventory/datasets.csv")
        if state=="present" and row.get("sha256_journal") and hashlib.sha256(path.read_bytes()).hexdigest()!=row["sha256_journal"]:
            state="changed"
        db.execute("INSERT INTO inventories VALUES(?,?,?,?,?)",
                   ("legacy",key,path.relative_to(history).as_posix(),state,encode(row)))
    for name in ("archive","retired-prototype"):
        for row in rows(repo/f"docs/inventory/{name}.csv"):
            root=row.get("root","archive")
            old=row.get("original_path") or row["old_path"]
            rel=relative(row.get("archive_relative_path") or "e0f5e44/"+old)
            path=directories[root]/rel
            if not path.is_file() and row.get("external_only")=="0" and (repo/relative(old)).is_file():
                root="checkout"
                path=repo/relative(old)
            status=check(db,root,directories[root],path,name,row.get("bytes"))
            db.execute("INSERT INTO inventories VALUES(?,?,?,?,?)",(name,old,path.relative_to(directories[root]).as_posix(),status,encode(row)))
    for other in (repo/"docs/inventory").glob("*.csv"):
        if other.name in {"archive.csv","datasets.csv","retired-prototype.csv"}:
            continue
        for row in rows(other):
            value=row.get("baseline_path") or row.get("old_path")
            if value:
                db.execute("INSERT INTO inventories VALUES(?,?,?,?,?)",
                           (other.stem,value,None,"context_only",encode(row)))
    for path in (repo/".local").glob("*review*/inventory.csv"):
        if not path.parent.name.startswith(("gold_", "wse2_")):
            continue
        seen=set()
        if path.parent.name.startswith("gold_") and (path.parent/"frame_index.csv").exists():
            path=path.parent/"frame_index.csv"
        for row in rows(path):
            original=row.get("source") or row.get("original") or row.get("source_directory","")
            if re.match(r"20\d\d-\d\d-\d\d/", original):
                volume = row.get("archive")
                if volume:
                    db.execute("INSERT OR IGNORE INTO copies VALUES(?,?,?,?,?)",
                               ("history",original,path.parent.name+"/"+volume,
                                row.get("entry"),"review_copy"))
            if not re.match(r"20\d\d-\d\d-\d\d/",original) or original in seen:
                continue
            seen.add(original)
            file=history/relative(original)
            if row.get("saved_frames")=="0" and not file.exists():
                status="no_frames_recorded"
            else:
                status=("directory" if file.is_dir() else check(db,"history",history,file,path.parent.name))
            db.execute("INSERT INTO inventories VALUES(?,?,?,?,?)",(path.parent.name,original,original,status,
                       encode([row.get("archive"),row.get("entry")])))


def build(output=DEFAULT, *, locations=None, repo=ROOT):
    """Build a new snapshot without overwriting an existing file or writing inside raw roots."""
    paths = dict(roots() if locations is None else locations)
    for key in ("history","archive","reference","data"):
        paths.setdefault(key,repo.parent/("missing-root-"+key))
    paths.update(checkout=repo, results=repo/"results", calibration=repo/"flakefinder/calibration/assets")
    paths = {name:Path(path).resolve() for name,path in paths.items()}
    if (repo/".local").is_dir():
        paths["derived"] = (repo/".local").resolve()
    output = Path(output).resolve()
    if any(output.is_relative_to(path) for name,path in paths.items() if name not in ("checkout","derived")):
        raise ValueError("Keep the index outside the evidence roots")
    if output.is_relative_to(repo/".local") and output.relative_to(repo/".local").parts[0] in LOCAL_EVIDENCE:
        raise ValueError("Keep the index outside the evidence roots")
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("xb"):
        pass
    db = sqlite3.connect(output)
    try:
        db.executescript(SCHEMA)
        for key, base in paths.items():
            print("Indexing", key, file=sys.stderr, flush=True)
            db.execute("INSERT INTO roots VALUES(?,?,?)",(key,str(base),int(base.is_dir())))
            if key=="checkout" or not base.is_dir():
                continue
            mapping = base/PATH_MAP
            moves = {relative(dest):relative(src) for src,dest in json.loads(
                mapping.read_bytes())["moves"].items()} if mapping.is_file() else {}
            index_root(db,key,base,repo,moves)
        reconcile(db,paths,repo)
        db.executescript("""
        CREATE INDEX source_indices ON inventories(source,resolved);
        INSERT OR IGNORE INTO legacy_links
          SELECT d.id, i.source, i.original, 'journal'
          FROM datasets d JOIN links l ON d.id=l.dataset
          JOIN inventories i ON i.source='legacy' AND i.resolved=l.path
          WHERE l.role='journal' AND d.root='history';
        INSERT OR IGNORE INTO legacy_links
          SELECT d.id,i.source,i.original,'folder'
          FROM datasets d JOIN inventories i ON i.source='browser' AND i.resolved=d.folder
          WHERE d.root='history';
        INSERT OR IGNORE INTO legacy_links
          SELECT d.id,i.source,i.original,'file'
          FROM frames f JOIN datasets d ON d.id=f.dataset JOIN inventories i
          ON i.source='browser' AND i.resolved=f.path WHERE d.root='history';
        CREATE INDEX folders_by_root ON datasets(root,original);
        CREATE INDEX link_sources ON links(dataset,role);
        CREATE INDEX scene_lookups ON datasets(root,material,objective);
        """)
        db.commit()
    except Exception:
        db.close()
        output.unlink()
        raise
    finally:
        db.close()


def query(db, *, material=None, substrate=None, objective=None, linear=False, focus=False,
          candidate=False, annotated=False, site=None, day=None, root=None, dataset=None,
          frames=False, aperture=None, kind=None):
    """Find field folders or individual images. Scene filters are always per exposure."""
    conditions, args = [], []
    for field,value in (("material",material),("substrate",substrate),("objective",objective),
                        ("site",site),("date",day),("root",root),("id",dataset),
                        ("aperture_mm",aperture),("kind",kind)):
        if value is not None:
            conditions.append(f"d.{field} = ? COLLATE NOCASE")
            args.append(value)
    if focus or candidate:
        conditions.append("d.kind='focus'")
    if candidate:
        conditions.append("z.candidate=1")
    if annotated:
        conditions.append("d.annotation='independent_1L_field'")
    join = "JOIN frames f ON d.id=f.dataset" if frames else ""
    if linear:
        conditions.append("f.scene=80 AND f.role='frame'" if frames else "c.linear>0")
    columns = ("d.id,d.root,d.folder,d.date,d.kind,d.material,d.substrate,d.objective,d.aperture_mm,"
               "d.site,d.nominal_nm,d.physical_nm,d.annotation,c.scene_scope,c.linear,c.images,z.candidate")
    if frames:
        columns += ",f.path,f.source,f.pointer,f.scene,f.exposure_us,f.gain,f.wb,f.role"
    sql = f"""SELECT {columns} FROM datasets d LEFT JOIN coverage c ON d.id=c.dataset
              LEFT JOIN focus z ON d.id=z.dataset {join} WHERE {" AND ".join(conditions) or "1"}
              ORDER BY d.root,d.folder""" + (",f.path" if frames else "")
    return db.execute(sql,args)


def report(db):
    def count(sql):
        return db.execute(sql).fetchone()[0]
    def grouped(sql):
        return dict(db.execute(sql))
    return dict(roots=grouped("SELECT name,count(path) FROM roots LEFT JOIN files ON root=name GROUP BY name"),
                inventories=[list(r) for r in db.execute("SELECT source,state,count(*) FROM inventories GROUP BY source,state")],
                journal_issues=count("SELECT count(*) FROM issues"),
                dataset_count=count("SELECT count(*) FROM datasets"),
                campaigns=grouped("SELECT date,count(*) FROM datasets WHERE root='history' GROUP BY date"),
                scenes=grouped("SELECT scene_scope,count(*) FROM coverage JOIN datasets ON dataset=id WHERE root='history' GROUP BY scene_scope"),
                frame_scene=grouped("SELECT coalesce(cast(scene as text),'unknown'),count(*) FROM measurements WHERE root='history' and role='frame' GROUP BY scene"),
                missing=count("SELECT count(*) FROM (SELECT DISTINCT root,expected FROM checks WHERE status='missing')"),
                focus=count("SELECT count(*) FROM focus JOIN datasets ON id=dataset WHERE root='history'"),
                candidates=count("SELECT count(*) FROM focus JOIN datasets ON id=dataset WHERE root='history' AND candidate=1"),
                independent_fields=count("SELECT count(distinct site) FROM datasets WHERE annotation='independent_1L_field'"),
                linear_wse2_20x=count("SELECT count(*) FROM measurements WHERE root='history' AND material='WSe2' AND objective=20 AND role='frame' AND scene=80"),
                pdms_stacks=count("SELECT count(*) FROM datasets WHERE substrate='PDMS' AND kind='focus'"),
                flatfields=count("SELECT count(*) FROM profiles"),
                by_kind=grouped("SELECT kind, count(*) FROM datasets WHERE root='history' GROUP BY kind"),
                reconciled=grouped("SELECT status,count(*) FROM checks GROUP BY status"),
                annotations=grouped("SELECT annotation,count(*) FROM datasets WHERE root='history' AND annotation IS NOT NULL GROUP BY annotation"),
                frame_roles=grouped("SELECT role,count(*) FROM measurements WHERE root='history' GROUP BY role"))


def write_csv(result):
    writer=csv.writer(sys.stdout,lineterminator="\n")
    writer.writerow([c[0] for c in result.description])
    writer.writerows(result)


def flat_matches(db, identity):
    """Compare every linked image. Unknown optical context cannot validate a flat."""
    data = db.execute("SELECT objective,illumination,band,filter_placement FROM datasets WHERE id=?",
                      (identity,)).fetchone()
    if not data:
        raise ValueError(f"No dataset: {identity}")
    objective, illumination, band, placement = data
    if not band and illumination=="broadband":
        band="broadband"
    total = db.execute("SELECT count(*) FROM frames WHERE dataset=? AND role IN ('frame','missing')",
                       (identity,)).fetchone()[0]
    items = list(db.execute("SELECT e.path,e.optics,e.camera FROM exposures e JOIN frames f "
                            "ON e.dataset=f.dataset AND f.path=e.path "
                            "WHERE e.dataset=? AND f.role='frame' AND f.quality IS NULL",(identity,)))
    candidates = db.execute("SELECT p.*,d.root FROM profiles p JOIN datasets d ON p.dataset=d.id "
                            "WHERE p.objective=? ORDER BY reference",(objective,))
    for row in candidates:
        _, ref, _, camera_json, optics_json, recorded_band, recorded_placement, policy, gain, verified, root = row
        desired, optics = json.loads(camera_json), json.loads(optics_json)
        blockers = set()
        if not verified:
            blockers.add("missing_validation_or_gain_hash_failed")
        if not total or len(items)!=total:
            blockers.add("incomplete_delivered_profiles")
        if not band or not recorded_band:
            blockers.add("band_missing")
        elif band != recorded_band:
            blockers.add("band_mismatch")
        if placement != recorded_placement or (band not in (None,"broadband") and not placement):
            blockers.add("filter_placement_unresolved_or_different")
        if not optics or any(optics.get(k) is None for k in ("aperture_mm","observation_mode","cassette_position")):
            blockers.add("missing_flat_optics")
        if not illumination or not (desired or {}).get("illumination"):
            blockers.add("missing_illumination")
        if not gain:
            blockers.add("missing_gain_file")
        if not policy:
            blockers.add("missing_qualification_scope")
        for _,raw_optics,raw_camera in items:
            actual = json.loads(raw_camera)
            measured = json.loads(raw_optics)
            if not measured:
                blockers.add("missing_measurement_optics")
            elif optics and measured != optics:
                blockers.add("optics_mismatch")
            for key, value in (desired or {}).items():
                if key in ("illumination","gamma","optics"):
                    continue
                if value is None or actual.get(key) is None:
                    blockers.add("unknown:"+key)
                elif actual[key]!=value:
                    blockers.add("different:"+key)
        required = ("exposure_us","gain","white_balance_rgb","processing","width","height",
                    "exposure_mode","mode","color","trigger_mode","roi_left","roi_top")
        if not desired or any(desired.get(k) is None for k in required) or (desired.get("processing") or {}).get("scene") is None:
            blockers.add("incomplete_flat_profile")
        if desired and desired.get("illumination")!=illumination:
            blockers.add("illumination_unresolved_or_different")
        if desired and desired.get("gamma") is not None:
            blockers.add("gamma_unverified")
        yield dict(root=root,reference=ref,gain_path=gain,policy=policy,frames=total,
                   comparable=len(items),compatible=not blockers,blockers=sorted(blockers))


def write_snapshot(db, folder):
    """Emit a small aggregate report. Never export workstation paths or image arrays."""
    folder.mkdir(parents=True,exist_ok=False)
    (folder/"summary.json").write_text(json.dumps(report(db),indent=2)+"\n",encoding="utf-8")
    outputs = {
        "campaigns": """SELECT date, count(*) AS folders, sum(coalesce(c.images,0)) AS image_entries,
                sum(coalesce(c.linear,0)) AS linear_readbacks,
                count(z.dataset) AS focus_stacks,coalesce(sum(z.candidate),0) AS candidates
                FROM datasets d LEFT JOIN coverage c ON d.id=c.dataset
                LEFT JOIN focus z ON d.id=z.dataset WHERE root='history'
                GROUP BY date ORDER BY date""",
        "apertures": "SELECT * FROM sweeps WHERE root='history' ORDER BY date,site",
        "missing": "SELECT root,expected,source FROM checks WHERE status='missing' ORDER BY root,expected,source",
        "flatfields": """SELECT d.root,p.reference,p.objective,p.verified,p.policy,
                          json_extract(p.camera,'$.processing.scene') AS scene,p.optics,p.band
                          FROM profiles p JOIN datasets d ON d.id=p.dataset ORDER BY d.root,p.objective""",
        "sweep_fields": """SELECT site,objective,count(DISTINCT id) AS folders,group_concat(DISTINCT aperture_mm) AS settings,
                          count(DISTINCT stage_mm) AS recorded_poses FROM datasets d JOIN coverage c ON d.id=c.dataset
                          WHERE d.root='history' AND aperture_mm IS NOT NULL AND c.known>0
                          AND (site like 'verified-%' or site like 'annotated-%')
                          GROUP BY site,objective HAVING count(distinct aperture_mm)>1 ORDER BY site""",
        "frame_modes": """SELECT d.root,f.role,coalesce(f.scene,'unknown') AS scene,count(*) AS files
                          FROM datasets d JOIN frames f ON d.id=f.dataset
                          GROUP BY 1,2,3 ORDER BY 1,2,3""",
        "focus": """SELECT d.date,d.objective,count(*) AS stacks,sum(f.candidate) AS candidates
                    FROM datasets d JOIN focus f ON f.dataset=d.id WHERE d.root='history'
                    GROUP BY 1,2 ORDER BY 1,2""",
        "quality": """SELECT key.value AS reason,count(*) AS folders FROM datasets d,
                      json_each(d.quality) AS key WHERE d.root='history' GROUP BY 1 ORDER BY 2 DESC,1""",
    }
    for name,sql in outputs.items():
        with (folder/(name+".csv")).open("x",encoding="utf-8",newline="") as out:
            result = db.execute(sql)
            writer = csv.writer(out,lineterminator="\n")
            writer.writerow([c[0] for c in result.description])
            writer.writerows(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=DEFAULT)
    sub = parser.add_subparsers(dest="command",required=True)
    sub.add_parser("build")
    sub.add_parser("summary")
    sub.add_parser("export").add_argument("directory",type=Path)
    sub.add_parser("missing")
    sub.add_parser("sweeps")
    sub.add_parser("profiles")
    sub.add_parser("annotations")
    sub.add_parser("issues")
    find = sub.add_parser("find")
    for flag in ("material","substrate","day","site","root","kind","dataset"):
        find.add_argument("--"+flag)
    for flag in ("objective","aperture"):
        find.add_argument("--"+flag,type=float)
    for flag in ("linear","focus","candidate","annotated","frames"):
        find.add_argument("--"+flag,action="store_true")
    for cmd in ("show","flats","files"):
        sub.add_parser(cmd).add_argument("id")
    args = vars(parser.parse_args())
    path,action = args.pop("db"),args.pop("command")
    if action=="build":
        build(path)
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as db:
        db.row_factory=sqlite3.Row
        if action in ("build","summary"):
            print(json.dumps(report(db),indent=2))
        elif action=="export":
            write_snapshot(db,args["directory"])
        elif action=="annotations":
            write_csv(db.execute("SELECT root,path FROM files WHERE role='annotation' ORDER BY root,path"))
        elif action in ("sweeps","profiles","issues"):
            results=db.execute(f"SELECT * FROM {action}")
            write_csv(results)
        elif action=="files":
            write_csv(db.execute("SELECT f.root,f.path,f.role,f.bytes FROM files f JOIN datasets d "
                                 "ON d.root=f.root WHERE d.id=? AND substr(f.path,1,length(d.folder)+1)=d.folder||'/' "
                                 "ORDER BY f.path",(args["id"],)))
        elif action=="show":
            for table,field in (("datasets","id"),("links","dataset"),("focus","dataset"),("coverage","dataset"),
                                ("references_by_field","dataset"),("settings","dataset"),
                                ("legacy_links","dataset")):
                for row in db.execute(f"SELECT * FROM {table} WHERE {field}=?",(args["id"],)):
                    print(encode(dict(row)))
        elif action=="flats":
            candidates = list(flat_matches(db,args["id"]))
            for row in candidates:
                print(encode(row))
            if not candidates:
                print(encode(dict(compatible=False,blockers=["no_same_objective_profile_or_unknown_objective"])))
        else:
            result = query(db,**args) if action=="find" else db.execute(
                "SELECT DISTINCT root,expected,source FROM checks WHERE status='missing' ORDER BY root,expected")
            write_csv(result)


if __name__=="__main__":
    main()
