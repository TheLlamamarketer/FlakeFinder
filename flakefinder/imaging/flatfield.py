"""Use independently checked gain maps in native sensor coordinates."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path

import numpy as np

from flakefinder.calibration.objective_review import profile
from flakefinder.workspace import roots


def gain_view(gain, shape, origin=(0, 0)):
    """Return the gain over a full frame or a native crop with a known origin."""
    h, w = shape
    x, y = origin
    if not (0 <= x < x+w <= gain.shape[1] and 0 <= y < y+h <= gain.shape[0]):
        raise ValueError("Flat-field crop falls outside the calibrated sensor geometry")
    return gain[y:y+h, x:x+w]


def apply_gain(image, gain, dark=None, *, origin=(0, 0)):
    field = gain_view(gain, image.shape[:2], origin)
    if field.ndim not in (2, 3) or field.ndim == 3 and field.shape[2] != 3:
        raise ValueError("Use a scalar or RGB sensor gain")
    pixels = np.asarray(image, dtype=np.float32)
    if dark is not None:
        pixels = pixels-dark
    return pixels*(field[...,None] if field.ndim==2 else field)


def valid_gain(gain, frame_wh):
    w, h = frame_wh
    return gain.shape in ((h,w),(h,w,3)) and np.isfinite(gain).all() and (gain>0).all()


@dataclass(frozen=True)
class FlatField:
    gain: np.ndarray
    digest: str


@dataclass(frozen=True)
class MeasurementCalibration:
    field: FlatField | None
    status: str

    def evidence(self):
        return dict(status=self.status, sha256=self.field.digest if self.field else None)

    def pixels(self, native, *, origin=(0, 0)):
        if self.field is None:
            raise ValueError(f"Flat-field correction unavailable: {self.status}")
        return apply_gain(native,self.field.gain,origin=origin)

    def saved_pixels(self, native, roi=None):
        if self.field is None:
            return self.pixels(native)
        if native.shape[:2]==self.field.gain.shape[:2]:
            return self.pixels(native)
        if roi is None or list(roi[2:])!=list(native.shape[1::-1]):
            raise ValueError("A cropped measurement needs its recorded native sensor origin")
        return self.pixels(native,origin=tuple(roi[:2]))


class FlatFields:
    """Load applicable profiles on demand, retaining only maps used in this run."""

    def __init__(self, directory=None):
        if directory is None:
            directory = Path(os.environ.get("FLAKEFINDER_FLATFIELDS") or roots()["reference"]/"flatfields")
        self.records = [(path, json.loads(path.read_text(encoding="utf-8-sig")))
                        for path in sorted(Path(directory).glob("*/profile.json"))]
        self.maps = {}

    def measurement(self, metadata, context):
        """Resolve the same calibration for every member of an intensity measurement."""
        objective, optics = context.get("objective"), context.get("optics")
        band = context.get("band",context.get("illumination"))
        if isinstance(band,str) and band.endswith("-nm"):
            band = band.removesuffix("-nm")+"nm"
        if not objective or not optics or (band!="broadband" and
                not (isinstance(band,str) and band.removesuffix("nm").isdigit() and band.endswith("nm"))):
            return MeasurementCalibration(None,"missing_optical_context")
        members = list(metadata)
        if not members or any(not item for item in members):
            return MeasurementCalibration(None,"missing_camera_metadata")
        maps = [self.match(item,objective,optics,band,context.get("filter_placement")) for item in members]
        if not any(maps):
            return MeasurementCalibration(None,"no_matching_calibration")
        if not all(maps) or len({field.digest for field in maps})!=1:
            return MeasurementCalibration(None,"inconsistent_calibration")
        return MeasurementCalibration(maps[0],"applied")

    def match(self, metadata, objective, optics, band="broadband", filter_placement=None):
        if not self.records or not optics or any(optics.get(k) is None for k in
                                                ("aperture_mm","observation_mode","cassette_position")):
            return None
        if band!="broadband" and not filter_placement:
            return None
        for path, saved in self.records:
            if (not saved.get("independent_validation") or saved.get("objective")!=objective
                    or saved.get("optics")!=optics or saved.get("band")!=band
                    or saved.get("filter_placement")!=filter_placement):
                continue
            expected = saved["camera"]
            actual = profile(dict(metadata=metadata, illumination=expected["illumination"],
                                  gamma=expected.get("gamma"), optics=optics if "optics" in expected else None))
            if saved.get("exposure_range_us"):
                low,high = saved["exposure_range_us"]
                if low<=actual["exposure_us"]<=high:
                    actual["exposure_us"] = expected["exposure_us"]
            if actual!=expected:
                continue
            digest = saved["sha256"]
            if digest not in self.maps:
                file = path.parent/saved["gain_file"]
                if sha256(file.read_bytes()).hexdigest()!=digest:
                    raise ValueError(f"Flat-field checksum differs for {file}")
                gain = np.load(file,allow_pickle=False)
                if saved["frame_wh"]!=[metadata["width"],metadata["height"]] or not valid_gain(gain,saved["frame_wh"]):
                    raise ValueError(f"Invalid native geometry or gain values in {file}")
                self.maps[digest] = FlatField(gain.astype(np.float32,copy=False),digest)
            return self.maps[digest]
        return None
