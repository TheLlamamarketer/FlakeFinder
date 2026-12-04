"""Read archived cross stacks and preserve the provenance of wavelength corrections."""

import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re

import numpy as np


CORRECTIONS = json.loads(Path(__file__).with_name("wavelength_corrections.json").read_text(encoding="utf-8"))
FILTER = re.compile(r"(?<!\d)([4-7]\d\d)\s*[-_ ]?nm\b",re.I)


def wavelength(source, metadata):
    """Return the directory band, journal label, authoritative band and provenance."""
    path = PurePosixPath(str(source).replace("\\","/"))
    journal = FILTER.search(str(metadata.get("illumination",""))+" "+str(metadata.get("feature_id","")))
    labelled = int(journal[1]) if journal else None
    directory = next((FILTER.fullmatch(part) for part in reversed(path.parts) if FILTER.fullmatch(part)),None)
    nominal = int(directory[1]) if directory else labelled
    for key,entry in CORRECTIONS.items():
        if path.as_posix().endswith("/"+key) or path.as_posix() == key or key in path.parts:
            return dict(nominal_nm=nominal,journal_nm=labelled or entry["journal_wavelength_nm"],
                        original_journal_nm=entry["journal_wavelength_nm"],
                        wavelength_nm=entry["wavelength_nm"],wavelength_source=entry["reason"])
    return dict(nominal_nm=nominal,journal_nm=labelled,wavelength_nm=nominal,
                wavelength_source="archive directory" if directory else ("journal" if journal else "unfiltered or unspecified"))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def cross_kind(path, metadata):
    name = "/".join(path.parts).lower()
    feature = " ".join(str(metadata.get(k,"")) for k in ("feature_id","target_type")).lower()
    if "flake" in feature or "chip-edge" in feature or "substrate" in feature:
        return False
    return ("cross" in feature or "filter-cross50" in name or "objective-points" in name
            or "objective-recovery" in name or "dense_z" in name or "stack-timing" in name
            or "wide_cross" in name or "cross-footprint-check/" in name or "cross-map-repeat/" in name
            or "cross-surface-fill/" in name)


def paired_cross_stack(path, stack):
    """Adapt the saved Friday two-frame cross validation manifests."""
    feature = path.parts[-3]
    return dict(stack,objective=50,feature_id=feature,mounting_id="Friday cross chip",
                sweep_frame_selection="recorded paired heights",frames=[
        dict(direction=stack["direction"],target_um=row.get("target_um"),z_um=row["z_um"],
             repeat=i,log_energy=row.get("log"),path=PureWindowsPath(image).name,metadata=md,
             x_mm=row.get("x_mm"),y_mm=row.get("y_mm"))
        for row in stack["rows"] for i,(image,md) in enumerate(zip(row["images"],row["frames"],strict=True))])


def catalogue(root, optics):
    """Return stack and frame rows plus canonical original frames, with no writes to the archive."""
    matrices = {int(m):np.asarray(o["pixel_to_stage_um"])
                for m,o in optics["objectives"].items() if o.get("pixel_to_stage_um")}
    # Nikon inventory values recovered with the saved instrument geometry.
    numerical_aperture = {5:.15,10:.30,20:.40,50:.60}
    datasets,frames,canonical = [],[],{}
    checksums = {}
    manifests = sorted(root.rglob("stack.json"),key=lambda p: ("saved" in p.parts,p.as_posix()))
    for path in manifests:
        relative = path.relative_to(root).as_posix()
        stack = read_json(path)
        if not cross_kind(path.relative_to(root),stack):
            continue
        if "rows" in stack and not stack.get("objective") and any(
                k in path.parts for k in ("cross-footprint-check","cross-map-repeat","cross-surface-fill")):
            stack = paired_cross_stack(path,stack)
        objective = stack.get("objective")
        if not objective:
            continue
        objective = int(objective)
        matrix = matrices.get(objective)
        correction = wavelength(relative,stack)
        journal_feature = stack.get("feature_id")
        feature = journal_feature
        if (feature and correction["journal_nm"] is not None
                and correction["journal_nm"] != correction["wavelength_nm"]):
            feature = FILTER.sub(f'{correction["wavelength_nm"]}nm',feature)
        for direction in sorted({str(r.get("direction","unknown")) for r in stack.get("frames",[])}):
            ident = relative+"#"+direction
            group = []
            for record in stack["frames"]:
                if str(record.get("direction","unknown")) != direction:
                    continue
                metadata = record.get("metadata") or {}
                wb = metadata.get("white_balance_rgb")
                if wb is None and metadata.get("sdk_image_info_hex"):
                    from Nikon_test.calibration.camera import white_balance_codes
                    wb = white_balance_codes(metadata)
                image = path.parent/record["path"] if record.get("path") else None
                exists = bool(image and image.is_file())
                digest = None
                if exists:
                    with image.open("rb") as stream:
                        digest = hashlib.file_digest(stream,"sha256").hexdigest()
                row = dict(sweep=ident, image=str(image.relative_to(root)) if image else None,sha256_file=digest,
                           measured_z_um=record.get("z_um"),commanded_z_um=record.get("target_um"),
                           repeat=record.get("repeat"),frame_number=record.get("frame_number",metadata.get("frame_number")),
                           exposure_us=metadata.get("exposure_us"),gain=metadata.get("gain"),
                           white_balance_rgb=wb,
                           sdk_end_time64=metadata.get("sdk_end_time64"),
                           received_monotonic_s=metadata.get("received_monotonic_s"),
                           captured_s=record.get("captured_s"),pose_source=record.get("pose_source"),
                           x_mm=record.get("x_mm"),y_mm=record.get("y_mm"),
                           z_score=record.get("log_energy"))
                group.append(row)
            valid = [r for r in group if r["sha256_file"] and r["measured_z_um"] is not None]
            key = tuple((r["sha256_file"],r["frame_number"],r["measured_z_um"]) for r in group)
            duplicate = checksums.get(key) if group and all(r["sha256_file"] for r in group) else None
            if group and all(r["sha256_file"] for r in group):
                checksums.setdefault(key,ident)
            datasets.append(dict(sweep=ident,manifest=relative,direction=direction,objective=objective,
                                 na_nominal=numerical_aperture.get(objective),**correction,
                                 feature=feature,journal_feature=journal_feature,mounting=stack.get("mounting_id"),
                                 acquisition_mode=stack.get("sweep_frame_selection"),
                                 roi_xywh=stack.get("roi_xywh"),
                                 pixel_to_stage_um=matrix.tolist() if matrix is not None else None,
                                 frames=len(group),usable_frames=len(valid),
                                 heights=len({r["measured_z_um"] for r in valid}),duplicate_of=duplicate))
            frames.extend(group)
            if not duplicate and valid:
                canonical[ident] = valid
    return datasets,frames,canonical
