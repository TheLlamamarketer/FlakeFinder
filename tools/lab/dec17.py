"""December 17 attended sequence using the established FlakeFinder commands."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from flakefinder.workspace import ROOT


CAMPAIGN = "winter-2026"
SPECTRAL_BANDS = {
    "spectra": [540,600,520,480,440,560,500,620,580,460],
    "monolayer": [500,560,620,460,580,440,480,520,540,600],
    "cross": [600,620,560,580,500,440,460,480,520,540],
}


def invoke(*args, module="flakefinder", **kwargs):
    return subprocess.run([sys.executable, "-m", module, *map(str,args)], cwd=ROOT, check=True, **kwargs)


def spectra(args, directory):
    cross = args.phase in ("cross", "cross-wide")
    specimen = "original-gold-cross" if cross else "wse2-chip"
    placement = args.placement or ("gold-20261217" if cross else "wse2-20261217")
    filters = list(dict.fromkeys(args.filters or SPECTRAL_BANDS["cross" if cross else args.phase]))
    iris = 8.5 if args.phase == "cross-wide" else 2.4
    native_zero = not cross and args.max_ms <= 5000
    illumination = f"December 17 {args.phase} 50x BF"
    flags = ["--output-root",directory,"--specimen",specimen,"--mounting-id",placement,
             "--oxide-nm",280 if cross else 90,"--oxide-source","confirmed" if cross else "nominal",
             "--illumination",illumination,"--fixed-profile","--filters",*filters,
             "--frames",3,"--maximize-ms",args.max_ms,"--expect-gain",200,"--expect-wb",246,100,195]
    if cross:
        flags.append("--isolated")
    else:
        flags += ["--layer-labels",*(["1L"] if args.phase=="monolayer" else ["A","B"])]
    flags.append("--native-zero" if native_zero else "--no-dark")
    if not args.ladder:
        flags.append("--quick")
    if args.reference_run:
        flags.extend(["--reference-run",args.reference_run])
    if args.filter_placement:
        flags.extend(["--filter-placement",args.filter_placement])
    if args.dry_run:
        print(f"Planned iris: {iris:g} mm; exposure ceiling: {args.max_ms:g} ms", flush=True)
        invoke(*flags,"--dry-run",module="flakefinder.workflows.filter_reflectance")
        return
    matching = []
    for path in directory.glob("filter_reflectance_50x_*/run.json"):
        run = json.loads(path.read_bytes())
        config = run.get("configuration",{})
        if (config.get("mounting_id")==placement and config.get("illumination")==illumination
                and config.get("wavelengths")==filters and bool(config.get("quick")) != args.ladder
                and config.get("maximum_ms") == args.max_ms
                and config.get("filter_placement") == args.filter_placement
                and bool(config.get("no_dark")) != native_zero
                and bool(config.get("native_zero")) == native_zero):
            matching.append((run["created_utc"],path.parent,run["status"]))
    if matching:
        _,folder,status = max(matching)
        if status=="complete":
            print(f"Spectrum already complete at {folder}")
            return
        flags.extend(["--resume",folder])
    else:
        invoke("aperture", iris)
    invoke("spectra",*flags)


def mono_iris(args, placement, dry):
    rois = [value for box in args.exposure_roi or [] for value in ("--exposure-roi", *box)]
    invoke("research-acquire", "layers", f"verified-mono-{placement}-irises",
           "--campaign", CAMPAIGN, "--specimen", "wse2-chip", "--mounting-id", placement,
           "--oxide-nm", 90, "--oxide-source", "nominal", "--objective", 20,
           "--automatic-iris", "--apertures", "1.6,2,3.2,4", "--verified-z-range", *args.z_range,
           "--focus-roi", 928, 512, 1024, 1024, "--fast-focus", *rois, *dry)


def closeout(directory, archive, dry):
    if archive is not None:
        archive = archive.resolve()
        if archive == directory or directory in archive.parents or archive.exists():
            raise ValueError("Choose a new archive folder outside the campaign directory")
        if not archive.anchor or not Path(archive.anchor).exists():
            raise ValueError(f"Archive drive is unavailable: {archive.anchor}")
    if dry:
        print(f"Would export the daily review for {directory}")
        if archive is not None:
            print(f"Would copy native campaign data to {archive}")
        return
    invoke("research-export", "--campaign", CAMPAIGN, "--daily-review")
    if archive is None:
        return
    copy = subprocess.run(["robocopy", str(directory), str(archive), "/E", "/XJ", "/R:1", "/W:2", "/NFL", "/NDL", "/NP"])
    if copy.returncode >= 8:
        raise subprocess.CalledProcessError(copy.returncode, copy.args)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",nargs="?",default="spectra",
                        choices=(*SPECTRAL_BANDS, "cross-wide", "mono-iris", "near", "far", "wide", "mid", "closeout"))
    parser.add_argument("--placement",help="Physical mounting ID; defaults to a specimen-specific December 17 label")
    parser.add_argument("--reference-run",type=Path)
    parser.add_argument("--filter-placement")
    parser.add_argument("--filters",type=int,nargs="+",help="Override the ordered full filter set")
    parser.add_argument("--ladder",action="store_true",help="Acquire the four-exposure linearity ladder instead of quick spectra")
    parser.add_argument("--transfer-z",type=float,nargs=2,metavar=("MIN_UM","MAX_UM"))
    parser.add_argument("--max-ms", type=float, default=5000, help="Spectral auto-exposure ceiling in ms")
    parser.add_argument("--z-range", type=float, nargs=2, metavar=("MIN_UM", "MAX_UM"))
    parser.add_argument("--exposure-roi", action="append", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    parser.add_argument("--archive-to", type=Path, help="New destination folder for a native campaign copy")
    parser.add_argument("--dry-run",action="store_true")
    args = parser.parse_args(argv)
    if args.phase == "mono-iris" and args.z_range is None:
        parser.error("mono-iris requires the verified --z-range MIN_UM MAX_UM")
    if args.archive_to is not None and args.phase != "closeout":
        parser.error("--archive-to is for closeout")
    doctor = json.loads(invoke("doctor",capture_output=True).stdout)
    directory = (Path(doctor["roots"]["data"]) / "research" / CAMPAIGN).resolve()
    if not args.dry_run and args.phase != "closeout" and doctor["host"].casefold()!="bolotin18":
        parser.error("Run acquisitions on BOLOTIN18")
    dry = ("--dry-run",) if args.dry_run else ()
    placement = args.placement or "wse2-20261217"
    try:
        if args.phase=="closeout":
            closeout(directory, args.archive_to, dry)
        elif args.phase == "mono-iris":
            mono_iris(args, placement, dry)
        elif args.phase in SPECTRAL_BANDS or args.phase == "cross-wide":
            spectra(args, directory)
        elif args.phase in ("near","far"):
            site = f"final-{args.phase}-{placement}"
            extra = ()
            if args.transfer_z:
                if args.transfer_z[0]>=args.transfer_z[1]:
                    parser.error("Supply increasing verified Z limits")
                extra = ("--automatic-objectives","--verified-z-range",*args.transfer_z)
            invoke("research-acquire","surface-verify",site,"--campaign",CAMPAIGN,"--mount","flake-chip",*dry)
            invoke("research-acquire","objective-transfer",site,"--campaign",CAMPAIGN,"--mount","flake-chip",
                   "--transfer-20-50",*extra,*dry)
        else:
            wide = args.phase=="wide"
            matched = () if wide else ("--match",f"final-wide-{placement}")
            invoke("research-mosaic",f"final-{args.phase}-{placement}","--campaign",CAMPAIGN,"--mount","flake-chip",
                   "--objective",20,"--mode","bf","--size-um",450,450,"--frozen","--keep-frames",
                   "--calibration","results/2026-12-16/objective-matrices.json","--aperture",8.5 if wide else 2.4,
                   "--expect-ms",6 if wide else 30,"--expect-gain",200,"--expect-wb",246,100,195,*matched,*dry)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"Stopped with exit code {error.returncode}. Inspect the run path printed above.",file=sys.stderr)
        return error.returncode or 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
