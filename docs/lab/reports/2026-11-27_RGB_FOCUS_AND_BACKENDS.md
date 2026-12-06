# RGB focus and LoG comparison · 27 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Friday acquires the planned bidirectional objective stacks and keeps both individual RGB crops at paired heights. The sparse surface and revisit autofocus preserve the corresponding fixed center crops. The live focus decision still uses the existing grayscale OpenCV score and fitter. Channel analysis, alternate fits and backend comparisons run from the saved observations.

## Recorded RGB focus

Use a fixed sensor crop and a constant camera profile within each stack. The offline reader checks geometry, bit depth and recorded settings. It scores individual R, G, B and OpenCV grayscale planes at σ=1 and 2, and reports mean, population standard deviation, floor fraction and saturation fraction for each. The pixels remain in native digital levels. Curves group repeats by commanded height and use median measured Z and median score. Plots divide each curve by its observed peak solely for display. An interior sampled maximum brackets a possible peak. Flat or competing peaks and fits outside the neighboring bracket can still reject the estimate.

`curves.json` retains the measurements and fits, coefficients, supporting positions, widths, residuals, conditional center standard errors and a local sampling floor. The three-point fit has zero residual degrees of freedom, so its residual-based standard error is blank. The quadratic width is relative to the minimum in the local fit window. Gaussian and edge widths are relative to their fitted baselines. The separate observed width uses half prominence. `offsets.csv` carries fitted channel differences and `repeatability.csv` carries same-stack forward-minus-reverse results. The image figures use the original RGB crop selected at the sampled maximum; the saved PNGs retain original pixel values.

## Fit replay on measured 50× data

The 23 November archive contains a dense forward sweep and separate repeated forward/reverse cross sweeps. This checkout contains the tables previously computed from original microscope pixels. The dense TIFF sequence itself is lab-local. The replay uses those existing scores without changing the archive's original ROI or normalization. The figures link to their measurement tables. [Dense measurement report](../../../results/calibration/2026-11-23_dense_stack/REPORT.md), original RGB montage from the archive (`results/calibration/2026-11-23_dense_stack/image_montage.png`, [archive manifest](../../inventory/archive.csv)), [replay figures and measurements](../../../results/calibration/2026-11-27_rgb_focus_replay)

The edge model approximates a step edge blurred by a Gaussian. Its squared second-derivative energy, integrated across the edge, scales approximately as the inverse cube of blur width. If blur variance grows quadratically with defocus, a constant background plus that energy gives the specified exponent of −3/2. The fitted width (w) describes Z in this approximation. A cross image can combine several edges, chromatic halos and contrast changes, so the model needs residual and out-of-sample checks.

The replay uses the existing three-point parabola, five-point quadratic and seven-point Gaussian. The edge model uses seven to thirteen symmetric near-peak samples when available to estimate its baseline and width. Local fits choose their support using only training samples. Interleaved holdout folds compare the methods on the exact same withheld heights that lie within all their fit supports. Sampling changes use every second, third and fourth point, keeping all grid phases. The dense comparison uses 620–628 µm and 0.25 µm native spacing.

| Method | Dense gray σ=2 median held-out absolute error, 3 common heights (DN²) | Largest accepted shift at 0.50 µm spacing | Largest direction gap in three separate gray σ=2 cross repeats |
| --- | ---: | ---: | ---: |
| 3-point parabola | 0.00704 | 0.0260 µm, 2/2 phases | 0.2743 µm, 3/3 repeats |
| 5-point quadratic | 0.00530 | 0.0246 µm, 1/2 phases | 0.0212 µm, 2/3 repeats |
| 7-point Gaussian | 0.00547 | 0.0582 µm, 2/2 phases | 0.0503 µm, 2/3 repeats |
| Edge energy | 0.01984 | 0.0824 µm, 2/2 phases | No accepted directional pair |

The dense gray σ=2 edge fit gave 624.126 µm versus 624.061 µm for the five-point quadratic. The quadratic placed red at 623.372 µm and green at 624.351 µm. Blue had a sampled maximum at 622.25 µm and a competing peak, so the benchmark rejected its fitted offset. The edge fit also rejected the red and green centers as outside their neighbor brackets. These outcomes favor retaining the production fitter for Friday. Residuals and repeatability constrain fit behavior and consistency. Absolute focus accuracy would require an independent reference and a defined optical target.

```powershell
$dense = 'results/calibration/2026-11-23_dense_stack'
python -m flakefinder.analysis.rgb_focus --archived-scores "$dense/scores.csv" "$dense/repeat_scores.csv" --z-window 620 628 --output "$out/rgb-archive-replay"
```

## Backend equivalence and contention

The optional backend adapts `Learning/cross_test.py` into a separable row-buffer reduction with per-thread partial sums. It validates σ and the available interior and converts input to contiguous float32. Both accelerated paths cache the smoothing and mean-corrected derivative kernels. The original scale-normalized second derivative multiplies response by σ². Dividing the squared energy by σ⁴ restores the production convention. Every backend uses the same interior margin of ceil(4σ) pixels. Compilation and warm-up precede timing.

The benchmark uses pixel-identical PNG conversions from original microscope TIFFs at 20×, 50× and 100×, centered 64, 128, 256 and 512 px square ROIs and full images. It times grayscale and a complete R/G/B/grayscale pass at both σ values. Timings, equivalence checks, versions and trial conditions are in the output. TIFF conversion provenance (`cross_png_conversion.json`, [archive manifest](../../inventory/archive.csv)), [timings and contention figures](../../../results/calibration/2026-11-27_log_benchmark)

On Hematite, all **300** timing conditions agreed with production scores within the stated tolerance. The maximum relative difference was 7.21×10⁻⁶. At 512×512 on the saved 50× field and σ=2, the median four-plane pass took **6.10 ms** on production OpenCV, **5.23 ms** on cached OpenCV, **2.07 ms** on three Numba threads and **2.04 ms** on six. At 128×128, the original and cached OpenCV times were 0.36 and 0.40 ms in this run. The replay producer's p95 inter-frame interval was 67.27 ms by itself and 67.23–67.44 ms under the tested scoring loads. These short host measurements leave USB delivery, Nikon driver scheduling and the live BOLOTIN18 timing budget unmeasured.

```powershell
python -m flakefinder.analysis.log_benchmark cross_50x02.png cross_20x01.png cross_100x1.png --replay-camera --output "$out/log-benchmark"
```

The contention replay runs a separate 15 Hz recorded-image copy and RGB decode thread under a 512 px RGB/grayscale scoring load. It measures this host's scheduling and CPU contention. The optional live variant uses the same stationary SDK reader pattern as preview. Use it only on BOLOTIN18, at a cleared stationary pose with fixed manual settings and the camera released from other clients. It makes no stage movement. The required Friday experiments end before this optional comparison.

```powershell
python -m flakefinder.analysis.log_benchmark cross_50x02.png --sizes 128 512 --numba-threads 3 --repeats 5 --live-camera --confirm-exclusive-control --seconds 2 --output "$out/log-live-reader"
```

Numba and SciPy are analysis dependencies. Add `--opencv-only` to benchmark the two OpenCV paths in an analysis environment without Numba. The production acquire commands retain crops without those analysis steps.

## 30 November Learning update

The updated `Learning/New/autofocus.py` uses symmetric row-buffer convolution and scale-normalized derivative kernels. Its full-frame score includes reflected borders. FlakeFinder’s shared scoring keeps the established interior and divides normalized energy by σ⁴. Cached OpenCV is shared by the live focus paths. Offline RGB, Monday edge comparisons and flake channel scoring use the Numba interior reduction for ROIs of at least 65,536 pixels when available, with up to three threads. Small crops and environments without Numba use cached OpenCV. `rgb_focus --backend opencv_cached` or `--backend numba` selects a specific replay implementation.

On Hematite, a warmed RGB-plus-grayscale σ=2 pass for the archived 50× image took 2.76 ms with three Numba threads and 5.88 ms with cached OpenCV on a 512×512 crop. All 192 tested timing conditions on original 20× and 50× images met the comparison tolerance. On 20 paired focus curves replayed at both σ values from archived objective and edge stacks, all accept/reject decisions agreed. The largest relative paired-score difference was 2.3×10⁻⁷ and the largest accepted peak difference was 1.6×10⁻⁶ µm. The scratch comparison with the current Learning response also agreed after excluding its reflected border and renormalizing. These are numerical and host-side timing checks. Live BOLOTIN18 timing is still a separate measurement.

The RGB replay now estimates the variance of the mean of two individual LoG scores as their squared difference divided by four. It reports both repeat peak series and propagates those score variances through the fitted edge-energy curve, conditional on fixed width and independent noise across heights. LoG applied to the mean image is nonlinear, so this estimates uncertainty from the individual scores. Two frames per height leave that estimate noisy, and common systematic errors can cancel. The separate noise-burst command quantifies how the image-noise component varies with time lag and averaging depth.
