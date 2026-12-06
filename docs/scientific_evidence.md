# Scientific evidence and selection of methods

The 4 December replay used saved measurements on Hematite. Source journals are identified by relative path and SHA-256. The script recomputed frame statistics from the archived pixel arrays. The external directory contains PNG companions for several recorded TIFF names. Their decoded scores are reproducible. Equivalence of every PNG pixel to an absent TIFF remains unknown. [Replay data](inventory/dec04-replay.json)

| Observation | Result | Consequence |
|---|---|---|
| 20× brightfield stack | All 68 per-frame LoG scores reproduced exactly. Both directions reached a boundary and rejected the fit. | A completed acquisition can have an unresolved focus height. |
| 50× bottom upper-surface stack | All 84 scores reproduced exactly. Accepted peaks at 624.071 and 623.836 µm differ by 0.235 µm. | A local surface feature was measurable. One site cannot establish a chip plane. |
| Perimeter pilot | Final Linear reviews accepted one slot. The opposing side remained at the stack boundary. The 10× overview route accepted zero slots. | Keep these as failure regressions. Inspect the prior and the actual edge geometry before another bounded acquisition. |
| 20× raster | Both runs had 12 tiles and 24 accessible images at a measured 630.55 µm. Coarse registration had 17 candidate overlaps and zero locked test pairs. | Classify as fixed-height acquisition. Registration accuracy and surface following remain unqualified. |
| Brightfield and darkfield comparison | Whole-frame RGB medians were 85/80/75 and 23/24/23 DN. Exposure changed from 30 to 200 ms, gain code from 200 to 4226, and XY, Z and WB also changed. | These frames cannot isolate the effect of illumination alone. |
| Darkfield exposure sweeps | Recomputed frame mean RGB agreed with all stored means. The last 100× series reached 1.345% clipped channel samples at 240 ms. Its whole-frame green mean was 14.7 DN. | A low global mean can coexist with clipped features. Retain the individual field, exposure and ROI. |
| Flat-field validation | At 5×, 10×, 20×, 50× and 100×, independent median overlap mismatch fell from 3.27/2.78/3.65/2.99/2.96% to 0.86/0.94/0.76/0.88/1.00%. | Restrict gains to compatible objective and processing profiles. Each 325-pair statistic reuses fields and does not represent 325 independent chips. |

## Optical models

The reconstruction reran the repository's spectral validation using 47 prepared sweeps and ten eligible physical groups. The 4,092 profile-prediction rows and corresponding LoG table reproduced the archived CSVs byte for byte. Extracting each query geometry from its own image reproduced the original 2,304-row single-frame table across 452 source images. Using the stored sweep-reference geometry answers a different question and gives a different table.

For the same 408 excluded-sweep predictions per physical model, the median relative profile RMS was 23.83% for independent fits, 24.15% for shared parameters and 21.01% with a fitted lateral shift. The empirical interpolation covered only 111 rows in this split. Its 8.46% median cannot establish superiority over the models with full coverage. The historical comparison also observed a wavelength-dependent sign discrepancy for nominal WSe₂ contrast. Maintain separation between fitting an edge profile, predicting a height and assigning physical thickness. [Model evaluation](../results/calibration/2026-12-03_optical_model/REPORT.md)

The signed-direction model improved white-light independent-repeat profile RMS from 7.80% to 3.30%. At 600 nm the result depended on the focus reference. Friday's 45° same-cross rotation test found a centered horizontal difference comparable to return variation. These results justify retaining signed directions in analysis and leave the physical source of asymmetry unresolved. [Directional benchmark](../results/calibration/2026-12-03_optical_model/directional/REPORT.md)

## Regression corpus

The catalogue covers 540 recognized acquisition and analysis journals across nine dates. Of these, 358 provide a decodable original DS-Fi3 header. Those 358 show full-frame 2880 × 2048 RGB24, trigger off and metering code 0. Scene code 16 occurs in 317 entries and code 80 in 41. The decoded metadata comes from individual observations, stack reference frames or initial sweep settings. These are counts of journals, with repeated fields and related acquisitions included. The catalogue also flags 286 rotations recorded in native dim 2, which require an independently measured angular scale for the actuator. [Dataset catalogue](inventory/datasets.csv)

The external December regression exercises all three darkfield exposure sequences, both final stacks, both fixed-height rasters, rejection results and source identity. The suite explicitly skips this regression on computers without the acquisition corpus. The 50× cross score comparison also uses an external physical image. Synthetic test inputs live in the test suite. [Regression tests](../tests/test_reconstruction.py)

The unified edge-candidate command replayed the 54-tile 5× overview of the 30 November sample. The fitted footprint measured 12.656 by 10.974 mm and yielded 12 primary and 12 alternate edge targets. Those candidates describe the saved low-magnification overview. They do not establish that the higher-magnification field contains the edge or that its focus is bracketed.
