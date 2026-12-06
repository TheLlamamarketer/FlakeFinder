# Evidence for the Friday calibration

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Reviewed on Hematite through 25 November. The checkout contains the 24–25 November reports and maps, earlier original event journals including the 20 November grid archive, timing replay records from 23 November, and processed dense-stack tables. The 24–25 November acquisition directories are local to BOLOTIN18 and were unavailable here. The numbers below that depend on those runs are report-derived. Preserve their original journal and image paths in the Friday record.

## Sample-wide focus and drift

| Evidence | Inference |
| --- | --- |
| On 20 November, a three-corner plane fit exactly and predicted the independent center 0.310 µm too high. The bottom-left sweep had a boundary maximum. An earlier local patch was approximately 0.293 µm below the wide plane. | The center provides an independent error. Three fitted corners provide zero residual degrees of freedom. The earlier patch and later plane confound time and location. [20 November wide plane](2026-11-20_SAMPLE_WIDE_PLANE.md) |
| On 23 November, the repeated fixed cross shifted −0.034 µm in 161 s by pair-average Z. Six fits spanned 0.057 µm, with 0.058–0.126 µm heuristic uncertainties. The four-corner wide fit placed an earlier center patch 0.893–0.933 µm below the plane. The independent center of that wide run was interrupted by a Tango readback fault. | Short-term fixed-field repeatability was good in the earlier setup. It leaves a larger time offset or spatial departure in the wide test unresolved. [Fixed cross](2026-11-23_FIXED_CROSS_DRIFT.md), [wide-area test](2026-11-23_WIDE_AREA_FOCUS.md) |
| On 24 November whole-row local holdouts gave 0.105 µm RMS for a plane and 0.110 µm for a quadratic. On 25 November an independent local ten-anchor validation gave 71/71 at ≥90% LoG and 99.9% median. | Use a plane as the local baseline. These results cover a local grid. [24 November grid](2026-11-24_STRIDE_ONE_GRID.md), [25 November 9×9 and wide area](2026-11-25_UNATTENDED_RESULTS.md) |
| On 25 November four wider 2×2 corners had 0.002 µm fitted RMS. An independently measured earlier center was 0.131 µm below the forward plane. The frozen quadrant and combined models returned 5/8 and 7/8 holdout images at ≥90% LoG. | The fitted residuals measure corner agreement. The center and held-out captures measure transfer. Different run times and approaches remain relevant. [Wider 2×2](2026-11-25_WIDE_2X2.md), [wide-area follow-up](2026-11-25_UNATTENDED_RESULTS.md) |
| Final rechecks at inside_01, 02, 04 and 10 had predicted-minus-measured Z of +0.341, +0.456, +0.461 and +0.582 µm. Mean +0.460 µm, median +0.4585 µm and range 0.241 µm. Subtracting the mean leaves −0.119, −0.004, +0.001 and +0.122 µm. Three original predicted images were below 90% LoG. | A common offset is compatible with these data. Post-hoc centering uses the four outcome measurements and supplies zero independent accuracy checks. The sites were selected and share one frozen plane, so the four signs cannot establish a temporal trend. Spatial departures, focus-fit variation and a common temporal or session shift are all plausible. [Final rechecks](2026-11-25_FINAL_RECHECK.md) |

On BOLOTIN18, compare the frozen wide-plane fit and anchor timestamps, the first fixed-Z pair and reference stack by cross ID, actual XY/R, sweep direction, camera profile and controller events. Compare matching mounts and settings. If a same-cross series fails to span the anchor and recheck times, record that the two effects remain confounded. A correlation of residual with route time includes the effect of changing position.

Friday's same-cross repeats estimate common change independently of the held-out positions. A large reference shift with improvement under causal correction supports a temporal component. Persistent location-linked residuals, or better causal and optical performance of interpolation on the same held-out crosses, support spatial structure. Both can occur. A result that uses the next reference is diagnostic. Deployment uses the most recent verified reference and the actual predicted-Z pairs.

## 5× brightness and optical settings

The 5× 8 ms wide sweep reported the same initial/final XY and Z, and at 677.5 µm reported 26.97 DN forward and 14.46 DN reverse, a **46.4%** relative reduction. The narrow repeat at that height gave 26.96/26.97 DN. The darkening was isolated in the reported sweeps. Possible causes include illumination or optical-path changes, acquisition transients, or a shifted ROI. [5× follow-up](2026-11-25_5X_FOLLOWUP.md)

Compare the original frames and packed metadata at that Z and adjacent heights. Check whether the darkening covers the full field and off-cross neutral regions, whether RGB scales together, whether consecutive frames agree, and whether gain, exposure mode, WB, processing or timing changes. Use Friday's 5× calibration stack for the same comparison. The targeted stationary repeat adds a same-field check if the mechanism stays unresolved.

The 24 November 50× run used WB 272/100/174 and the 25 November run used 324/100/79. The 25 November stationary p99 RGB values were 14/14/14 at 5 ms, 27/27/26 at 10 ms and 131/133/129 at 60 ms. They show an increasing response in that field. Use stable neutral-ROI means and repeat noise to assess linearity and usable range. Starting exposures were 8, 12, 20 and 60 ms for 5×, 10×, 20× and 50×. The first 20× capture at 60 ms was too bright. [24 November settings](2026-11-24_TWO_FRAME_LAB.md), [25 November exposure](2026-11-25_FINAL_RECHECK.md), [objective measurements](2026-11-25_QUICK_OBJECTIVES.md)

## Objective and controller sources

| Slot | Recorded in NIS cross metadata | NA | Nominal Nikon WD | Archived code | Archived focus value |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | TU Plan Fluor EPI 5× | 0.15 | 23.5 mm | 157 | 728.00 |
| 2 | TU Plan Fluor EPI 10× | 0.30 | 17.3 mm current table, 17.5 mm LV-N brochure | 158 | 718.00 |
| 3 | TU Plan EPI ELWD 20× | 0.40 | 19.0 mm | 167 | 719.00 |
| 4 | TU Plan EPI ELWD 50× | 0.60 | 11.0 mm | 168 | 718.00 |
| 5 | TU Plan Fluor BD 100× | 0.90 | 1.0 mm | 178 | 715.00 |

Nikon's current 10× objective table gives 17.3 mm. Nikon's LV-N brochure gives 17.5 mm. Record the physical barrel label, part number and slot to identify the applicable specification for the installed lens. The archived codes and historical NIS labels provide cross-checks. [Nikon objective table](https://industry.nikon.com/en-aom/products/industrial-microscopy/industrial-microscopes/microscope-components/objectives-lenses/), [Nikon LV-N brochure](https://industry.nikon.com/en-gb/wp-content/uploads/sites/6/2026/04/eclipse-lv-n-en.pdf)

The archived XML records safety lock ON, ALF ON, upper limitation 19000.00 and lower limitation −1000.00. The LV-ECON-E manual pp. 35–36 describes parfocal correction, objective-dependent preset illumination and aperture, the optional low-to-short-WD switch restriction, configurable focus travel limits, and the hardware-button direction (+ farther from the specimen). The manual leaves the archived compensation encoding and its mapping to installed COM command counts unspecified. The archived ConfigObj.txt has five 8500 values with unspecified encoding. On Friday read the live LVSetup fields, record their labels and units, and compare them with the exported XML and COM readback. Base physical limits on verified clearance with any ambiguous limit recorded separately. Archived LVSetup export (`hardware_reference/glovebox/ECON.xml`, [archive manifest](../../inventory/archive.csv)), [LV-ECON-E manual text](../../labview_analysis/manual_text/04_Microscope%20controller%20manual,%20LV-ECON-E.txt), [lab controller inventory](../../labview_analysis/01_inventory.md)

The working COM contract is Position in µm and MoveRelative in 20 counts/µm. The sign of readback versus actual clearance on the installed geometry is a separate observation. A one-count command that changed Position by 0.05 µm establishes controller-reported displacement. Independent specimen-clearance metrology remains open.
