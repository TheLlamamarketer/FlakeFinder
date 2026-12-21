"""Compare physical WSe2 reflectance with December 16–17 camera contrast."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path

import numpy as np

from flakefinder.optics.diffraction import disk_source
from flakefinder.optics.fresnel import wse2_on_oxide
from flakefinder.optics.prepare import write_rows


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def reflectance(waves_nm, oxide_nm, na):
    source = [(np.hypot(x, y), weight) for x, y, weight in disk_source(na, radial=5, azimuth=1)]
    return np.array([[sum(weight * abs(wse2_on_oxide(wave / 1000, layer, oxide_um=oxide_nm / 1000,
                                                     transverse_na=angle, polarization=pol))**2 / 2
                          for angle, weight in source for pol in ("s", "p"))
                      for layer in (0, 1, 2)] for wave in waves_nm])


def contrast(film, oxide):
    return 100 * (film / oxide - 1)


def integrated_bands(spectrum, waves, centers):
    return np.stack([np.trapezoid(spectrum[(waves >= band - 10) & (waves <= band + 10)], axis=0)
                     for band in centers])


def broadband(dec16, spectrum_rows, bands, integrated):
    # Bare oxide rates already include substrate reflectance. Do not multiply by it again.
    by_band = {(int(row["band"][:-2]), row["channel"]): float(row["substrate_rate_dn_per_ms"])
               for row in spectrum_rows if row["region"] == "1L" and row["band"].endswith("nm")}
    weights = np.array([[by_band[band, channel] for channel in "RGB"] for band in bands])
    weights /= weights.sum(axis=0)
    proxy = weights.T @ contrast(integrated[:, 1:], integrated[:, :1])
    rows = []
    for row in read_csv(dec16 / "session-aperture.csv"):
        layer = int(row["layer"])
        if layer not in (1, 2):
            continue
        rows.append((row["attempt"], float(row["iris_mm"]), layer, json.loads(row["contrast_rgb_pct"])))
    for row in read_csv(dec16 / "session-monolayer-noise.csv"):
        if row["block_frames"] == "8":
            rows.append(("separate verified 1L", float(row["iris_mm"]), 1, json.loads(row["contrast_rgb_pct"])))
    return [dict(source=source, iris_mm=iris, layer=layer, channel=channel, measured_pct=observed,
                 predicted_proxy_pct=predicted, measured_minus_predicted_pp=observed-predicted)
            for source, iris, layer, rgb in rows
            for channel, observed, predicted in zip("RGB", rgb, proxy[:, layer-1], strict=True)]


def compare_focus(dec16):
    stacks = defaultdict(lambda: {1: [], 2: []})
    for row in read_csv(dec16 / "session-defocus.csv"):
        layer = int(row["layer"])
        if layer in (1, 2):
            stacks[row["site"]][layer].append((row["direction"], float(row["offset_um"]),
                                               json.loads(row["contrast_rgb_pct"])))
    rows = []
    for site, layers in stacks.items():
        pairs = list(zip(layers[1], layers[2], strict=True))
        if any(mono[:2] != bilayer[:2] for mono, bilayer in pairs):
            raise ValueError(f"Unpaired contrast measurements in {site}")
        z = np.array([mono[1] for mono, _ in pairs])
        delta = np.array([np.subtract(bilayer[2], mono[2]) for mono, bilayer in pairs])
        rows.extend(dict(site=site, frames=len(z), min_z_um=z.min(), max_z_um=z.max(), channel=channel,
                         min_delta_2l_minus_1l_pp=delta[:, i].min(), max_delta_2l_minus_1l_pp=delta[:, i].max())
                    for i, channel in enumerate("RGB"))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dec16_results", type=Path)
    parser.add_argument("dec17_results", type=Path)
    parser.add_argument("terrace_results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    measured = [row for row in read_csv(args.terrace_results / "matched-band-comparison.csv") if row["region"] == "1L-seeded"]
    bands = np.array([int(row["wavelength_nm"]) for row in measured])
    observed = np.array([float(row["local_pct"]) for row in measured])
    waves = np.arange(400, 701, dtype=float)
    nominal = reflectance(waves, 90, .35)
    band_reflectance = integrated_bands(nominal, waves, bands)
    nominal_bands = contrast(band_reflectance[:, 1:], band_reflectance[:, :1])
    sensitivity = []
    for oxide in (85, 90, 95):
        for na in (0., .35, .50):
            spectrum = reflectance(waves, oxide, na)
            sensitivity.append(spectrum)
    band_cases = np.array([integrated_bands(case, waves, bands) for case in sensitivity])
    band_ranges = contrast(band_cases[:, :, 1:], band_cases[:, :, :1])
    observations = []
    for i, (band, row) in enumerate(zip(bands, measured, strict=True)):
        observations.append(dict(wavelength_nm=band, channel=row["channel"], measured_1l_pct=observed[i],
                                 predicted_1l_pct=nominal_bands[i, 0], predicted_2l_pct=nominal_bands[i, 1],
                                 predicted_1l_min_pct=band_ranges[:, i, 0].min(),
                                 predicted_1l_max_pct=band_ranges[:, i, 0].max(),
                                 residual_1l_pp=observed[i]-nominal_bands[i, 0]))
    rgb = broadband(args.dec16_results, read_csv(args.dec17_results / "spectra.csv"), bands, band_reflectance)
    write_rows(args.output / "narrowband.csv", observations)
    write_rows(args.output / "broadband.csv", rgb)
    write_rows(args.output / "defocus-layer-separation.csv", compare_focus(args.dec16_results))
    write_rows(args.output / "reflectance.csv",
               [dict(wavelength_nm=w, oxide_reflectance=r[0], mono_reflectance=r[1], bilayer_reflectance=r[2])
                for w, r in zip(waves, nominal, strict=True)])
    write_rows(args.output / "common-spectral-weight-bounds.csv",
               [dict(layer=i, nominal_min_pct=contrast(nominal[:, i], nominal[:, 0]).min(),
                     nominal_max_pct=contrast(nominal[:, i], nominal[:, 0]).max(),
                     sampled_cases_max_pct=max(contrast(case[:, i], case[:, 0]).max() for case in sensitivity))
                for i in (1, 2)])


if __name__ == "__main__":
    main()
