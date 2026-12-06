"""Read calibration candidates from TIFF metadata without applying them.

Tag 65326 is used as um/pixel by new_functions/compare_views.py and the supplied
NIS TIFFs. It is not a universal TIFF standard. Generic DPI is not interpreted
as microscope calibration. Only readable XML fragments in private tags are
decoded; proprietary binary structures are not guessed.
"""

import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import tifffile


def xml_fields(blob):
    if not isinstance(blob, bytes):
        return {}
    fields = {}
    # Some binary containers align UTF-16 strings on odd byte boundaries.
    for offset in (0, 1):
        decoded = blob[offset:].decode("utf-16-le", errors="ignore")
        for match in re.finditer(r"<variant\b.*?</variant>", decoded, re.DOTALL):
            try:
                root = ET.fromstring(match.group())
            except ET.ParseError:
                continue
            for element in root.iter():
                name = element.tag
                value = element.get("value")
                relevant = (name in ("m_SWNameString", "m_GrabberString", "m_VersionString") or
                            re.search(r"calibr|magnification|camera|binning|objective", name, re.I))
                if relevant and value is not None and len(value) <= 1000:
                    fields[name] = value
    return fields


def inspect_tiff(path):
    path = Path(path).resolve()
    warnings = []
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        result = {"path": str(path), "pages": len(tif.pages),
                  "width": page.imagewidth, "height": page.imagelength,
                  "dtype": str(page.dtype), "samples_per_pixel": page.samplesperpixel,
                  "calibration_applied": False, "private_tag_codes": [t.code for t in page.tags.values() if t.code >= 32768]}
        fields = {}
        for code in (65330, 65331, 65332):
            tag = page.tags.get(code)
            if tag:
                fields.update(xml_fields(tag.value))
        result["readable_nis_fields"] = fields
        result["camera_name"] = fields.get("m_GrabberString")
        result["software_name"] = fields.get("m_SWNameString")
        result["software_version"] = fields.get("m_VersionString")
        tag = page.tags.get(65326)
        scale = None
        if tag:
            try:
                candidate = float(tag.value)
                if math.isfinite(candidate) and candidate > 0:
                    scale = candidate
                else:
                    warnings.append("NIS scale tag is not a positive finite value")
            except (TypeError, ValueError):
                warnings.append("NIS scale tag does not contain a scalar")
        result["nis_65326_candidate_um_per_pixel"] = scale
        if scale is not None:
            warnings.append("Tag 65326 is interpreted as um/pixel by this repository; verify objective, camera coupling and image mode")
        else:
            warnings.append("No interpretable NIS scale tag 65326; no scale inferred from magnification or DPI")
        camera = result["camera_name"]
        if camera and "ds-fi3" not in camera.lower():
            warnings.append(f"Camera metadata says {camera}, not the target DS-Fi3")
        if not camera:
            warnings.append("Camera identity unavailable in readable XML metadata")
        result["standard_resolution_tags"] = {name: str(page.tags[name].value) for name in
            ("XResolution", "YResolution", "ResolutionUnit") if name in page.tags}
    result["warnings"] = warnings
    return result
