# FlakeFinder acquisition results and code review for 1 December 2026

The main result was sustained acquisition at **about one second per tile**, with two native TIFFs saved per field. The 10× scan completed 160 fields at **1.037 s/tile** and the 20× scan completed 551 fields at **1.024 s/tile**, measured between saved pairs within scan attempts. The small matched move benchmark dropped from **1.67 to 1.03 s per field** with coordinated XYZ and next-frame capture, about 38% less time per field. This regime carried over from a short timing test to two full-chip scans.

The optical findings set the conditions for using that speed. At 20× the second saved frame substantially outscored the first on 36% of the raster. The new early-frame discard policy still needs a measured full-scan cadence and quality check. At 5× a valid fit on substrate texture put flake boundaries about 34 µm out of focus at two checked fields.

The archive now stores the acquired pixels as verified lossless PNGs. Each replacement preserves the original TIFF metadata and supports byte-for-byte reconstruction. The conversion index and original manifest backups are under `PNG_CONVERSION` in the dated archive.

![5× texture focus and paired raster quality](focus_and_raster_quality.png)

## What the acquisitions established

| Acquisition | Verified result |
|---|---|
| 50× near-edge plane | The first three coarse attempts rejected irregular, competing or weak edge transitions. The three coarse substrate-strip sweeps recovered usable seeds, then all 12 fine paired strip stacks qualified, three per side. The fitted slope is +0.037 µm/mm in Tango X and −1.064 µm/mm in Y. The edge heights span 12.29 µm. Residual RMS is 0.37 µm, the largest residual is 1.02 µm and maximum leave-one-out error is 1.40 µm. The fitted surface describes this mounting's near-edge substrate. |
| 5× chip survey | The initial 35-field raster used a transfer based on the 610.89 µm texture peak. At two separate flake fields, visual comparisons preferred 640.0 and 636.6 µm over the predictions of 606.15 and 602.75 µm. The second field tested the +33.85 µm correction with four sampled heights. The corrected raster kept the slopes, covered 35 fields from 634.75 to 644.90 µm and retained all 70 originals. Interior checks were limited to the two fields. |
| 10× chip survey | All 160 fields and 320 originals are present, at 30 ms exposure. Mean within-attempt frame-pair interval was 1.037 s. Summed attempt time was 177.6 s. The separate fine RGB focus sweep had endpoint maxima across all three channels. |
| 20× chip survey | All 551 fields and 1,102 originals are present, at 16 ms. Mean within-attempt frame-pair interval was 1.024 s. The attempts totalled 580.2 s, and elapsed time from the first start to the last completion was 731.2 s including the recovery gap. In the independent blue-flake focus sweep, the sampled maximum was 626 µm in all three channels. |
| 50× blue flake | 622.30 µm was the visual choice for resolving internal and outer boundaries with limited halos. The whole-ROI red and green scores were highest at the upper endpoint of the fine stack, 622.90 µm. Blue was highest at 622.60 µm. The score and the visual boundary criterion give different focus choices. |

Both high-magnification raster manifests record actual Z matching commanded Z at every saved tile. For the 20× recovery, both native TIFF descriptions match the restored metadata and frame events for tile 370. The restored record lacks the normal tile timing fields. Logged frame receipt times allow the within-attempt interval analysis to include the saved pair without inventing timing fields.

The fixed-Z dither reduced held-out overlap mismatch from 1.01% to 0.40%. The corrected 5× mosaic's overlap-derived correction reduced it from 2.97% to 0.61%. The repeated center in the dither changed by at most about 0.04 DN in mean RGB. These results validate an illumination correction for these saved images. [Plane, focus and flat-field data](analysis.json)

## First-frame quality and known limits

The archive scores cover all 711 pairs. Thirty raw pairs sampled across the score distribution reproduced their archived sharpness scores and selected frame. In the worst sampled 20× field, tile 230, the second frame scored 15.4 times higher. Its full-resolution X-gradient energy increased by 23.5 times and Y-gradient energy by 7.6 times. The direction of this effect and its prevalence on X moves are consistent with the horizontal smear seen in the provisional first-frame stitch.

| Survey | Second frame at least 20% ahead | Within-row moves | Row transitions |
|---|---:|---:|---:|
| 10× | 21/160 | 20/143 | 0/15 |
| 20× | 198/551 | 196/492 | 1/56 |

No first frame exceeded its pair by 20% in either survey. At 20×, 198 of 494 fields approached with changing X passed the 20% threshold and zero of 57 fields with essentially unchanged X did. Visit location and acquisition attempt covary with these groups, and the score is sensitive to field texture. The pattern establishes a quality risk, while the paired image clock and position records cannot determine exposure start or the physical source of blur. The median gap between the two frame receipts was 62 ms. The saved survey plans use the next-frame policy from before the later early-frame discard change. [All raster pairs](raster_pair_audit.csv) · [Raw pixel checks](raw_pair_pixel_checks.csv)

## Code changes worth testing

1. **Qualify the exact capture policy on ordinary raster legs.** The current coordinated planner sets `skip_early_frame` for newly generated plans. Test the new policy on the same textured sites with the tested move envelope, include both X directions and row transitions, and compare the saved pairs with a guarded reference at the same XY and Z. Record motion completion, frame receipts, SDK frame identifiers, which frame was discarded and frame-by-frame optical quality. Log these alongside the following full pose readback. The representative pilot should gate image quality as well as timing. The 20× pilot archive already contains seven of twelve fields with a 20% or larger second-frame advantage. [Raster capture path](../../../flakefinder/workflows/predicted_raster.py#L615) · [Frame pose association](../../../flakefinder/workflows/recover_scan.py#L165)
2. **Qualify transfer offsets on the feature the raster is supposed to resolve.** Store the plane slopes and current-mounting per-objective focus anchor separately. Require a bracketed same-feature check and an independent field before accepting an automatically transferred intercept. Keep a manual evidence path where full-ROI scores and visible boundary focus disagree. Today's 5× fit passed its curve checks, and the two independent flake comparisons both required a shift of +33.85 µm. That value is evidence for this scan. [Raster planning](../../../flakefinder/workflows/predicted_raster.py#L140)
3. **Make completed image pairs individually recoverable.** The current bounded Windows replacement retry is already in place. The run loop also rewrites the growing aggregate journal before and after each tile. Make the pair plus its per-tile record a recoverable commit and regenerate the summary from a contiguous verified prefix after interruption. At resume, reconcile file pairs against the approved plan, frame IDs, poses and acquisition events. A missing or ambiguous pair needs review before movement resumes. Tile 370 shows the evidence available for that reconciliation. [Raster progress and resume](../../../flakefinder/workflows/predicted_raster.py#L531) · [Atomic write and retry](../../../Nikon_test/calibration/images.py#L107)
4. **Review coordinated abort separately.** The concurrent failure path explicitly aborts Nikon Z. Review how Tango XY should be stopped and verified if either controller fails while the other can still move, using mocked faults and an approved controller test before changing the live motion path. [Raster runner](../../../flakefinder/workflows/predicted_raster.py)

## Native maps, registration and color

The saved sharper 10× and 20× previews are 2657 × 3071 and 2623 × 3071 pixels, respectively. Their source fields are 2880 × 2048 RGB24. Before overlap registration, the 20× stage-aligned raster at the recorded 0.238 µm/pixel pitch spans about 40,934 × 47,431 pixels. The archived 20× pairs occupy 8.06 GB as verified reversible PNGs, down from 19.50 GB of original TIFFs. The same 10× comparison is 2.31 GB versus 5.66 GB.

| Survey | Held-out texture matches | Median XY mismatch, stage → registered | Max XY mismatch, stage → registered | Held-out quiet-overlap RGB mismatch |
|---|---:|---:|---:|---:|
| 5× flake-focused | 20 | 39.40 → 2.64 µm | 54.48 → 5.85 µm | 2.97% → 0.62% |
| 10× | 104 | 13.68 → 2.21 µm | 20.05 → 5.80 µm | 2.50% → 0.54% |
| 20× | 406 | 9.89 → 3.96 µm | 16.05 → 17.15 µm | 2.56% → 0.52% |

Relative XY registration improves typical seams. The 20× worst held-out seam still needs review. The fitted 10× and 20× center corrections have median magnitudes of 53.45 and 54.48 µm. A smooth affine spatial trend explains most of those corrections, leaving 1.19 and 3.19 µm RMS departures, respectively. Revisited targets or independent metrology would be needed to separate calibration errors from temporal drift. The 20× quiet-overlap red, green and blue mismatches after correction are 0.50%, 0.35% and 0.72%. The one gain shared across channels preserves their ratios before display quantization. These overlap checks assess same-objective shading in this imaging profile.

The registered 20× grid is 41,319 × 48,397 pixels with 98.12% coverage. In the dated archive, `FlakeFinder_2026-12-01_native-maps/20x-map` contains 1,953 native PNG blocks (2.66 GB combined) and a single full-size PNG (2.83 GB). The single image passed chunk checksum verification and pixel comparisons with the native blocks. For color analysis, the map's source index and `source-crop` provide the exact unwarped camera pixels. The archived 512 × 512 example matched its original array pixel for pixel. Use a nearby bare substrate at the same objective and profile, retain the original camera clipping mask and evaluate sharpness on the feature of interest. The corrected floating-point crop preserves values above 255 for analysis. The focus plane alone cannot establish flake focus throughout the map.

The last-frame receipt cadence across attempts was 1.037 s at 10× (median 1.093 s, p95 1.219 s) and 1.024 s at 20× (median 0.984 s, p95 1.282 s). On 20× the median coordinated motion was 0.531 s and the following frame/pose stage was 0.390 s. The median background storage task was 0.078 s. It overlaps other work. Use receipt intervals for rate and the component medians to locate the bottleneck.

The experimental pair screen took about 11 ms per full-resolution pair on this analysis PC. In a reproducible 30-pair sample per objective it flagged 3 at 10× and 10 at 20×, matching the archived 20% sharpness-disagreement decisions for those samples. A third stationary frame was unavailable in the archive. The third-frame acquisition and averaging workflow was exercised with mocked hardware and remains a supervised pilot option. [PowerShell workflow](../../../MONDAY_LAB_RUNBOOK.md#build-a-color-analysis-map-offline)

The [edge-plane figure](focus-plane-reviewed/focus-plane.png) uses the 12 fitted 50× edge anchors. Stems and color encode the signed vertical residuals. The display exaggerates Z by 386× while retaining actual height ticks. Anchor MAE is 0.27 µm, RMSE 0.37 µm and maximum 1.02 µm. The two 5× flake checks belong to the separate objective transfer review.
