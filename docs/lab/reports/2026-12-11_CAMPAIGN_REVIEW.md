# December 11 campaign review

> The fixed-stack audit supersedes the earlier Au and oxide hypothesis. [Current reflection and surface results](2026-12-11_REFLECTION_AND_MANUAL_SURFACE.md)

The [offline correction](2026-12-11_OFFLINE_CORRECTION.md) adds historical surface reproduction, native rim and substrate focus comparisons, WSe₂ interior measurements, and complete-group optical holdouts.

The local copy contains all 3,714 files listed in the USB verification manifest at their recorded sizes, totaling 8.41 GB. The offline replay processed 18 completed conditions across seven manifests. This review uses the saved journals and numerical RGB edge profiles. It includes a separate center-crop replay for A6 and a corrected native-image replay of the multilayer field. The source data were read in place.

The multilayer diffraction results now use the operator’s color-coded image. These profiles replace the earlier automatically selected edges. The earlier warped-mask layer statistics and material-model overlays were withdrawn.

## What we measured

| Run | Result | Interpretation |
|---|---|---|
| A2, `cross-1` | 50× BF focus 631.422 µm. The diagnostic edge prediction was 631.164 µm, 0.257 µm below the measurement. Three of four offset trials returned within 0.079 µm using conventional fallback. The fourth, starting 0.622 µm below reference, returned no final focus. | One independently focused field. All 36 offline estimator evaluations rejected the December 11 camera profile against the December 7 calibration. |
| A4, narrow iris ladder | Focus at 1.2 → 2.0 → 2.4 → 1.2 mm was 631.329 → 631.306 → 631.286 → 631.341 µm. The 1.2 mm return differed by 0.012 µm and reproduced median near-focus RGB edge contrast within 2 DN per channel at 60 ms. | Good 1.2 mm repeat. The 2.4 mm edge profiles clipped and exposures varied across apertures. |
| A4, wide iris ladder | Focus at 4.0 → 8.5 → 4.0 mm was 631.485 → 631.569 → 631.599 µm. The two 4.0 mm visits used 26 and 11 ms. At 26 ms, saturation affected every red and green strip somewhere in the sampled region. | The 0.114 µm return difference exceeds the shift from first 4.0 mm to 8.5 mm. An aperture-only shift is unresolved. |
| A6, wide defocus | Both 2.0 and 8.5 mm completed with 72 frames each, 47 distinct heights, and about ±10 µm coverage. Focus references were 631.483 and 631.678 µm, at 30 and 13 ms respectively. The standard detector failed on the 2048 px crops. Centering the analysis on the same 512 px sensor region used by A4 recovered eight edges per aperture. | In green, median local edge contrast at approximately −10/+10 µm was 19/31 DN at 2.0 mm and 3/9 DN at 8.5 mm. The median green undershoot at approximately −2/+2 µm was 17/23 DN at 2.0 mm and 0/3 DN at 8.5 mm. Green was unclipped in both sets. Red clipping reached 18% on one sampled edge at 8.5 mm. These comparisons describe this field and its delivered exposures. |
| A8, return | The matched 2.0 mm, 60 ms return was 631.532 µm, +0.110 µm from A2 at the same recorded XY. The 11 ms return was 631.441 µm. | A same-site repeatability check. The mounting plane remained unqualified. |
| Multilayer field | Three stacks at 2.0, 8.5 and 2.4 mm and an aperture repeat at 1.2 → 4.0 → 1.2 mm completed at one 50× field. The 1.2 mm focus return differed by −0.041 µm. | The same 20 hand-marked segments were measured at each diffraction aperture. The 4.0 mm stationary frame group contains green saturation. |

The transferred records contain no completed objective-transfer series, wavelength-matched series or multi-site held-out surface check. The first wide-defocus run stopped on a CSV field mismatch involving `combined_log_energy` and `combined_tenengrad`. The completed retry retained the earlier 2.0 mm reference and saved both science stacks.

## A4 camera saturation and model comparison

The DS-Fi3 RGB24 output stores 8-bit values from 0 to 255 DN per channel. The original overlays omitted the camera range when converting relative Fresnel predictions to DN. The revised plots autoscale each panel within the camera range. An affected profile point is marked and omitted from the fit and residual calculation only when clipped native pixels can change its along-edge median. Other points on the same curve remain in the comparison. The raw profiles, clipping fractions and masks are included.

| Wide-ladder visit | Red points retained | Green points retained | Fresnel RMSE on the same red/green points, R / G |
|---|---:|---:|---|
| 4.0 mm, 26 ms | 11,580/24,400 | 12,118/24,400 | 40.4 / 23.4 DN |
| 8.5 mm, 11 ms | 23,253/24,400 | 24,400/24,400 | 34.6 / 9.7 DN |
| 4.0 mm, 11 ms return | 23,543/24,400 | 24,400/24,400 | 34.7 / 9.7 DN |

At 8.5 mm, the relative material prior scaled to DN implied values above 255 at 11,937 of 23,253 usable red points before the camera range was applied. At the unclipped 1.2 mm return, the bounded camera prediction produced 91.2 DN red RMSE and 7.1 DN green RMSE. The red error persists when the recorded data have headroom.

The Au/oxide specimen hypothesis and optical parameters were frozen on green aperture data. The broadband replay approximates red, green and blue by 620, 540 and 460 nm respectively, and the saved model sets chromatic focus shift to zero. The bounded shape fit estimates the low and high intensity extrema from the usable points, constraining both to 0–255 DN. At 8.5 mm it reduces the in-sample red residual to 5.6 DN. That figure describes how the shape fits after its intensity has been learned from the same data. The independent material prior still misses red contrast.

## Hand-marked multilayer boundaries

Twenty strokes were extracted from `roi_0024_manual.png`. A straight line was fitted within each stroke, with 8% removed at either end. The other two near-focus crops registered within 0.23 px of the marked frame. Each of the 50 native frames per aperture was sampled along the fitted segments. The profile signs follow the camera axes. The color key supplies the layer pair, with the teal 5L–2L assignment approximate.

The table gives median absolute green-channel contrast in DN across the marked segments, using the two local bands 4–8 px from the marked line in the frame group closest to the independently measured focus.

| Marked pair | Segments | 2.0 mm, 27 ms | 2.4 mm, 14 ms | 8.5 mm, 14 ms |
|---|---:|---:|---:|---:|
| 1L–0L, blue | 8 | 8.20 | 3.60 | 1.82 |
| 2L–0L, red | 3 | 13.36 | 6.31 | 1.17 |
| 1L–2L, purple | 6 | 6.66 | 3.54 | 0.74 |
| 2L–4L, yellow | 1 | 31.78 | 22.69 | 31.39 |
| 4L–5L, green | 1 | 16.00 | 14.05 | 25.98 |
| Approximate 5L–2L, teal | 1 | 43.29 | 31.96 | 51.91 |

At matched 14 ms exposure, 8.5 mm gave lower green-channel contrast for the three marked thin-layer pairs and higher green-channel contrast for the three individual thicker-region segments. The 8.5 mm outer 1L and 2L boundaries were more visible in red, at 9.46 and 8.63 DN respectively. The sampled near-focus strips showed zero clipping. These contrasts describe the marked strips and recorded camera settings. The 27 ms condition supplies a separate exposure comparison.

## Why A1 failed

1. The first initialization stopped when changing Nikon scene 16 to 80 changed delivered exposure from 42.0 to 97.4 ms. The next attempt saved the 70-tile 5× overview and ranked outline. It then stopped because the first perimeter target had Y = 18.449 mm, beyond the approved minimum of 18.700 mm. Separate reviewed perimeter bounds cleared that blocker.
2. Two runs were stopped during conventional focus. The eventual perimeter sequence produced eight accepted local focus brackets, two per side. All eight finished edge detections were marked supported. The recorded Z/acquisition stage of initialization took about 30 minutes. Nine saved nearby searches were rejected before the workflow used broader searches. A separate 50× diagnostic stack around 638.95 µm also failed with flat or boundary peaks.
3. The final robust plane fit had 0.092 µm inlier RMS on six sites. It excluded both right-side measurements, whose residuals were +0.671 and +1.056 µm against gates of 0.173 and 0.211 µm. The four-side coverage check correctly prevented publication of that model as a mounting plane. The automatic route had already counted two locally focused points per side, so its completion criterion did not trigger a replacement for the missing side.
4. The manual right-side recovery found two interior LoG peaks at 626.018 and 625.812 µm, inside the 624.45–629.25 µm stack. Their 0.2064 µm gap exceeded the 0.200 µm gate by 0.0064 µm. The mean was still +0.707 µm above the six-point plane at that location. Widening the sweep or allowing that small direction-gap overage alone would therefore have left the right-side discrepancy unresolved.

The repeated positive right-side residual is consistent with a systematic focus-height difference. These observations cannot distinguish local surface shape from a repeatable bias in the physical feature selected for edge focus. A sharp edge ROI shows that the image has a usable focus peak. It does not establish that the peak represents the same physical surface as the interior crosses.

## What the saved points could have supported

An offline search enumerated subsets spanning all four sides and minimized the largest residual divided by the original per-point gate, `max(3σ, 0.10 µm)`. The best arrangement with seven points needed 1.473 times the gates. A six-point arrangement used at most 0.915 times the gates by omitting `top_3` and `right_2_alt`. Its plane is approximately

```text
Z [µm] = 659.671 − 0.862665 X [mm] + 0.292352 Y [mm]
```

It predicted 631.354 µm at the A2 cross, 0.068 µm below the independently measured height. An unconstrained weighted refit of that subset exceeds a point gate, and the feasible fit has only one top and one right inlier. The agreement at one interior cross makes this a useful provisional seed. Qualification would require repeated edge and interior evidence, especially on the right.

The smallest discriminating follow-up on the same mounting is a paired measurement at two separated right-side locations. At each, compare the detected rim ROI with a nearby visible feature confirmed to lie on the chip surface. Use the reviewed clearance and local best-focus bracket, with matched camera settings and a repeatable Z approach. If the rim alone reads high, choose inboard features for this side. If both measurements read high, add held-out interior measurements near the right before choosing a surface model. The initialization workflow should preflight scene and exposure alongside all candidate XY bounds, then request reviewed replacement sites when a fit loses side coverage. A quick local stack should use the current provisional plane as a seed once enough points exist, with the wider search reserved for measured misses.

The acquisition summary, estimator decisions, wide-defocus profiles and updated multilayer overlays are in `.local/dec11-review/`. The multilayer results include `manual-edges.json` and `manual-near-focus-contrast.csv` in the existing diffraction site directory.
