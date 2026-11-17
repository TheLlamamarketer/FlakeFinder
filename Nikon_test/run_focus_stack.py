"""One real cross, two small Z sweeps. See FOCUS_STACK_WALKTHROUGH.md."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--objective', type=int, choices=(5, 10, 20, 50, 100), required=True)
    p.add_argument('--half-range', type=float, required=True, help='Sweep +/- this many um from current Z')
    p.add_argument('--step', type=float, required=True, help='Z spacing in um')
    p.add_argument('--z-min', type=float, required=True, help='Operator-approved safe lower height in um')
    p.add_argument('--z-max', type=float, required=True, help='Operator-approved safe upper height in um')
    p.add_argument('--command-units-per-um', type=float, required=True,
                   help='Verified command scale; old NikonFocus uses 20. Readback stays in um.')
    p.add_argument('--allow-motion', action='store_true')
    p.add_argument('--repeats', type=int, default=3)
    p.add_argument('--settle', type=float, default=0.4, help='Stable readback duration in seconds')
    p.add_argument('--tolerance', type=float, default=0.02, help='Readback tolerance in um')
    p.add_argument('--timeout', type=float, default=10)
    p.add_argument('--sigma', type=float, default=1.0, help='Gaussian derivative sigma in pixels')
    p.add_argument('--roi', type=int, nargs=4, metavar=('X', 'Y', 'W', 'H'),
                   help='Fixed original-pixel crop; default is centered 512 x 512')
    p.add_argument('--output-root', type=Path, help='Defaults to a unique run under local FlakeFinder storage')
    p.add_argument('--full-frames', action='store_true', help='Keep one full lossless PNG per sampled height and sweep')
    p.add_argument('--dll', type=Path)
    return p


if __name__ == '__main__':
    args = parser().parse_args()
    from Nikon_test.calibration.focus_experiment import main
    raise SystemExit(main(args))
