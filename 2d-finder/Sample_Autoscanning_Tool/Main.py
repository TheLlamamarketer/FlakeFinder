"""Measure sample boundaries and focus, then capture a microscope scan."""

from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR.parent))
OUTPUT_DIR = BASE_DIR / "scan_output"
OBJECTIVE = "x100"  # x100 or x50
RELAX_TIME = 0.75  # Seconds to wait after movement
INITIAL_POSITION = (42.6616, 10.9664, 331.6296)  # X, Y, rotation
INITIAL_FOCUS = 630
EPI_APERTURE = 22
# Optionally return to an image position after scanning.
RETURN_TO_PICTURE = None


def main():
    """Run scanning with interactive boundary and focus measurements."""
    from shared import scanning
    from shared.hardware import NikonFocus as focus

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    # The scanning functions append filenames, so include a separator.
    output_path = str(OUTPUT_DIR) + "/"

    scanning.initialize_stage(*INITIAL_POSITION, initial_focus=INITIAL_FOCUS)
    focus.Set_EPI_aperture(EPI_APERTURE)
    edges = scanning.sample_limits(output_path)
    x, y, z = scanning.focus_edges(edges, output_path)
    scanning.surface_plot(x, y, z)
    scanning.surface_fit(x, y, z)
    scanning.focus_autocorrection()

    scanning.img_counter = 0
    positions = scanning.ScanRangev4(
        edges, output_path, OBJECTIVE, relax_time=RELAX_TIME
    )
    if RETURN_TO_PICTURE is not None:
        if not 0 <= RETURN_TO_PICTURE < len(positions):
            raise ValueError("RETURN_TO_PICTURE is outside the scan position list.")
        scanning.GoToPicture(RETURN_TO_PICTURE, positions)
    return positions


if __name__ == "__main__":
    main()
