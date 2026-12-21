"""Build a searchable, local index of the dated FlakeFinder acquisition archive."""

import argparse
from collections import defaultdict
import csv
import json
import os
from pathlib import Path
import re
from urllib.parse import quote

import tifffile

from flakefinder.catalogue import describe_readbacks
from flakefinder.history import history_path


DATE = re.compile(r"20\d\d-\d\d-\d\d")
IMAGE = {".png", ".tif", ".tiff", ".jpg", ".jpeg", ".bmp"}
JOURNALS = {
    "run.json", "experiment.json", "stack.json", "burst.json", "capture.json",
    "observation.json", "measurements.json", "raster-review.json", "flatfield-report.json",
    "edge-review.json", "export.json", "surface-verification.json", "viewer.json",
    "aperture.json", "optics.json", "tango-status.json", "manual_stack.json",
    "matched-response.json", "comparison.json", "suite.json", "result.json", "check.json",
    "manifest.json", "surface-layout.json", "initialization-plan.json",
}
FIELDS = (
    "collection", "title", "date", "scene", "scene_evidence", "objective_x", "objective_evidence", "aperture_mm",
    "optics_evidence", "band", "filter_placement", "illumination", "specimen", "mounting",
    "oxide_nm", "oxide_source", "exposure_us", "gain", "white_balance_rgb", "status", "review",
    "notes", "path", "evidence", "images_here", "bytes",
)

HIGHLIGHTS = {
    "WSe2 spectra - December 16 and 17.html": "WSe₂ spectra across December 16 and 17 · paired terrace observations, 440 nm repeat, and separate monolayer reference.",
    "2026-12-02/flake-chip-A-20x.ome.tif": "Native chip mosaic · 20× pyramidal OME-TIFF (5.4 GiB). The 5×, 10× and 50× editions are beside it.",
    "2026-12-07/flake-0002-183320/50x-mosaic/mosaic.png": "50× flake mosaic · December 7 offline review measured median held-out overlap error of 3.2 native pixels after repair.",
    "2026-12-04/flakefinder/dec04-candidate/linear-dark-154816-290875/matched-response.json": "Matched Linear and Wafer/IC scene-response comparison · 20× oxide with dark subtraction.",
    "2026-12-04/flakefinder/dec04-candidate/linear20-flatfield-161503-657220": "Linear flat-field qualification · independent overlap checks.",
    "2026-12-15/layers/annotated-20x-iris-full-20261215-185319-crop": "Annotated WSe₂ · 20× iris sweep with cropped high-SNR measurements. Check clipping before using each condition.",
    "2026-12-16/research/winter-2026/layers/verified-mono-20261216-124602": "Independent monolayer field · aperture transfer and holdout data.",
    "2026-12-17/local/research/winter-2026/stationary-refs-20261217-150207": "Stationary references · substrate controls and spatial repeats for the winter campaign.",
    "2026-12-17/local/research/winter-2026/filter_reflectance_50x_20261217_151031_619455_ecb0ae/run.json": "WSe₂ narrowband sweep · recorded Linear at 50× and 2.4 mm, with unfiltered bookends.",
}


def mapping(value):
    return value if isinstance(value, dict) else {}


def first(*items):
    return next((item for item in items if item is not None and item != ""), None)


def values(items):
    def label(item):
        return " / ".join(map(str, item)) if isinstance(item, (list, tuple)) else str(item)

    return "; ".join(dict.fromkeys(label(item) for item in items if item is not None and item != ""))


def scene_data(doc):
    groups = defaultdict(list)

    def add(meta, scope):
        profile = mapping(meta.get("recorded_camera_profile"))
        scene = mapping(profile.get("processing")).get("scene")
        if scene is None and meta.get("sdk_image_info_hex"):
            scene = describe_readbacks({"metadata": meta}).get("sdk_scene_code")
        groups[scope].append((scene, first(meta.get("exposure_us"), profile.get("exposure_us")),
                              first(meta.get("gain"), profile.get("gain")), profile.get("white_balance_rgb")))

    if "sdk_image_info_hex" in doc or "recorded_camera_profile" in doc:
        add(doc, doc.get("_catalogue_scope", "Frame sidecar"))
    for frame in doc.get("frames", []) if isinstance(doc.get("frames"), list) else []:
        if isinstance(frame, dict):
            for key in ("metadata", "metadata2", "camera"):
                if isinstance(frame.get(key), dict):
                    add(frame[key], "Delivered frame metadata")
    for key in ("metadata", "reference_metadata", "initial_camera", "reference_camera"):
        if isinstance(doc.get(key), dict):
            add(doc[key], key.replace("_", " ").capitalize())
    for scope, readings in groups.items():
        if any(reading[0] is not None for reading in readings):
            return scope, readings
    if isinstance(doc.get("scene"), int):
        return "Journal scene", [(doc["scene"], None, None, None)]
    return ("", [])


def classify(path, journals, doc):
    name = path.as_posix().lower()
    if path.suffix.lower() == ".zip":
        return "Transfer bundles"
    if path.suffix.lower() in IMAGE and ("mosaic" in path.name.lower() or ".ome.tif" in name):
        return "Mosaics and maps"
    physical = {
        "Spectra": "Spectra and filters", "Calibration": "Calibration and references",
        "Snapshots": "Snapshots", "Layers and aperture": "Layers and aperture",
        "Focus and surface": "Focus and surface", "Camera and setup": "Diagnostics and setup",
    }
    if len(path.parts) > 1 and path.parts[1] in physical:
        return physical[path.parts[1]]
    if ("filter_reflectance" in name or "filter-cross" in name or "narrowband" in name
            or re.search(r"\b\d{3}-?nm\b", name) or doc.get("bands")):
        return "Spectra and filters"
    if any(token in name for token in ("flatfield", "flat-field", "dark-", "oxide-", "stationary-ref",
                                       "stability", "sio2-reference", "exposure-match")):
        return "Calibration and references"
    if any(token in name for token in ("/layers/", "terrace", "monolayer", "aperture-cross", "iris-")):
        return "Layers and aperture"
    if any(token in name for token in ("defocus", "diffraction", "focus", "surface", "objective-transfer",
                                       "chip-initialization", "edgeplane")) or "stack.json" in journals:
        return "Focus and surface"
    if any(token in name for token in ("mosaic", "raster", "cross-map", "survey-7x7", "native-maps")):
        return "Mosaics and maps"
    if any(token in name for token in ("viewer_", "camera-series", "timing", "preflight", "retry",
                                       "live-check", "optics-status", "tango-status", "aperture_")):
        return "Diagnostics and setup"
    if "burst.json" in journals:
        return "Calibration and references"
    return "Other acquisitions and reviews"


def archive_title(path, doc):
    words = []
    for part in path.parts[1:]:
        if DATE.fullmatch(part) or part in {"research", "winter-2026", "local", "network", "flakefinder"}:
            continue
        if DATE.match(part):
            continue
        part = re.sub(r"^FlakeFinder_20\d{2}-\d{2}-\d{2}_", "", part, flags=re.I)
        part = re.sub(r"[-_]20\d{6}(?:[-_]\d{6,9})?(?:[-_][0-9a-f]{6,8}){0,2}$", "", part)
        part = re.sub(r"-[0-9a-f]{8}$", "", part)
        words.append(part.replace("_", " ").replace("-", " "))
    subject = first(doc.get("specimen"), mapping(doc.get("context")).get("specimen"), doc.get("feature_id"))
    if isinstance(subject, str) and subject and subject not in " ".join(words):
        words.insert(0, subject)
    return " › ".join(words[-4:]) or path.name


def row(path, documents, files, source_bytes=None, spectral_run=None):
    fields = dict.fromkeys(FIELDS, "")
    fields.update(title=archive_title(path, {}), date=path.parts[0], path=path.as_posix(),
                  bytes=source_bytes, images_here=sum(p.suffix.lower() in IMAGE for p in files))
    docs = [doc for _, doc in documents]
    primary = next((doc for doc in docs if doc), {})
    fields["title"] = archive_title(path, primary)
    fields["collection"] = classify(path, [p.name for p, _ in documents], primary)
    fields["evidence"] = "; ".join(p.as_posix() for p, _ in documents)
    contexts = [mapping(doc.get("context")) for doc in docs]
    optics = [mapping(d.get("optics")) for d in docs + contexts]
    apertures = [d.get("aperture_mm") for d in optics]
    apertures += [d.get("aperture_mm") for d in docs + contexts]
    fields["aperture_mm"] = values(apertures)
    fields["optics_evidence"] = "Journal or context" if fields["aperture_mm"] else ""
    if spectral_run:
        journal, run, band = spectral_run
        fields["evidence"] = values([fields["evidence"], journal.as_posix()])
        if not fields["aperture_mm"]:
            fields["aperture_mm"] = values([mapping(run.get("optics")).get("aperture_mm")])
            fields["optics_evidence"] = "Parent spectral run" if fields["aperture_mm"] else ""
    for target, keys in {
        "objective_x": ("objective", "objective_operator_selected", "objective_operator_confirmed"),
        "specimen": ("specimen", "chip_id"), "mounting": ("mounting_id",),
        "illumination": ("illumination", "illumination_operator_recorded"),
        "oxide_nm": ("oxide_nm", "oxide_thickness_nm"), "oxide_source": ("oxide_source",),
        "filter_placement": ("filter_placement",),
    }.items():
        fields[target] = values(d.get(key) for d in docs + contexts for key in keys
                                if isinstance(d.get(key), (str, int, float)))
        if not fields[target] and spectral_run:
            fields[target] = values(run.get(key) for key in keys if isinstance(run.get(key), (str, int, float)))
    if fields["objective_x"]:
        fields["objective_evidence"] = "Journal or parent spectral run"
    elif source_bytes is not None and fields["collection"] == "Mosaics and maps":
        named = re.search(r"(?<!\d)(5|10|20|50|100)x\b", path.as_posix(), re.I)
        if named:
            fields["objective_x"] = named[1]
            fields["objective_evidence"] = "Product name"
    bands = [d.get("band") for d in docs + contexts] + [d.get("filter") for d in docs]
    for doc in docs:
        if isinstance(doc.get("bands"), list):
            bands.extend(b.get("label") for b in doc["bands"] if isinstance(b, dict))
    if spectral_run:
        bands.append(band.get("label"))
    bands = [band for band in bands if isinstance(band, (str, int))]
    if not bands and fields["illumination"].lower() in {"broadband", "unfiltered"}:
        bands.append(fields["illumination"])
    fields["band"] = values(bands)
    readings = defaultdict(list)
    for doc in docs:
        scope, measurements = scene_data(doc)
        readings[scope].extend(measurements)
    used = [(scope, samples) for scope, samples in readings.items() if samples]
    delivered = [(scope, samples) for scope, samples in used if scope in {
        "Delivered frame metadata", "Metadata", "Frame sidecar", "Sampled TIFF descriptions"}]
    used = delivered or used
    samples = [sample for _, group in used for sample in group]
    labels = {80: "Linear (80)", 16: "Wafer/IC (16)"}
    scenes = {sample[0] for sample in samples if sample[0] is not None}
    fields["scene"] = ("Mixed · " if len(scenes) > 1 else "") + (
        values(labels.get(code, f"Scene {code}") for code in sorted(scenes)) or "Unknown")
    fields["scene_evidence"] = values(scope for scope, _ in used)
    for i, key in enumerate(("exposure_us", "gain", "white_balance_rgb"), start=1):
        fields[key] = values(sample[i] for sample in samples)
    states = [str(d["status"]) for d in docs if d.get("status") is not None]
    fields["status"] = values(states)
    review = []
    if any(re.search(r"abort|fail|reject|partial|cancel|error|incomplete|interrupt", state, re.I) for state in states):
        review.append("Incomplete or rejected status")
    if any(doc.get("_catalogue_error") for doc in docs):
        review.append("Unreadable journal")
    # A complete acquisition can still contain a rejected focus fit.
    for doc in docs:
        metric = mapping(mapping(doc.get("focus")).get(doc.get("selected_focus_curve")))
        acceptance = [fit["accepted"] for fit in metric.values() if isinstance(fit, dict) and "accepted" in fit]
        if acceptance and not all(acceptance):
            review.append("Focus fit rejected" if not any(acceptance) else "One or more focus fits rejected")
    if fields["collection"] == "Spectra and filters" and fields["date"] == "2026-12-16":
        review.append("Check December 16 band audit")
        if "540nm" in bands:
            fields["band"] = values([fields["band"], "560nm (physical filter audit)"])
            fields["notes"] = "The December 16 narrowband audit identifies the recorded 540 nm band as physical 560 nm."
    fields["review"] = values(review)
    return fields


def read_journal(path):
    try:
        return mapping(json.loads(path.read_bytes()))
    except (OSError, ValueError) as exc:
        return {"_catalogue_error": str(exc)}


def sampled_tiff_metadata(images, root):
    tiffs = [p for p in images if p.suffix.lower() in {".tif", ".tiff"} and ".ome.tif" not in p.name.lower()]
    for path in dict.fromkeys(tiffs[:1] + tiffs[-1:]):
        try:
            with tifffile.TiffFile(path) as tif:
                doc = mapping(json.loads(tif.pages[0].description))
            if "sdk_image_info_hex" in doc or "recorded_camera_profile" in doc:
                yield path.relative_to(root), dict(doc, _catalogue_scope="Sampled TIFF descriptions")
        except (OSError, ValueError):
            continue


def collect(root):
    rows = []
    for date in sorted(p for p in root.iterdir() if DATE.fullmatch(p.name) and p.is_dir() and p.resolve() == p):
        spectral = {}
        for folder, dirs, names in os.walk(date):
            location = Path(folder)
            dirs[:] = sorted(d for d in dirs if d != "PNG_CONVERSION" and not d.startswith(".")
                             and (location / d).resolve() == location / d)
            paths = [location / name for name in sorted(names) if not name.startswith(".")]
            journals = [(p.relative_to(root), read_journal(p)) for p in paths
                        if p.name in JOURNALS or re.fullmatch(r"frame_0*1\.json", p.name)]
            images = [p for p in paths if p.suffix.lower() in IMAGE]
            products = [p for p in images if "mosaic" in p.name.lower() or ".ome.tif" in p.name.lower()]
            if location.parent == date and location.name == "Snapshots":
                for p in images:
                    rows.append(row(p.relative_to(root), [], [], p.stat().st_size))
                continue
            if journals or (images and len(location.relative_to(root).parts) <= 3 and not products):
                for journal, doc in journals:
                    if journal.name == "run.json" and isinstance(doc.get("bands"), list):
                        for item in doc["bands"]:
                            if isinstance(item, dict) and isinstance(item.get("attempt"), str):
                                spectral[location / item["attempt"]] = (journal, doc, item)
                inherited = next((spectral[parent] for parent in (location, *location.parents)
                                  if parent in spectral), None)
                if images and not any(scene_data(doc)[0] for _, doc in journals):
                    journals.extend(sampled_tiff_metadata([p for p in images if p not in products], root))
                rows.append(row(location.relative_to(root), journals, paths, spectral_run=inherited))
            for p in products:
                # The adjacent layout describes this product. A parent's camera
                # record may be a different run, so it is never inherited.
                layouts = [(q.relative_to(root), read_journal(q)) for q in paths
                           if q.name in {"layout.json", "mosaic_layout.json"}]
                rows.append(row(p.relative_to(root), layouts, [], p.stat().st_size))
            for p in paths:
                if p.suffix.lower() == ".zip":
                    rows.append(row(p.relative_to(root), [], [], p.stat().st_size))
    return rows


def write_index(root, output, rows):
    def link(relative):
        return quote(Path(os.path.relpath(root / relative, output)).as_posix(), safe="/")

    output.mkdir(parents=True, exist_ok=True)
    browse = output / "_Browse"
    browse.mkdir(exist_ok=True)
    with (browse / "datasets.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    highlights = [(label, link(path.relative_to(root))) for relative, label in HIGHLIGHTS.items()
                  if (path := history_path(root, relative)).exists()]
    audit_doc = Path(__file__).resolve().parents[2] / "results/2026-12-16/NARROWBAND.md"
    model = {
        "rows": [dict(item, href=link(item["path"]), journals=[
            [Path(path).name, link(path)] for path in item["evidence"].split("; ") if path
        ]) for item in rows],
        "highlights": highlights,
        "dates": [(d.name, link(d.name)) for d in sorted(root.iterdir()) if DATE.fullmatch(d.name) and d.is_dir()],
        "band_audit": quote(Path(os.path.relpath(audit_doc, output)).as_posix(), safe="/") if audit_doc.is_file() else "",
    }
    data = json.dumps(model, ensure_ascii=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("history_browser.html").read_text(encoding="utf-8")
    index = output / "START HERE.html"
    temporary = output / ".history-index.tmp"
    temporary.write_text(template.replace("<!-- HISTORY_DATA -->", data), encoding="utf-8")
    temporary.replace(index)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, help="Write the index here instead of the archive root")
    args = parser.parse_args(argv)
    root = args.archive.resolve(strict=True)
    output = args.output.resolve() if args.output else root
    rows = collect(root)
    write_index(root, output, rows)
    print(f"Indexed {len(rows):,} entries from {len({item['date'] for item in rows})} dates in {output}")


if __name__ == "__main__":
    main()
