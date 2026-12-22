"""Quantify alternate instrument explanations without fitting optical parameters."""

import argparse
from pathlib import Path

import numpy as np

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import write_json
from flakefinder.optics.prepare import write_rows
from tools.lab.offline_optical_transfer import ROOT, index, slab_matrix
from tools.lab.dec21_color_physics import read_csv


def nominal_envelope(wavelength_nm):
    """Finite envelope of the same stack over s/p rays and vacuum wavelength."""
    wave = np.asarray(wavelength_nm)[:, None]/1000
    rays = np.linspace(0, .65, 66)
    silica = np.sqrt(1+sum(b*wave**2/(wave**2-c**2)
                          for b,c in ((.6961663,.0684043), (.4079426,.1162414), (.8974794,9.896161))))
    silicon = index("si", wave)
    mono = index("wse2_1", wave)
    contrast = []
    for pol in ("s", "p"):
        oxide = abs(slab_matrix(wave, [1., silica, silicon], [.09], rays, pol))**2
        covered = abs(slab_matrix(wave, [1., mono, silica, silicon], [.0007,.09], rays, pol))**2
        contrast.append(100*(covered/oxide-1))
    data = np.stack(contrast, axis=1)
    return data.min(axis=(1,2)), data.max(axis=(1,2))


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    bands = np.arange(400, 751)
    low, high = nominal_envelope(bands)
    rows = []
    for r in read_csv(ROOT/"spectral-sensitivity.csv"):
        if r["region"] != "1L" or not r["measured_local_pct"]:
            continue
        window = float(r["wavelength_nm"])
        measured = float(r["measured_local_pct"])
        inside = abs(bands-window) <= 10
        best = high[inside].max()
        leak = high[~inside].max()
        # A mixture is weighted by detected oxide photons from the band and leak.
        fraction = max(0., (measured-best)/(leak-best)) if leak > best else None
        rows.append(dict(wavelength_nm=window, measured_local_pct=measured, measured_far_pct=float(r["measured_far_pct"]),
                         most_favorable_in_band_pct=best, most_favorable_leak_pct=leak,
                         bound_leak_wavelength_nm=int(bands[~inside][high[~inside].argmax()]),
                         minimum_oxide_weighted_visible_leak_fraction=fraction if fraction is not None and fraction<=1 else None,
                         excess_beyond_visible_envelope_pp=max(0.,measured-max(leak,best)),
                         minimum_local_oxide_underestimate_fraction=max(0.,1-(1+best/100)/(1+measured/100))))
    rows.sort(key=lambda r:r["wavelength_nm"])
    write_rows(out/"optical-discriminants.csv", rows)
    write_json(out/"optical-discriminants.json", dict(wavelength_nm=bands.tolist(), min_contrast_pct=low.tolist(),
               max_contrast_pct=high.tolist(), oxide_nm=90., monolayer_nm=.70, cone_na_range=[0.,.65],
               polarization=["s","p"], spectral_band_halfwidth_nm=10,
               scope="Visible-only sampled bounds. Leakage fraction is a fraction of detected oxide signal, including camera response."))
    fig,axes = pyplot().subplots(1,2,figsize=(10,4),layout="constrained")
    axes[0].fill_between(bands,low,high,color="#597da8",alpha=.32,label="Fixed stack · sampled s/p rays")
    axes[0].scatter([r["wavelength_nm"] for r in rows],[r["measured_local_pct"] for r in rows],
                    c="#242424",label="Verified 1L · local oxide")
    axes[0].axhline(0,color=".6",linewidth=.7)
    axes[0].set(xlabel="Wavelength (nm)",ylabel="Contrast (%)",title="Nominal optical envelope")
    axes[0].legend(frameon=False,fontsize=8)
    axes[1].bar([r["wavelength_nm"] for r in rows],
                [100*r["minimum_local_oxide_underestimate_fraction"] for r in rows], width=11, color="#a95c32")
    axes[1].set(xlabel="Band center (nm)",ylabel="Minimum oxide DN underestimate (%)",
                title="Local-reference error needed to reconcile")
    fig.savefig(out/"optical-discriminants.png",dpi=150)
    pyplot().close(fig)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    run(cli.parse_args().output)
