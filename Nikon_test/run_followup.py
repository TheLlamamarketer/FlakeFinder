"""Run from the repository root: python Nikon_test/run_followup.py [options]."""

from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from Nikon_test.calibration.cli import entrypoint


if __name__ == "__main__":
    options = sys.argv[1:]
    if "--output" not in options and not any(a.startswith("--output=") for a in options) and "--help" not in options and "-h" not in options:
        output = Path(os.environ.get("LOCALAPPDATA",tempfile.gettempdir()))/"FlakeFinder"/datetime.now().strftime("lab_%Y%m%d_%H%M%S")
        options += ["--output",str(output)]
        print(f"Saving bounded follow-up evidence on local storage: {output}",flush=True)
    sys.argv = [sys.argv[0],"lab-check",*options]
    raise SystemExit(entrypoint())
