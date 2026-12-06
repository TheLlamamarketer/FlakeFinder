"""One site, forward and reverse Z sweeps. See FOCUS_STACK_WALKTHROUGH.md."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flakefinder.calibration.config import NIKON_Z_UNITS_PER_UM
from flakefinder.imaging.focus import STACK_METRICS, TARGET_TYPES


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--objective', type=float, metavar='EXPECTED',
                   help='Optional magnification check; the active objective is read from Nikon')
    sweep = p.add_mutually_exclusive_group(required=True)
    sweep.add_argument('--start-z', type=float, help='First sampled Z height in um')
    sweep.add_argument('--half-range', type=float, help='Sweep +/- this many um from current Z')
    p.add_argument('--end-z', type=float, help='Last sampled Z height in um (requires --start-z)')
    p.add_argument('--step', type=float, required=True, help='Z spacing in um')
    p.add_argument('--z-min', type=float, help='Approved lower limit in um (defaults to the lower endpoint)')
    p.add_argument('--z-max', type=float, help='Approved upper limit in um (defaults to the upper endpoint)')
    p.add_argument('--command-units-per-um', type=float, choices=(NIKON_Z_UNITS_PER_UM,),
                   default=NIKON_Z_UNITS_PER_UM, help=argparse.SUPPRESS)
    p.add_argument('--allow-motion', action='store_true')
    p.add_argument('--repeats', type=int, choices=(1, 2), default=2,
                   help='Frames per height, averaged by pixel before scoring (default: 2)')
    p.add_argument('--settle', type=float, default=0.1, help='Stable readback duration in seconds (default: 0.1)')
    p.add_argument('--stationary', action='store_true', help='Use stationary captures for a timing comparison')
    p.add_argument('--xy-port', default='COM7', help='Tango port for read-only XY and rotation checks (default: COM7)')
    p.add_argument('--tolerance', type=float, default=0.02, help='Readback tolerance in um')
    p.add_argument('--timeout', type=float, default=10)
    p.add_argument('--sigma', type=float, default=1., help='Gaussian derivative sigma in pixels')
    p.add_argument('--target-type',choices=TARGET_TYPES,default="generic")
    p.add_argument('--focus-metric',choices=STACK_METRICS,default="opencv_cached")
    p.add_argument('--require-five',action='store_true',help='Require five samples centered on the maximum')
    p.add_argument('--roi', type=int, nargs=4, metavar=('X', 'Y', 'W', 'H'),
                   help='Fixed original-pixel crop; default is centered 512 x 512')
    p.add_argument('--output-root', type=Path, help='Defaults to a unique run under local FlakeFinder storage')
    images = p.add_mutually_exclusive_group()
    images.add_argument('--full-frames', action='store_true', help='Keep one full lossless frame per sampled height and sweep')
    images.add_argument('--crop-only', action='store_true', help='Save only the fixed ROI, including in best_sample.png')
    p.add_argument('--archive-png', action='store_true', help='Verify and archive TIFFs as lossless PNGs after capture')
    p.add_argument('--flatfield-profile', type=Path, help='Generate background display PNGs with a compatible profile')
    p.add_argument('--illumination', help='Recorded illumination string required with --flatfield-profile')
    p.add_argument('--dll', type=Path)
    return p


def main(argv=None):
    from flakefinder.workflows.focus_experiment import main as collect
    return collect(parser().parse_args(argv))


if __name__ == '__main__':
    raise SystemExit(main())
