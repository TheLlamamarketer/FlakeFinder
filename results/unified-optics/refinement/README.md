# Physical transfer and practical aperture

This update uses the original unified [splits](../splits.json). It retains the previous benchmark as a historical comparator and varies one physical assumption at a time in the same forward implementation. No target aperture, verified-flake image, or archived mosaic was used to optimize a transfer parameter.

## What actually transfers from narrowband to broadband

The previous constrained broadband path carried over the fitted oxide adjustment only. Its effective spectral weights, pupil, and cone law came from a separate calibration path. The current model represents the shared narrowband fit explicitly and measures the effect of transferring each parameter. A band-center correction is applied to filter wavelengths in the narrowband replay. Shifting every white-light node by the same amount is a separate counterfactual, since a filter label error has no automatic white-light equivalent. The additive term is a fraction of modeled oxide intensity. It is distinct from the camera’s dark DN offset.

The fit reports a cone NA of 0.64, larger than both objective priors used in the broadband replay. Its transfer anchors the fitted cone at 2.4 mm and applies the same linear iris-radius law with the existing objective stop. The resulting effective cone is limited by the objective. This comparison therefore tests a **pupil-limited transfer**, not a physically calibrated image of an overfilled source. The archived spectral dataset cannot independently determine the white-light angular distribution or validate the fractional pedestal. [Parameter provenance](parameter-provenance.json)

| Correction, all other assumptions matched | WSe₂ narrowband holdout RMS (pp) | Gold narrowband holdout RMS (pp) | WSe₂ 50× 2.4 mm RGB RMS (pp) |
|---|---:|---:|---:|
| Nominal | 41.32 | 251.64 | 49.08 |
| Oxide adjustment only | 7.89 | 303.72 | 11.69 |
| Wavelength shift only | 40.68 | 247.41 | 48.33 |
| Pedestal only | 31.43 | 173.53 | 37.21 |
| Cone transfer only | 45.77 | 196.96 | 51.53 |
| Joint transfer | 12.21 | 153.02 | 8.95 |

Oxide dominates the WSe₂ improvement, but its fitted value remains a stack hypothesis. The same kind of change worsens the gold prediction, and gold gains much of its improvement from contrast compression and a wider cone. This difference is evidence against identifying one shared correction from these two stacks. The same 2.4 mm broadband transfer predicts 20× data at 10.05 pp RMS versus 55.23 pp nominal, using a distinct objective NA prior and the same effective spectral weights. Absolute cross-objective response is still unmeasured. On the fixed-outline 50× native image at 2.4 mm, RMS is 42.30 pp for the matched nominal stack, 13.73 for oxide only, 12.76 for oxide plus pedestal, and 12.32 for joint transfer. The 8.5 mm crop gives 37.87, 10.61, 9.92 and 9.53 pp. These are geometry-conditioned extrapolations using parameters estimated on other measurements. [Factorial ablation](parameter-ablation-summary.csv) · [Per-observation predictions and residuals](parameter-ablation.csv) · [Broadband image and signed residuals](broadband-physical-transfer.png) · [Native-image metrics](broadband-image-ablation.csv)

## Shape and chromatic focus

The shape-only benchmark divides each observed and predicted profile by its own far-side step. This removes the plateau magnitude from the score. It uses a single fitted phase piston on 1.2 and 2.0 mm near-focus X-facing gold training profiles and tests withheld normals, Z, apertures, and additional image-derived rotary angles. Each pupil variant changes only its stated prior. No test phase, plateau or lateral displacement is fitted. The normalized shape task is conditional and complements the previous absolute edge benchmark.

Replaying the raw RGB Z planes at matched exposure revealed that red best focus was 0.125–0.157 µm below green at 2.0 mm and 0.087–0.091 µm below green at 2.4 mm. The independent 1.6 mm series gave about −0.20 µm. The earlier December 4 original-angle stack gives −0.16 µm in the usable direction. Blue offsets are smaller and vary with direction. Some channel peaks fail the same focus or clipping gates. This is measured **RGB focus**, not monochromatic longitudinal aberration. The linear chromatic hypothesis uses the effective RGB wavelength centers and is trained from the matched 2.0 mm control only. The changing RGB focus offsets across apertures limit a single chromatic slope as an instrument calibration. [Focus controls](chromatic-focus-controls.csv) · [Pupil fit](pupil-shape-fit.json) · [Conditional holdouts](pupil-shape-summary.csv) · [Fringe amplitudes, locations and widths](pupil-shape-benchmark.csv)

On the extra rotary views, median RMS was 23.76% of the plateau step for Gaussian blur, 22.10% for the existing pupil and 21.14% with the independent RGB focus slope. On omitted apertures Gaussian blur scored 21.32%, compared with 22.34% for the wider pupil and 22.68% with the focus slope. Changing source imbalance alone barely changes those scores. The fitted conditional phase piston ranges from −0.060 to −0.088 µm across these pupil hypotheses, while the previous absolute-edge fit gives +0.027 µm. The difference shows sensitivity to the plateau objective and prevents interpreting the phase as a measured material property. The physical response helps some orientation transfers, but current pupils do not explain aperture and Z transfer consistently.

## Operating aperture and discovery

| Iris | 50× exposure | 1L–2L red temporal CNR | Red spatial CNR | Median red edge excursion | Apparent 10–90 edge width |
|---|---:|---:|---:|---:|---:|
| 1.2 mm | 92 ms | 3.27–3.52 | 13.44–22.41 | 17.32 pp | 0.11 µm |
| 2.0 mm | 27 ms | 3.67 | 7.92 | 11.37 pp | 0.16 µm |
| 2.4 mm | 14 ms | 2.88 | 5.32 | 5.22 pp | 0.38 µm |
| 8.5 mm | 14 ms | 0.99 | 1.77 | 3.13 pp | 1.19 µm |

These are provisional terrace labels under the matched 50× camera setting. The spatial noise at 50× is variation between patch means. The first 90% crossing can be reached by a diffraction overshoot, so the apparent width describes the recorded edge response and cannot establish optical resolving power. All six aperture visits are retained, including the 1.2 mm repeat and valid channels at 4 mm. [Edge measurements across the sweep](aperture-edge-measurements.csv) · [Exposure and CNR, including available 20× rows](aperture-operating-tradeoff.csv) · [Combined plots](physical-refinement.png)

**Use 2.0 mm for quantitative interior layer separation on sufficiently broad terraces.** It gave the strongest temporal separation per captured frame in this comparison. **Use 2.4 mm as the reference for small or edge-dominated flakes.** It more than halves the 2.0 mm fringe excursion and uses about half the exposure while retaining useful layer separation. Exposure-only (CNR^2/t) favored 2.4 mm, 0.59 versus 0.50 per ms. A common per-frame overhead over about 7 ms reverses this ranking under the same repeat-noise assumptions. The current archive does not resolve a single winner across flake sizes, camera profiles and objectives. At 1.2 mm stronger spatial separation comes with higher exposure cost and the largest fringes.

At 8.5 mm retain the red–green native-frame proposal set for discovery. The two region-level alternatives rank this same proposal set by a noise-whitened forecast direction and by that direction weighted by effective interior support. Both rank the known flake first on all five wide-iris native frames, as does original color strength. The earlier pixel-level score still misses all five. The results support keeping statistical scoring downstream of proposal generation. They offer no evidence of improved rank on the known flake. The archive lacks independent chip-wide negatives or instance labels to justify a new production cutoff. [Native ranking](detector-ranking.csv) · [Mosaic point checks](detector-point-review.csv) · [Full detector comparisons](detector-benchmark.csv)

## Replay

```powershell
python -m tools.lab.unified_optics ../lab-data results/unified-optics/refinement --refine
```

The original calibration and validation command still regenerates the parent benchmark. The refinement reads its frozen numerical inputs and replays relevant archived native frames independently. The 1.2–2.4 mm quantitative regime and the 8.5 mm scouting task remain separate in the outputs.
