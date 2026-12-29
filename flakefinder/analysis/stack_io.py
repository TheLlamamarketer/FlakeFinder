"""Shared saved-stack conventions, independent of plotting or camera drivers."""
from pathlib import Path, PureWindowsPath

from flakefinder.imaging.images import native_image_path


def image_path(directory, name):
    windows = PureWindowsPath(name)
    relative = windows.name if windows.is_absolute() or Path(name).is_absolute() else Path(*windows.parts)
    path = native_image_path(directory / relative)
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def normalize_shape(metadata):
    keys = ("exposure_us", "gain", "exposure_mode", "trigger_mode", "mode", "color", "width", "height",
            "roi_left", "roi_top")
    info = bytes.fromhex(metadata.get("sdk_image_info_hex", ""))
    codes = tuple(info[a:b].hex() for a, b in ((97, 100), (106, 110), (120, 132), (140, 152)))
    return tuple(metadata.get(key) for key in keys) + codes
