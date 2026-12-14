# December 11 offline correction

> The fixed-stack audit supersedes the earlier Au and oxide hypothesis. [Current reflection and surface results](2026-12-11_REFLECTION_AND_MANUAL_SURFACE.md)

The right-side focus discrepancy survives separate measurements on the rim and the strip immediately inside it. The broadband red model also fails on flat gold and substrate interiors, before diffraction enters the calculation. The archive leaves the physical cause of the right-side height difference and the calibrated RGB optical model unresolved.

## Surface calibration

The archived fits were reproduced before changing initialization. RMS measures fitted heights unless the row identifies a holdout.

| Evidence | Reproduced result | Scope |
|---|---:|---|
| November 25, ten patterned crosses selected around a 9×9 grid | 0.05219 µm RMS | Ordinary least squares on increasing-Z heights at measured XY. The archived run subsequently passed 71 separate fixed-Z sharpness checks. The matching fit code is `Nikon_test/plane_trial.py` in commit `53c9bf7481516d37b43b00adc59dc1fcb4579805`. The report records 60 ms, gain 200 and WB 324/100/79 at 50×. These were crosses near the grid perimeter. |
| November 27, manually taught physical chip edges | 0.38589 µm fitted RMS, 0.10087 µm RMS and 0.183 µm maximum on 13 interior crosses | Twelve hand-focused positions, plus one duplicate snapshot. The contemporaneous edge-stack implementation is `Nikon_test/chip_edge_focus.py` in `e625e0d316a39beb8e10e7e37d2ed3744084918b`. The automated revisit used ±1.2 µm, 0.2 µm and two RGB frames per height, with a second wider pass. Its qualified stack-derived subset transferred less accurately than the hand-taught plane. |
| December 1, upper substrate beside the rim | 0.37226 µm RMS | Twelve points, none discarded. The archived edge raster, run journal and reviewed heights are available. The upper-surface selection is preserved in `upper_chip_edge.substrate_roi`. An exact acquisition commit is absent from the journal. |
| December 2, assisted manual remount fit | 0.00747 µm RMS | The original slopes and intercept reproduce from three manual probes and the fixed 626.15 µm blue-flake focus anchor. The focus-selection file records a local Z bracket. The archive has no independent holdout or revision ID for the one-off fit command. |
| December 11, eight focused perimeter sites | 0.28765 µm ordinary RMS, +0.061 µm at the separate interior cross | Signed error is measured minus predicted. A single interior point cannot qualify the whole chip. |
| December 11, original weighted robust fit | 0.09155 µm inlier RMS, +0.257 µm at the same interior cross | Both right-side points fell above the fitted plane by 0.671 and 1.056 µm. The separate right-side stack was +0.707 µm before applying its failed direction-agreement gate. |

The native RGB replay recomputed LoG curves in three tangential segments each for holder, rim and upper substrate. The upper band was 25–95 px inside the detected line, narrower than the historical December 1 substrate strip. Accepted rim estimates at the first and second right sites had median residuals of +0.71 and +0.73 µm relative to the robust plane. Upper-strip medians were +1.37 and +0.98 µm. The manual right field gave +0.63 and +1.30 µm respectively. The first-right crop shows isolated bright features beside a straight transition. The second-right crop shows an irregular bright rim and competing structure. Different segments and RGB channels favor different heights. The images support a concern about which feature is being focused. They cannot establish its material or separate local chip geometry from a focus-metric bias farther inboard.

Centered five-height subsets recovered 0/8 accepted sites. Seven heights recovered 6/8. Nine heights with one native frame per direction and height recovered 8/8 within 0.017 µm of the full 52-frame stacks. The rejected manual-right field stayed rejected. Eighteen frames instead of 52 is a 65% reduction on those successful fine brackets. This is a retrospective count. Initialization now tries that short bracket and uses the original full 52-frame method for optical recovery. The table retains each failed subset and the archived acquisition attempts.

A side rejected by the plane fit now seeks supported unused reserve targets within existing travel before initialization can complete. All successful local measurements still enter the same robust fit. A completed edge fit remains provisional until an independent strictly in-hull 50× BF focus check meets the earlier pilot’s 0.50 µm gate. Mosaic and dither scans require that qualification and use the frozen plane with the existing run-local anchor.

## Optical model

At the unclipped December 11 1.2 mm return, four homogeneous native patches per material gave a gold-to-substrate red ratio of **3.169**. The frozen candidate gives **6.995** after angular and polarization integration. Independent green and blue patch ratios were 1.647 and 1.199 against 1.641 and 1.191 for the candidate. A matched black frame was absent, so the recorded side is an RGB24 DN ratio. The patches avoid the boundary used for diffraction.

The independent plateau path evaluates complex multilayer reflection, integrates the two polarized intensities over the aperture source, then sums wavelengths with supplied spectral quadrature before forming the ratio. The interface cascade agreed with explicit 2×2 characteristic matrices to 4.5 × 10⁻¹⁶ in complex amplitude across 24 wavelength, angle and polarization cases. The spatial replay retains the same angle-dependent Fresnel fields and partially coherent Abbe path with calibrated objective pupil and measured Z. The frozen hypothesis fixes a zero chromatic focus shift and does not have independently measured higher-order aberrations. Its source is the existing aperture-dependent disk-fill approximation. The code accepts measured broadband lamp, filter and RGB curves when supplied. Available local spectra are condition-specific camera measurements or nominal filter labels. The manufacturer QE graph does not characterize the combined lab camera, processing and illumination response. [Nikon brochure with QE graph](https://bioscience.fi/wp-content/uploads/2020/03/Nikon-DS-Fi3.pdf#page=3)

The tabulations use Johnson–Christy gold, Malitson fused silica, Green silicon and Hsu WSe₂. The WSe₂ sample file records 90 nm oxide. The cross chip has no verified oxide, adhesion or Au layer thickness or substrate stack. The candidate 31.7 nm Au and 124.0 nm oxide are fitted hypotheses. Low predicted red substrate reflection makes the modeled gold/substrate ratio sensitive to the assumed stack, spectrum and camera transfer. [Gold](https://doi.org/10.1103/PhysRevB.6.4370) · [Silica](https://doi.org/10.1364/JOSA.55.001205) · [Silicon](https://doi.org/10.1016/j.solmat.2008.06.009) · [WSe₂](https://doi.org/10.1002/adom.201900239)

| Archival holdout | Frozen Fresnel result | Comparison |
|---|---|---|
| Full 1.6 mm aperture | Red observed plateau 3.227, predicted 7.074. Green 1.692 observed, 1.673 predicted. | Normalized profile RMS was 2.812 red and 0.072 green against 0.119 and 0.076 for the calibrated effective-phase comparator. |
| 600 nm, independent filtered field | Measured ratio 4.277, predicted 5.706, combined profile RMS 1.122 | Effective-phase comparator RMS 0.259. The filter stack lacks a recorded aperture, so both results use the declared historical fill proxy. |
| December 7 physical crosses B and C | Mean green profile RMS 0.059 across six saved probes | Effective-phase comparison 0.067. The empirical first-harmonic library scored the four probes within its common Z support at 0.059 µm mean absolute Z error. The two outside the common interval are listed as unscored. |
| Four held-out orientations | Mean green profile RMS 0.064 vs 0.067 effective-phase | The first-harmonic library gave a separate 0.029 mean step-normalized shape RMS and 0.052 µm mean absolute Z error across 36 measured heights. It trains on other complete visits and aligns their measured heights before fitting. |

The frozen filtered replay scored nine original visits and lists all six rejected native-focus visits separately. The CSV retains the complete aperture, filter and site groups. It records plateau ratio, shape normalized to the measured contrast scale, and combined absolute material contrast separately. A measured-plateau shape fit is an in-sample diagnostic.

Fitting the measured December 4 dark-subtracted 50× white-light transfer on 4, 8 and 16 ms predicted the 24, 40 and 60 ms points within 0.175 DN in that condition with an affine transfer. The output also records error for a dark-corrected through-zero model. The bounded linear camera path accepts a measured effective gain, recorded exposure and black level. The archive does not calibrate the December 11 gain-code change, WB mixing or absolute spectral throughput. An independently validated absolute RGB prediction for this specimen remains blocked on the missing physical and radiometric inputs. No physical prediction is used for automatic Z correction.

## WSe₂

The oriented edge table uses the operator’s 20 color-coded marks and assigns layer sides by visual inspection of the native image. Teal remains an approximate 5L–2L identity. The independent interior result uses three 14 × 14 native patches per layer. It registers the same field across conditions and excludes saturated patch/channel measurements. Patch ranges and temporal covariance are recorded separately. Three neighboring patches describe sampling variability on this field.

| Aperture | 1L signed RGB contrast | 2L signed RGB contrast | 1L–2L RGB distance |
|---|---|---|---:|
| 1.2 mm, 92 ms | −8.85%, +3.45%, +3.89% | −1.21%, +8.72%, +3.50% | 4.14 DN |
| 2.4 mm, 14 ms | −13.97%, +0.28%, +2.36% | −8.52%, +3.74%, +1.58% | 2.39 DN |
| 8.5 mm, 14 ms | −18.50%, −4.76%, −0.19% | −17.34%, −3.76%, −2.27% | 1.89 DN |

At matched 14 ms, opening from 2.4 to 8.5 mm increased red substrate contrast while the RGB distance between 1L and 2L decreased. The 1.2 mm results reproduce the direction and approximate magnitude of the supplied comparison. Angular averaging changes the weight of the thin-film interference terms. The 90 nm literature-index candidate with monochromatic channel proxies does not explain the magnitude or the 1.2 mm green sign. This leaves system spectrum and camera transfer confounded with the pupil and specimen response. At 4.0 mm, 95.37% of the central native crop’s green pixels reached 255. Green was invalid in all three patch groups. The layer acquisition preflights clipping before focus motion and saves a frame before rejecting an over-range measurement.

## Camera compatibility and reproduction

The 36 rejected December 11 estimator combinations differed from their calibration in **gain 100 → 200**, **white balance 326/100/97 → 234/100/73**, and **exposure 30–40 → 60 ms**. Scene 80, exposure and trigger modes, ROI, RGB24 delivery and recorded processing controls matched. Under a verified linear response, black subtraction and a measured per-channel exposure gain can normalize intensities. Scaling camera gain codes or WB codes numerically would assume a transfer function the archive does not establish. The checks remain active. Transfer workflows now record the differences before moving Z and use the existing conventional fallback for incompatible observations.

```powershell
python -m tools.lab.dec11_offline_review ../lab-data .local/dec11-review --historical-optical-archive ../analysis/FlakeFinder-independent-science-2026-12-07.zip
```

The output includes the historical surface fits, adaptive-bracket trials, native RGB edge curves, cross interiors, spectral holdouts and failures, matched empirical residuals, the radiometry replay, and WSe₂ interior and signed-edge evidence. The latest workflow changes were exercised offline. December 11 supplies no qualified A1 mounting or new hardware validation.
