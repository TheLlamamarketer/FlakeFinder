# Flake Chip A · offline follow-up

Acquired 2 December 2026. WSe₂ on 90 nm SiO₂/Si. A and C are operator-labelled monolayer and B is bilayer. The upper-edge autofocus workflow remains the first hardware priority. All work here used saved files.

## Original-field detection

The detector calculated native RGB contrast against an automatically fitted local background. It excluded clipped and camera-floor pixels. At 20× it applied the validated shared gain in floating point. At 50× it used a separate color reference with local background correction. Stitching supplied only display and map coordinates.

Five manually selected check patches were excluded from the fit in each of three real 20× fields. Median absolute RGB background residuals were 0.46 percentage point on quiet substrate, 0.67 on the flake-rich field and 3.00 at a contaminated rim. The worst rim check was 10.71 points. Rim checks can contain residue, so they bound the reliability of the detector in such fields.

The full 20× raster was processed, with 587 of 620 fields yielding a substrate model and 33 retained as insufficiently supported. About 3.317 billion ROI-valid native pixels were evaluated. The joint histogram contains 2.987 billion within the displayed ±16% range in each channel. All 99 50× fields yielded a local fit, with 579.6 million valid pixels. Overlap pixels can contribute more than once to the distributions.

| Method | 20× proposals | 50× proposals |
|---|---:|---:|
| Pixel-first RGB distance | 9 | 0 |
| Pixel-first covariance | 20 before deduplication, 10 after | 13 |
| Substrate-deviation regions classified by mean RGB | 13 | 4 |

The covariance detector retained eight 1L-like and two 2L-like candidates at 20×, and eight 1L-like and five 2L-like at 50×. Five 20× candidates and all 13 50× candidates are within 0.4 mm of the reference flake. These are candidate components. Overlap deduplication suppressed ten 20× components using proximity, area and RGB agreement across fields. Registration error can leave repeats or merge adjacent regions.

Both pixel models recognized the A, B and C patch centers at both magnifications. These sites informed the prototype and cannot establish independent accuracy. The region-first comparison groups the substrate excursion, which can merge adjacent terraces. Native contrast was computed before 4× block aggregation for segmentation. Minimum tested component area was 20 µm² at 20× and 5 µm² at 50×. The detailed objective directories retain the locations, areas, colors, unknowns, rejections and actual original-image candidate galleries. Most deviations were retained as unknown, especially around residue and complex features. Independent labelled flakes are needed to measure accuracy.

## White balance and spectra

The stationary 50× images were registered, with blockwise held-out regions and the entire terrace field excluded from training. Near-black or near-saturated values excluded 2.25% of image pixels. An additional spatial split left 164,776 training and 164,203 held-out samples outside the flake field. Median held-out red DN errors for gain, diagonal affine, full RGB affine and monotonic channel transforms were 15.85, 1.64, 1.27 and 1.46, respectively. Good generic pixel prediction did not transfer to layer contrast. Full RGB affine overpredicted B red contrast by 9.33 percentage points. Even the monotone model, which gave the best red terrace fit on average, predicted +2.03% for B versus −2.40% measured. Some target pixels lie below the fit's useful low-DN range. None of these two-condition models qualifies a common quantitative WB profile.

Spectral analysis compares matched interiors in all usable channels, retaining spatial and temporal pixel scatter and frame repeatability. At 50×, 600 nm red and 560 nm green gave the largest median-receipt-time-normalized separation among repeated conditions. Spatial CNR divided by square root of median frame receipt gap was 3.28 and 3.25 s⁻½, followed by 580 nm green at 2.82 s⁻½. These are descriptive rankings for the recorded RGB response. They omit filter handling and setup time. A single 300 ms 600 nm red frame is promising by the exposure-only proxy and has no repeat estimate. The two-exposure offset test is in the parent analysis.

The optical audit checked 90 Fresnel power-budget cases against an independent amplitude recursion, including oxide thicknesses of 85, 90 and 95 nm. The maximum absolute reflectance discrepancy was 3.61e−16. The audit verified the complex-index convention, energy balance and magnitude of the 90 nm reference calculation. The published optical constants and hypothetical pupil still do not reproduce the measured sign at several nominal filters. No fit was performed. Measured filter curves, actual pupil weighting and camera response remain unknown.

## Calibration and next tests

The reusable 20× shared 3×3 gain is in the parent flatfield-profile-20x directory. Its manifest verifies the camera settings, objective, declared illumination and gain file checksum. The independent quiet-substrate dither yielded 0.98% median brightness mismatch after correction versus 3.02% before. No new gain was fit.

The 20× and 50× actual-flake replay measured RGB LoG at two scales, terrace contrast, layer separability and a candidate boundary profile. All six fits per objective were unresolved by the five-point criterion. No selected profile gave a unique defensible 20–80% edge width. These short stacks cannot determine chromatic focus or provide a blur calibration.

Prepared lab entry points reuse the bounded focus collector for wider 20× and 50× stacks and selected 540, 560 and 600 nm stacks. The independent dither command records a 3×3 grid and repeated centers at 5×, 10× or 50× using supervised manual positioning and verified readbacks. The stationary camera workflow captures independent WB changes, exposure series and matched darks with repeat baselines. Scene 16 is Industrial Wafer/IC in the Nikon headers. Linear is SDK preset code 80 and still needs a physical delivered-frame check. No hardware experiments were run for this follow-up.

## Files

RESULTS.csv, CANDIDATES.csv, ACQUISITIONS.csv, analysis.json and figures.pdf are directly accessible. The detailed 20× and 50× maps, original-image candidate galleries, field audits, density histograms, classifications and unknowns are stored in the separate objective directories. The numerical ZIP duplicates the compact tables and includes per-region spectral noise and substrate validation exports.
