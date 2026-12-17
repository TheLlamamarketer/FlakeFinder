"""December 17 attended sequence using the established FlakeFinder commands."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from flakefinder.workspace import ROOT


CAMPAIGN = "winter-2026"
ILLUMINATION = "December 17 WSe2 final 50x BF iris 2.4 mm"


def invoke(*args, module="flakefinder", **kwargs):
    return subprocess.run([sys.executable, "-m", module, *map(str,args)], cwd=ROOT, check=True, **kwargs)


def spectra(args, directory):
    flags = ["--output-root",directory,"--specimen","wse2-chip","--mounting-id",args.placement,
             "--oxide-nm",90,"--oxide-source","nominal","--illumination",ILLUMINATION,"--fixed-profile",
             "--layer-labels","A","B","--filters",*args.filters,"--frames",3,"--maximize-ms",5000,
             "--expect-gain",200,"--expect-wb",246,100,195,"--native-zero"]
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
        if (config.get("mounting_id")==args.placement and config.get("illumination")==ILLUMINATION
                and config.get("wavelengths")==args.filters):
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
                        choices=("spectra","near","far","wide","mid","closeout"))
    parser.add_argument("--placement",default="wse2-20261217")
    parser.add_argument("--reference-run",type=Path)
    parser.add_argument("--filter-placement")
    parser.add_argument("--filters",type=int,nargs="+",default=[500,560,620])
    parser.add_argument("--transfer-z",type=float,nargs=2,metavar=("MIN_UM","MAX_UM"))
    parser.add_argument("--dry-run",action="store_true")
    args = parser.parse_args(argv)
    doctor = json.loads(invoke("doctor",capture_output=True).stdout)
    if not args.dry_run and args.phase!="closeout" and doctor["host"].casefold()!="bolotin18":
        parser.error("Run acquisitions on BOLOTIN18")
    dry = ("--dry-run",) if args.dry_run else ()
    try:
        if args.phase=="closeout":
            invoke("research-export","--campaign",CAMPAIGN,"--daily-review",*dry)
        elif args.phase=="spectra":
            spectra(args,Path(doctor["roots"]["data"])/"research"/CAMPAIGN)
        elif args.phase in ("near","far"):
            site = f"final-{args.phase}-{args.placement}"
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
            matched = () if wide else ("--match",f"final-wide-{args.placement}")
            invoke("research-mosaic",f"final-{args.phase}-{args.placement}","--campaign",CAMPAIGN,"--mount","flake-chip",
                   "--objective",20,"--mode","bf","--size-um",450,450,"--frozen","--keep-frames",
                   "--calibration","results/2026-12-16/objective-matrices.json","--aperture",8.5 if wide else 2.4,
                   "--expect-ms",6 if wide else 30,"--expect-gain",200,"--expect-wb",246,100,195,*matched,*dry)
    except subprocess.CalledProcessError as error:
        print(f"Stopped with exit code {error.returncode}. Inspect the run path printed above.",file=sys.stderr)
        return error.returncode or 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
