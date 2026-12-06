# Flake chip edge plane and 5× mosaic · 1 December 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The 50× run measured three sites per edge on the remounted chip. At each site, a two-frame stack sampled the substrate strip just inside the physical rim. All 12 focus fits qualified. Measured heights span 12.29 µm. Plane residuals have a mean absolute error of 0.27 µm, RMS of 0.37 µm and maximum of 1.02 µm. The largest leave-one-out error is 1.40 µm. These measurements describe the near-edge substrate and give the slopes used on the 5× raster.

The first 35-field raster used a 5× focus offset measured on a textured substrate patch. Visually comparing the same flake outlines at two separate locations supported 640.0 and 636.6 µm over the initial predictions of 606.15 and 602.75 µm. The repeat kept the edge-plane slopes and used a 33.85 µm offset increase, giving tile heights from 634.75 to 644.90 µm. It completed all 35 fields and saved 70 original TIFFs. The registered, illumination-corrected PNG was rendered afterward. Median pair writing took 16 ms. The two acquisition attempts took 99.8 s combined, including setup and finalization.

| Motion and frame selection | Median seconds per field |
| --- | ---: |
| Separate X, Y and Z with frame guard | 1.67 |
| Tango XY vector, then Z with frame guard | 1.51 |
| Tango XY vector and Nikon Z concurrently with frame guard | 1.34 |
| Concurrent XYZ and next two frames after position verification | 1.03 |

Each method used six transitions over 0.20 mm in both XY axes and 0.60 µm in Z. The two-frame image comparison supported immediate capture at these endpoints. Full-field raster timing used the existing guarded motion, with median XY, Z and frame-selection components of 0.92, 0.97 and 0.64 s. The coordinated result applies to the tested small moves.

A separate fixed-Z 3 × 3 dither plus a repeated center used 0.20 mm shifts. Its fitted flat field reduced held-out overlap mismatch from 1.01% to 0.40%. The final mosaic used a flat field estimated from its own overlaps, where the independent mismatch fell from 2.97% to 0.61%.

Source and review files are under `C:/src/flakefinder/tuesday-edge-20261201` on BOLOTIN18. Key outputs are `plane-review/edge-plane.json`, `plane-review/heights.csv`, `flake-focus-check/606-vs-640-flakes.png`, `flake-focus-holdout/holdout-comparison.png`, `flake-mosaic5/run.json`, `flake-mosaic5-review/illumination-corrected/mosaic.png`, `coordinated-timing/comparison.json` and `flatfield-dither/dither-report.json`. The original focus choice remains in `mosaic5`.

## 10x and 20x full-chip follow-up

The marked blue flake was identified in the 5x mosaic near reference X 44.01 mm and Y 29.56 mm. The 10x observation confirmed the individual flake shape, and the 50x stack re-centered it at X 44.026 mm, Y 29.519 mm. Inspection of the matched images favored Z 622.30 um for clear internal and outer boundaries with limited halos. Both original TIFFs are in blue-flake-followup/50x-fine/04. The cropped preview averages those two frames.

| Objective | Fields | TIFF originals | Exposure | Mean interval within scan attempts | Total attempt time |
| --- | ---: | ---: | ---: | ---: | ---: |
| 10x | 160 | 320 | 30 ms | 1.04 s | 178 s |
| 20x | 551 | 1102 | 16 ms | 1.02 s | 580 s |

At 10x the initial 12 ms exposure was dark. At 30 ms the blue-flake field had a median intensity of 81 DN and red clipping of 0.075%. The 20x exposure check at 16 ms gave a median of 123 DN and 0.956% red clipping. The 20x RGB focus sweep bracketed focus at 626 um. Both mosaics used the slopes of the 50x edge plane with separately anchored objective offsets.

Both scans used simultaneous bounded XY and Nikon Z motion, stable readback before immediate two-frame capture, and background writes of uncompressed original TIFFs. The first positioning move was sequential. Small independent tests bracketed immediate within-pair displacement at about 0.08 pixels at 10x and 0.14 pixels at 20x. Revisited fields also showed subpixel-to-pixel placement shifts relative to the first guarded capture. This mode is the default for new supervised 10x and 20x TIFF raster plans that meet the tested move and exposure limits. The existing acquisition viewer provides Pause and Stop run controls.

The 20x scan paused on a Windows journal replacement error after 369 fields. Tile 370 had both TIFF originals. Frame numbers, SDK timestamps, event poses and independent live readback agreed, so the pair was restored to the journal. Capture resumed at field 371 and completed every field. The recorded cadence excludes the recovery gap. A bounded retry now handles transient Windows journal replacement locks.

The 10x and 20x products and timing manifests are in blue-flake-followup under the local run root. The full-chip mosaic PNGs are overview renderings. Each original TIFF retains the native sensor pixels.

The first-frame stitched 20x preview showed horizontal streaking around the central flakes. Offline review of every saved pair found a second-frame sharpness score at least 20% higher for 21 of 160 tiles at 10x and 198 of 551 at 20x. The pair-reviewed mosaics select the second frame unless the first scores at least 20% higher. The 20x central streaks cleared in the reviewed stitch. The pair-selection JSON records both scores and chosen image per tile. The new coordinated default discards one early frame before taking the two saved frames. The whole-chip rate with that extra discarded frame has yet to be measured.
