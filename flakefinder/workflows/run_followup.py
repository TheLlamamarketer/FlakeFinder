"""Run from the repository root: python flakefinder/workflows/run_followup.py [options]."""

from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from flakefinder.diagnostics.cli import entrypoint
from flakefinder.storage.local_output import local_run_path


if __name__ == "__main__":
    options = sys.argv[1:]
    if "--output" not in options and not any(a.startswith("--output=") for a in options) and "--help" not in options and "-h" not in options:
        output = local_run_path("lab")
        options += ["--output",str(output)]
        print(f"Saving bounded follow-up evidence on local storage: {output}",flush=True)
    sys.argv = [sys.argv[0],"lab-check",*options]
    raise SystemExit(entrypoint())
