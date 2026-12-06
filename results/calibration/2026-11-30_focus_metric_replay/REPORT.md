# Cross autofocus and chip-edge replay · 30 November

Replayed **74 cross stacks or separately logged sweeps** at 5×, 10×, 20× and 50× and **18 stacks at 12 physical edge locations**, including six rechecks. The inventory records the exclusions. No hardware or source data was changed. [Inventory](inventory.json)

## Reproducing the old 50× A0 score

The saved native crop was `[1184, 768, 512, 512]` in sensor coordinates. The historical stack converted RGB to float32 OpenCV grayscale in native digital counts. It used normalized Gaussian taps with radius `ceil(4σ)`, the discrete Gaussian second derivative with its mean removed, and the mean squared sum of both separable responses on the valid interior. It fit the mean of two individual frame scores per measured height. Pixel averaging is a separate replay variant. For the Learning implementation, the second-derivative scale factor is σ², so the squared interior response is divided by σ⁴ when exchanging scores with the original metric. A positive constant energy rescaling at fixed σ leaves a fitted peak unchanged. Changing σ changes the spatial weighting.

| σ (px) | Historical preprocessing forward (µm) | Reverse (µm) | Forward − reverse (µm) | Forward minus visual A0 reference (µm) |
|---:|---:|---:|---:|---:|
| 0.75 | 626.098 | 625.961 | 0.137 | +0.048 |
| 1.0 | 626.130 | 625.994 | 0.136 | +0.080 |
| 1.5 | 626.214 | 626.086 | 0.128 | +0.164 |
| 2.0 | 626.388 | 626.272 | 0.116 | +0.338 |
| 3.0 and 4.0 | Boundary | Boundary | | |

The archived σ=2 journal values reproduce to the printed precision. The visual reference is the separate 626.05 µm A0 teaching observation, with unknown absolute error. The replay confirms a **0.290/0.310 µm** shift between σ=0.75 and σ=2 in the forward/reverse passes. The prompt’s approximate σ=2 values differ by 0.056/0.063 µm from the journal reproduction. Changing the RGB averaging rule, rounding grayscale to uint8, and including the reflected border produced much smaller changes on this crop. A centered 256 px subcrop shifted the σ=2 peak downward by about 0.013–0.014 µm. Matching the manual result exactly would require its original ROI, channel, Z support and preprocessing. [A0 plots](A0-scale-sweeps.pdf) · [All cross fits and residuals](cross-fits.csv)

## Cross performance and repeatability

The table uses the mean RGB image when two originals exist and one image for genuine single-frame acquisitions. Both directions count separately. A strict five-point fit requires two measured heights on either side of the sampled maximum. The count includes different acquisition spans and saved ROIs, and does not establish cross-objective accuracy.

| Objective | σ=0.75 | σ=1 | σ=1.5 | σ=2 |
|---|---:|---:|---:|---:|
| 5× | 9/14 | 12/14 | 13/14 | 5/14 |
| 10× | 4/4 | 4/4 | 4/4 | 4/4 |
| 20× | 4/4 | 4/4 | 4/4 | 4/4 |
| 50× | 58/74 | 61/74 | 67/74 | 74/74 |

The 13 rejected 50× σ=1 curves had an interior maximum too close to an endpoint to supply two neighbors on both sides. The richer bracket coverage at σ=2 does not measure physical focus accuracy. On one same-pose 0.10 s dwell condition, σ=2 same-direction pairwise ranges were 0.0172 µm forward and 0.0026 µm reverse. A0’s signed direction difference was substantially larger. Each CSV keeps the recorded measured Z, raw scores and timing, fit coefficients in score units centered on the sampled peak, residuals and rejection flags. RMSE compares residuals in that metric’s own scale. [Objective curves](objective-sweeps.pdf) · [Repeatability](repeatability.csv) · [Signed directions](direction-differences.csv)

The warmed three-thread Numba and cached OpenCV comparison on the preparation computer gave **0.178 vs 0.925 ms median** for one 512×512 grayscale A0 score at σ=1. The largest relative score disagreement across the replay was **9.8×10⁻⁷**. This measures score computation on host memory. It gives no estimate of camera delivery, stage motion or full scan time. [Matched score timings](scoring-times.csv)

## Chip edge and independent cross validation

For each paired strip, the replay fit a fixed edge line to a smoothed RGB transition near the recorded focus seed. A positive normal coordinate is on the chip side. All LoG filters convolved the unmasked strip. Side masks then selected energy 8–48 px from the line on the chip and background sides, within the valid kernel interior. Profiles show RGB and gray intensities and their lightly smoothed first derivatives. Principal gradient amplitude and half-maximum width use a local peak near the aligned edge. They are empirical fringe-sensitive measurements. The plots and CSV also retain the opposite-lobe ratio. No Gaussian optical calibration or fitted physical blur width enters the autofocus path.

The comparison fits each edge-only plane using accepted height estimates with all four sides represented. It takes the original accepted measurement first and uses a recheck only when needed. Each plane is evaluated on the same **33 independent interior and perimeter cross focus values**, with no fitted intercept correction. The bias convention is measured cross minus edge-plane prediction.

| Forward edge metric | Sites | Cross MAE (µm) | Bias (µm) | Within 0.40 µm |
|---|---:|---:|---:|---:|
| Manual edge focus | 12 | 0.106 | +0.053 | 32/33 |
| Whole strip LoG σ=1 | 12 | 0.107 | +0.032 | 33/33 |
| Whole strip LoG σ=0.75 | 12 | 0.112 | +0.065 | 33/33 |
| Blue principal gradient amplitude | 12 | 0.127 | +0.084 | 33/33 |
| Whole strip LoG σ=2 | 12 | 0.205 | −0.196 | 32/33 |
| Whole strip Tenengrad | 12 | 0.238 | −0.235 | 30/33 |
| Blue inverse gradient width | 12 | 0.239 | +0.236 | 29/33 |
| Chip-side LoG σ=1 | 10 | 0.578 | −0.578 | 6/33 |
| Background-side LoG σ=1 | 8 | 0.707 | +0.707 | 0/33 |

Reverse whole-strip σ=1 gave 0.193 µm MAE with +0.193 µm bias. The chip-only and background-only planes have slopes near the whole-strip plane and large opposing biases. Their fitted heights respond to different edge structure. The short recorded edge brackets sample a local transition and do not reach the background’s separate focal plane. Blue amplitude is an independent comparison candidate. The observed fringes and weaker width performance favor retaining upward whole-strip σ=1 and manual focus as the existing acquired-edge baselines. [Profiles, derivatives and fitted curves](edge-profiles-and-focus.pdf) · [Independent residual maps](edge-plane-heldout-residuals.pdf) · [Edge-plane table](edge-plane-validation.csv)

## Available acquisition options and remaining measurements

The stack and raster runners expose `opencv`, `opencv_cached`, `numba` and `tenengrad` as metric choices. A stack with `--target-type cross` at 50× has a provisional σ=1 px when no explicit σ is supplied. `--sigma` on `friday stack` or `run_focus_stack` overrides it. Raster plans freeze `--focus-sigma` and `--focus-metric` with their target kind. Existing default acquisitions retain their established metric. Use `--frames 2 --stationary` on `friday stack` or `--repeats 2 --stationary` on `run_focus_stack` for an optional stationary pair; the individual originals and the mean-image score are retained. The experimental Numba path requires five centered points, and `--require-five` enables that gate explicitly for the references. Each sweep keeps its own result and actual Z support. The theoretical Gaussian profile and physical width models stay outside acquisition decisions.

Further laboratory evidence would answer three questions. A wider, still-cleared bracket on several independent 50× crosses could distinguish poor bracket placement from weak σ=1 performance. Separate measurements of a known top-surface feature at multiple edges could test whether the low-bias whole-strip or blue amplitude estimate transfers to a new chip and optical profile. A timed live comparison on BOLOTIN18 could test scorer contention and end-to-end impact. Existing images suffice for comparing these metrics and documenting direction dependence on the current mounting.

Reproduce from the existing archive in a new output directory:

```powershell
python -m flakefinder.analysis.focus_metric_replay 'C:/path/to/FlakeFinder Data' 'C:/path/to/new-output'
```
