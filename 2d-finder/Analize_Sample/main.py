"""Train a flake classifier, analyze sample images, and copy detections."""

from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR.parent))
TRAINING_DIR = BASE_DIR / "train"
MASK_DIR = BASE_DIR / "Mask"
SAMPLE_DIR = BASE_DIR.parent / "Dataset" / "test" / "Test" / "SiO2" / "mono"
DETECTED_DIR = BASE_DIR / "detected"
MODEL_TYPE = "XGB"  # XGB, CAT, or ADA
MIN_FLAKE_AREA = 100  # Square micrometers


def main():
    """Run the complete image analysis workflow."""
    
    from shared import detection

    detection.train_model(
        str(TRAINING_DIR / "*.jpg"), str(MASK_DIR), model_type=MODEL_TYPE
    )
    monolayers = detection.identify_monolayers(
        str(SAMPLE_DIR / "*.jpg"),
        MIN_FLAKE_AREA,
        show_prediction=True,
        save_prediction=True,
    )
    DETECTED_DIR.mkdir(parents=True, exist_ok=True)
    detection.copy_monolayers(monolayers, str(SAMPLE_DIR), str(DETECTED_DIR))
    return monolayers


if __name__ == "__main__":
    main()
