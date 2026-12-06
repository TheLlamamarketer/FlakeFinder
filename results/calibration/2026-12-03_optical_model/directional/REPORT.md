# Directional diffraction at 50×

Signed camera-normal interpolation improves predictions of unseen edges and heights in all four archived conditions. It also improves independent white-light transfer. No tested physical asymmetry explains the full-image residuals consistently across bands. The clearest physical improvement is at 560 nm, which has only one sweep in this archive.

## What was measured

The eight segments are two spatially separated straight edges each facing +X, −X, +Y and −Y. Camera X increases right and camera Y increases down. Each sweep uses one rigid XY registration for the entire cross. No individual fringe is shifted. The spectral fits share the contour of one physical cross, with matching stage XY, mounting, rotation, objective and ROI checked from the acquisition journals. White light uses its own same-cross repeated pair.

For four equal-weight directional means, the exported components are

```text
I0 = (I+X + I−X + I+Y + I−Y) / 4
 U = (I+X − I−X) / 2
 V = (I+Y − I−Y) / 2
 Q = (I+X + I−X − I+Y − I−Y) / 4
```

The replay preserves DN, intensity relative to substrate, and the contrast-normalized profile when both outer intervals are sufficiently flat and the material step exceeds 6% of substrate. At 560 nm the two +Y segments differ by **12.29% of substrate**, or **11.83% of the material step** after plateau normalization. The other same-facing pairs differ by 2.78–3.98% of substrate. At 600 nm the four same-facing differences shrink to **1.75–4.29% of the material step** after plateau normalization. Direction is useful, and there is still site-to-site structure within a direction. [Components vs distance and measured Z](figures/components-substrate.png) · [Plateau-normalized components](figures/components-plateau.png) · [Same-facing pairs and material steps](figures/same-facing-edges.csv)

The camera journals record mode 1, RGB24 and a 2880 × 2048 sensor frame. Each saved crop decoded at its logged 512 × 512 native ROI dimensions. All 26 white-light crops with a full-frame companion matched the corresponding sensor pixels exactly. The spectral stacks lack full-frame companions, and the journals omit a dedicated binning value. The replay uses the full calibrated 2×2 matrix, including the unequal perpendicular scales of roughly 0.098 and 0.107 µm per camera pixel. Pixel integration uses this geometry in both half-plane and 2D propagation.

## Empirical reference and joint defocus

The model interpolates the four coefficients over measured Z and evaluates `I0 + U cos(α) + V sin(α) + Q cos(2α)`. It fits one Z to the complete set of observed edge profiles. The pooled control uses the same calibration profiles and heights. For excluded edges, each fold trains on one edge in each direction and checks the other. The repeat comparison uses the overlap in measured Z of the independent acquisition after reserving one image for its fixed XY registration.

| Comparison | Pooled | Signed direction |
|---|---:|---:|
| White light, excluded edges and Z | 8.44% | **6.12%** |
| 540 nm, excluded edges and Z | 7.92% | **2.72%** |
| 560 nm, excluded edges and Z | 9.83% | **3.92%** |
| 600 nm, excluded edges and Z | 14.17% | **7.74%** |
| White light, independent repeat | 7.80% | **3.30%** |
| 540 nm, independent repeat | 8.67% | **7.93%** |
| 600 nm, independent repeat at recorded Z | **19.50%** | 20.80% |
| 600 nm, repeat with archived LoG reference alignment | 16.32% | **6.03%** |

Numbers are median profile RMS in percent of substrate for this fixed-registration replay. They use its own split and normalization. For the 600 nm aligned row, both runs had accepted LoG references and the archived difference was 0.465 µm. This offset is available only in the reference-aligned diagnostic.

Using one XY registration per sweep, the directional model reduced white-light repeat Z MAE from **0.035 to 0.023 µm**, with 22 of 24 frames accepted by each model. With strict single-image XY registration, it accepted **23/24** frames at **0.063 µm** all-estimate MAE. Pooling accepted **16/24** at **0.033 µm** MAE. A joint search adds one common XY correction of at most 0.45 camera pixel per axis and fits the same Z across all eight edges. It accepted **24/24** at **0.055 µm** for the directional model and **22/24** at **0.035 µm** for the pooled model. At 540 nm, fixed single-image XY gave **0.090 → 0.060 µm** as pooling was replaced with signed direction, with **6/8 → 8/8** accepted. At recorded Z, the 600 nm single-image repeat still showed roughly **0.43–0.45 µm** MAE for all three registration methods. Profile prediction and independent Z estimation respond differently to XY alignment and the focus reference. [All held-out metrics](figures/validation-summary.csv) · [Single-image defocus comparisons](figures/defocus-summary.csv)

## Physical variants and whole images

A is the rotationally symmetric optical model. B adds two source-weight gradients on the illumination disk. C adds two coma coefficients. D adds two astigmatism coefficients. All use one specimen geometry, one common focal coordinate and one material reflection phase per band. B–D use the symmetric fit’s outline and XY adjustment in each fold. This prevents a different fitted outline from accounting for a gain attributed to the optics. The white-light physical run is an effective-wavelength green-channel proxy at 540 nm. Its spectrum and RGB camera response remain uncalibrated. [Source–pupil ambiguity in partially coherent imaging](https://doi.org/10.1364/OE.23.011394.m002)

| Independent test | Profile RMS, A → D | LoG curve RMS, A → D |
|---|---:|---:|
| White-light repeat | 8.50% → **7.22%** | 0.292 → **0.204** |
| 540 nm repeat | 12.67% → **11.42%** | 0.487 → **0.235** |
| 560 nm omitted edges and heights | 13.87% → **13.17%** | 0.349 → **0.137** |
| 600 nm repeat at recorded Z | 32.97% → **31.97%** | **0.204** → 0.211 |

LoG uses the straight-edge second-derivative energy at one camera pixel and is scaled by the measured curve maximum. Source imbalance and coma can help individual components, but they fail the joint profile and LoG criterion. D passes the 5% improvement gate across primary splits at white light and within the single 560 nm sweep. No band justified combining two directional extensions. Astigmatism can improve an even component while leaving the odd difference unresolved. The exported signed-component residuals show this explicitly. [Optical component residuals](figures/component-validation.csv) · [Held-out LoG curves](figures/focus-curves.png)

In the matched 2D panels, the selected asymmetric model improves the 560 nm example from **18.95% to 17.81%** edge-band RMS. It worsens the selected white-light, 540 nm and 600 nm examples, even where straight-edge curve scores improved. Those panels use the same material outline, registration and display scales for symmetric and asymmetric predictions, with matching scales for the residuals. The eight-edge plots expose the spatial differences. Directional interpolation remains the reference benchmark. [560 nm full image](figures/full-image-560.png) · [560 nm eight edges](figures/eight-edges-560.png) · [600 nm full image](figures/full-image-600.png) · [All 2D scores](figures/scenes.csv)

The full-image LoG replay renders all omitted heights and all scored repeat heights. At 560 nm the normalized curve RMS improves **0.219 → 0.055** on omitted heights. The white-light repeat improves **0.140 → 0.129**, while both models place its sampled peak **0.60 µm below** the measured one. The 540 nm repeat improves **0.310 → 0.097**, with its measured maximum at an endpoint of the scored interval. At 600 nm the repeat curve worsens **0.251 → 0.280** on measured images and improves **0.142 → 0.117** after subtracting the LoG energy of half the difference between the two stationary frames. The latter is a noise sensitivity check under independent-frame noise and stable signal assumptions. Both 600 nm models also miss the measured sampled peak by **0.60 µm**. [Whole-image LoG curves](figures/image-focus-curves.png) · [Whole-image validation](figures/image-focus-summary.csv)

## What requires a physical measurement

- **Source skew versus pupil asymmetry.** Save the source pupil or compare equal and opposite verified illumination offsets at fixed sample orientation. Measure the centered return to separate drift from reversal.
- **Specimen structure versus camera-fixed optics.** Rotate the same physical cross under a separately cleared route and rematch its physical edges. If oblique astigmatism is the priority, an approximately 45° orientation samples a part of the angular model that near-axis edges constrain poorly.
- **Repeatability and reference Z.** Acquire the missing complete 560 nm repeat and a matched white-light repeat. Keep a common measured Z bracket, both approach directions and interleaved reference images. Record geometry, aperture and delivered camera settings.

Use the [Friday, 4 December execution plan](../../../../docs/lab/DECEMBER_04_LAB_PLAN.md#directional-diffraction-at-50). All analysis was offline.

## Reproduce from the saved archive

~~~powershell
$archive = 'C:/Users/Alexander/Documents/Uni/Bachelor/FlakeFinder Data'
$input = 'results/calibration/2026-12-03_optical_model/profiles'
$output = 'results/calibration/directional-replay'
foreach ($band in @('white','540','560','600')) {
    python -m flakefinder.optics.directional_replay $archive $input "$output/$band" --band $band
}
python -m flakefinder.optics.directional_figures $archive $input $output --image-focus
~~~
