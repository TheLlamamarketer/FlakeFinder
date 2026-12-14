# December 11 reflection and manual surface audit

## Surface calibration

The normal 50× brightfield scan can use a manually taught perimeter or the assisted anchored remount. Registration fits every taught position, derives XY coverage from their convex hull and stores the survey with the active mount. It registers without hardware access or an approval prompt. The normal scan uses an independent in-footprint focus measurement and the existing 0.50 µm qualification gate. Automatic edge selection is opt-in. The [operating procedure](../../operation.md#boundaries-and-focus) records the survey format and commands.

| Replay with the revised implementation | Fitted RMS | Independent interior result |
|---|---:|---:|
| November 27, twelve manually taught perimeter poses | 0.38589 µm | **0.10087 µm RMS over 13 crosses** |
| December 2, three manual probes and a fixed 626.15 µm anchor | 0.00747 µm with anchor included, 0.00863 µm across the three probes | Unavailable |
| December 11, eight focused perimeter sites | 0.28765 µm ordinary RMS | +0.061 µm at one cross |
| December 11, six weighted sites after both right-side rejections | 0.09155 µm inlier RMS | +0.257 µm at the same cross |

The November 27 stack script is `Nikon_test/chip_edge_focus.py` at `e625e0d316a39beb8e10e7e37d2ed3744084918b`. It used a ±1.2 µm bracket at 0.2 µm steps with two frames per height and a wider retry. The saved hand-taught coordinates, heights and separate crosses reproduce the reported plane and its transfer. The archive identifies the December 2 anchor and three probes. It contains no revision ID for that separate one-off fitting command.

On November 27 the right rim fit was +0.523 µm above visual focus with only 0.105 µm direction disagreement. Two other right sites failed. The accepted left rim was also +0.458 µm above its visual focus. December 7 right sites S2-1 and S2-3 had accepted local focus curves and residuals of +0.294 and +0.538 µm. December 11 right-side residuals were +0.671 and +1.056 µm relative to the robust plane, with +0.707 µm from the failed manual recovery. The native images show a straight transition with isolated bright features at one field and an irregular rim with competing features at the other. The three tangential segments and separate RGB curves select different peaks. Moving the score window 25–95 px onto the chip raised the right-site median errors from +0.71/+0.73 µm to +1.37/+0.98 µm. These results rule out using the immediately adjacent strip as a fix and leave local surface geometry, contamination and feature identity unresolved. The exported historical montage, native best-focus crops, per-segment scores and edge-normal profiles preserve the evidence.

In the December 7 native crops, the visually cleaner right edge had the larger discrepancy, +0.538 µm. Visible debris alone cannot explain the pattern. The 18-frame fine bracket reproduced all eight accepted full-stack focus estimates within 0.017 µm and still rejected the failed right recovery. The automatic benchmark retains the full 52-frame fallback. The 18-frame result measures agreement with the original stack. The November 27 interior cross errors measure physical transfer. The revised registration and prediction entry point were exercised offline.

## Fixed gold specimen and narrowband holdouts

The owner confirmed 280 nm SiO₂ and supplied a provisional Au range of 100–200 nm. The actual Au deposition thickness, adhesion specification and underlying base have no corroborating fabrication record in the supplied archive. The calculation uses air/Au/SiO₂/Si and adjacent air/SiO₂/Si, at fixed Au thicknesses of 100, 150 and 200 nm. It compares normal incidence and the existing nominal illumination disk as a bracket on angular response. The stack implementation can represent an adhesion layer when its composition and thickness are known. The earlier fitted dimensions are retired. The plots give separate absolute reflectances before division. [Johnson–Christy gold](https://doi.org/10.1103/PhysRevB.6.4370) · [Malitson silica](https://doi.org/10.1364/JOSA.55.001205) · [Green silicon](https://doi.org/10.1016/j.solmat.2008.06.009)

| Band | Calculated substrate | Calculated covered | Calculated ratio | Camera DN ratio |
|---|---:|---:|---:|---:|
| 500 nm | 0.1649 | 0.4815 | 2.921 | 0.808 |
| 520 nm | 0.1196 | 0.6291 | 5.259 | 0.876 |
| 540 nm | 0.1020 | 0.7444 | 7.301 | 1.293 |
| 600 nm | 0.1637 | 0.9093 | 5.553 | 4.244 and 4.277 |
| 620 nm | 0.1971 | 0.9332 | 4.734 | 3.677 |

These are unfitted holdouts for the nominal disk and 150 nm Au. Each uses a rectangular 20 nm passband from λ₀−10 nm to λ₀+10 nm. The shape sweep uses super-Gaussians of orders 2, 4 and 8 with the same half-maximum wavelengths. At 600 nm the four ratios span 5.548–5.553. At 620 nm they span 4.7342–4.7346. Lamp and channel sensitivity are held flat for this filter-only comparison. Nine visits were scored and six unscored visits are listed with their reasons. The 500 and 520 nm sign reversals rule out a common monotone tone response as an explanation for all bands under nominal narrowband illumination.

`--filters filters.json` accepts entries keyed by nominal band, such as `"620-nm"`. Each measured entry supplies `wavelength_nm`, `transmission` as fractions from 0 to 1, and an optional `source`. It is used directly for the holdout while the shape sweep remains available. A curve measured in the operating geometry can be supplied as delivered. For a normal-incidence reference curve or a nominal passband, optional `angle_deg`, matching `angle_weights`, and a supplied `effective_index` apply the thin-film blue-shift approximation at the **filter plane**. This treats the measured incidence distribution and specimen illumination disk as independent. The archive identifies manual insertion but gives no filter-plane ray angles or coating index, so the baseline uses zero applied shift. [Alluxa filter angle and polarization guidance](https://alluxa.com/optical-filter-specs/angle-of-incidence-aoi-and-polarization/)

## Nikon processing

The SDK delivers RGB24 and records scene, white balance, gain, exposure, exposure bias, brightness, sharpness, hue and saturation. The filtered gold runs used scene 16, neutral WB and gain 200. December 11 used scene 80. The Dec 4 dark controls showed means at or below 0.00425 DN. Unclipped oxide exposure sweeps deviated from their exposure lines by at most 0.108 DN in Linear scene 80 and 5.824 DN in Wafer/IC scene 16. The scene 16 straight-line intercept is an illuminated-response property. The dark readings are the separate black-level measurement.

For gold at 600/620 nm the near-focus channel maxima were 60–100 DN and the forward predictions scaled to the measured substrate also lie below 255 DN. Clamping leaves the discrepancy intact. A common positive pedestal would need 3.1–3.7 DN at 600 nm and 6.6 DN at 620 nm. A power response with exponent around 0.84 could compress these red ratios considered alone. Those are inverse diagnostics. The saved scene 16 reference establishes nonlinearity but does not measure that red transfer on the cross. Exposure, gain and positive diagonal WB cancel for a single linear narrowband ratio. A fixed color matrix acting on one monochromatic sensor response also preserves that ratio. Spectral leakage or a broader source before color mixing would change the comparison.

In the matched scene 80 white-balance survey, the measured oxide-derived diagonal change predicted green DN on the three other regions within 0.28 DN, red within 0.62 DN and blue within 1.11 DN on unclipped points. This is a local end-to-end control. The manufacturer QE plot and SDK fields do not supply Bayer samples, effective lab spectral sensitivities, filter transmission, or a color correction matrix. A signed cross-channel transform could in principle reverse a broadband sign when raw channel deficits differ. The available controls do not identify or validate such a transform. The recorded December 11 estimator reference and visits had differing gain, white balance and exposure. The compatibility checks remained in force. [Nikon DS-Fi3 specifications](https://www.microscope.healthcare.nikon.com/en_AOM/products/cameras/ds-fi3) · [Nikon QE brochure](https://bioscience.fi/wp-content/uploads/2020/03/Nikon-DS-Fi3.pdf#page=3)

## WSe₂ sign contradiction

The Hsu publication defines a complex refractive index. The archived 1L–3L triplets match the authors’ numerical transcription exactly. The paper’s `n−iκ` convention is equivalent to `n+ik` in the implementation’s `exp(+ikz)` propagation convention. The export includes all five source files, checksums and spectral predictions for 0L–5L. The 4L/5L Gu indices come from sapphire-grown films and serve as comparators. The lab WSe₂ sample record specifies nominal 90 nm oxide and has no independent local oxide-thickness or interface verification. [Hsu et al.](https://doi.org/10.1002/adom.201900239) · [Author repository](https://zenodo.org/records/14563669) · [Gu et al.](https://doi.org/10.1039/C9NR04270A)

| Layer | Greatest model contrast over 397–850 nm at 2 mm | Measured green | Gap |
|---|---:|---:|---:|
| 1L | −11.71% | +1.72% | 13.43 percentage points |
| 2L | −4.84% | +5.73% | 10.58 percentage points |

Nonnegative spectral integration forms a substrate-weighted average of the wavelength-resolved contrasts. The calculated upper limits already fall below the observed values. Positive channel gains, a common black offset and monotone tone or saturation preserve order. At 85 or 95 nm oxide, or 0.6 or 0.8 nm per layer at 90 nm oxide, the 1L maximum stays negative. At 95 nm oxide the 2L maximum reaches +0.94%, still below +5.73%. Applying 280 nm to the flake as a counterfactual permits positive 1L and 2L contrast at some wavelengths. That checks sensitivity to physical structure and gives no evidence that the two specimens share oxide thickness. The December 11 comparison uses the annotated 2 mm native plateau patches with no clipped pixels. The separate green-clipped 4 mm acquisition remains flagged in the measurement tables.

Both physical diffraction predictions are withheld from current acquisition analysis. The audit evaluates planar reflection, angular and spectral weighting and processed RGB as distinct stages. It runs offline and leaves the original material measurements available for reanalysis.
