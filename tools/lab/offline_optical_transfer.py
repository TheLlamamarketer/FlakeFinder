"""Independent multilayer check and constrained stack transfer on archived spectra."""

import argparse
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import write_json
from flakefinder.optics.fresnel import optical_constants, reflection
from flakefinder.optics.prepare import write_rows
from tools.lab.dec21_color_physics import read_csv


ROOT = Path("results/2026-12-21/optical-replay/scientific-audit")
BOUNDS = {
    "Nominal": (),
    "Thickness convention / 85–95 nm oxide": (("oxide", 90., 85., 95.), ("layer_nm", .70, .60, .80)),
    "Oxide within 70–110 nm": (("oxide", 90., 70., 110.),),
    "Shared residue": (("oxide", 90., 70., 110.), ("cover", 2., 0., 20.), ("n_cover", 1.4, 1.33, 1.55)),
    "Flake-only residue": (("oxide", 90., 70., 110.), ("cover", 2., 0., 20.), ("n_cover", 1.4, 1.33, 1.55)),
    "Buried gap": (("oxide", 90., 70., 110.), ("gap", 2., 0., 10.), ("n_gap", 1.2, 1., 1.5)),
    "Wide oxide counterfactual": (("oxide", 150., 40., 350.),),
}


def slab_matrix(wave, media, thickness, transverse=0., polar="s"):
    """Characteristic matrix from tangential E/H boundary conditions."""
    longitudinal = [np.sqrt(n*n-transverse*transverse+0j) for n in media]
    admittance = longitudinal if polar == "s" else [n*n/k for n, k in zip(media, longitudinal, strict=True)]
    shape = np.broadcast_shapes(np.shape(wave), *(np.shape(v) for v in longitudinal))
    product = np.broadcast_to(np.eye(2, dtype=complex), shape+(2, 2)).copy()
    for k, y, d in zip(longitudinal[1:-1], admittance[1:-1], thickness, strict=True):
        delay = 2*np.pi*k*d/wave
        sin, cos = np.sin(delay), np.cos(delay)
        slab = np.empty_like(product)
        slab[..., 0, 0] = slab[..., 1, 1] = cos
        slab[..., 0, 1] = -1j*sin/y
        slab[..., 1, 0] = -1j*sin*y
        product = product@slab
    electric = product[..., 0, 0]+product[..., 0, 1]*admittance[-1]
    magnetic = product[..., 1, 0]+product[..., 1, 1]*admittance[-1]
    return (admittance[0]*electric-magnetic)/(admittance[0]*electric+magnetic)


def verify(cache):
    rng = np.random.default_rng(42)
    deviations = []
    for _ in range(120):
        wave = rng.uniform(.40, .78)
        layers = np.r_[1, rng.uniform(1.05, 4., 4)+1j*rng.uniform(0., 1, 4)]
        thickness = rng.uniform(0., .30, 3)
        angle = rng.uniform(0., .75)
        for polar in ("s", "p"):
            result = slab_matrix(wave, layers, thickness, angle, polar)
            deviations.append(abs(result-reflection(wave, layers, thickness, transverse_na=angle, polarization=polar)))
    np.testing.assert_array_less(max(deviations), 1e-11)
    np.testing.assert_allclose(slab_matrix(.55, [1., 2., 1.5], [0.]), -.2, atol=1e-14)
    np.testing.assert_allclose(abs(slab_matrix(.55, [1., np.sqrt(1.5), 1.5],
                                             [.55/(4*np.sqrt(1.5))])), 0, atol=1e-14)
    errors = {}
    for layer in (1, 2, 3):
        values = []
        for line in (cache / f"dec11-review/Hsu-{layer}L.yml").read_text(encoding="utf-8").splitlines():
            fields = line.split()
            if len(fields) == 3:
                try:
                    values.append([float(v) for v in fields])
                except ValueError:
                    continue
        table = optical_constants()[f"wse2_{layer}"]
        np.testing.assert_array_equal(values, table)
        errors[layer] = len(table)
    return dict(matrix_max_abs_field_error=max(deviations), cases=len(deviations), hsu_source_rows=errors,
                nominal_monolayer_nm=.70, nominal_oxide_nm=90., reference="air/WSe2/SiO2/Si")


def index(name, wave):
    table = optical_constants()[name]
    if wave.min() < table[0, 0] or wave.max() > table[-1, 0]:
        raise ValueError(f"{name} outside source wavelength coverage")
    return np.interp(wave, table[:, 0], table[:, 1])+1j*np.interp(wave, table[:, 0], table[:, 2])


def reflectance(bands, na, params, model, layer=1, gold=None):
    nodes, weights = np.polynomial.legendre.leggauss(7)
    wave = (np.asarray(bands)[:, None]+10*nodes[None, :])[..., None]/1000
    ray = na*np.sqrt((nodes+1)/2)
    silica = np.sqrt(1+sum(b*wave**2/(wave**2-c**2)
                          for b, c in ((.6961663, .0684043), (.4079426, .1162414), (.8974794, 9.896161))))
    under = (silica, params.get("oxide", 90.))
    bare = [under]
    film = [(index("au_johnson" if gold else f"wse2_{layer}", wave),
             gold if gold else params.get("layer_nm", .7)*layer)]
    covered = film+[(params.get("n_gap", 1.), params.get("gap", 0.)), under]
    coat = (params.get("n_cover", 1.4), params.get("cover", 0.))
    covered.insert(0, coat)
    if model == "Shared residue":
        bare.insert(0, coat)
    powers = []
    for stack in (bare, covered):
        powers.append(sum(np.einsum("w,r,bwr->b", weights/2, weights/2,
                                   abs(slab_matrix(wave, [1., *[n for n, _ in stack], index("si", wave)],
                                                   [d/1000 for _, d in stack], ray, polar))**2)/2
                          for polar in ("s", "p")))
    return 100*(powers[1]/powers[0]-1)


def run(out, cache):
    checks = verify(cache)
    audited = read_csv(ROOT / "spectral-sensitivity.csv")
    monolayer = sorted((r for r in audited if r["region"] == "1L" and r["measured_local_pct"]),
                       key=lambda r: float(r["wavelength_nm"]))
    wavelength = np.array([float(r["wavelength_nm"]) for r in monolayer])
    target = np.array([float(r["measured_local_pct"]) for r in monolayer])
    # Alternating wavelength split. The whole spectrum has already been inspected historically.
    folds = np.arange(len(wavelength)) % 2
    rows, parameters = [], {}
    for model, spec in BOUNDS.items():
        names = [name for name, *_ in spec]+(["na"] if spec else [])
        start, low, high = map(np.array, zip(*[x[1:] for x in spec]+[(.35, 0., .65)]))
        for fold in (0, 1):
            train = folds != fold

            def forecast(p):
                settings = dict(zip(names, p))
                return reflectance(wavelength, settings.get("na", .35), settings, model)

            if names:
                starts = [start, *np.random.default_rng(32).uniform(low, high, size=(5, len(start)))]
                attempts = [least_squares(lambda p: (forecast(p)-target)[train], x, bounds=(low, high),
                                          max_nfev=65) for x in starts]
                best = min(attempts, key=lambda a: a.cost)
                chosen = best.x
                singular = np.linalg.svd(best.jac, compute_uv=False)
            else:
                chosen = []
                singular = np.array([])
            parameters[f"{model} / fold {fold}"] = dict(parameters=dict(zip(names, chosen)),
                bounds={k: [float(lo), float(hi)] for k, lo, hi in zip(names, low, high)},
                jacobian_singular_values=singular.tolist(), held_wavelength_nm=wavelength[~train].tolist())
            for nm, observed, predicted in zip(wavelength[~train], target[~train], forecast(chosen)[~train], strict=True):
                rows.append(dict(specimen="verified WSe2 1L", hypothesis=model, wavelength_nm=nm,
                                 measured_pct=observed, predicted_pct=predicted,
                                 signed_residual_pp=predicted-observed, fold=fold))
    gold = [r for r in read_csv(ROOT/"controls.csv") if r["role"] == "gold spectral fixed-stack comparator"]
    for row in gold:
        nm = float(row["wavelength_nm"])
        observed = float(row["measured"])
        prediction = reflectance([nm], .35, {"oxide": 280}, "Nominal", gold=150.)[0]
        bracket = [reflectance([nm], na, {"oxide": 280}, "Nominal", gold=thickness)[0]
                   for na in (0., .35, .60) for thickness in (100., 150., 200.)]
        rows.append(dict(specimen="gold independent stack control", hypothesis="Au 150 nm on 280 nm oxide",
                         wavelength_nm=nm, channel=row["channel"], measured_pct=observed, predicted_pct=prediction,
                         signed_residual_pp=prediction-observed, prior_min_pct=min(bracket), prior_max_pct=max(bracket)))
    write_rows(out/"stack-transfer.csv", rows)
    scores = {model: float(np.sqrt(np.mean([r["signed_residual_pp"]**2 for r in rows if r["hypothesis"] == model])))
              for model in BOUNDS}
    checks.update(parameters=parameters, retrospective_held_wavelength_rms_pp=scores)
    write_json(out/"stack-verification.json", checks)
    fig, axes = pyplot().subplots(1, 2, figsize=(10, 4.2), layout="constrained")
    axes[0].scatter(wavelength, target, color="black", marker="o", label="Measured, local oxide")
    for model in BOUNDS:
        values = [r for r in rows if r["hypothesis"] == model]
        axes[0].scatter([r["wavelength_nm"] for r in values], [r["predicted_pct"] for r in values], s=18, label=model)
    axes[0].set(xlabel="Wavelength (nm)", ylabel="Contrast (%)", title="Predictions with each wavelength excluded")
    axes[0].legend(fontsize=7, frameon=False)
    axes[1].barh(list(scores), list(scores.values()))
    axes[1].set(xlabel="Omitted-wavelength RMS (pp)", title="Fixed literature WSe₂ indices")
    fig.savefig(out/"stack-transfer.png", dpi=150)
    pyplot().close(fig)
    print("Stack held-wavelength RMS", scores, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, default=Path("results/offline-optics-followup/inputs"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    run(args.output, args.cache)
