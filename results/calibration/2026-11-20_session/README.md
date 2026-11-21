# 20 November 2026 · 50× focus, acquisition timing and maps

The physical DS-Fi3 on BOLOTIN18 delivered about 15 frames/s at 60 ms manual exposure, gain code 200 and 2880 × 2048 RGB24. The fast 3 × 3 focused and saved all nine crosses in 307.05 s, down from 712.06 s for the original run, which verified six. The outer measurements show an optical focus gradient of 1.135 µm/mm, about 0.065°, across the roughly 7.8 × 7.8 mm pattern. One corner still lacks a bracketed peak.

[Session figure](session_overview.png) · [Machine-readable audit](evidence.json)

[Offline follow-up on noise and channel-dependent focus](NOISE_AND_COLOR.md)

[Manual SiO₂ focus plane comparison](MANUAL_SIO2.md)

## Source data

The dated archive is `C:\Users\Alexander\Documents\Uni\Bachelor\FlakeFinder_2026-11-20`. It contains byte-verified copies of the two original deliveries under `outer_plane` and `take_home`. SHA-256 checks matched every relative path and file in both copies. The absolute lab paths in the original manifests are historical provenance.

| Archive folder | Files | Bytes | Decoded PNG and TIFF images | Contents |
| --- | ---: | ---: | ---: | --- |
| `outer_plane` | 355 | 186,631,818 | 335 | Four stationary landmark TIFFs, coarse and fine sweeps, focus plane check, offline plans |
| `take_home` | 5,012 | 1,601,953,724 | 4,910 | Wide sweep, original and fast grids, direct-window trials, Z timing, replays |

The audit reads run timestamps, score and motion events, per-site manifests, raster pixels, burst arrival data, and supplied replay tables. Acquisition durations run from start to end in the manifests and exclude subsequent bulk export and map rendering. Plane slopes are given in stage coordinates.

## Optical height and repeatability

| Outer site | Fitted forward focus (µm) | Forward/reverse gap (µm) |
| --- | ---: | ---: |
| Top left | 621.977 | 0.054 |
| Top right | 629.552 | 0.011 |
| Bottom right | 624.971 | 0.011 |
| Center | 623.124 | 0.017 |
| Bottom left | — | — |

- The three valid outer corners give **−0.985 µm/mm in X** and **−0.563 µm/mm in Y**. The measured high-to-low span is **7.575 µm**. With the unverified bottom-left prediction of **617.394 µm**, the modeled corner-to-corner span is **12.158 µm**. This is optical best-focus height on the crosses, so sample mounting, stage geometry and optical effects can contribute.
- The bottom-left seed came from the **626.20 µm** stationary preview. Its first 11-height sweep peaked at the low boundary of 623.20 µm. The shifted sweep reached 620.20 µm, where the score was **11.7% higher than at the adjacent 620.80 µm sample** and still increasing toward lower Z. Its failed interval ends **2.806 µm** above the plane prediction. This is consistent with focus lying below the tested range and leaves its exact value unresolved. All four original landmark TIFFs record viewer position and appearance. Independently focused images exist for the other three corners and the center.
- The three fitted corners necessarily have zero fit residual. The independent center came in **0.310 µm below** prediction. The earlier fast patch also sat systematically low, **−0.293 µm median** across nine crosses. Subtracting that single offset leaves **0.035 µm median and 0.063 µm maximum** absolute disagreement. The similar offsets could reflect run-to-run Z shift, surface shape, or both. The center residual alone cannot distinguish them.
- The fast 3 × 3 independently gives **−1.041 and −0.498 µm/mm** in X and Y, all nine sites included, with **0.042 µm RMS** in-sample residual. Ordinary least squares, withholding each site in turn, gives **0.060 µm median and 0.094 µm maximum** absolute error. This measures prediction across one 0.4 mm-wide patch. The wider 2 × 2's **0.002 µm RMS** plane residual illustrates the limits of a fit statistic. Four sites constrain a three-parameter plane with one residual degree of freedom, while three of those sites disagree between sweep directions by about 0.19–0.21 µm.
- Across six matched original and fast sites, every fast height is higher by **0.106–0.268 µm**, median **+0.219 µm**. Removing the median shift leaves a maximum discrepancy of **0.113 µm**. Measured cross XY differed by at most 2.03 µm between these visits, which would explain about 0.002 µm of Z under the outer slope. Travel order, elapsed time, and focus recipe changed together. Most within-visit gaps are much smaller than the inter-run shift.
- The wide 600–700 µm stack took **144.57 s** for 82 crops at 2.5 µm spacing. Both directions and both original metrics selected the 625 µm sampled plane. The endpoints are visibly blurred. LoG sigma 2 preserved that sampled maximum and suppressed endpoint response to roughly 9–11% of peak, versus 53–63% for sigma 1. On the fast grid’s 18 fine sweeps, changing to sigma 2 still produced valid fits but moved them by **0.163 µm median and 0.212 µm maximum**. Tenengrad shifted them **0.142 µm median, 0.204 µm maximum**. A better defocus baseline can come with a different best-focus height. The wide stack’s fitted uncertainties are about 0.72 µm, consistent with its coarse spacing.

## How much faster acquisition was

| Test | Acquisition | Seconds per planned visit | Verified |
| --- | ---: | ---: | ---: |
| Original 3 × 3 | 712.06 s | 79.12 | 6/9 |
| Fast 3 × 3 | 307.05 s | 34.12 | 9/9 |
| Narrow 2 × 2, ±0.4 µm direct then fallback | 173.45 s | 43.36 | 4/4, zero direct |
| Wider 2 × 2, ±0.6 µm direct then fallback | 145.46 s | 36.37 | 4/4, one direct |
| Outer check | 211.18 s | 42.24 | 4/5 |

- The faster grid took **56.9% less wall time**, or **2.32× the visit throughput**. With the higher verification yield it produced verified images **3.48× as fast**. It used 0.2 µm fine spacing with two frames per height. Original versus fast logs contain **388 versus 270** distinct scored site/phase/heights, **770 versus 531** scored frames, and **397 versus 279** Z move calls. The primary coarse sweeps used 99 heights each. Most of the count difference is in the fine sweeps. The three original rejected heights recovered by offline replay remain provisional for that original run. The fast visit independently verified all three.
- Z move calls and frame acquisition/readbacks account for about **570 s original versus 218 s fast**, using the batch time once for shared readbacks. On the fast run, 243 short moves reached the first in-tolerance readback in **0.372 s median**, then two stream frames plus a shared position check took **0.329 s median**. A conservative fresh frame and its checks alone took **0.657 s median**. The second frame in a short pair took **0.066 s median**, XY settle calls totaled **7.64 s**, focus scoring took **11 ms median per frame**, and final PNG writes took **0.879 s median per image**. These are instrument and software timing categories with some additional overhead outside them.
- The five burst logs contain **3,557 within-burst frame intervals**, with median arrivals near **66.7 ms** and **14.96–15.00 delivered frames/s** by burst group. Frame numbers show zero skips within those bursts. The fast scan scored **1.73 frames/s** across its complete sequence, or saved about **one verified image per 34.1 s**. Camera throughput, per-height throughput and finished-map throughput answer different questions. The captured tests held exposure at 60 ms. They demonstrate lower capture latency at that exposure and provide no shorter-exposure image-quality comparison.
- The separate same-height timing tests reduced median cycles from **1.239 to 0.926 s (0.1 µm)**, **1.245 to 0.837 s (0.2 µm)** and **1.306 to 0.871 s (0.3 µm)**. The earlier standard-dwell frame selection replay saved about 0.40 s per height, with up to 0.0034 µm peak change on its paired fine curve. A frame already buffered before the first in-tolerance read moved a reverse fit by 0.114 µm in another trial. These comparisons use host delivery timestamps.
- The centered one-frame trial took **27.25 s** versus **30.30 s** for two frames, saving **3.05 s**. Its directional gap rose from **0.004 to 0.416 µm**, although both saved images look sharp and pass the image-return check. Five-height direct windows had flat curves, boundary peaks and a directional-gap rejection. The only successful direct visit took **15.30 s**. The wider trial averaged **36.37 s** including fallback, slightly slower than the full fast 3 × 3. All three wider fallbacks had directional gaps of about 0.19–0.21 µm.
- Linear scaling at 34.12 s/site gives **23.7 h for 2,500 independently focused sites** or **56.9 min for 100 focus anchors**. Those are projections from a nine-site patch. The archive's 25-visit plan is an offline design for a small extension of the local patch. Its estimated 14.2 min provides no sample-wide interpolation result.

## Image and map quality

- All **5,245** PNG and TIFF exports decoded. Across the **29** manifest-linked final images, all were 8-bit RGB at **2880 × 2048**. None contained a channel value of 255. One outer image contained a single zero channel sample. Fast-grid mean grayscale is **31.6–32.1 / 255** per image, with 1st–99th percentile limits across files of **28–59**. Original images were brighter at **32.8–33.3 / 255** despite matching recorded exposure and gain. That few-percent session difference matters for measurements of weak contrast. The crosses have visually sharp outlines on a dark background. Some crops show colored specks and neighboring marks. Image color, illumination uniformity and contrast transfer on actual flakes were uncalibrated by these cross tests.
- In the fast run, detected cross centers were within **0.50 µm** of the field center according to the affine calibration. Template correlations were **0.962–0.979**. The final saved frame was taken within **0.025 µm of the fitted forward peak**, with a verification score of **100.3–101.5% of the maximum sampled forward-sweep score**. Values over 100% can arise from a separate frame and from sampling near the interpolated peak. The score verifies the central fiducial. It provides limited evidence about focus and fine texture near the full-frame edges.
- The fast mosaic is the best **local cross overview**. The original covers **70.1%** of its preview bounds (**0.300 mm²**), with visible holes at rejected cells. The fast version covers **94.3%** (**0.406 mm²**) with all nine crosses visible. The fast preview samples at **0.224 µm/pixel**, versus roughly **0.094 × 0.099 µm/pixel** in the source images. Use the full frames for small features. The two 2 × 2 previews each cover about **93.8%** of their own bounds, about **0.190 mm²**.
- Stage registration applies the recorded affine transformation and selects source tiles by proximity to their focused cross. Using saved stage centers and the transform, nominal overlap is **70–71 µm between columns** and **1.0–3.9 µm between rows** in the fast mosaic. This near-butt join leaves little tolerance for registration errors between rows. The coverage fractions measure raster alpha masks and give no independent seam alignment or photometric validation.
- The outer mosaic covers **0.332%** of its preview bounds and has four widely separated footprints. Its **2.67 µm/pixel** scale makes it a locator image. The outer height plot and per-site PNGs give a clearer account of the result. Only the independently checked center probes the three-corner plane away from its fit sites.

## Repository state reviewed

The review used `d55648b` on `main`. The preceding history added the bounded serpentine focus mapper, stage-registered mosaics, offline replay, the Qt viewer, and a stationary camera-rate utility. Changes merged for 20 November set the 50× defaults to 0.2 µm fines and 0.1 s Z settle, and add the mode-gated early-frame path with shared readback on short moves. Verification still uses the full wait. The camera wrapper changed the SDK's newest-required flag from true to false. Frame timing comparisons here use the archived observations and contain no isolated comparison of that SDK flag. There are also crop-only stack exports, expanded product fields, and the compact review ZIP. Some hardware trials used separate archived capture scripts, including the direct windows and sample-wide check.

The current product renderer has an export regression. [The journal loop](../../../Nikon_test/calibration/map_products.py#L110) iterates the write-only `sites.csv` handle and raises `io.UnsupportedOperation: not readable`. The changed score writer and timing accumulator also lack initialization in that block. Running `Nikon_test/tests/test_recover_map.py` and `Nikon_test/tests/test_focus_experiment.py` reproduced **4 failures, 22 passes and 8 passing subtests**. The failure is in rendering, after acquisition records exist. This audit used the existing archived maps and source records and did not change mapper or hardware code.

[Settling pilots](../../../Nikon_test/reports/2026-11-20_CROSS_PILOT_SETTLING.md) · [Original grid and timing](../../../Nikon_test/reports/2026-11-20_GRID3_AND_Z_CAPTURE_TIMING.md) · [Short-cycle tests](../../../Nikon_test/reports/2026-11-20_FAST_Z_AND_GRID_REVIEW.md) · [Fast grid and defocus](../../../Nikon_test/reports/2026-11-20_WIDE_STACK_AND_GRID_SPEED.md) · [Outer plane](../../../Nikon_test/reports/2026-11-20_SAMPLE_WIDE_PLANE.md)
