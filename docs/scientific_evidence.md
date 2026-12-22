# Scientific evidence and selection of methods

The offline follow-up to the December 22 audit independently verifies Fresnel amplitudes, measures conditional edge transfer, and replays the detector regression and revisit workflow. [Results, evidence limits and reproduction commands](../results/offline-optics-followup/README.md)

The experimental mosaic replay compares native frames with bursts, tracks candidates through registered overlaps and revisits, and places no-fit bounds on visible leakage and local-reference error. [Mosaic replay and optical discriminants](../results/offline-mosaic-replay/README.md)

The unified replay publishes archive coverage and compares forward optical, empirical and hybrid predictions under the same held-out conditions. [Unified optical model and detector benchmark](../results/unified-optics/README.md)

The 7 December replay covers angular transfer across crosses, aperture-dependent diffraction, BF/DF boundary comparison, chip initialization, and candidate maps. [7 December results and original data inventory](lab/reports/2026-12-07_INTEGRATION.md)

## 4 December 2026 measurements

The physical session has a detailed `RESULTS.md` under `2026-12-04/flakefinder/dec04-candidate` in the configured history. Open that directory in the saved-data viewer to examine its images, fitted results and acquisition journals. DN denotes camera digital levels. Absolute reflectance and layer number require separate validation. [Open saved measurements](quickstart.md#open-saved-measurements)

### Camera response, focus and spectral contrast

| Measurement | Result and scope | Source relative to the session folder |
|---|---|---|
| Dark-subtracted oxide response | At 20×, gain 200, WB 322/100/98 and 4–24 ms, maximum straight-line residual was 0.11 DN in Linear (scene 80) and 5.83 DN in Wafer/IC (scene 16). Linear persisted after SDK reopen. | `linear-dark-154816-290875/matched-response.json` |
| Red and blue WB response | In the separate 50× focused comparison, red WB 322 → 260 lowered red slope by 18%. Blue WB 98 → 135 raised blue slope by 37%. The other channels changed by less than 0.6%. | `linear50-reference-focused-WB/summary.json` |
| A/B/C reference focus | The upward 50× Linear stack bracketed a local peak at 626.71 µm. Its median acquisition time was 401 ms per Z position including both frames. Follow-up data were recorded at 626.70 µm. The earlier reference observations at 633.55 µm preceded refocus. | `linear50-reference-fast-stack-160819351/SUMMARY.md` |
| Isolated flake exposure | At 50×, gain 200, the nominal 560 nm exposure at 4 s gave 116.7 dark-subtracted green DN with no clipping in the measured ROI. At 8 s, 4.5% of its green samples clipped. The nominal 600 nm exposure at 3 s gave about 171 dark-subtracted red DN with no clipping in the same measured ROI. | `linear50-spectrum-summary.json` |
| Refocused A/B/C contrast relative to oxide | Nominal 560 nm at 4 s gave green contrasts +1.6%, +13.1%, +2.9%. Nominal 600 nm at 3 s gave red contrasts −18.5%, −3.6%, −14.5%. These are local camera-channel measurements. The terrace thicknesses require independent physical verification. | `reference-terrace-spectra-focused.json` |
| Cross rotation | Registration of the same cross measured a 45° image turn. Its centered horizontal red odd component was about 3.0% before, 2.8% after and 3.3% on return. The rotation difference was comparable to the return variation. | `cross-rotation-directional.json`, `cross-return-original-angle/directional-return.json` |

### Flat-field validation

Shared nonradial gain fits were evaluated on separately acquired dither grids in the tested Linear configurations. Each 325-pair statistic reuses fields. The results characterize these optical conditions and do not estimate uncertainty across independent chips.

| Objective | Median overlap mismatch before → after | Corner mismatch before → after |
|---|---|---|
| 5× | 3.27% → 0.86% | 7.45% → 0.91% |
| 10× | 2.78% → 0.94% | 6.00% → 0.96% |
| 20× | 3.65% → 0.76% | 7.59% → 0.77% |
| 50× | 2.99% → 0.88% | 6.26% → 0.93% |
| 100× | 2.96% → 1.00% | 6.47% → 1.07% |

At 50×, the average contrast scatter of the recorded terrace windows across 16 visits fell from 1.22 to 0.52 percentage points. The greatest shift of a mean terrace/channel contrast was 0.70 percentage points. See `linear50-flatfield-161040-278412/review/terrace-contrast.json`. At 100×, the first focus probe followed dust and the soft-field grids failed registration. After manual refocus at 622.30 µm, the new calibration measured about 49 nm/px and 0.17 µm held-out diagonal error. See `linear100-focused-pixel-calibration/calibration.json`. Preserve the objective and processing profile when applying a correction.

### Independent replay of the final acquisition sequence

The 4 December replay used saved measurements on Hematite. Source journals are identified by relative path and SHA-256. The script recomputed frame statistics from the archived pixel arrays. The external directory contains PNG companions for several recorded TIFF names. Their decoded scores are reproducible. Equivalence of every PNG pixel to an absent TIFF remains unknown. [Replay data](inventory/dec04-replay.json)

| Observation | Result | Consequence |
|---|---|---|
| 20× brightfield stack | All 68 per-frame LoG scores reproduced exactly. Both directions reached a boundary and rejected the fit. | A completed acquisition can have an unresolved focus height. |
| 50× bottom upper-surface stack | All 84 scores reproduced exactly. Accepted peaks at 624.071 and 623.836 µm differ by 0.235 µm. | A local surface feature was measurable. One site cannot establish a chip plane. |
| Perimeter pilot | Final Linear reviews accepted one slot. The opposing side remained at the stack boundary. The 10× overview route accepted zero slots. | Keep these as failure regressions. Inspect the prior and the actual edge geometry before another bounded acquisition. |
| 20× raster | Both runs had 12 tiles and 24 accessible images at a measured 630.55 µm. Coarse registration had 17 candidate overlaps and zero locked test pairs. | Classify as fixed-height acquisition. Registration accuracy and surface following remain unqualified. |
| Brightfield and darkfield comparison | Whole-frame RGB medians were 85/80/75 and 23/24/23 DN. Exposure changed from 30 to 200 ms, gain code from 200 to 4226, and XY, Z and WB also changed. | These frames cannot isolate the effect of illumination alone. |
| Darkfield exposure sweeps | Recomputed frame mean RGB agreed with all stored means. The last 100× series reached 1.345% clipped channel samples at 240 ms. Its whole-frame green mean was 14.7 DN. | A low global mean can coexist with clipped features. Retain the individual field, exposure and ROI. |

## Optical models

The reconstruction reran the repository's spectral validation using 47 prepared sweeps and ten eligible physical groups. The 4,092 profile-prediction rows and corresponding LoG table reproduced the archived CSVs byte for byte. Extracting each query geometry from its own image reproduced the original 2,304-row single-frame table across 452 source images. Using the stored sweep-reference geometry answers a different question and gives a different table.

For the same 408 excluded-sweep predictions per physical model, the median relative profile RMS was 23.83% for independent fits, 24.15% for shared parameters and 21.01% with a fitted lateral shift. The empirical interpolation covered only 111 rows in this split. Its 8.46% median cannot establish superiority over the models with full coverage. The historical comparison also observed a wavelength-dependent sign discrepancy for nominal WSe₂ contrast. Maintain separation between fitting an edge profile, predicting a height and assigning physical thickness. [Model evaluation](../results/calibration/2026-12-03_optical_model/REPORT.md)

The signed-direction model improved white-light independent-repeat profile RMS from 7.80% to 3.30%. At 600 nm the result depended on the focus reference. Friday's 45° same-cross rotation test found a centered horizontal difference comparable to return variation. These results justify retaining signed directions in analysis and leave the physical source of asymmetry unresolved. [Directional benchmark](../results/calibration/2026-12-03_optical_model/directional/REPORT.md)

## Regression corpus

The catalogue covers 540 recognized acquisition and analysis journals across nine dates. Of these, 358 provide a decodable original DS-Fi3 header. Those 358 show full-frame 2880 × 2048 RGB24, trigger off and metering code 0. Scene code 16 occurs in 317 entries and code 80 in 41. The decoded metadata comes from individual observations, stack reference frames or initial sweep settings. These are counts of journals, with repeated fields and related acquisitions included. The catalogue also flags 286 rotations recorded in native dim 2, which require an independently measured angular scale for the actuator. [Dataset catalogue](inventory/datasets.csv)

The external December regression exercises all three darkfield exposure sequences, both final stacks, both fixed-height rasters, rejection results and source identity. The suite explicitly skips this regression on computers without the acquisition corpus. The 50× cross score comparison also uses an external physical image. Synthetic test inputs live in the test suite. [Regression tests](../tests/test_reconstruction.py)

The unified edge-candidate command replayed the 54-tile 5× overview of the 30 November sample. The fitted footprint measured 12.656 by 10.974 mm and yielded 12 primary and 12 alternate edge targets. Those candidates describe the saved low-magnification overview. They do not establish that the higher-magnification field contains the edge or that its focus is bracketed.
