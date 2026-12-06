"""Use archived matched-filter exposure pairs to test an additive-offset explanation."""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent / "contrast-by-objective"
with (ROOT / "filter-matched-terrace-contrast.csv").open(newline="", encoding="utf-8") as file:
    original = list(csv.DictReader(file))

groups = defaultdict(lambda: defaultdict(list))
for row in original:
    if row["objective"] != "50" or row["region"] not in ("A", "B", "C"):
        continue
    key = (int(row["nominal_wavelength_nm"]), int(row["gain"]), row["wb"], row["scene"], row["channel"], row["region"])
    if float(row["saturation_fraction"]) == 0:
        groups[key][float(row["exposure_ms"])].append(row)

results = []
for (nm, gain, wb, scene, channel, region), exposures in sorted(groups.items()):
    if not {300., 950.} <= exposures.keys():
        continue
    short, long = exposures[300.], exposures[950.]
    source_means = [(mean(float(r["substrate_dn"]) for r in captures),
                     mean(float(r["signal_dn"]) for r in captures)) for captures in (short,long)]
    (s1,f1),(s2,f2) = source_means
    if s1 < 10 or s2-s1 < 10:
        continue
    results.append(dict(wavelength_nm=nm,gain=gain,wb=wb,scene=scene,channel=channel,region=region,
                        frames_300ms=len(short),frames_950ms=len(long),
                        substrate_300ms_DN=s1,substrate_950ms_DN=s2,substrate_DN_ratio=s2/s1,
                        flake_300ms_DN=f1,flake_950ms_DN=f2,contrast_300ms_pct=100*(f1/s1-1),
                        contrast_950ms_pct=100*(f2/s2-1),
                        two_exposure_difference_contrast_pct=100*((f2-f1)/(s2-s1)-1)))

with (ROOT / "filter-exposure-offset-test.csv").open("w",newline="",encoding="utf-8") as file:
    writer = csv.DictWriter(file,fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)
keys = ("contrast_300ms_pct","contrast_950ms_pct","two_exposure_difference_contrast_pct")
for nm,channel in sorted({(x["wavelength_nm"],x["channel"]) for x in results}):
    rows = {x["region"]:x for x in results if x["wavelength_nm"]==nm and x["channel"]==channel}
    print(nm,channel, "sub ratio",round(mean(x["substrate_DN_ratio"] for x in rows.values()),2),
          [(key,round((rows["A"][key]+rows["C"][key])/2,2),round(rows["B"][key],2)) for key in keys])
