"""One source of paths, layer styles, and view identities for this experiment."""

import json
from pathlib import Path

import numpy as np
from PIL import Image


from flakefinder.workspace import ROOT as PROJECT_ROOT, evidence, roots
SAMPLE_DIR = PROJECT_ROOT / "data" / "wse2"
SAMPLE = json.loads(evidence("data/wse2/sample.json").read_text(encoding="utf-8"))
IMAGE_PATH = evidence(Path("data/wse2") / SAMPLE["reference"])
RESULTS_DIR = roots()["data"] / "analysis" / SAMPLE["id"]
LAYER_STYLES = {
    layer["name"]: {"path": evidence(Path("data/wse2") / layer["path"]),
                    "rgb": tuple(layer["rgb"]), "cmap": layer["cmap"]}
    for layer in SAMPLE["layers"]
}
VIEWS = tuple({**view, "path": evidence(Path("data/wse2") / view["path"])} for view in SAMPLE["views"])


def load_image(path, mask=False):
    """Read recorded RGB, or a Boolean mask using the existing 127 threshold."""
    with Image.open(path) as source:
        image = np.asarray(source.convert("L" if mask else "RGB"))
    return image > 127 if mask else image
