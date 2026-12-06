# Offline autofocus benchmark on the recorded 50× cross stacks

[Output index and image inventory](README.md) · [All raw grayscale curves](focus_curves_all.pdf) · [RGB comparison](rgb_focus_curves.png) · [ROI placement](roi_placement.png) · [Peak fit comparison](peak_fits.png)

## Findings and shortlist

**Keep grayscale LoG σ=1 as the clean-image baseline. Carry LoG σ=2 as a low-contrast/noise candidate and Tenengrad as the independent comparator.** All three produced bracketed peaks on every fast-grid fine sweep. The chosen metric needs to remain explicit in a focus map because it shifts the height reference. These crosses establish consistency and failure behavior. Absolute focus accuracy for exfoliated flakes requires representative flake images and a reference focus criterion.

| Grayscale metric on full saved crop | Usable 5-point fits, clean fast grid | Median forward/reverse gap (µm) | Median half-prominence width (µm) | Median score time (ms) |
| --- | ---: | ---: | ---: | ---: |
| Tenengrad | 18/18 | 0.041 | 0.96 | 0.98 |
| Brenner X | 18/18 | 0.043 | 0.95 | 0.75 |
| Brenner Y | 18/18 | 0.045 | 0.97 | 0.75 |
| Gradient energy | 18/18 | 0.048 | 0.98 | 1.25 |
| Laplacian variance | 0/18 | — | 0.88 | 0.46 |
| Modified Laplacian | 0/18 | — | 0.85 | 2.39 |
| Normalized variance | 0/18 | — | — | 0.32 |
| LoG σ=1 | 18/18 | 0.046 | 0.89 | 1.02 |
| LoG σ=2 | 18/18 | 0.050 | 0.97 | 1.31 |

Times are for metric calculation on the analysis PC. Median PNG load across all runs was 3.55 ms. A measurable width on a rejected curve can come from a shallow local maximum. The modified Laplacian, for example, had the narrowest median width but only **1.1%** peak-to-trough score change across the fine sweep. Normalized variance consistently chose a sweep endpoint. At the unverified bottom-left outer site, eight metrics still peaked at the lower boundary of 620.20 µm after the window shifted. Normalized variance alone gave an interior sampled peak at 620.80 µm. The other eight curves and the saved images provide stronger grounds to treat that site as unbracketed.

### Peak fitting and repeatability

- For LoG σ=1, the median forward/reverse gap was **0.200 µm** for the best measured sample, **0.056 µm** for the three-point parabola, **0.046 µm** for five points and **0.033 µm** for the local Gaussian. On the clean fine scans the Gaussian moved the five-point estimate by at most **0.010 µm**. That shows improved agreement for this curve and window. On the 2.5 µm wide sweep, the five-point LoG fits failed the shape test and the accepted three-point and Gaussian estimates differed by up to **0.22 µm**. Retain the sampled maximum, use a local quadratic when its bracket is supported, and keep the Gaussian as a secondary fit.
- For LoG σ=1 with three-point fitting, median absolute differences against the fast grid were **0.047 µm** across eight matched directions in the narrow trial and **0.071 µm** across six in the wider trial. Their maxima were **0.093** and **0.209 µm**. The separate settled 0.1 µm run differed by **0.081 and 0.152 µm** on its two directions at one site. The visits varied in time, approach and sampling window, so these are observed between-visit differences. At matched fast-grid sites, changing the metric alone moved five-point peaks upward by **0.138 µm** for Tenengrad and **0.160 µm** for LoG σ=2 at the median relative to σ=1.

### Color and ROI

- In all **18/18** valid LoG σ=1 red/green fine-sweep comparisons on the fast grid, red peaked lower. The median was **−0.376 µm** relative to green. The eight comparable outer sweeps gave a median of **−0.425 µm** and the same sign. With σ=2, blue peaked **−0.478 µm** relative to green across 18 fast sweeps. Several channel peaks are clipped by the grayscale-centered sweep window. In particular, σ=1 blue produced zero usable three-point fits there. The sign is repeatable for these colored crosses. An optics-only interpretation requires a neutral target and a window which brackets all channels.
- A fixed **400 × 400** cross crop shifted the LoG σ=1 peak by only **0.006 µm median** across paired fast-grid coarse and fine curves. Using the edge mask increased LoG σ=1 score span from **20.0% to 34.2%** on the fine sweeps, and rescued **18/18** fine peaks for both Laplacian variance and the modified Laplacian. Same-height LoG σ=1 repeat scatter went from **0.36%** on the saved image to **0.50%** on the edge mask. The mask increased focus contrast while using fewer pixels, and the individual orientations could shift the peak. The fixed crop is a simpler default. The edge band remains worth comparing on faint flakes.

### Robustness and acquisition implications

- **Thinner Z sampling.** With every other height retained and both phase offsets tested, LoG σ=1 retained **36/36** usable three-point fits at 0.4 µm spacing. The median shift from the dense fit was **0.011 µm**, maximum **0.037 µm**. With every third height retained it passed **41/54**, so results depend on where the samples land. This is replay of captured stacks and estimates the effect of spacing on these same curves.
- **Noise and faint contrast.** LoG σ=2 retained **18/18** fits at 5 added grayscale digital levels and **17/18** at 10. The paired median shifts were **0.017** and **0.054 µm**, with one accepted 10-level shift of **0.219 µm**. At 5 levels LoG σ=1 and Tenengrad both failed the gate in all 18. Reducing contrast to 30% and adding two levels of noise left **18/18** usable σ=2 fits with **0.029 µm** median shift. This models reduced contrast on a cross. The actual low-contrast flake autofocus performance is still unknown.
- **Brightness and resolution.** Static 0.7× and 1.3× brightness scaling changed the shortlisted three-point estimates by under **0.005 µm at the median**. Halving XY resolution shifted LoG σ=1 by **0.184 µm** at the median, and at quarter size it gave zero usable fits. The replay holds kernel sizes fixed in pixels, which changes the effective filter scale as resolution changes.

## Averaging settled frames

An additional replay used the six settled baseline frames at each of the 22 directional heights of the separate `0p1um_fine_curve` timing trial. All 132 frames report 60 ms exposure. Each height was split into two disjoint three-frame blocks. For one- and two-frame comparisons all matching subsets of the two blocks were used. The three-frame case used both complete blocks. The subsets share underlying frames, so the results describe one cross and one pair of sweeps.

| Frames at each Z | Median grayscale RMS difference between the two image averages (8-bit levels) | Median difference between LoG σ=1 scores after pixel averaging | Median difference between separately fitted LoG σ=1 peaks after pixel averaging |
| ---: | ---: | ---: | ---: |
| 1 | 1.783 | 0.406% | 0.071 µm |
| 2 | 1.260 | 0.303% | 0.018 µm |
| 3 | 1.029 | 0.278% | 0.015 µm |

Averaging the scores after scoring each frame instead gave median peak differences of 0.071, 0.038 and 0.030 µm for LoG σ=1. Pixel averaging reduces the contribution of uncorrelated pixel noise before the derivative energy is computed. The typical differences between independent averages fell approximately as the inverse square root of the frame count. The settled baseline frames arrived 66.75 ms apart at the median. A third frame therefore adds about 67 ms after the second before processing and any position checks. This experiment contains no longer-exposure acquisition and uses one stationary cross.

## Wider-range replay

[Wide-sweep curves for all nine metrics](range_replay_all_metrics.png) · [All nested-window outcomes](range_replay_all_metrics.csv)

[Follow-up on window coverage and matched RGB comparisons](window_review/README.md)

The same 600–700 µm stack was replayed in successively larger windows centered at 625 µm, clipped at the recorded endpoints. The test used the entire saved grayscale crop, native 2.5 µm sampling, and the same three-point fit and rejection rules. The first window in which both directions passed is specific to this stack and these rules.

| Metric | First tested window with both directions accepted | Best sampled Z (µm) | Forward / reverse fit (µm) |
| --- | --- | ---: | ---: |
| LoG σ=1 | 622.5–627.5 µm | 625.0 | 625.27 / 625.19 |
| LoG σ=2 | 622.5–627.5 µm | 625.0 | 625.74 / 625.51 |
| Tenengrad | 622.5–627.5 µm | 625.0 | 626.16 / 625.78 |
| Brenner X | 622.5–627.5 µm | 625.0 | 626.19 / 625.81 |
| Brenner Y | 622.5–627.5 µm | 625.0 | 626.11 / 625.73 |
| Gradient energy | 622.5–627.5 µm | 625.0 | 626.12 / 625.73 |
| Laplacian variance | 615–635 µm | 625.0 | 626.13 / 625.53 |
| Modified Laplacian | 600–670 µm | 627.5 | 626.63 / 626.63 |
| Normalized variance | 620–630 µm | 627.5 | 628.60 / 628.43 |

Laplacian variance and the modified Laplacian gain enough total score variation to pass on wider windows. For the modified Laplacian, that happens only after including substantially defocused frames above the peak. Its three local samples remain the same as the window extends, so the wider window mostly changes acceptance. Normalized variance passes much earlier but favors a peak about 3.3 µm higher than LoG σ=1 on the same recorded images. Both Brenner axes, gradient energy, Tenengrad and LoG σ=1 also passed all nine of the fast grid's native coarse sweeps. Laplacian variance, modified Laplacian and normalized variance passed zero of nine on those roughly 3 µm whole-crop windows.

The 2.5 µm native spacing limits what can be inferred about submicron accuracy. At ordinary fine-sweep spacing, a fixed edge mask recovered both Laplacian operators without extending the travel. That is the more relevant comparison for selecting a fine-focus metric.

Extending the window to 600–700 µm leaves the sampled maximum and the three-point estimate unchanged for Tenengrad, both Brenner axes, gradient energy and both LoG scales. Those local fits use the same three measured images. The full sweep exposes more of the defocused baseline. LoG σ=2 drops to about 9–10% of its peak, versus about 52–54% at the lowest-scoring end for LoG σ=1. The forward/reverse three-point gap on this one cross is 0.09 µm for LoG σ=1, 0.23 µm for LoG σ=2, and about 0.38 µm for Tenengrad, Brenner and gradient energy.

## Data and methods

The replay uses 1,522 real Nikon DS-Fi3 images. The wide sweep contributed 82 images at 600–700 µm. The fast, narrow, wider and outer scans contributed 531, 296, 249 and 320 images. The timing experiment contributed 44 late baseline images whose frame numbers and SDK times match the recorded settled keys, two per forward or reverse height. All selected images have a measured Z readback in µm. The program sorts by that readback and groups repeats by requested height, using median readback and median score. The original slow 3 × 3 has 770 score records but only verification images, so its saved scores cannot be used to compare new focus measures. The timing bursts contain additional frames recorded near motion. Those lack an exposure-specific Z assignment for this replay.

The wide stack contains 640 × 640 saved crops, and the other sweeps use 512 × 512 crops. The whole-image result means the entire **saved raster**. The few 2880 × 2048 verification frames supply a single height per site, so they cannot produce a full-sensor focus curve. The recorded setting was 60 ms, gain code 200. Wide-stack frames explicitly include both fields, settled-burst frames include exposure, and map crop rows use the run's initial camera settings. Exposure differences across these runs cannot serve as a physical exposure experiment.

All derivatives use an eight-pixel interior margin. Tenengrad uses Sobel gradient energy, Brenner uses a two-pixel difference on one axis at a time, and gradient energy uses one-pixel forward differences in both axes. Laplacian variance uses the four-neighbor Laplacian. The modified Laplacian is the sum of absolute second derivatives in X and Y, divided by the number of valid pixels. Its threshold is zero. Normalized variance is variance divided by mean intensity. LoG is Gaussian second-derivative energy at one or two native pixels of filter scale. [Primary reference for the modified Laplacian](https://cave.cs.columbia.edu/Statics/publications/pdfs/Nayar_PAMI94.pdf)

For each visit and site, one reference frame fixes a center rectangle and a mask of strong edges. The mask uses the strongest 4% of blurred-gradient samples in the rectangle and expands them by approximately four pixels. Directional masks require one gradient component to exceed the other by a factor of 1.5. The mask geometry is fixed across that visit's images and shared between the grayscale and channel analyses. The reference is selected from recorded sharpness scores when available, otherwise from the middle of the observed positions. The mask method can follow arbitrary contours within a supplied rectangle. A faint flake needs an inspectable reference and can have different optimal focus from the crosses.

Peak width is measured at half prominence, with interpolation in actual Z. Roughness is the mean deviation of an interior sample from the line through its neighbors, divided by score span. Fit rejection includes boundaries, low prominence, duplicate readback positions, competing maxima, lack of a local bracket, and poor fit shape. Quadratic vertices must lie between the surrounding measured heights. The Gaussian has a free background and needs seven local samples, resolved tails and width, and acceptable local residuals. Fits using different sample sets can disagree on the same asymmetric curve.

The two-image pair at each identical height measures frame-to-frame score scatter. Forward versus reverse compares Z within a visit. The later 2 × 2 fallback trials compare new visits to the same nominal crosses on the fast grid. The settled 0.1 µm run revisits one of those sites. These are recorded measurements. Downsampling, reduced Z sampling, independent Gaussian noise, static brightness conversion and faint-contrast stress are offline perturbations of real frames. They quantify sensitivity to those models without a calibrated exposure change or an external best-focus reference.

## Reproduce

From the repository root, use a new output directory. The archive remains read-only.

```powershell
python -m flakefinder.analysis.autofocus_benchmark --archive "C:/Users/Alexander/Documents/Uni/Bachelor/FlakeFinder_2026-11-20" --output "results/calibration/autofocus_replay"
```

Additional `--stack` paths can point to saved stack manifests. If measured Z is missing, curves use manifest frame indices and the estimates carry that unit. `--roi X Y W H` selects a different fixed feature rectangle. `frames.csv` gives measured Z, order, metadata provenance, dimensions and image load times. Join it to `scores.csv` on `run,index` for raw values. `estimates.csv` includes each fit, rejection reason and score runtime. `roi_definitions.csv` records the fixed geometry and the reference image.
