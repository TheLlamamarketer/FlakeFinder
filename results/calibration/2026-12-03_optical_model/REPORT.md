# Offline microscope diffraction calibration

The [signed-edge diffraction follow-up](directional/REPORT.md) keeps the eight cross segments separate and tests source imbalance, coma and astigmatism. The [Friday, 4 December execution plan](../../../docs/lab/DECEMBER_04_LAB_PLAN.md) specifies the experiments that can separate the remaining physical explanations.

The archive confirms **560 nm** for run `164821161`. The erroneous 580 nm text was corrected in the active `stack.json`. Its previous bytes are preserved in `stack.before-wavelength-correction.json`, and the separately acquired `165217248` remains **580 nm**. The correction registry also covers the exact legacy name `560(1).zip`. [Wavelength metadata](../../../flakefinder/optics/wavelength_corrections.json)

## What the archive supports

The catalogue contains **110 sweep records and 2,877 frame records** at 5×, 10×, 20× and 50×. It detected nine archive copies by ordered file SHA-256, frame identifiers and measured Z, and used only canonical sweeps for fitting. The profile export contains 47 sweeps, including the 15 filtered and two unfiltered 50× runs, white-light objective stacks, other patterned cross sites and the dense 23 November record when its ROI could be extracted. The catalogue retains missing metadata and profile rejections. Metadata includes frame receipt clocks and SDK identifiers where recorded, plus measured and commanded Z, exposure, gain, white balance, rotation-associated run identity and sampling geometry. Original camera frames remain in the acquisition archive. [Sweep index](profiles/datasets.csv) · [Frame index](profiles/frames.csv) · [Prepared profile index](profiles/prepared.json)

A straight cross arm is fitted from opposing candidate gradients and their homogeneous interior and exterior. The two sides can lie on the same side of the crop center. Tangent-wise subpixel line fits supply the actual normal used to sample each RGB profile. NPZ files preserve the fixed-geometry profiles, half-height-aligned profiles, estimated shifts and clipping separately. Aligned profiles support diagnostic comparison. The fit results below use the fixed geometry. Repeat-profile noise is the standard deviation of their difference divided by √2, measured after tangent aggregation. Residual shifts are apparent edge positions and can contain optical fringe motion. [Noise, clipping and shifts](figures/noise-and-apparent-edge-shifts.csv)

## Held-out predictions

The optical kernel uses a circular finite pupil and angular-spectrum defocus linked by wavelength and numerical aperture. It sums intensities across source angles and wavelengths, averages over each camera pixel and then applies the optional camera response. It accepts either measured relative reflection amplitudes with fitted phases or Fresnel multilayer amplitudes. The archive comparison uses nominal narrow-band centers and an identity camera response. Filter widths, illumination spectra and angular distributions remain unmeasured. This scalar reflection model also approximates the high-NA vector field. [Angular source integration](https://pmc.ncbi.nlm.nih.gov/articles/PMC5832211/) · [Multilayer Fresnel conventions](https://arxiv.org/abs/1603.02720)

A fits each band independently. B shares the fractional pupil scale and illumination fill across all ten bands at 50× and fits the relative reflection phase and reference Z for each band. Both use the same vertical-edge training data and omit alternate interior heights. D uses measured-Z, shape-preserving interpolation and pools its trained edges when predicting a new orientation. The results below compare exactly the same profile samples. Complete-sweep comparisons use the overlapping measured Z ranges. C needs independent camera calibration at the tested profiles before its additional parameters can be evaluated.

| Held-out split | Profiles | A independent | B shared | D interpolation |
|---|---:|---:|---:|---:|
| Omitted heights | 212 | 22.05% | 22.70% | 1.75% |
| Omitted orientation | 445 | 20.85% | 21.52% | 3.90% |
| Complete omitted repeat sweeps | 240 | 20.22% | 19.83% | 7.82% |

Errors are median profile RMS in percent of the local substrate signal. A training-only lateral shift per band improved B’s held-out median errors on all three splits. The complete-sweep median fell from 24.15% to 21.01% across B’s full available set. The added shift is retained as a fitted nuisance option. Independent wavelength fits range from 0.39 to 0.57 effective NA. The shared fit gives effective NA **0.516** and source fill **0.580** of that effective radius. The Jacobian has a singular-value ratio of about 910 and fit parameters reach bounds. These values do not independently identify the two physical apertures, the chromatic focus zeros or the reflection phases. Fitted fringe positions, half-prominence widths and LoG curves show where the optical residual persists. The exported LoG curves are one-dimensional edge-energy comparisons at sigma 1 camera pixel. [Matched errors](figures/matched-profile-errors.csv) · [Profiles and LoG](figures/profiles-and-log.png) · [Fit and sensitivity](validation/fit.json)

The follow-up spectral check uses the 600 nm contour as a shared specimen geometry at the same recorded XY. Repeats reserve one image for a fixed XY alignment and use identical camera settings within each band. Models are selected on omitted heights of the training sweep. Repeated-sweep straight-edge RMS improved from 0.296 to 0.261 substrate units at 600 nm and from 0.265 to 0.170 at 620 nm. Refinement made little difference at 440 and 540 nm. Of the five repeated bands in this check, only the 600 nm pair has two accepted archived LoG reference peaks. At 560 and 580 nm the test covers omitted heights of a single sweep. Lower errors at weak-contrast bands also reflect their smaller signal relative to substrate. [Matched spectral recheck](spectral-recheck/spectral-summary.csv) · [Reference checks](spectral-recheck/spectral-recheck.json)

## Defocus from a single image

The inverse test uses a complete held-out sweep and extracts each query’s geometry from that query image alone. Repeated exposures remain separate. The model supports lateral shift and optional gain and offset, and reports an interval of plausible matches. Wide, competing and boundary matches are flagged. The interval is a matching diagnostic. Its statistical coverage has yet to be calibrated.

| Capture | Intensity model | Accepted / in-range frame-channel checks | MAE on accepted | Maximum on accepted |
|---|---|---:|---:|---:|
| White light, 50× | Fixed | 150 / 228 | 0.085 µm | 0.24 µm |
| White light, 20× | Fixed | 165 / 306 | 0.249 µm | 0.80 µm |
| White light, 10× | Fixed | 0 / 306 | — | — |
| White light, 5× | Fixed | 0 / 204 | — | — |
| Filtered, 50× | Fixed | 28 / 60 | 1.074 µm | 3.16 µm |
| Filtered, 50× | Fitted gain and offset | 38 / 60 | 0.780 µm | 3.96 µm |

The white-light comparisons use repeats or opposite sweeps on the same central cross and mounting. They compare to measured stage Z. For the filtered affine matches, subtracting a median error per held-out sweep and channel lowers MAE to 0.137 µm. That calculation uses the held-out recorded Z and diagnoses a reference shift. It is unavailable to a single-image predictor. Filtered repeats can differ in exposure, time, positioning and apparent focus reference. [Rejections and individual estimates](validation/single-frame-defocus.csv) · [Stage errors](figures/single-frame-defocus.png)

At 5× all 204 in-range frame-channel checks lacked enough usable matching edges. At 10× this accounted for 206 of 306 checks. The remaining 100 produced broad matches, often with competing minima. These failures limit the inverse method at those objectives and identify which part of the estimator needs development.

## Full scenes and material transfer

### Same-cross 600 nm correction

The previous figure mixed a 600 nm repeat of the same cross with a white-light test on a different cross. It also thresholded one image to define the material, so some diffraction structure ended up inside the simulation mask. This made a shape error look like a diffraction error. The replacement uses only the 600 nm site at stage XY (22.176, 26.6779) mm. The reference and repeat agree in mounting, rotation, objective, ROI and camera profile.

The material outline comes from multiple registered training heights, with a continuous subpixel boundary and filled interior. The propagation now uses the calibrated 2×2 pixel-to-stage matrix. Five training heights fit the optical parameters and outline. Four omitted heights select the model, and a separately acquired sweep tests it across 16 heights after reserving one image for a fixed XY registration. The second sweep's archived LoG landmark was 0.465 µm higher. The recorded-Z test retains this difference. The LoG-aligned comparison removes it using a separately derived reference and tests shape transfer.

| Median 2D edge-band RMS | Nominal pupil | Fitted circular | Circular with spherical term | Circular with sharpening | Refined outline and pupil |
|---|---:|---:|---:|---:|---:|
| Omitted heights | 0.331 | 0.328 | 0.321 | 0.327 | **0.276** |
| Independent repeat at recorded Z | 0.444 | 0.413 | 0.399 | 0.412 | **0.361** |
| Independent repeat with LoG Z alignment | 0.334 | 0.334 | 0.300 | 0.335 | **0.279** |

RMS is in units of substrate intensity. The initial contour displacement reached its bound in every optical fit. Allowing the training contours to expand and translate moved that estimate to the interior of its bounds and nearly eliminated the fitted spherical term. Sharpening provided little benefit. The refined result reproduces the main fringe sequence and improves all three matched comparisons. Its independent edge RMS remains above the estimated single-frame noise of 0.079 substrate units. The residuals remain spatially structured, and the recovered pupil parameters are provisional. [Same-cross figure](scene/cross-transfer.png) · [Per-height errors](scene/cross-transfer.csv) · [Fit, split and parameters](scene/same-cross-fit.json)

The hypothetical 50 nm Au and 90 nm oxide stack predicts cross-to-substrate intensity ratios of 2.16, 7.44 and 8.40 at 440, 560 and 620 nm. The corresponding measured camera-DN ratios are 1.18, 2.09 and 3.74. The substrate stack and gold thickness on this chip remain unverified. For WSe₂, an approximate 1L/2L mask was drawn on the 20× reference and independently projected into the registered 440 nm views at 50× and 100×. The nominal Fresnel model predicted monolayer contrast of −15.6% and −17.5%. The measured processed blue-channel contrast was +2.09% and +2.44%. The predicted and measured profiles along the shared terrace boundary differed by 20.2 and 22.3 percentage points RMS. These are comparisons to a nominal stack and a fixed modeled defocus of zero. A common monotone camera response applied to the two homogeneous intensities preserves their ordering, so adjusting only gain, black level or gamma cannot explain the sign discrepancy. Resolving it requires evidence about the stack, actual spectral weighting, or other camera processing. [Gold optical constants](https://doi.org/10.1103/PhysRevB.6.4370) · [WSe₂ optical constants](https://doi.org/10.1002/adom.201900239) · [Material contrasts](scene/material-contrasts.png) · [WSe₂ boundary comparison](flake/flake-edge-transfer.png)

The named earlier diffraction-trial scripts were absent from the accessible repository history and local archive. A and B therefore implement the described finite-pupil comparisons with common held-out splits. They do not reproduce the original trial outputs. The previous WSe₂ material constants, calibrated geometry and existing acquisition metadata were reused.

## Measurements with the highest value

1. Repeat a few representative bands on the same cross with a common fine Z bracket, fixed camera settings within each band and a repeatedly revisited reference frame. Use both approach directions and a separately acquired cross as the transfer target. These measurements separate lateral drift, chromatic Z offset and direction-dependent focus.
2. Measure camera DN response using fixed illumination, dark references, and a stepped exposure series without clipping at the same gains used for the stacks. Record sharpening, white balance and other processing settings. Pair the response with actual filter transmissions and source-pupil extent before testing a calibrated camera model or adding optical parameters.
3. Identify the gold, adhesion and oxide stack or acquire a calibrated reflectance reference. Compare the material phase and reflectance hypotheses with a separately labeled flake and registered through-focus data at two objectives before using the model for layer inference.

## Reproduce offline

Use the project Python environment from the repository root. Choose a new output directory. These commands read the archive and write derived products.

```powershell
$archive = 'C:/Users/Alexander/Documents/Uni/Bachelor/FlakeFinder Data'
$result = 'results/calibration/optical-replay'
$material = 'results/calibration/2026-12-02_offline_analysis'
python -m flakefinder.optics.prepare $archive "$result/profiles"
python -m flakefinder.optics.validate "$result/profiles" "$result/validation" --archive $archive
python -m flakefinder.optics.summarize "$result/profiles" "$result/validation" "$result/figures"
python -m flakefinder.optics.same_cross $archive "$result/same-cross-baseline"
python -m flakefinder.optics.same_cross $archive "$result/same-cross" --baseline "$result/same-cross-baseline"
python -m flakefinder.optics.spectral_check $archive "$result/spectral-recheck"
python -m flakefinder.optics.scene "$result/validation/fit.json" "$result/material-contrasts" --material-reference $material
python -m flakefinder.optics.flake_trial $material "$result/validation/fit.json" "$result/flake"
python -m pytest tests/instrument/test_optical_model.py -q
```
