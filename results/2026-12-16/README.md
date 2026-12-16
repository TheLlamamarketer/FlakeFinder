# December 17 supervisor briefing

The completed December 16 session has its own report, including the independent monolayer, surface repeatability and the corrected spectral wavelengths. [December 16 session results](SESSION.md)

## Result to present

The December 15 20× sweep found a stronger monolayer-to-oxide red signal at maximum aperture. The three-box red contrast moved from −5.45% at 1.2 mm to −12.45% at 8.5 mm. The registered full-mask replay supports a useful adjacent-layer comparison at both 2.4 and 8.5 mm. Its 1L-to-2L mean red gap was 8.00 percentage points at 2.4 mm and 6.77 at 8.5 mm. The pooled spatial Mahalanobis distance was 3.99 and 5.69, respectively. Raw channel gap and covariance-weighted separability capture different properties of the distributions. [December 15 measurements](../2026-12-15/README.md) · [Full-mask profiles](mask-profiles.png) · [Adjacent-layer statistics](adjacent-separation.csv)

| Same-field spatial holdout, five frames per aperture | 1L recall | 2L recall | 5L recall |
|---|---:|---:|---:|
| 1.2 mm | 95.8% | 83.6% | 92.4% |
| 2.4 mm | 89.9% | 93.8% | 77.1% |
| 4.0 mm | 93.8% | 94.1% | 38.2% |
| 8.5 mm | 92.2% | 94.7% | 97.7% |
| 1.2 + 8.5 mm | 95.0% | 94.7% | 93.9% |
| 2.4 + 8.5 mm | 92.8% | 95.0% | 80.9% |

All four single apertures and six pairs were evaluated with one, two and five frames per aperture. The profiles use separate 40-pixel training and evaluation blocks from the same acquisitions. Unknown pixels count as misses. Precision is conditional on the annotated evaluation sample. It contains 3,035 1L, 1,669 2L, 131 5L and 72 oxide pixels. Mosaic false-positive density, independent-monolayer transfer and 3L classification performance await measurement. [Confusion counts, rejection and precision](classification-replay.csv) · [Classification comparison](aperture-classification.png) · [RGB distributions](aperture-rgb-distributions.png)

At 4 mm, 81 of 131 5L pixels were rejected and none were assigned to other layers. In the five-frame mean, 63 reached the near-ceiling gate of 254 DN in blue. At 2.4 + 8.5 mm, 23 of the 25 rejected 5L pixels reached that blue gate at 2.4 mm. The fusion requires both views to be usable. The data support inspecting exposure headroom in verified 5L regions before using 4 mm for thickness classification. [Replay details](classification-replay.csv)

At roughly comparable recorded sample times, five frames at 8.5 mm took an estimated 10.3 s and reached 92.2/94.7/97.7% recall for 1L/2L/5L. Two frames each at 1.2 + 8.5 mm took an estimated 8.1 s and reached 92.3/95.0/94.7%. Two frames each at 2.4 + 8.5 mm took approximately 10.7 s and reached 89.0/94.9/77.9%. These estimates use median receipt gaps from the original sample journals and exclude iris switching and reference focus. One wide pass is a strong starting point for the short session. Retain the 2.4/8.5 mm matched-route plan for continuity and to measure transfer. The 1.2/8.5 mm pair is a supported alternative if 1L recall is the priority. [Timing and confusion data](classification-replay.csv)

## Where the thickness claims stop

The replay projects all 1–5L masks with the saved annotation transform. The 3L and 4L masks project to 115 and 264 pixels. Both have zero usable interiors beyond three pixels. At 1.2 mm, 100 of the 115 3L pixels are within one pixel of a boundary. Median red contrast changes from +27.7% in that band to +41.5% in the next 15 pixels. The deepest 11 4L pixels still span roughly −22% to +127% from the 5th to 95th percentiles in red. The annotation registration RMS was 1.46 px, comparable to the width of these strips. Use the bands for boundary evidence and keep the training classes at 0L, 1L, 2L and 5L. [Mask support](mask-support.csv) · [Boundary-distance measurements](narrow-layer-distance.csv)

### Right-hand terraces

The two right-hand locations are labeled A and B on the recorded 20× field. Registration on the adjacent silhouette moved the complete sweep by at most about 1.1 px relative to the reference. In the 1.2 mm five-frame mean, A measured −0.86/+5.72/+3.05% RGB and B measured +12.94/+17.81/+9.58%. At 8.5 mm, the values were −6.26/+4.30/+1.62% and +14.07/+21.08/+10.34%. A is near the established 2L box at some settings. B is brighter than 2L and well below the established 5L interior. The narrow sampled strips and the adjoining thick-flake fringe leave both assignments provisional. All five annotated endpoint bursts used the centered 1024 × 1024 crop, which excluded both terraces. The full-frame samples, white-balance and exposure series supply the usable measurements. [Annotated native field](terrace-reference.png) · [Coverage and registration](terrace-coverage.json) · [Contrast, covariance and repeatability](terrace-contrasts.csv) · [Image-axis transect across the terraces](terrace-transect.csv)

### Intermediate apertures and white balance

December 7 includes both gold-cross controls and a genuine 20× Linear flake sweep at 1.2/1.6/2.0/2.4 mm. The different, unannotated field used gain 100. Its central flake measured −3.79/−5.54/−5.05/−5.64% red contrast. This is exploratory evidence, with aperture-dependent exposure and an unknown thickness. The December 11 2.0 mm Linear WSe₂ boundary stack is at 50× with different WB and exposure. The December 15 2.0 mm full-frame qualification measured writer throughput. The proposed 20× sweep fills the annotated-field gap with a 2.4 mm return and full native science frames. [Historical ROI replay](historical-intermediate.csv) · [December 7 qualification](../../docs/lab/reports/2026-12-07_QUALIFICATION.md) · [December 11 optical and focus evidence](../../docs/lab/2026-12-11_RESULTS.md)

In the 1.2 mm, 145 ms sweep, the oxide red response fitted **0.217 DN per WB code**, with **0.25 DN RMS** across codes 246–799. Green and blue varied by less than 0.6% over that sweep. The blue slope fitted **0.517 DN per code** over the unsaturated subset. The red 1L–2L temporal CNR proxy rose from **2.61 to 3.26** at red WB 480. In the separate fixed-WB ladder, increasing exposure from 145 to 240 ms raised it from **2.67 to 3.36** and raised green from **1.98 to 2.52**. Both experiments used the full eroded 1L/2L masks. Some blue pixels in those masks clipped by 300 ms, while the small boxes still looked clear. At 340 ms, blue clipping reached 3.5% in A and 16.6% in B. Keep the baseline for aperture measurements. The optional block tests red gain at a matched 145 ms and then a reduced-blue profile at 220 ms. A profile change still requires a repeat on the separate monolayer. [WB response and noise](wb-response.png) · [Fit coefficients](wb-response.json) · [Temporal separation proxy](wb-exposure-separation.csv) · [ROI clipping and covariance](terrace-contrasts.csv)

## Acquisition readiness

- Recovery checks the saved focus crop independently of the science ROI. Shortened defocus is explicit and budgets the upward approach inside the verified interval. On the archived wide-iris geometry, the 1.0 µm half-range would have been reduced to 0.8 µm, with nine heights and a 1053.40 µm approach.
- The full 20× reference replay accepted 9 of 10 annotated brackets. Keeping all positions with one frame per height accepted the same 9, with a maximum 0.020 µm difference against the full fit. In the five cropped cases, the every-other-position single-frame replay accepted four. The maximum difference among accepted cropped replays was 0.044 µm. Median retained-operation time was 51.4 s versus 98.8 s for the full crop bracket. The sparse bracket is opt-in and falls back on a rejection. The time figures are estimates from saved frame and movement timings. [Focus replay](focus-brackets.json)
- Native mosaic scoring retains local oxide normalization, RGB covariance, unknown pixels and duplicate marking. Candidate regions require a long dimension of at least 5 µm. The commands generate classification figures from registered mosaics and a verified-mask comparison for the independent monolayer once those inputs exist. Quantifying scratch and debris false positives needs new labeled controls. The archived 50× flat field cannot qualify 20× illumination correction. Keep the fixed reflection-model residuals visible until the material and camera assumptions are resolved. [Fixed-stack optical audit](../../docs/lab/reports/2026-12-11_REFLECTION_AND_MANUAL_SURFACE.md)
- Live aperture motion in the new sequence, independent transfer, whole-mosaic accuracy and wide-aperture fringe behavior remain to be measured. Preserve the native 20× held-out field, 50×/100× terrace evidence, matched darks and homogeneous oxide, two spatially separated surface checks, both objective transfers and the original matched mosaic tiles.
- Offline verification passed **259 instrument tests and 39 subtests**. Seven laboratory workflows passed launcher dry runs. All 12 operator PowerShell blocks parsed, and the proposed WB command reached the expected offline host guard.

## Run and reproduce

- [December 16 operator command sequence](../../docs/lab/2026-12-16_COMMANDS.md)
- `python -m tools.lab.dec16_focus_replay ../lab-data/winter-2026 results/2026-12-16`
- `python -m flakefinder.analysis.layer_profiles replay ../lab-data/winter-2026 results/2026-12-16` reproduces the historical comparison with the available calibration.
- `python -m tools.lab.dec16_terraces ../lab-data/winter-2026 results/2026-12-16`
- [Profiles for original-tile evaluation](profiles.json) · [Archived native pixel-to-stage matrices](objective-matrices.json)
