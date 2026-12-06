"""Simulate complete multilayer masks and compare material contrast hypotheses."""

import argparse
import csv
import importlib.util
import json
from pathlib import Path

import numpy as np

from flakefinder.optics.diffraction import broadband,disk_source,reflection_map
from flakefinder.optics.fresnel import reflection
from flakefinder.optics.prepare import write_rows


def simulate_labels(labels, pitch_um, wavelengths_um, weights, amplitudes, pupil, illumination_na,
                    z_um, *, supersample=2):
    """Simulate arbitrary integer material labels supplied on the camera grid."""
    high = np.repeat(np.repeat(labels,supersample,axis=0),supersample,axis=1)
    colors = np.asarray(amplitudes,complex)
    if colors.ndim != 2 or len(colors) != len(wavelengths_um) or len(set(wavelengths_um)) != len(wavelengths_um):
        raise ValueError("Supply one amplitude per wavelength and material")
    bands = dict(zip(wavelengths_um,colors,strict=True))
    return broadband(lambda w:reflection_map(high,bands[w]),pitch_um/supersample,wavelengths_um,weights,
                     z_um,pupil,disk_source(illumination_na),samples_per_pixel=supersample)


def compare_materials(archive_analysis, fit, out):
    """Compare planar material hypotheses against independently sampled interiors."""
    from matplotlib import pyplot as plt
    spec = importlib.util.spec_from_file_location("material_reference",archive_analysis/"model_wse2_reflectance.py")
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    directory = archive_analysis/"contrast-by-objective"
    with (directory/"filter-matched-terrace-contrast.csv").open(newline="",encoding="utf-8") as file:
        frames = list(csv.DictReader(file))
    fill = fit["shared"]["illumination_fill"]*fit["shared"]["na_scale"]
    # Johnson and Christy, Table I values distributed by refractiveindex.info (CC0).
    gold = np.array([[.4305,1.45,1.948],[.4509,1.38,1.914],[.4714,1.31,1.849],[.4959,1.04,1.833],
                     [.5209,.62,2.081],[.5486,.43,2.455],[.5821,.29,2.863],[.6168,.21,3.272],[.6595,.14,3.697]])
    predicted = []
    foil = []
    for row,silicon in zip(reference.WSE2,reference.SILICON,strict=True):
        nm,n1,k1,n2,k2 = row
        wave = nm/1000
        si = complex(*silicon)
        oxide = reference.silica(nm)
        au = complex(*(np.interp(wave,gold[:,0],gold[:,i]) for i in (1,2)))
        # Illustrative foil. The cross chip oxide, adhesion and gold thicknesses
        # have no independent metrology in the supplied archive.
        bare = reflection(wave,[1,oxide,si],[.090])
        for thickness in (.020,.050,.100):
            rg = reflection(wave,[1,au,oxide,si],[thickness,.090])
            measured = next((entry["band_ratio"] for entry in fit["bands"] if entry["band_nm"]==nm),None)
            foil.append(dict(wavelength_nm=int(nm),assumed_gold_nm=int(1000*thickness),assumed_oxide_nm=90,
                             predicted_intensity_ratio=abs(rg/bare)**2,camera_dn_ratio=measured))
        for objective,na in ((20,.4),(50,.6),(100,.9)):
            q = na*fill*np.sqrt((np.arange(24)+.5)/24)

            def intensity(indices, depths):
                return float(np.mean([abs(reflection(wave,indices,depths,transverse_na=t,polarization=p))**2
                                      for t in q for p in ("s","p")]))

            bg = intensity([1,oxide,si],[.090])
            channel = "B" if nm<490 else "G" if nm<590 else "R"
            for layer,nk in ((1,complex(n1,k1)),(2,complex(n2,k2))):
                R = intensity([1,nk,oxide,si],[.000649*layer,.090])
                measured = [float(f["contrast_pct"]) for f in frames if int(f["objective"])==objective
                            and int(f["nominal_wavelength_nm"])==nm and f["channel"]==channel
                            and f["layer"]==("monolayer" if layer==1 else "bilayer")
                            and f["contrast_pct"] and float(f["saturation_fraction"])<.01]
                predicted.append(dict(objective=objective,wavelength_nm=int(nm),layer=layer,channel=channel,
                                      reflectance_contrast_pct=100*(R/bg-1),
                                      measured_dn_contrast_pct=float(np.median(measured)) if measured else np.nan,
                                      measured_region_observations=len(measured),illumination_na=na*fill))
    write_rows(out/"wse2-interior-transfer.csv",predicted)
    write_rows(out/"hypothetical-gold-stack.csv",foil)
    fig,axes = plt.subplots(1,3,figsize=(12,3.6),layout="constrained")
    for ax,objective in zip(axes[:2],(50,100),strict=True):
        for layer,color in ((1,"#2373a6"),(2,"#b65319")):
            rows = [r for r in predicted if r["objective"]==objective and r["layer"]==layer]
            ax.plot([r["wavelength_nm"] for r in rows],[r["reflectance_contrast_pct"] for r in rows],
                    color=color,label=f"{layer}L model")
            ax.scatter([r["wavelength_nm"] for r in rows],[r["measured_dn_contrast_pct"] for r in rows],
                       color=color,marker="x",label=f"{layer}L measured DN")
        ax.axhline(0,color=".75",lw=.8)
        ax.set(title=f"WSe₂ · {objective}×",xlabel="Filter center (nm)",ylabel="Substrate-relative contrast (%)")
        ax.legend(fontsize=7)
    ax = axes[-1]
    for thickness in (20,50,100):
        r = [f for f in foil if f["assumed_gold_nm"]==thickness]
        ax.plot([f["wavelength_nm"] for f in r],[f["predicted_intensity_ratio"] for f in r],label=f"Au {thickness} nm")
    r = [f for f in foil if f["assumed_gold_nm"]==50 and f["camera_dn_ratio"] is not None]
    ax.scatter([f["wavelength_nm"] for f in r],[f["camera_dn_ratio"] for f in r],c="black",marker="x",label="Camera DN")
    ax.set(title="Hypothetical gold / 90 nm oxide",xlabel="Filter center (nm)",ylabel="Cross / substrate")
    ax.legend(fontsize=7)
    fig.savefig(out/"material-contrasts.png",dpi=160)
    plt.close(fig)


def main(argv=None):
    import matplotlib
    matplotlib.use("Agg")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("fit",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--material-reference",type=Path,required=True)
    args = p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    fit = json.loads(args.fit.read_text(encoding="utf-8"))
    compare_materials(args.material_reference,fit,args.output)


if __name__ == "__main__":
    main()
