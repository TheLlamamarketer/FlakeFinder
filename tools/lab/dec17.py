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
    cross = args.phase=="cross"
    specimen = "original-gold-cross" if cross else "wse2-chip"
    placement = args.placement or ("gold-20261217" if cross else "wse2-20261217")
    filters = list(dict.fromkeys(args.filters or SPECTRAL_BANDS[args.phase]))
    illumination = f"December 17 {args.phase} 50x BF"
    flags = ["--output-root",directory,"--specimen",specimen,"--mounting-id",placement,
             "--oxide-nm",280 if cross else 90,"--oxide-source","confirmed" if cross else "nominal",
             "--illumination",illumination,"--fixed-profile","--filters",*filters,
             "--frames",3,"--maximize-ms",5000,"--expect-gain",200,"--expect-wb",246,100,195]
    if cross:
        flags.append("--isolated")
    else:
        flags += ["--layer-labels",*(["1L"] if args.phase=="monolayer" else ["A","B"])]
    flags.append("--no-dark" if cross else "--native-zero")
    if not args.ladder:
        flags.append("--quick")
    if args.reference_run:
        flags.extend(["--reference-run",args.reference_run])
    if args.filter_placement:
        flags.extend(["--filter-placement",args.filter_placement])
    if args.dry_run:
        invoke(*flags,"--dry-run",module="flakefinder.workflows.filter_reflectance")
        return
    matching = []
    for path in directory.glob("filter_reflectance_50x_*/run.json"):
        run = json.loads(path.read_bytes())
        config = run.get("configuration",{})
        if (config.get("mounting_id")==placement and config.get("illumination")==illumination
                and config.get("wavelengths")==filters and bool(config.get("quick")) != args.ladder
                and bool(config.get("no_dark")) == cross
                and bool(config.get("native_zero")) == (not cross)):
            matching.append((run["created_utc"],path.parent,run["status"]))
    if matching:
        _,folder,status = max(matching)
        if status=="complete":
            print(f"Spectrum already complete at {folder}")
            return
        flags.extend(["--resume",folder])
    invoke("spectra",*flags)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",nargs="?",default="spectra",
                        choices=(*SPECTRAL_BANDS,"near","far","wide","mid","closeout"))
    parser.add_argument("--placement",help="Physical mounting ID; defaults to a specimen-specific December 17 label")
    parser.add_argument("--reference-run",type=Path)
    parser.add_argument("--filter-placement")
    parser.add_argument("--filters",type=int,nargs="+",help="Override the ordered full filter set")
    parser.add_argument("--ladder",action="store_true",help="Acquire the four-exposure linearity ladder instead of quick spectra")
    parser.add_argument("--transfer-z",type=float,nargs=2,metavar=("MIN_UM","MAX_UM"))
    parser.add_argument("--dry-run",action="store_true")
    args = parser.parse_args(argv)
    doctor = json.loads(invoke("doctor",capture_output=True).stdout)
    if not args.dry_run and args.phase!="closeout" and doctor["host"].casefold()!="bolotin18":
        parser.error("Run acquisitions on BOLOTIN18")
    dry = ("--dry-run",) if args.dry_run else ()
    placement = args.placement or "wse2-20261217"
    try:
        if args.phase=="closeout":
            invoke("research-export","--campaign",CAMPAIGN,"--daily-review",*dry)
        elif args.phase in SPECTRAL_BANDS:
            spectra(args,Path(doctor["roots"]["data"])/"research"/CAMPAIGN)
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
    except subprocess.CalledProcessError as error:
        print(f"Stopped with exit code {error.returncode}. Inspect the run path printed above.",file=sys.stderr)
        return error.returncode or 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
