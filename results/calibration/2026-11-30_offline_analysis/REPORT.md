# FlakeFinder autofocus and optical calibration on 30 November 2026

The 50× filter sequence is suitable for studying how the focus estimator responds to wavelength and spatial scale. Use the dominant channel and σ=1.25 px as a starting point for replaying this sequence. It is the smallest tested sigma that yielded an accepted fit in 12 of 15 filtered acquisitions. Chip A's upward whole-strip grayscale LoG at σ=1 px gave the closest agreement with independently refocused crosses among the tested edge-plane recipes. The exfoliated flake showed a substantially larger dependence on sigma at 10× than at 50×.

![Accepted dominant-channel peaks for one acquisition per wavelength](wavelength_sigma_selected_matrix.png)

## Wavelength and focus scale

The selected matrix uses one acquisition per wavelength from 440 to 620 nm. Selection favors the acquisition with the most accepted dominant-channel fits. Ties favor the acquisition whose closest fitted peak has the greatest distance from a sweep endpoint. Blank cells have no accepted fit. The side panel fixes σ at 1.25 px, the smallest tested sigma with an accepted fit at all ten wavelengths after selection. [Selected matrix PDF](wavelength_sigma_selected_matrix.pdf) · [Selected values and run identifiers](wavelength_sigma_selected_values.csv)

The full comparison includes 15 filtered acquisitions and two unfiltered references, with a separate row for each acquisition. The dominant sensor channel is blue at 440–480 nm, green at 500–580 nm and red at 600–620 nm. Accepted cells report the fitted peak in measured Nikon Z. Cells marked E or R report the measured height with the largest sampled score when the maximum was at an endpoint or the fit failed another check. Each run's measured Z grid is visible in the curves on pages 2–4 of the full comparison PDF. The counts below refer to all filtered acquisitions. [Full matrix and curves](wavelength_sigma_focus_matrix.pdf) · [All channel values](spectral_matrix_values.csv)

Run `164821161` used the **560 nm** filter. The operator confirmed that the 580 nm text was a typo. The active journal now records 560 nm, with the original retained as `stack.before-wavelength-correction.json`. The separate 580 nm acquisition `165217248` retains its 580 nm label. [Run-specific correction](../../../flakefinder/optics/wavelength_corrections.json)

| LoG sigma in pixels | 0.75 | 1 | 1.25 | 1.5 | 1.75 | 2 |
|---|---:|---:|---:|---:|---:|---:|
| Dominant-channel accepted fits | 7/15 | 10/15 | 12/15 | 12/15 | 12/15 | 12/15 |
| Grayscale accepted fits | 6/15 | 9/15 | 10/15 | 11/15 | 12/15 | 12/15 |

- The first 460, 540 and 620 nm acquisitions peaked at the lower sweep endpoint at every tested sigma in both displayed panels from σ=1 upward. Lower-starting repeats recovered dominant-channel peaks at all three wavelengths at σ=1.25. Changing sigma also recovered the 480 nm blue fit, which was flat at σ=1.
- Peak Z moved substantially with sigma in some accepted curves. The 520 nm green peak moved from **645.61 to 646.42 µm** from σ=0.75 to 2. At 460 nm on the lower-starting repeat, grayscale σ=1 fitted **642.52 µm**, while dominant blue σ=1.25–2 fitted **645.21–645.25 µm** and grayscale σ=1.5–2 agreed with the blue branch to within 0.03 µm. A fit that passes the curve checks can still select a different optical feature.
- At σ=1 the accepted dominant-channel peaks span about **1.22 µm**, from 644.84 µm at 620 nm to 646.05 µm at 440 nm. Repeats at the same nominal wavelength differ by **0.42 µm at 440 nm** and **0.45 µm at 600 nm**. The acquisition brackets, time, exposure and gain differ across the series. Filtered runs used 300 or 950 ms and gain codes 200 or 800, with unity white balance. An absolute chromatic focus correction would require separating these sources of variation.
- At 60 ms in the unfiltered comparison, changing white balance from **100/100/100** to **323/100/81** coincided with a **0.049 µm** rise in the grayscale σ=1 peak and a **33%** rise in its peak score. The green σ=2 peak shifted by **0.424 µm**. The two series were sequential, so these changes describe the observed comparison, including any drift.

## Gold crosses and chip-edge focus

The 50× fast stack retained 52 individual 512×512 crops across two directions at 13 heights with matched commanded and measured Z, from 650.05 to 652.45 µm at 0.20 µm. It used 60 ms, gain 200 and white balance 322/100/79. At grayscale σ=1 the upward and downward peaks differed by **0.095 µm**. The incomplete settled reference gives differences from the fast result of **0.029 µm upward and 0.036 µm downward** at the same sigma. The forward fast peak moves **0.31 µm** across σ=0.75–2, larger than either fast-versus-settled difference. Use the 23 November dense TIFF sweep for the far-defocus response. [Stack inventory](stack_inventory.csv) · [All peak fits](all_stack_sigma_fits.csv)

The frozen edge plane used eight sites, two per side. Edge-fit leave-one-out error reached **0.402 µm**. On the seven measurable independent crosses, the archived plane predicted continuous Z to **0.145 µm MAE** and **0.302 µm worst error**. Comparing the physical capture command to the fitted cross instead gives **0.153 µm MAE** and **0.317 µm worst error**. The image replay reproduced all seven archived sharpness ratios. Six of nine attempted crossings passed both the 0.40 µm error and 90% retained-LoG gates. Cross 10 retained 88.8% sharpness and two sites had no unique landing. These are separate crosses on Chip A. The Chip B folder contains no acquisitions. [Validation replay](analysis.json)

The corrected wide stacks at the top and bottom chip edges cover 7.20 µm at 0.20 µm increments with two individual exposures per height. Replaying a fixed perpendicular profile gave blue-channel 20–80% minimum widths of **2.50 px at top 2** and **2.74 px at bottom 2**. These minima sit 0.11 and 0.02 µm below their whole-strip LoG peaks. The same eight edge sites support a direct comparison of plane inputs. The measured crosses were held fixed, with no cross-derived intercept correction.

| Edge-plane height recipe | Cross MAE (µm) | Mean measured minus predicted (µm) | Within 0.40 µm |
|---|---:|---:|---:|
| Whole-strip LoG σ=1 | 0.145 | −0.029 | 7/7 |
| Grayscale 20–80% width minimum | 0.163 | +0.109 | 6/7 |
| Blue 20–80% width minimum | 0.216 | +0.213 | 6/7 |

The blue width plane had similar slopes to LoG and predicted a lower average focal surface. The comparison uses the narrowest sampled width in each usable curve. The apparent width is a property of the recorded edge profile, including its material transition, fringes and sampling. [Plane comparison](monday_edge_plane_comparison.csv) · [Widths by height](chip_edge_widths.csv) · [Optical diagnostics](optical_diagnostics.png)

## Exfoliated sample and imaging stability

The paired stack on the operator-labelled flake gives a bracketed peak at every tested grayscale sigma at **50× and 20×**. Over σ=0.75–2 the peak moves from **620.62 to 620.91 µm** at 50× and **623.13 to 623.93 µm** at 20×. The two 10× ranges yield some accepted interior peaks in the new replay. The same lower sweep gives **628.90, 630.11 and 631.48 µm** at σ=0.75, 1 and 1.25. The upper sweep gives **633.81, 638.33 and 642.15 µm** at σ=1.25, 1.5 and 1.75. The two σ=1.25 estimates disagree by **2.33 µm**. At 5× no grayscale sigma yielded an accepted fit. The 10× three-field focus checks at σ=1 also had limited transfer, with no accepted peaks on the first pass and one on the recheck near 638.40 µm. That point retained 95.4% sharpness at the predicted height despite a **1.60 µm** fitted-height error. The 54-field 5× overview uses one verified readback of 661.85 µm for all fields. [Flake sigma plot](flake_focus_by_sigma.png) · [Raster index](raster_tiles.csv)

The 50× and 10× stationary bursts each retained 64 full RGB frames. At 50× the single-frame R/G/B noise was **2.10/1.91/1.75 DN**, falling to **1.48/1.35/1.24 DN** for two-frame means and **0.74/0.68/0.62 DN** for eight-frame means. The burst records leave numeric Z blank. The separate 10× sample stability checks each ran for 25 minutes, logging 5,313 and 5,307 observations with 46 full images per run. Blue ranged over **8.71% and 7.48%** within the two checks. All three channel means rose from first to last in the first check and fell in the last check. This brightness variation matters for comparing long scans even when adjacent-frame noise falls with averaging. [Noise replay](analysis.json) · [Sample intensity over time](sample_intensity_stability.png) · [Stability and cadence metadata](stability_and_cadence.json)

## Capture, disk and scan time

The 16-field 5× test progressed from **2.578 s/field** with PNG and the pinned capture guard to **2.297 s/field** with TIFF and the pinned guard and **1.992 s/field** with TIFF and the next-frame guard. The TIFF comparison reduced median storage time from 469 to 16 ms. The next-frame comparison reduced median capture time from 680 to 375 ms. All 16 next-frame fields retained at least 97.6% of the baseline LoG score. The acquisition-overlap trial was slower in this test at **2.855 s/field**. At the camera alone, 39.3 and 60 ms delivered about **14.98 frames/s** without skipped frame numbers. At 20 ms delivery rose to **16.37 frames/s** with 1,631 skipped frame numbers in the corresponding block. [Raster timing breakdown](raster_timing_breakdown.csv) · [Camera cadence](stability_and_cadence.json)

The 10× Chip A mosaic acquired **204 fields** in **523.8 s of active acquisition**, about **2.57 s/field**. The registered mosaic reports 98.4% coverage of its output grid. Each field used the edge plane and measured objective offset, with no independently refocused mosaic tiles. The archive retains the **408 full-field originals**. TIFF acquisition and subsequent verified PNG conversion preserve the individual exposures for later replay. [Raster index](raster_tiles.csv) · [Mosaic evidence](analysis.json)

## Replay scope

The replay processed the 55 stack manifests with original frames, including a partial stationary run, and logged one empty failed stack separately. It generated **1,368 LoG curves and 25,056 measured-height scores**. It averaged original RGB pairs in float32, computed the LoG energy on the valid image interior and used the repository peak-fit rules. Sample maxima and fitted vertices are recorded separately. All 204 available archived spectral curves matched the new scores to within **9.5×10⁻⁷ relative error**, and their peak classifications matched. The remaining spectral curves are the additional individual RGB channels. The raster inventory covers 448 fields. Long-run stability uses its per-observation ROI statistics, since only selected full exposures are archived. [Measured-height scores](all_stack_sigma_scores.csv) · [Peak fits](all_stack_sigma_fits.csv) · [Replay scope and verification](sigma_replay_summary.json)
