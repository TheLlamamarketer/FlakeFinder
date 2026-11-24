# Dense 50× Z stack analysis from 23 November 2026

**624.00 µm is the best sampled grayscale height for fine structural detail on this field.** LoG σ1, σ1.5, σ2, Tenengrad, both Brenner directions and first-gradient energy all select it. The new 0.25 µm mesh separates three effects that a coarse sweep could merge. The blue, red and green channel peaks fall at different heights. Larger LoG kernels favor broader structure at a different height. Within the narrow focus windows, alternate peaks can pass the fitter even when the broad sweep shows a higher peak elsewhere.

[Original RGB frames at 12 heights](image_montage.png) · [Grayscale comparisons](grayscale.png) · [Per-channel focus curves](rgb_focus.png) · [Colour and edge measurements](colour_and_edges.png) · [Sampling and noise replay](sampling_and_noise.png)

## What was measured

The Nikon DS-Fi3 archive has **125 full 2880 × 2048 RGB TIFFs** from one increasing-Z sweep at 50×, with manual 40 ms exposure and gain code 100. There are **33 measured heights from 620 to 628 µm at 0.25 µm**, with 1 µm sampling outside that interval through 600–700 µm. All logged readbacks match the targets. A separate pre-sweep TIFF was acquired at 624.00 µm. The follow-up processed the actual pixels of the dense stack, all **84 recorded repeat-sweep crops** from the fixed cross and all **348 crops** from the four outer-corner sweeps. Only the dense stack has the wide range and quarter-micron mesh needed to bracket the different channel peaks at one site.

The fixed cross ROI is (1252, 826, 384, 384) and the separate 12l mark ROI is (1655, 825, 500, 384) in sensor XYWH pixels. The replay also scores fixed strong-edge bands and their horizontal and vertical subsets, the full-sensor grayscale image, and a 256 × 256 background patch left of the cross. Edge masks use the strongest 4% of smoothed grayscale gradients in the 624 µm reference and expand them by approximately four pixels. The reference fixes every mask across Z. The scores share a 12 px interior margin, which is sufficient for the σ3 kernel. [ROI and mask placement](roi_masks.png) · [Frame metadata](frames.csv) · [Source acquisition report](../../../Nikon_test/reports/2026-11-23_DENSE_CROSS_Z_STACK.md)

## Grayscale methods and best focus

The table uses the 33 measured quarter-micron heights. Fitted heights use the mapper's local quadratic with up to five samples. Width is measured at half the peak’s **prominence within that interval**, using the local baseline. The three fit methods and the production acceptance flags are available for every curve. Width describes that curve and interval. An optical depth-of-field measurement would require a specified image-resolution criterion.

| Metric on the cross | Best sampled Z (µm) | Fitted cross Z (µm) | Fitted mark Z (µm) | Cross width at half prominence (µm) | Cross peak-to-trough / peak |
| --- | ---: | ---: | ---: | ---: | ---: |
| LoG σ1 | 624.00 | 623.920 | 623.953 | 1.87 | 77.1% |
| LoG σ1.5 | 624.00 | 623.972 | 624.005 | 2.06 | 84.0% |
| LoG σ2 | 624.00 | 624.061 | 624.097 | 3.21 | 79.3% |
| LoG σ3 | 625.75 | 625.751 | 625.789 | 3.13 | 60.1% |
| Tenengrad | 624.00 | 624.041 | 624.081 | 3.26 | 59.4% |
| Brenner X | 624.00 | 624.023 | 624.069 | 3.38 | 54.8% |
| Brenner Y | 624.00 | 624.047 | 624.081 | 3.12 | 60.4% |
| First-gradient energy | 624.00 | 624.018 | 624.056 | 3.17 | 53.0% |
| Laplacian variance | 623.75 | 623.863 | 623.934 | 1.64 | 26.3% |
| Modified Laplacian | 624.00 | 623.907 | 623.952 | 2.94 | 8.6% |
| Normalized variance | 626.75 | 626.811 | 626.884 | 1.30 | 19.0% |

**Fit choice is a small effect for the main fine-detail peak.** On the cross, the three-point, five-point and seven-point Gaussian estimates span 623.919–623.929 µm for σ1, 623.971–623.974 µm for σ1.5, and 624.049–624.072 µm for σ2. The difference between σ1 and σ2 five-point peaks is **0.141 µm**, several times their within-metric fit spread. The earlier clean fast-grid replay found a +0.160 µm median shift from σ1 to σ2. [Raw score series](scores.csv) · [Fits, widths and rejection flags](estimates.csv) · [20 November benchmark](../2026-11-20_autofocus/REPORT.md)

**ROI choice explains part of the σ3 shift.** Selecting only the sharp cross edges moves the σ3 fit from **625.751** to **624.573 µm**. Separate horizontal and vertical edge masks give **624.466** and **624.654 µm**. At σ1.5 those same edge masks give **623.980** and **623.931 µm**, and the combined edge-mask fit is **623.958 µm**. The 625.75 µm maximum reflects the larger spatial scale and how the crop weights the structure. The grayscale edge profiles and the other derivative scales provide independent checks on the 624 µm height.

**Weak and broad scores have distinct failure modes.** Modified Laplacian gains score variation from the edge mask, **8.6% → 43.3%** on the cross. Normalized variance moves from **626.811 to 625.306 µm** under the same mask and still favors a different height. On the full frame, LoG σ1.5 gives **624.006 µm** and LoG σ2 gives **624.102 µm**. Full-frame Laplacian variance misses the 8% variation requirement in the dense interval and passes only with the wide interval in this comparison. All 11 methods reject the isolated background patch over 620–628 µm. The bright cross and mark provide most of the useful structure in the full-frame result here. [Grayscale curves by crop and mask](grayscale.png)

**The broad tails and shoulders matter.** Cross LoG σ1.5 retains **3.6% and 3.4%** of peak at 600 and 700 µm, and **87.0% and 84.0%** at 623.50 and 624.50 µm. The σ2 curve retains **85.1% and 90.7%** at those half-micron offsets and has a higher-Z shoulder. Tenengrad still retains about **80%** of peak at 625.75 µm. σ3 has another local maximum near **621.75 µm**, in addition to its main crop maximum at 625.75 µm. Thus the shape of the score over several microns matters for a coarse-to-fine search even though the fine-detail peaks near 624 µm are consistent.

## RGB, chroma and edge profiles

The fits use the original recorded channels and all 33 dense-band heights. The final column gives the spread between the highest and lowest channel fits. LoG σ1.5 gives about **1.47 µm** spread on the cross and **1.44 µm** on the mark.

| Feature and metric | Blue (µm) | Red (µm) | Green (µm) | RGB spread (µm) |
| --- | ---: | ---: | ---: | ---: |
| Cross, LoG σ1 | 622.792 | 623.673 | 623.952 | 1.161 |
| Mark, LoG σ1 | 622.810 | 623.707 | 623.979 | 1.169 |
| Cross, LoG σ1.5 | 622.608 | 623.561 | 624.078 | 1.469 |
| Mark, LoG σ1.5 | 622.662 | 623.623 | 624.104 | 1.442 |
| Cross, LoG σ2 | 622.219 | 623.371 | 624.351 | 2.132 |
| Mark, LoG σ2 | 622.255 | 623.435 | 624.394 | 2.139 |

At σ1.5 red is **0.517 µm lower than green** on the cross and **0.480 µm lower** on the mark. The earlier nine-cross archive found a median **0.600 µm** red–green separation of the same sign. The new stack brackets a blue peak that was often outside the earlier fine windows. The cross and mark replicate the ordering within this field. They are neighboring shapes of the same coloured material in the same frame, so the measurement characterizes the target, optics and processing together.

- **A narrow sweep can return the wrong blue branch.** With only 623.25–624.75 µm, blue LoG σ1.5 hits the lower boundary on both features. Blue LoG σ2 instead passes the mapper with local peaks near **623.883** and **623.851 µm**, about **1.66 and 1.60 µm** above the higher-scoring blue peaks found in the broader interval. The same risk appears at a different end of the range for green Tenengrad. Its cross maximum is sampled at **625.75 µm** over 620–628 µm, versus **624.25 µm** inside the short window. The prior benchmark’s competing-peak rule rejects the broad green Tenengrad cross fit while the mapper returns a local vertex. Those different flags are recorded in the fit CSV.
- **Changing colour weights changes the focus criterion.** LoG σ1.5 on the signed R−G image fits **622.536 µm** on the cross and **622.573 µm** on the mark. Averaging red, green and blue score curves after scaling each to its own 620–628 µm peak gives **623.749 and 623.756 µm**. Both choices move the result relative to the clean grayscale fits of **623.972 and 624.005 µm**. At Z=624 the cross's raw σ1.5 energies are **2.195, 1.399 and 0.197** for R, G and B. Equal weighting explicitly amplifies the contribution of the weaker blue curve.
- **Direct edge profiles agree with the main ordering where the profile has a clear step.** The vertical and horizontal grayscale edges have their narrowest measured 10–90% rises at **624.00 µm**, **1.60 px** and **2.28 px**. The corresponding red widths reach minima at **623.50** and **623.75 µm**, **3.34 px** and **3.10 px**. The green and blue profiles have weak or sign-changing steps and multiple level crossings from the edge halos. Their 10–90% widths can jump between crossings. The raw profiles and score curves are more informative than a minimum width for those bands.
- **Apparent lateral shift varies with feature and defocus.** At 624 µm, gradient phase correlation gives R relative to G of **(+0.71, −0.02) px** on the cross with response 0.81, and **(+0.13, −0.13) px** on the mark with response 0.67. The blue responses are 0.27 and 0.23. These are image registration observations at two central regions. They give no single reliable shift to apply to the full sensor. [RGB focus curves](rgb_focus.png) · [Edge profiles](edge_profiles.csv) · [Width measurements](edge_widths.csv) · [Lateral estimates](channel_shift.csv) · [Earlier colour replay](../2026-11-20_session/NOISE_AND_COLOR.md)

## Actual contrast and intensity through focus

The colour analysis compares a reference-defined eroded material core with a nearby background ring. The cross mask contains 11,049 material pixels and 24,537 background pixels. The mark uses 21,262 and 45,285. The masks stay at fixed sensor coordinates as the feature defocuses. Percentages are signed (material − background) / background, in the saved RGB digital levels. Grayscale uses the same conversion as the focus code. The values describe the appearance of the saved images through focus.

| Cross Z (µm) | Red contrast | Green contrast | Blue contrast | Grayscale contrast |
| ---: | ---: | ---: | ---: | ---: |
| 600.00 | +100.9% | −12.9% | +4.0% | +27.5% |
| 623.50 | +209.2% | +27.7% | −13.0% | +76.9% |
| 624.00 | +210.9% | +27.3% | −13.0% | +76.9% |
| 624.50 | +210.5% | +26.4% | −12.8% | +76.2% |
| 625.75 | +197.3% | +22.1% | −12.1% | +70.6% |
| 700.00 | +15.2% | +1.3% | +0.2% | +6.3% |

At 624 µm the cross-core mean is **(138.25, 57.70, 39.12) DN** against **(44.46, 45.32, 44.99) DN** locally. Blue is darker than the substrate at focus. At 625.75 µm the red core stays at about **137.84 DN** while the red background ring rises about **1.90 DN**, explaining much of the red contrast loss. Wider defocus changes the amount and shape of light around the edge and can reverse the sign of weak channel contrast. Simple brightness and contrast maximization would choose other planes. The full-sweep cross contrast maxima occur at **615 µm red**, **635 µm green** and **632 µm grayscale**. Dividing each LoG energy by the squared nearby background mean leaves the sampled red, green and blue LoG σ1–2 maxima at the same heights on both features. Simple multiplicative brightness changes therefore do not account for the measured channel peak ordering.

At 624 µm the independent pre-sweep TIFF and the swept TIFF differ by **1.61, 1.31 and 1.15 DN mean absolute pixel difference** in the cross RGB crop. Their cross contrasts agree within **0.20 percentage points** in every band. This is one same-Z reference pair with a time gap. The wide stack itself is a single upward sweep, so time and Z are coupled outside the repeated heights. [Colour curves and profiles](colour_and_edges.png) · [Material and substrate statistics](colour.csv)

## What the denser mesh changed

The grid replay takes every second, third or subsequent sample from the 620–628 µm band and tests all available grid offsets. The table gives the largest absolute accepted shift from that metric's full 0.25 µm fit on the cross.

| Retained spacing | LoG σ1 | LoG σ1.5 | LoG σ2 | Tenengrad |
| ---: | ---: | ---: | ---: | ---: |
| 0.50 µm | 0.053 µm | 0.052 µm | 0.099 µm | 0.135 µm |
| 0.75 µm | 0.144 µm | 0.159 µm | 0.225 µm | 0.368 µm |
| 1.00 µm | 0.187 µm | 0.185 µm | 0.298 µm | 0.536 µm |
| 1.25 µm | 0.272 µm | 0.246 µm | 0.224 µm | 0.584 µm |
| 1.50 µm | 0.328 µm | 0.286 µm | 0.234 µm | 0.484 µm |

Every tested grid phase passed for those methods through 1.50 µm on this feature. At 2.00 µm only 1/8 phases had five measured heights inside that interval. At 2.50 µm zero phases did. This is a coverage and fit-count limit of the selected 8 µm replay window. Independently, on the full 600–700 µm stack the **101 integer heights** put the cross LoG σ1.5 fit at **624.064 µm**, LoG σ2 at **624.225 µm** and Tenengrad at **624.473 µm**. Their errors relative to this stack's fine replay are **0.092, 0.164 and 0.432 µm** despite all three still selecting 624 µm as their best sampled height. Keeping even or odd integer heights on the broad range gives two different 2 µm interpolations. Sparse grids can keep the sampled winner and still move the vertex because the neighboring samples mix the narrow peak and broad shoulder. [Phase-by-phase replay](resampling.csv) · [Broad-range replay](broad_sampling.csv)

Window placement also matters. For σ1.5 grayscale on the cross, I replayed 17 possible seeds spaced 0.25 µm from 622 to 626 µm. **7/17** passed with ±1 µm around the seed, **11/17** with ±1.5, **15/17** with ±2 and **17/17** with ±3. Those same ±3 windows passed **14/17** blue σ1.5 fits, with acceptance still sensitive to seed placement. This is retrospective coverage of one site using measured points, including the 1 µm steps outside the dense band. [All seed and range outcomes](windows.csv)

### Noise and lower contrast

I replayed the real cross images from 622.5 to 626.5 µm with additive independent Gaussian noise and 12 deterministic seeds per condition. The low-contrast replay scales the image about its median to 30% of original contrast before adding 2 DN noise. These are synthetic perturbations of saved pixels with error measured against each metric’s own clean fit.

| Cross grayscale metric | 5 DN added | 10 DN added | At 10 DN, median / max accepted shift | At 30% contrast + 2 DN, median / max shift |
| --- | ---: | ---: | ---: | ---: |
| LoG σ1 | 12/12 | 7/12 | 0.062 / 0.112 µm | 0.030 / 0.051 µm |
| LoG σ1.5 | 12/12 | 12/12 | 0.016 / 0.040 µm | 0.010 / 0.024 µm |
| LoG σ2 | 12/12 | 12/12 | 0.008 / 0.043 µm | 0.005 / 0.028 µm |
| LoG σ3 | 12/12 | 12/12 | 0.015 / 0.085 µm | 0.010 / 0.068 µm |
| Tenengrad | 12/12 | 3/12 | 0.006 / 0.034 µm among 3 accepted | 0.015 / 0.059 µm |

All methods passed 12/12 at 2 DN and at 30% contrast plus 2 DN. σ1.5 retained the fine-detail peak with a clean offset of **+0.052 µm** from σ1 and stronger noise tolerance. σ2 was also robust and had a clean offset of **+0.141 µm**. σ3 was robust around its own higher peak. This is the same trade-off seen in the previous replay, although the wider 4 µm test window here gives noisier metrics more score variation than the earlier narrow-window experiments. [Noise trials and fit shifts](noise.csv) · [Sampling and noise plot](sampling_and_noise.png)

## Cross-check on the existing repeat and corner stacks

The repeat-sweep case uses saved pixels at the same cross as the dense stack. The corner case reconstructs the same tracked 400 × 400 crop used in the scan for every original frame. The pair of frames at each requested height is grouped by median score and evaluated at median measured Z. The table compares the production fitter with identical crop geometry within each run. A bracket failure means the method cannot locate a peak in that saved window.

| Grayscale method | Fixed cross 0.20 µm sweeps accepted | Four corners, eight fine sweeps accepted | Interpretation on these saved curves |
| --- | ---: | ---: | --- |
| LoG σ1 | 6/6 | 7/8 | Top-right increasing fit fails the local shape check. |
| LoG σ1.5 | 6/6 | 8/8 | Fixed-cross accepted fits span 623.898–623.972 µm. |
| LoG σ2 | 6/6 | 8/8 | Fixed-cross accepted fits span 623.994–624.051 µm. |
| LoG σ3 | 1/6 | 2/8 | Six corner curves peak on an endpoint. |
| Tenengrad | 5/6 | 6/8 | Both bottom-right fine curves have too little score variation. |
| Modified Laplacian | 0/6 | 0/8 | Crop-wide fine sweeps are too flat under the production gate. |

**Channel ordering extends to the corners in the available wide windows.** With σ1.5, all four corner coarse stacks, sampled at 1 µm, give blue below red below green. Red fits **0.44–0.86 µm below green** and blue **1.60–2.85 µm below green**. These coarse estimates give ordering and approximate scale. In the narrow corner fine stacks, green fits **8/8** directions, red **1/8**, and blue **4/8**. The fine windows were centered on a grayscale focus criterion and often clipped the short-wavelength channel peak. In the fixed-cross drift window of 623.4–624.6 µm, σ1.5 red fits **1/6** and green and blue each **5/6**. The dense stack shows why a fine RGB curve can look flat, unbracketed or centered on a secondary mode inside these bounds.

**The interior discrepancy persists under a second focus scale.** At the actual dense-stack XY (42.5972, 29.0585 mm), the four-corner increasing-Z plane predicts **624.698 µm** at σ1.5 and **624.888 µm** at σ2. The dense-stack fits at that same XY are **623.972** and **624.061 µm**, respectively. That leaves residuals of **−0.726 and −0.826 µm** with the focus metric matched across the dense interior stack and the corners and the same increasing-Z approach. The σ1.5 corner fit gives (−1.232, −0.153) µm/mm and the σ2 fit (−1.241, −0.146) µm/mm. A change of LoG scale shifts the absolute heights while preserving the broad tilt and the interior deficit. The dense interior and corner sessions were separate, which leaves time or position-dependent offsets as alternatives to sample curvature. [Repeat and corner fits](repeat_estimates.csv) · [Corner planes by band and metric](corner_planes.csv) · [Full-session analysis](../../../Nikon_test/reports/2026-11-23_ANALYSIS.md)

## What the saved data support

- **For this target’s fine structural focus,** the consistent result is around **624.0 µm**. Grayscale LoG σ1.5 is the best compromise in this replay between the sharp-edge peak, sampled-spacing sensitivity, simulated noise and observed corner acceptance. σ2 remains a useful comparator and is the recorded reference for the existing focus maps. The two scales have different absolute height references.
- **For interpreting RGB contrast,** retain the independent curves and compare signed local background contrast. Red, green and blue are separated by roughly **1.4–2.1 µm** for the two smoothed LoG choices on this field. Neither raw crop brightness, chroma-only scoring nor equal-weight channel scores reproduces the grayscale structural criterion in general.
- **For a wide search,** the dense parts of the stack show how much genuine focus information is lost on a coarse grid. The 0.50 µm replay stayed within **0.053 µm** for σ1 and σ1.5 on the cross and within **0.050 µm** for σ1.5 on the mark. Derivative scale, window coverage and samples on both sides of the peak remain relevant even when the sampler chooses the same maximum.
- **Limits of offline identification.** This archive establishes a channel-dependent response for the orange alignment target, an interior offset relative to the corners and a narrow grayscale structural focus. A spectral or neutral-edge calibration would be needed to attribute the apparent channel differences to optics alone. There are no flake Z stacks in this run for setting a channel-specific layer-contrast or segmentation tolerance. The existing sparse-grid and timing findings remain in the full-session review.

## Reproduce and inspect

From the repository root, use the saved archive and a new analysis output directory. The replay opens TIFFs, PNG crops and journals from disk.

```powershell
python -m Nikon_test.reports.dense_stack_replay --archive "C:/Users/Alexander/Documents/Uni/Bachelor/FlakeFinder_2026-11-23" --output "results/calibration/dense_stack_replay"
```

The 125 frames produce **186 score curves and 23,250 score values**. The tables preserve the original full-precision values, source Z, channel, region, fit method and rejection reason. The photometry and repeat runs are stored separately. [Replay source](../../../Nikon_test/reports/dense_stack_replay.py) · [Score rows](scores.csv) · [Original-crop repeat scores](repeat_scores.csv)
