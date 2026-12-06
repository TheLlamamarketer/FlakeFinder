# Offline flat-field replay · 2 December 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

> In the 4 December follow-up, physical independent grids were acquired at all five objectives. The first 100× grids failed registration and were repeated after manual refocus and recalibration. See the [4 December scientific results](../../scientific_evidence.md#flat-field-validation) for the updated evidence.

This work used saved microscope images and an optical simulation. The microscope and stage were untouched.

## Saved-image tests

The 5x train set was the actual 3x3 dither plus a center repeat. A separately acquired mosaic provided the validation overlaps, at a different focus offset. At 10x and 20x, each fit and evaluation used distinct 16-field subsets of a saved full-chip mosaic. These were spatial holdouts within the same acquisition. Intensities were sampled at registered native pixel coordinates. Texture registration used reduced images and converted residuals back to native pixels or micrometres.

| Objective | Uncorrected brightness mismatch | Radial | Existing shared fit | Native shared fit | Separate RGB fit |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5x | 3.36% | 1.47% | 1.24% | 1.25% | 1.25% |
| 10x | 2.92% | 1.77% | 1.44% | 1.47% | 1.46% |
| 20x | 3.04% | 1.84% | 1.10% | 1.12% | 1.10% |

Mismatch is the median absolute fractional brightness error between matched overlap samples. Native fit and existing fit performed similarly. The restriction to a radially symmetric model increased residual errors at all three objectives. A common gain preserves pointwise RGB ratios in floating-point output. It left residual red/green and blue/green mismatch in the saved data. The separate RGB model changed ratios and reduced some residuals, but these scenes alone do not establish which channel corrections preserve accurate sample color.

On held-out texture links, median position residuals dropped from 3.10 to 1.14 um at 5x, 13.43 to 0.83 um at 10x, and 6.51 to 0.57 um at 20x. These compare stage-coordinate predictions with image registration. Optical calibration and registration errors can contribute. The frame-quality gate rejected 0, 4 and 9 fit frames respectively. This count includes both relative sharpness and within-burst misalignment checks.

## Grid and exposure checks

In a synthetic 20x scene with asymmetric shading, deliberate channel variation and distinct validation texture at 1.25 times the exposure, both 5x5 and centered 3x3 achieved about 0.333% independent brightness mismatch, down from 7.61%. Both reconstructed the known shared gain with about 0.62% RMS relative error. A simulated true uniform reference gave 0.340% independent mismatch. The programmed blurred center frame was rejected. This simulation does not establish that 3x3 suffices on the actual microscope.

In the recorded stationary 20x exposure sweep with constant gain and white balance, 10 to 20 ms gave median measured ratios of about 1.73 to 1.75 across RGB. At 20 to 40 ms the measured ratios were about 1.40 to 1.48. The test excluded very dark and saturated samples and had no matched dark subtraction. It characterizes the recorded RGB response under that profile.

Run files, native-size candidate gain arrays, example float32 output, synthetic inputs and the comparison figure are in C:/src/flakefinder/offline-flatfield-20261202 on the lab PC. The offline protocol records how to measure 3- versus 5-frame bursts, true uniform-reference candidates, observed flake contrast, and independently acquired 3x3 and 5x5 grids per objective. The 50x and 100x field calibrations and independent real grid comparison are still pending.

