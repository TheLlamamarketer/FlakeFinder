# 7 December 2026 lab data review

The attended tests ran on BOLOTIN18. This review used the exported copy on Hematite. Source paths below are relative to the 7 December folder. The original acquisition remains the record of what happened on the microscope.

## Findings checked against the data

| Experiment | Result | Interpretation |
|---|---|---|
| Capture and observer | The native 2880 x 2048 RGB24 capture and 12-frame burst recorded Linear code 80. The attended 20-frame capture paused after one frame and resumed in a second segment. | The service and stationary segmented pause worked on the instrument. Live disconnect/reconnect was outside this test. |
| Aperture | The 50x BF property write reached 1.6 mm, then the documented sequence reached 8.5, 1.2 and 1.6 mm with stable sampled pose and interlock. One earlier A.S. close press left the aperture at 1.6 mm; a second returned it to 1.2 mm. Fixed-profile cross ROI green rose from 51.72 DN at 1.2 mm to 95.99 DN at 1.6 mm and returned to 52.69 DN. | Aperture is physically controllable on this setup. Image response changes substantially, so match aperture when comparing quantitative fields. |
| 100x BD switch | The attended Nikon ApplyPresets test changed BF to DF, cassette 1 to 2 and aperture 1.2 to 8.5 mm. The reported settled Z remained 622.55 um. The later flake revisit separately fit BF at 638.518 um and DF at 638.032 um. | Distinguish discrete sampled readback from a continuous Z trace. The supplied flake BF and DF images used different gain and apertures, so image-level brightness comparison cannot isolate illumination mode. |
| Focus and storage | The fast 50x cross measured 400.5 ms median per height with two frames and accepted both fits. Its pair-averaged follow-up measured 400.6 ms and reached the upper boundary in the original window. A wider, approved adaptive run subsequently bracketed focus. | Pair-averaged TIFFs retain the two frame IDs. Original per-frame pixels and per-frame saturation cannot be reconstructed from their mean. |
| Initialization surface | The initial edge fit covered 97.42 mm^2. The fourth-side green-intensity recovery increased it to 108.31 mm^2, or 70.6% of the 153.43 mm^2 outline. The three recorded interior residuals were +0.363, +0.376 and +0.110 um (0.308 um RMS, 0.376 um maximum, 0.50 um limit). | The same three interior sites were reused to evaluate the expanded model. All residuals have the same sign. The hull and optical profile delimit interpolation. |
| Rotary sweep | The recorded 19-angle sweep plus return tracked the cross over a half turn. The same readback at return still differed by about 2.1 um in XY image position and -0.170 um in best focus. | The measured angular evidence applies to this mounting and route. The return difference includes any elapsed-time drift. |
| Signed defocus | The frozen cross model rejected four transfers at B/C and both probes roughly 10 um from focus. At the original site the near-focus result was consistent with an independent bracket. | Useful local experiment. Keep a bracket or independent verification for new fields and preserve rejected predictions. |

Primary evidence includes `optics/darkfield-test/df-command-100x.json`, `chip-initialization/fourth-side-intensity/surface-review.json`, `rotary-cross-live/angular-analysis.json`, `focus/signed-defocus/plus-minus-10um/result.json`, and `flake-0002-183320/progress.json`.

## What changed and where it failed

The microscope revision `585e5bd` added a guarded 50x BF aperture command, hostname-specific workspace settings, and wider raw rotary viewer bounds. The installed stage was tested over native readbacks 69 to 249 on this mounting. The wider viewer bounds are not a physical clearance envelope. The revision also enabled one bounded bidirectional recovery automatically when an approved envelope is supplied, made paired focus stacks store their average by default, and removed the explicit stationary stack flag. This review restores `stack --stationary` for an explicitly selected non-fast profile. The default continues to require the verified fast path before moving. The detached pilot and flake scripts in the export record further lab behavior such as preset switching and the fourth-side green signal.

- The broad Nikon accessory survey exited with native access violation `0xC0000005`. The targeted aperture and cassette reads through the working Z connection succeeded. The failing property or native call was not isolated.
- The first two detached flake attempts stopped on SDK exposure error `-4`. The third stopped before stack motion because continuous streaming was unavailable. The final successful mosaic used **125 ms** on all nine tiles, although the exported batch script contains a **40 ms** request for this mosaic. Delivered TIFF metadata and the acquisition layout are the record for this run.
- Initial chip navigation also had an import failure. The completed 14-minute pilot lacked timing breakdowns by optics, XY and focus. The fixed red-minus-blue polarity rejected a visible edge. The green-intensity follow-up recovered one candidate, and two earlier right-side heights remained outliers despite acceptable local focus.

## Rebuilt 50x flake mosaic

The original 3 x 3 preview used a fresh 5x matrix divided by ten as final 50x geometry, with hard nearest-field seams. Across the nine delivered tiles, Linear code 80, 125 ms and gain 100 matched. Whole-frame RGB clipping ranged from 0.008% to 0.694% of channel samples. The original placement was off by 20.8 to 54.8 native pixels on the 12 corroborated neighboring overlaps.

The offline repair uses the nominal matrix as a matching seed, fits a single local transform to matched translations and checks each overlap while leaving it out of the fit. Median error fell from **39.1 to 3.2 native pixels** and p90 from **53.0 to 5.7**. The display mosaic feathers overlap seams while retaining the original exposure values in the source files. This is a local visual reconstruction. It does not refocus individual tiles, correct clipping or establish a calibration for other samples.

```powershell
.\ff.cmd mosaic-repair LAYOUT_JSON NOMINAL_MATRIX_JSON NEW_OUTPUT_DIR --nominal-scale 0.1
```

The 0.1 scale above is specific to the archived 5x seed used for this 50x grid. Use the actual objective transform where available. The tool writes a new mosaic only when the image-based alignment improves held-out overlap errors.
