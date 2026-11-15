"""One source of paths, layer styles, and view identities for this experiment."""

import json
from pathlib import Path

import numpy as np
from PIL import Image


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = PROJECT_ROOT / "data" / "wse2"
SAMPLE = json.loads((SAMPLE_DIR / "sample.json").read_text(encoding="utf-8"))
IMAGE_PATH = SAMPLE_DIR / SAMPLE["reference"]
RESULTS_DIR = PROJECT_ROOT / "results" / SAMPLE["id"]
LAYER_STYLES = {
    layer["name"]: {"path": SAMPLE_DIR / layer["path"],
                    "rgb": tuple(layer["rgb"]), "cmap": layer["cmap"]}
    for layer in SAMPLE["layers"]
}
VIEWS = tuple({**view, "path": SAMPLE_DIR / view["path"]} for view in SAMPLE["views"])


def load_image(path, mask=False):
    """Read recorded RGB, or a Boolean mask using the existing 127 threshold."""
    with Image.open(path) as source:
        image = np.asarray(source.convert("L" if mask else "RGB"))
    return image > 127 if mask else image
