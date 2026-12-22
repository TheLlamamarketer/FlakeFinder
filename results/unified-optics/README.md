# Unified optical and detector replay

The archive supports a calibrated **empirical color forecast** and a reusable optical forward model. The forward model still fails to explain absolute gold and WSe₂ contrast. The hybrid diffraction renderer produces a small improvement at 8.5 mm and approximately ties the empirical blur baseline at 2.4 mm over the annotated field. The benchmark scores each task separately.

[Physical-parameter transfer, pupil holdouts and operating-aperture comparison](refinement/README.md) revisits these results under identical broadband weights and a shared comparison protocol.

## Evidence and protocol

The entry point scans all dated archive folders, resolves all **540** journals in the historical index through the archive move map, and records **1,178** current journals and manifests. The coverage table gives the evidence available for radiometry, spatial gain and texture, spectroscopy, aperture, edge/focus, WSe₂ transfer and mosaics. Topic counts overlap. A scene hint from an index or header helps find evidence, while quantitative use requires the profile and acquisition gates in the replay. Later reports and native inputs remain linked to the earlier index. [Dataset coverage](dataset-coverage.csv) · [Archive journal ledger](archive-journals.csv) · [Archive totals](archive-inventory.json)

| Archive evidence | Disposition in this replay |
|---|---|
| November 20–27 cross grids, dual-direction focus stacks and RGB focus curves | Objective geometry and focus evidence retained. Most runs use the legacy camera scene and do not supply a Linear radiometric response. Same-profile repeatability evidence is summarized in the repository. [Prior chromatic focus work](../../docs/lab/reports/2026-11-27_RGB_FOCUS_AND_BACKENDS.md) |
| November 30 filtered gold stacks | Re-extracted native signed profiles across the archived band registry, with X-facing 540/560 nm near-focus calibration. Other bands, Y-facing edges and farther Z are scored as legacy scene-16 stress tests. |
| December 1–2 chip campaign with dither and 20×/50× whole-chip rasters | Important geometry and same-specimen color comparisons. The full scene-16 mosaics remain excluded from a calibrated Linear detector benchmark. Existing cross-objective locations and provisional labels can seed a future remount-aware qualitative review. |
| December 4 dark/exposure/WB studies, independent flat fields, gold rotation, two Linear 20× rasters | Read camera qualification and dark series, replay 20× and 50× dithers, include both rasters in detector transfer. Rotation results provide a historical repeatability comparator. Other objectives lack a matched field and optical response for this benchmark. |
| December 7 gold aperture and rotary studies, 50× mosaic and higher-objective revisits | Expand the rotor validation beyond the earlier selected angles, test the 1.6 and 2.4 mm gold apertures, and evaluate the target mosaic. The 100× revisit has useful geometry and no verified layer or quantitative matched response. |
| December 11/15/16 WSe₂ outlines, same-Z aperture stacks and exposure/WB ladder | Freeze a native geometry and retain provisional 1L/2L color as substrate-referenced empirical calibration. Keep clipped channels out of calibrated means. |
| December 16/17 dark-matched narrowband ROI ladders, standalone monolayer, gold spectra, oxide flats and native bursts | Use matched exposures and labels from the audit. Retain the single-exposure verified monolayer as an optical sign check, with no free-intercept inference. Return and blank controls expose profile transfer limitations. Use the separate archived native monolayer field for a detector and color replay. |

The [frozen split](splits.json) leaves out 460, 500, 560 and 620 nm for the joint spectral comparison, 2.4 and 8.5 mm for the aperture forecasts, and specified orientations, wavelengths and focus positions for edge transfer. Additional December 7 rotary codes contributed 512 usable orientation profiles beyond the previous selected replay, evaluated with the same parameters. Geometry comes from recorded contours, the calibration image or focus-stack references. Test edge amplitudes, fitted shifts and transferred photograph intensities never enter the displayed forward predictions. Both image comparisons use a training registration and apply **no shift fitted on the target visit**. The first comparison uses a 224 px native window. The second uses the entire annotated 1024 px camera ROI at two-pixel sampling, masking clipped and unmodelled regions. Both score a known material outline. Historically inspected groups remain retrospective holdouts.

## Model and calibration

The reusable implementation propagates complex planar reflection and transmission, angle-weighted illumination, the finite objective pupil, chromatic defocus, and pixel integration. It sums intensities across wavelengths and source directions. The spatial and radiometric stage applies a frozen shading estimate, exposure gain, camera offset and clipping. The repeat-noise variance model is fitted to the accepted dark-matched oxide samples. The lossless-stack energy test verifies (R+T=1) for both polarizations and the uniform-image test checks consistency with integrated plateaus. [Model implementation](../../flakefinder/optics/unified.py) · [Radiometry parameters](radiometry.json) · [Noise observations](radiometry-noise.csv)

The Dec04 response isolates the Linear camera setting and supplies independent exposure and dark checks. Dec16 dark-matched ladders provide the strongest narrowband oxide rates. Dec17 qualified terrace slopes supply additional wavelength samples under the same recorded gain, WB, scene and native sensor geometry. The modeled RGB spectral weights are a normalized **product proxy** after division by nominal oxide reflectance. Lamp power, filter throughput, oxide reflectance and individual camera sensitivity are not separately identifiable. The detector noise law characterizes recorded repeat scatter in this regime. Its fitted intercept spans 0.088–0.098 DN² and slopes 0.017–0.023 DN² per DN. It does not extrapolate to unmeasured hardware profiles. [Rate evidence](radiometry-rates.csv)

Linear stage dithers confirm that texture follows the specimen in addition to sensor shading. The December 17 same-site blue 460 nm and green 500/560 nm blank corrections substantially reduce spatial spread, while transferring a 500 nm, 1 s flat to the 5 s red image worsens it. This motivates freezing a matched-profile surface and evaluating oxide separately. The absolute-DN image check uses an oxide rate and surface from training apertures. The contrast check uses independently scored target-side oxide as the reference for the **measured** image only. [Dither evidence](dither-spatial-controls.csv) · [Independent blank reference controls](oxide-reference-controls.csv)

## Predictive results

| Spectral model | WSe₂ omitted-band RMS (pp) | Gold omitted-band RMS (pp) |
|---|---:|---:|
| Nominal stack | 41.32 | 251.64 |
| Shared spectral shift, cone and pedestal | 29.49 | 174.38 |
| Add one common oxide-thickness error | 16.77 | 152.36 |
| Allow distinct oxide-thickness errors | 12.21 | 153.02 |
| Interpolate that specimen’s training reflectance contrasts | 6.67 | 18.32 |

The jointly constrained fits press the shift, pedestal, cone or oxide thickness against their bounds. Their sensitivity matrices have poorly constrained directions. The jackknife envelopes in the spectral table show sensitivity to removing one training band. The oxide errors and effective cone are competing explanations rather than material or instrument measurements. A shared bounded instrument correction reduces both errors without explaining either convincingly. Gold and WSe₂ require independent reference-stack evidence before any common instrumental explanation can be isolated. The prior visible-leakage bound still applies to the fixed nominal stack. [Measured and predicted spectra](spectral-holdouts.png) · [Spectral comparisons and jackknife](spectral-benchmark.csv) · [Parameter bounds](spectral-fit.json)

The **nominal** prediction uses literature stacks and a neutral spectral weight on the observed channel support. The **constrained** variant uses the bounded joint-fit stack and an effective spectral-response estimate with a shared pupil prior. The **empirical** case predicts RGB via a log-iris or saturating curve and uses a Gaussian edge. The **hybrid** renders that same predicted color using the partially coherent image model and a phase offset estimated on training curves only. Its plateau forecast is shared with the empirical comparator. This permits a paired test of whether diffraction improves the spatial prediction.

| Holdout task | Nominal | Constrained | Empirical | Hybrid |
|---|---:|---:|---:|---:|
| 20× interior at omitted apertures | 45.56 | 11.37 | 0.91 | 0.91 |
| 50× interior at omitted apertures | 41.46 | 12.10 | 2.18 | 2.18 |
| 50× 2L–1L separation at omitted apertures | 9.66 | 11.48 | 1.34 | 1.34 |
| WSe₂ held-aperture edge profiles | 10.99 | 8.88 | 2.13 | 2.13 |
| WSe₂ native image window, 2.4 mm | 37.27 | 13.73 | 9.72 | 9.92 |
| WSe₂ native image window, 8.5 mm | 33.51 | 10.61 | 5.96 | 5.66 |
| WSe₂ annotated 1024 px field, 2.4 mm | 17.27 | 7.26 | 5.81 | 5.83 |
| WSe₂ annotated 1024 px field, 8.5 mm | 15.42 | 5.47 | 3.86 | 3.70 |
| Dec07 additional Linear gold orientations | 288.28 | 260.30 | 18.66 | 18.75 |

Values are RMS percentage points. The edge aggregate weights profiles equally, with related edges and frames sharing acquisition conditions. Absolute interior, layer gap, fringe amplitude, extrema locations, width, asymmetry, edge-pixel residual, crop residual and absolute-DN prediction are stored separately. The hybrid's median absolute fringe-excursion error is 3.47 pp on the WSe₂ holdouts versus 3.79 pp for the empirical step. When they are defined on both profiles, hybrid WSe₂ extrema are typically displaced by 5–7 px and width errors are 1.3–1.8 px. The empirical step has no fringe extrema. Gold hybrid edge RMS approaches the empirical baseline, while its fringe excursion still has about 50 pp median absolute error over the combined aperture and additional orientation holdouts. These comparisons support calibrated color with partial diffraction benefit and leave the spatial physics unqualified for general transfer. [Consolidated benchmark](benchmark.csv) · [Color and edge comparisons](color-and-edges.png) · [Native image contrast and residuals](image-holdout.png) · [Edge metrics](edge-benchmark.csv) · [Image metrics](image-benchmark.csv) · [Phase and geometry provenance](wse2-geometry-phase.json)

## Detector use

The experimental score projects RGB into a chromatic plane, learns its covariance from reserved oxide frames, and tests the largest whitened projection onto the two calibrated layer-color directions. Its cutoff is fixed from the tail of the joint score on the training oxide. Connected proposals and a bright/floor halo exclusion are compared with the existing red–green baseline. Score ranking is also evaluated on the same baseline proposal set. This uses predicted RGB as a candidate prior with an empirical noise model. No optical thickness claim is made from the score alone. [Detector calibration and split](detector-calibration.json)

At 2.4 mm the statistical score recovered all annotated pixels on the known 1L on the ten native replay frames, while the baseline's worst coverage was 93.8%. Its median cleared-field queue was 12, versus 2.5 for the baseline. The halo gate reduced the statistical queue to 9.5. At 8.5 mm the statistical gate removed the known positive in all five native frames, along with the cleared-field proposals. The baseline preserved the known interior. Against that same proposal set, both ranking rules put the known flake first on all 15 frames. Both 12-tile Dec04 Linear scans and the Dec07 50× nine-tile mosaic were replayed. The halo-gated method queued 14, 14 and 2 candidates compared with 13, 15 and 2 for the baseline. The two Dec04 runs cover the same region and do not supply independent chip truth. On the separate verified field, the calibrated empirical color prediction scored 0.67 and 1.86 pp RMS at 2.4 and 8.5 mm. Keep the red–green proposal baseline for weak wide-iris detections. [Detector outcomes](detector-benchmark.csv) · [Point checks](detector-point-review.csv) · [Ranking](detector-ranking.csv) · [Independent 1L field color](verified-field-color.csv)

## Minimum remaining measurements

1. **Identify the stack and absolute spectral response together.** Measure local SiO₂ thickness at the verified WSe₂ and the gold-cross reference areas. Document the Au and adhesion thickness or use a characterized reflectance artifact. On the same mounted sites record 460/560/620 nm filter transmission and dark-matched Linear exposure ladders with an absolute reference and a return frame. This separates stack uncertainty from common response, label, pedestal and leakage hypotheses.
2. **Measure the pupil and check a two-aperture defocus transfer.** At 560 nm record the illumination cone and objective pupil for two apertures, then acquire a referenced gold and WSe₂ Z series with an original-angle return and independently tracked geometry. Add one separated band only if the residual changes substantially through the two recorded cones. This addresses the source of fringe positions and amplitudes while retaining the calibrated plateaus.
3. **Validate detection on differently contaminated unseen Linear fields.** Use registered wide and narrow revisits with independent masks for small verified flakes, oxide and obvious residue. Include genuine seam crossings. This is required to select a threshold or rank budget by instance recall and false-candidate density.

## Reproduce

From the repository root, run:

```powershell
python -m tools.lab.unified_optics ../lab-data results/unified-optics
python -m pytest -q
```

The entry point resolves the reorganized archive and uses committed numerical optical, calibration and annotation inputs. It writes temporary native averages under `.local/unified-optics-averages`. In a restricted Windows test shell, resolve Python first and redirect `LOCALAPPDATA` to a writable `.local` test directory for simulated instrument ownership. Raw acquisition data remain outside Git. Start future work from [the split](splits.json) and [the benchmark](benchmark.csv) to avoid reusing a held condition during optimization.
