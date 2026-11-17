# WSe2 view comparison

WSe2 on 90 nm SiO2/Si, photographed across an objective magnification series.
Reference/refocus are 100x; survey_04/05/06
are 20x/10x/5x. Only magnification was intentionally changed across this series.
The reference masks train the fixed classifier. Refocus (formerly test03) repeats the same
physical flake. This tests repeatability, not accuracy on a new specimen. The wider
views test transfer to changed optical conditions and expose residue false positives.

## Scale and clipping

| View | Effective micrometers/pixel | Stored calibration | Pixels with any channel at 255 |
| --- | ---: | ---: | ---: |
| refocus.tif | 0.02934 | 0.02934 | 0.00% |
| survey_04.tif | 0.14670 | 0.02934 | 4.86% |
| survey_05.tif | 0.29340 | 0.29340 | 1.91% |
| survey_06.tif | 0.58680 | 0.58680 | 1.13% |

Test04 is about 5 times coarser than reference; test05 is 10 times coarser,
and test06 is 20 times coarser. These are wider fields, at lower effective
magnification. Test04's stored calibration and 10-micrometer scale annotation
appear stale: the same drawn bar corresponds to approximately 50 micrometers
when anchored to reference. Original TIFFs were not modified.

All exports record Camera_ExposureTime1 = 173. Clipped RGB values cannot be
recovered by reducing brightness after acquisition. The known thin-layer flake
itself is not clipped in the evaluated interiors; clipping is mostly elsewhere.

## Refocus repeatability

Alignment gives a shift of about (+4.4, -5.1) pixels, with 0.87 pixel RMS landmark error.
Pixel classifications repeat on 98.50% of the original labeled flake area. The model was fitted on reference, not test03.

| Layer | Correct on registered mask interiors | Region overlap (IoU) between frames |
| --- | ---: | ---: |
| 1L | 99.26% | 96.84% |
| 2L | 98.95% | 97.20% |
| 3L | 100.00% | 64.34% |
| 4L | 99.29% | 90.41% |
| 5L | 99.93% | 96.09% |

Large layer regions are stable. Thin 3L regions have much less stable
boundaries/geometry, even when their small interior cores are classified correctly.
The mean location shift was removed before comparison; the aligned RGB difference
also contains interpolation and focus effects, so it is not a pure sensor-noise estimate.

## Wider-view transfer

The fixed reference color model leaves essentially all evaluated layer interiors
unknown in test04-test06, despite independent background correction. The measured
RGB contrast curves change substantially. Bare-substrate cross-checks have median
errors below approximately 2% per channel, too small to explain the large contrast shifts.

A scalar exposure correction is therefore not enough for this dataset. The files
do not isolate optical and camera contributions when changing objectives.
Other settings were not intentionally changed. Optical contrast can depend on collection angle/NA:
[Fresnel contrast study](https://onlinelibrary.wiley.com/doi/full/10.1007/s12598-017-0927-4).

Small 3L/4L strips have no sufficiently pure native-pixel interiors in some wider
views. Missing measurements are not reported as classification failures or successes.

## Automatic calibration experiment

Registration transfers only the existing reference training labels onto the known flake.
Those anchors teach a new color model for each optical setting. An automatic
substrate model supplies a negative class. Region detection elsewhere uses color
and geometry, with no requirement to connect to the calibration masks.

| View | Available layer models | Candidate regions | Centers outside calibration field |
| --- | --- | ---: | ---: |
| survey_04.tif | 1L, 2L, 4L, 5L | 24 | 5 |
| survey_05.tif | 1L, 2L, 5L | 16 | 4 |
| survey_06.tif | 1L, 2L, 5L | 252 | 247 |

These counts are proposals, not verified layers. In test06, the large number of
outer detections visibly includes scratches/residue. The calibration-field agreement
is not an independent test because those same transferred labels fitted its colors.
The additional right-side patches still need independent labels or confirmation.

At least 3 native pixels of width and 25 pixels of area are required for candidates.
Consequently the effective minimum physical size increases at lower magnification.
Exact values, model availability, and anchor counts are recorded in analysis.json.

## Files and reproduction

- [Source views and aligned reference fields](alignment_checks.png)
- [Focus pair and changed labels](refocus_repeatability.png)
- [Measured contrast drift](contrast_drift.png)
- [Clipping in each image](clipping.png)
- [Fixed-model transfer](frozen_model_transfer.png)
- [Calibrated candidates: exploratory, includes false positives](calibrated_candidates.png)
- [Native-pixel layer comparisons](layer_transfer.csv)
- [Full numeric measurements](analysis.json)

Run `python -m flakefinder.compare_views` to register and analyze all views, or add
`--reuse-registration` to reuse the stored transforms. Wider-view matching uses
an edge-template scale search within +/-15% of 1/5, 1/10, and 1/20, followed by
visual verification of the saved alignment plots. This bracket and roughly 2-pixel
translation sampling limit the precision of wider-view measurements.

Practical next experiment: use wide views for location proposals, then revisit at
100x with controlled exposure for layer counting. Label residue and some right-side
flakes in a separate field before measuring discovery precision. Shared-flake
cross-magnification agreement alone does not establish true-positive discovery.
