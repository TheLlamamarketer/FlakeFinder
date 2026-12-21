"""Fit and validate families of WSe2 contrast models on saved observations."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from flakefinder.analysis.report import pyplot
from flakefinder.optics.fresnel import optical_constants, wse2_on_oxide
from flakefinder.optics.prepare import write_rows
from flakefinder.imaging.images import write_json
from tools.lab.dec21_color_physics import read_csv


PARAMETERS = {
    "oxide_nm": (90., 85., 95.), "wide_oxide_nm": (90., 50., 350.),
    "interface_nm": (0., 0., 12.), "na": (.35, .02, .50), "na_slope": (.08, 0., .45),
    "real_scale": (1., .05, 2.), "loss_scale": (1., .05, 2.),
    "shift_nm": (0., -25., 25.), "background": (0., 0., 1.),
    "bi_real_scale": (1., .05, 2.), "bi_loss_scale": (1., .05, 2.),
    "bi_interface_nm": (0., 0., 12.),
}
FAMILIES = {
    "Nominal": (),
    "Cone": ("na", "na_slope"),
    "Oxide + cone": ("oxide_nm", "na", "na_slope"),
    "Add interface": ("oxide_nm", "na", "na_slope", "interface_nm"),
    "Add dielectric scale": ("oxide_nm", "na", "na_slope", "interface_nm", "real_scale", "loss_scale"),
    "Add spectral shift + stray": ("oxide_nm", "na", "na_slope", "interface_nm", "real_scale", "loss_scale",
                                   "shift_nm", "background"),
    "Layer-specific dielectric": ("oxide_nm", "na", "na_slope", "interface_nm", "real_scale", "loss_scale",
                                  "bi_real_scale", "bi_loss_scale"),
    "Layer-specific interface": ("oxide_nm", "na", "na_slope", "interface_nm", "real_scale", "loss_scale",
                                  "bi_real_scale", "bi_loss_scale", "bi_interface_nm"),
    "Free oxide counterfactual": ("wide_oxide_nm", "na", "na_slope", "interface_nm", "real_scale", "loss_scale",
                                   "shift_nm", "background"),
}


def observations(root):
    p = load(root / "physics-aperture-registration.json")
    rows = read_csv(root / "physics-aperture.csv")
    broadband = []
    for case in sorted(p):
        matching = [r for r in rows if r["case"] == case and float(r["max_roi_clip_fraction"]) <= .001]
        focus = p[case]["best_focus_um"]
        z = min({float(r["z_um"]) for r in matching}, key=lambda v: abs(v-focus))
        value = [[np.mean([float(r["contrast_pct"]) for r in matching
                          if int(r["layer"]) == n and r["channel"] == c and float(r["z_um"]) == z])
                  for c in "RGB"] for n in (1, 2)]
        broadband.append((case, float(matching[0]["iris_mm"]), value))
    current = load(root / "contrast-analysis-50x.json")["corrected_rgb_pct"]
    broadband.append(("Dec17 pooled", 2.4, current))
    narrow = read_csv(root / "narrowband.csv")
    return (np.array([int(r["wavelength_nm"]) for r in narrow]),
            np.array([float(r["measured_1l_pct"]) for r in narrow]),
            np.array([iris for _, iris, _ in broadband]), np.array([v for _, _, v in broadband]),
            [name for name, _, _ in broadband])


def load(path):
    return json.loads(path.read_bytes())


class PlanarModel:
    """Vectorized unpolarized planar stacks, checked against the scalar implementation."""

    def __init__(self, bands, irises, response):
        self.bands = bands
        self.irises = np.r_[2.4, irises]
        self.wave = (bands[:, None] + np.linspace(-10, 10, 9)).ravel()/1000
        area, weight = np.polynomial.legendre.leggauss(5)
        self.radius = np.sqrt((area + 1)/2)
        self.ray_weight = weight/2
        self.band_weight = np.array([.5, *([1.]*7), .5])/8
        self.optical = optical_constants()
        self.si = self.index("si", self.wave)
        b = (.6961663, .4079426, .8974794)
        c = (.0684043, .1162414, 9.896161)
        self.oxide = np.sqrt(1 + sum(B*self.wave**2/(self.wave**2-C**2) for B, C in zip(b, c, strict=True)))
        # Match the previous 90 nm/NA=.35 band weighting at its anchor. Reuse this throughput for every candidate.
        rates = {(int(r["band"][:-2]), r["channel"]): float(r["substrate_rate_dn_per_ms"])
                 for r in response if r["region"] == "1L" and r["band"].endswith("nm")}
        anchor = self.reflectance({})[0, :, 0]
        self.throughput = np.array([[rates[int(w), c] for c in "RGB"] for w in bands])/anchor[:, None]

    def index(self, key, wave):
        table = self.optical[key]
        return np.interp(wave, table[:, 0], table[:, 1]) + 1j*np.interp(wave, table[:, 0], table[:, 2])

    def fields(self, params, na):
        q = (na[:, None]*self.radius[None, :])[..., None, None]
        oxide_nm = params.get("wide_oxide_nm", params.get("oxide_nm", 90.))
        phase = 4j*np.pi/self.wave[None, None, :, None]

        def layer(index):
            kz = np.sqrt(index**2 - q**2 + 0j)
            return kz, np.concatenate(np.broadcast_arrays(kz, kz/index**2), axis=-1)

        def boundary(left, right):
            return (left-right)/(left+right)

        def attach(front, behind, kz, thickness_um):
            returned = behind*np.exp(phase*kz*thickness_um)
            return (front+returned)/(1+front*returned)

        _, air = layer(1.)
        substrate_kz, substrate = layer(self.oxide[None, None, :, None])
        _, silicon = layer(self.si[None, None, :, None])
        substrate_return = boundary(substrate, silicon)
        fields = [attach(boundary(air, substrate), substrate_return, substrate_kz, oxide_nm/1000)]
        for n in (1, 2):
            index = self.index(f"wse2_{n}", self.wave + params.get("shift_nm", 0.)/1000)
            chi = index**2-1
            real = params.get("real_scale", 1.)
            loss = params.get("loss_scale", 1.)
            interface = params.get("interface_nm", 0.)
            if n == 2:
                real = params.get("bi_real_scale", real)
                loss = params.get("bi_loss_scale", loss)
                interface = params.get("bi_interface_nm", interface)
            material = np.sqrt(1 + real*chi.real + 1j*loss*chi.imag)
            film_kz, film = layer(material[None, None, :, None])
            # The transparent interfacial layer uses the same index as SiO2 and occurs only below WSe2.
            coated_return = attach(boundary(film, substrate), substrate_return, substrate_kz,
                                    (oxide_nm + interface)/1000)
            fields.append(attach(boundary(air, film), coated_return, film_kz, .0007*n))
        return np.stack(fields, axis=-1)

    def reflectance(self, params):
        na = np.clip(params.get("na", .35) + params.get("na_slope", 0.)*np.log(self.irises/2.4), 0., .50)
        rays = (abs(self.fields(params, na))**2).mean(axis=-2)
        spectral = np.einsum("r,arwl->awl", self.ray_weight, rays)
        return np.einsum("w,abwl->abl", self.band_weight, spectral.reshape(len(na), len(self.bands), -1, 3))

    def check(self):
        actual = self.fields({}, np.array([0.]))[0, 0, :, 0, :]
        expected = np.array([[wse2_on_oxide(w, layer) for layer in (0, 1, 2)] for w in self.wave])
        np.testing.assert_allclose(actual, expected, atol=1e-12, rtol=0)

    def predict(self, params):
        r = self.reflectance(params)
        # Stray light is a nonnegative shared pedestal in units of the band/channel's oxide signal.
        divisor = 1 + params.get("background", 0.)
        narrow = 100*(r[0, :, 1]/r[0, :, 0]-1)/divisor
        broad = np.einsum("bc,abl->alc", self.throughput, r[1:])
        return narrow, 100*(broad[:, 1:]/broad[:, :1]-1)/divisor


def rms(a):
    return float(np.sqrt(np.mean(np.square(a))))


def aperture_regression(irises, train, response, aperture="log"):
    xb = np.log(irises/2.4) if aperture == "log" else (irises**2/(irises**2+2.4**2)-.5)
    basis = np.c_[np.ones(len(xb)), xb]
    coeff, *_ = np.linalg.lstsq(basis[train], response[train].reshape(train.sum(), -1), rcond=None)
    return (basis@coeff).reshape(response.shape)


def fit(family, model, wave, narrow, irises, broad, nt, bt, rng):
    if family in FAMILIES:
        names = FAMILIES[family]
        if not names:
            return (*model.predict({}), {}, 1)
        center, low, high = map(np.array, zip(*(PARAMETERS[k] for k in names), strict=True))

        def output(x):
            return model.predict(dict(zip(names, x, strict=True)))

        def residual(x):
            a, b = output(x)
            return np.r_[(a[nt]-narrow[nt]), (b[bt]-broad[bt]).ravel()/np.sqrt(3)]

        starts = [center, *rng.uniform(low, high, size=(9, len(names)))]
        attempts = [least_squares(residual, x, bounds=(low, high), x_scale=high-low, max_nfev=100)
                    for x in starts]
        best = min(attempts, key=lambda a: a.cost)
        return (*output(best.x), dict(zip(names, best.x, strict=True)), len(attempts))

    degree, aperture = {"Empirical linear": (1, "log"), "Empirical curvature": (2, "saturating"),
                        "Empirical cubic": (3, "log"), "Regularized curvature": (2, "log")}[family]
    xn = (wave-530)/100
    design = np.vander(xn, degree+1)
    training = design[nt]
    if family == "Regularized curvature":
        penalty = np.diag([.25, 0, 0])
        coefficients = np.linalg.solve(training.T@training + penalty, training.T@narrow[nt])
    else:
        coefficients, *_ = np.linalg.lstsq(training, narrow[nt], rcond=None)
    return design@coefficients, aperture_regression(irises, bt, broad, aperture), {
        "narrow_degree": degree, "aperture_predictor": aperture}, 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("spectra", type=Path)
    parser.add_argument("terrace_comparison", type=Path)
    args = parser.parse_args()
    root = args.root
    wave, narrow, irises, broad, cases = observations(root)
    model = PlanarModel(wave, irises, read_csv(args.spectra))
    model.check()
    families = [*FAMILIES, "Empirical linear", "Empirical curvature", "Empirical cubic",
                "Regularized curvature", "Dielectric + empirical iris"]
    bt = np.array([name.startswith(("01-aperture-1.2", "01-aperture-2-", "03-aperture-2.4")) for name in cases])
    assert bt.sum() == 3 and not bt[-1]
    scores, forecasts, dielectric = [], {}, []
    rng = np.random.default_rng(20261221)
    for family in families:
        test = np.empty_like(narrow)
        broad_predictions = []
        metadata = []
        for fold in (0, 1):
            nt = np.arange(len(wave)) % 2 == fold
            if family == "Dielectric + empirical iris":
                n, base, params = dielectric[fold]
                b = base + aperture_regression(irises, bt, broad-base)
                starts = 0
            else:
                n, b, params, starts = fit(family, model, wave, narrow, irises, broad, nt, bt, rng)
                if family == "Add dielectric scale":
                    dielectric.append((n, b, params))
            test[~nt] = n[~nt]
            broad_predictions.append(b)
            metadata.append(dict(fold=fold, starts=starts, parameters=params,
                                 training_narrow_rms_pp=rms(n[nt]-narrow[nt]),
                                 training_broadband_rms_pp=rms(b[bt]-broad[bt])))
        prediction = np.mean(broad_predictions, axis=0)
        errors = prediction-broad
        scores.append(dict(model=family, unseen_wavelength_rms_pp=rms(test-narrow),
                           aperture_8p5_rms_pp=rms(errors[irises == 8.5]),
                           return_1p2_rms_pp=rms(errors[[name.startswith("03-aperture-1.2") for name in cases]]),
                           dec17_rms_pp=rms(errors[-1]), starts=sum(r["starts"] for r in metadata)))
        forecasts[family] = dict(narrow_held_prediction_pct=test.tolist(),
                                 broadband_prediction_pct=prediction.tolist(), fits=metadata)
        print(family, scores[-1], flush=True)
    measured_a = {int(r["wavelength_nm"]): float(r["local_pct"]) for r in read_csv(args.terrace_comparison)
                  if r["region"] == "A-seeded"}
    transfer = np.array([measured_a[int(w)] for w in wave])
    write_rows(root / "model-iteration-scores.csv", scores)
    write_json(root / "model-iteration-predictions.json", dict(wavelengths_nm=wave.tolist(),
               measured_narrow_pct=narrow.tolist(), broadband_cases=cases, iris_mm=irises.tolist(),
               measured_broadband_pct=broad.tolist(), terrace_same_band_pct=transfer.tolist(),
               terrace_same_band_transfer_rms_pp=rms(transfer-narrow), models=forecasts))
    plot(root, scores, forecasts, wave, narrow, irises, broad, bt, transfer)


def plot(root, scores, predictions, wave, narrow, irises, broad, train, transfer):
    fig, axes = pyplot().subplots(1, 3, figsize=(14, 5), layout="constrained",
                                    gridspec_kw={"width_ratios": (1.25, 1, 1)})
    metrics = [("unseen_wavelength_rms_pp", "Unseen wavelengths"),
               ("aperture_8p5_rms_pp", "8.5 mm holdout"), ("dec17_rms_pp", "Dec 17 visit")]
    pos = np.arange(len(scores))
    for i, (metric, label) in enumerate(metrics):
        axes[0].barh(pos + .24*(i-1), [r[metric] for r in scores], height=.23, label=label)
    axes[0].set(yticks=pos, yticklabels=[r["model"] for r in scores], xlabel="Held-out RMS error (pp)")
    axes[0].invert_yaxis()
    axes[0].legend(frameon=False, loc="lower right", fontsize=8)
    best_physical = min(
        (row for row in scores if row["model"] in FAMILIES and row["model"] != "Free oxide counterfactual"),
        key=lambda row: row["unseen_wavelength_rms_pp"],
    )["model"]
    best_broadband = min(
        scores,
        key=lambda row: row["aperture_8p5_rms_pp"] + row["return_1p2_rms_pp"] + row["dec17_rms_pp"],
    )["model"]
    axes[1].scatter(wave, narrow, color="black", label="Measured 1L", s=18)
    axes[1].scatter(wave, transfer, edgecolor="#326f43", facecolor="none", s=58,
                    label="Terrace at same bands")
    for i, family in enumerate((best_physical, best_broadband)):
        predicted = predictions[family]
        spectrum = predicted["narrow_held_prediction_pct"]
        axes[1].scatter(wave, spectrum, marker=("x", "+")[i], label=family, s=40)
        pred = np.array(predicted["broadband_prediction_pct"])
        axes[2].scatter(irises+.045*(i+1), (pred[:, 1]-pred[:, 0])[:, 0], marker=("x", "+")[i],
                        label=family, s=40)
    gap = broad[:, 1, 0]-broad[:, 0, 0]
    axes[2].scatter(irises[train], gap[train], c="black", label="Measured · training", s=18)
    axes[2].scatter(irises[~train], gap[~train], edgecolor="black", facecolor="none", s=40,
                    label="Measured · held out")
    axes[1].set(title="Verified 1L · held out by band", xlabel="Nominal wavelength (nm)", ylabel="Contrast (%)")
    axes[2].set(title="Broadband red layer separation", xlabel="Iris (mm)", ylabel="2L − 1L (pp)")
    for axis in axes[1:]:
        axis.axhline(0, color="0.7", linewidth=.7)
        axis.legend(frameon=False, fontsize=8)
    fig.suptitle("WSe₂ model iterations · validation on omitted bands and visits")
    fig.savefig(root / "model-iterations.png", dpi=170)
    pyplot().close(fig)


if __name__ == "__main__":
    main()
