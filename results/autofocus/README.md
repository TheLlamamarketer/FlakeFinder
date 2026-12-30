# Offline autofocus comparison

[Measured curves](curves.png) · [Inventory](inventory.csv) · [Summary](comparison.csv) · [Operator comparisons](operator.csv) · [Local agreement and stress tests](spatial.csv) · [All curves and estimates](curves.jsonl.gz)

32 complete journals yielded 1,722 primary frames and 63 directional sweeps. Two failed journals remain visible. November 30 saved 46 frames before a manifest write failed. The December 7 stream failure provided zero. Neither contributes a focus estimate. This purposive panel includes repeated visits, 5×, 10×, 20× and 50×, and recorded 1.2, 2, 2.4, 4 and 8.5 mm settings. Objective, specimen, exposure and aperture are confounded across campaigns. Journal numbers are one-based selection rows.

## What the archive supports

**Operator agreement.** Twelve November 27 chip-edge sites have separate operator teaching readings at the same XY. Six have a second acquisition. All 18 visits started at the taught Z. These readings are independent of the scoring code but influenced the acquisition window. Visits and directions share references. There is no independently calibrated surface height. The operator column comes from [the archived teaching comparison](../calibration/2026-11-27_cross_experiment_analysis/edge_only_focus/edge-teaching-vs-stack.csv).

| Quadratic estimate | Accepted edge sweeps / 36 | Median absolute difference from operator (µm) | Whole-image LoG on same accepted pairs (µm) | Pairs |
|---|---:|---:|---:|---:|
| Whole-image LoG, sigma 1 | 28 | 0.353 | 0.353 | 28 |
| Green LoG | 30 | 0.320 | 0.353 | 28 |
| Edge-profile slope | 26 | 0.274 | 0.363 | 25 |
| Fourier band | 30 | 0.315 | 0.359 | 26 |
| Median of nine regions | 15 | 0.716 | 0.363 | 13 |

The last two columns of measurements use the intersection where both curves passed. Selecting only successful fits changes the sites under comparison. On journal 1 the edge derivative peaked 0.30 µm above whole-image LoG in each direction. The latter moved 0.30 µm between directions. Four local curves passed per direction, three agreeing and one 1.20 µm away. A simple median over all nine tile scores diluted the narrow edge. Preserve spatial evidence and direction for revisits.

**Cross controls.** Seven December 11 visits supplied 14 sweeps. Forward minus reverse whole-image quadratic LoG was positive on every visit (0.048–0.123 µm), including repeat apertures. Sampled maxima tied on several pairs with 0.20 µm sampling. Green and luminance sampled peaks agreed in all 14 sweeps. The fixed cross band shifted up to 0.20 µm and individual red-channel maxima up to 0.40 µm relative to luminance. Journal 11 at 4 mm has up to 6.7% clipped channel values. Inspect it separately. The two December 7 averaged sweeps peaked on the boundary. Both fast sweeps had less than 1% relative prominence.

**Sampling.** On the seven cross controls, keeping alternate target levels gave 28/28 accepted quadratic LoG curves across both phases. Median absolute movement from the dense fit was 0.013 µm, maximum 0.042 µm. Keeping every third gave 14/42 accepted because two phases retained only four positions. The existing fit requires five. The phases share frames with the dense curve. These are sensitivity checks, not independent accuracy or achieved acquisition speeds.

**Flakes and weak contrast.** Both December 16 visits at 20× and 2.4 mm had the same sampled LoG peak at 3134.0 µm in both directions. Relative prominence was only 2.0–3.1%, with zero to two accepted local tiles per sweep and some clipping. The 8% comparison gate rejects all four despite repeatability. The previous stack review used global range rather than the smaller shoulder and flagged clipping. At 5× the forward local candidates spanned 27.5 µm while the global curve was weak. Keep these fields unresolved. A flat local score cannot establish the surface.

**Stress tests.** On the 42 accepted dense LoG sweeps, adding seeded Gaussian noise (one 8-bit count equivalent RMS) moved four sampled maxima by up to 0.20 µm. A fixed black disk of radius 4% of the smaller crop dimension moved five by up to 0.30 µm. Shifts use raw candidates even when the perturbed result fails. These perturbations test sensitivity to noise and obscuration. The disk has no independent focal plane. Actual dust identity and height are unknown.

## Reproduction and interpretation

From the checkout run the following against the original local history.

```powershell
python -m flakefinder.analysis.focus_evaluation ../lab-data results/autofocus/selection.csv results/autofocus
python -m pytest -q tests/test_focus_evaluation.py
```

The selection accepts a relative stack path, optional feature and optional independently recorded operator Z in µm. The code uses recorded ROI images once, checks camera geometry, groups repeats by commanded position and takes median actual readbacks separately by direction. Missing pixels and incomplete acquisitions reject the stack. Cross masks and oriented chip-edge profiles use the first retained frame as a fixed seed. Feature-specific scores require compatible geometry. An unknown feature remains unlabeled. Prior calibrated RGB cross inversion requires its own compatible calibration and optical context and remains in the existing research workflow.

The reusable measures and peaks functions live in [imaging](../../flakefinder/imaging/focus_evaluation.py). Metrics include the existing Laplacian, Tenengrad, Brenner, LoG at 1/2/4 px, first differences, RGB LoG, windowed 0.10–0.35 cycles/px spectral power and nine local curves. Compare sampled maximum, existing local quadratic and three-position median-filtered maximum. The latter can flatten a narrow peak. Each record includes measured pairs, target groups, frame indices, candidate Z, rejection flags, prominence relative to peak height, rivals within 10% of score range, clipping, fitting time and shared metric-batch time excluding file decoding. Times vary by host. Do not sum batch times across metrics. The 8% prominence and competitor screens are experimental diagnostics. Acceptance describes curve shape alone. Clipping and tile disagreement require separate review. A rejected candidate must never drive motion.

## Unresolved experiments in priority order

1. On a glass-mounted PDMS sample, independently identify the flake interface, glass and debris at the same XY. Measure multiple nearby regions across bends. Quantify false locks to an alternate plane before accepting local surface anchors.
2. Repeat a fixed unclipped edge, cross and flake with reversed approach order, interleaved apertures and a common independent height reference. Separate drive hysteresis, drift, chromatic shifts and target choice.
3. Hold out entire samples and visits when validating low-texture rejection and sparse capture. Test both a plane on oxide controls and local predictions on PDMS. Preserve abstentions in coverage. Current data establish neither PDMS performance nor hBN sensitivity.
