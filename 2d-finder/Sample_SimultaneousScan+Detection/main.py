"""Train a flake classifier and detect flakes while scanning a sample."""

from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR.parent))
TRAINING_DIR = BASE_DIR / "train"
MASK_DIR = BASE_DIR / "Mask"
MODEL_TYPE = "XGB"  # XGB, CAT, or ADA
OBJECTIVE = "x100"  # x100 or x50
MIN_FLAKE_AREA = 1000  # Square micrometers
RELAX_TIME = 0.75  # Seconds to wait after movement
INITIAL_POSITION = (42.6616, 10.9664, 331.6296)  # X, Y, rotation
INITIAL_FOCUS = 630
EPI_APERTURE = 22


def main():
    """Train, measure sample boundaries and focus, then scan for flakes."""
    from shared import detection, scanning
    from shared.hardware import NikonFocus as focus

    detection.train_model(
        str(TRAINING_DIR / "*.jpg"), str(MASK_DIR), model_type=MODEL_TYPE
    )
    scanning.initialize_stage(*INITIAL_POSITION, initial_focus=INITIAL_FOCUS)
    focus.Set_EPI_aperture(EPI_APERTURE)
    edges = scanning.sample_limits()
    x, y, z = scanning.focus_edges(edges)
    scanning.surface_plot(x, y, z)
    scanning.surface_fit(x, y, z)
    scanning.Scan_until_find(
        MIN_FLAKE_AREA, edges, OBJECTIVE, relax_time=RELAX_TIME
    )


if __name__ == "__main__":
    main()
