# December 17 classification preparation

The [2.4 mm focus replay](../2026-12-21/optical-replay/aperture-edge-ringing-50x.png) uses exact-height repeats. The earlier three-image average combined 624.50 and 624.60 µm. Across the marked 1L–2L boundaries, median red fringe excursion was **4.91 pp at 624.50 µm**, **6.35 pp at 624.60 µm**, and **8.31 pp at 624.70 µm**. At the same recorded height of 624.50 µm, the 2.0, 2.4 and 8.5 mm stacks give **7.18, 4.91 and 4.34 pp** respectively. The 2.0 mm profile uses interpolation between adjacent captured heights. Equal recorded stage Z is a control for mechanical height. The best-focus height varies across apertures.

The [averaged images and diffraction residuals](../2026-12-21/optical-replay/aperture-averages-and-edge-models-50x.png) cover both 1.2 mm visits and the 2.0, 2.4, 4.0 and 8.5 mm settings. Each average uses the repeat frames at the nearest recorded height to that visit's reference focus. All visits use the same gain, white balance and scene setting. Exposure varies by visit. The 4.0 mm green channel is clipped and excluded from the quantitative comparisons. Red and blue are scored on valid pixels.

The [model validation plot](../2026-12-21/optical-replay/aperture-model-validation-50x.png) separates 1L/2L interior color, absolute image predictions near the edges, and conditional diffraction profile shape. The color fits use the first 1.2 mm and the 2.0 mm visits, plus the separate monolayer spectrum for the dielectric model. The empirical aperture model gives **1.15 pp RMS** at 2.4 mm and **1.88 pp** at 8.5 mm for the six RGB contrasts. The fitted dielectric model gives **4.26 and 5.48 pp**, and the nominal 90 nm stack gives **44.87 and 39.50 pp**. The fitted dielectric parameters still reach their allowed limits. The conditional edge fit uses the measured plateaus. The 2D Abbe predictions instead take their contrast from the respective color models and use a representative wavelength per RGB channel. The empirical and optical models share the archived layer geometry. Iris diameter is an input to an effective illumination-cone model, without an independent calibration of the cone.

The Gaussian RGB renderer has lower full-image edge error than calibrated RGB + Abbe from 1.2 through 2.4 mm. At 2.4 mm the oxide-normalized edge RMS is **10.06 pp versus 11.55 pp**, while the Abbe profile error on the measured 1L and 2L plateaus is **1.67 pp**. At 4.0 and 8.5 mm the calibrated Abbe renderer reduces the edge RMS from **6.21 to 5.34 pp** and **6.15 to 5.92 pp**, respectively. The 4.0 mm numbers use red and blue. The interior red separation between 2L and 1L falls from **7.56 pp** at the first 1.2 mm visit to **5.26 pp** at 2.4 mm and **1.29 pp** at 8.5 mm.

The [updated 50× broadband comparison](../2026-12-21/optical-replay/broadband-image-prediction-50x.png) transfers the full December 11 image of the same terrace and adjusts RGB using the spatial SiO₂ signal. It achieves **1.92 DN RMS** on held-out unclipped December 17 pixels. The previous renderer combined transferred edge patches with coarse layer outlines and left part of the crop outside the annotated field. The independent capture covers that area and retains the measured edge texture. [December 17 averaged image](../2026-12-21/optical-replay/broadband-average-50x.png)

Replay the aperture analysis with `python -m tools.lab.dec21_aperture_models ../lab-data .local results/2026-12-21/optical-replay`. The output directory supplies the December 17 average. The cache root supplies the original December 11 edge annotation and the December 17 spectral replay. The native averages and detailed scores are written to `.local/dec21-aperture-ladder`.

## Pre-session classification baseline

The December 16 2.4 mm failure originates after the native-pixel gate. All 2,500 labeled oxide pixels entered classification. Their median normalized RGB was +8.3/+7.8/+7.3%, compared with the frozen oxide center of +4.5/+3.5/+3.7%. The median normalized oxide-class score was 9.76 against an acceptance cutoff of 1. This is consistent with the fitted background underestimating the local oxide. The original spatial fit used 39 blocks on the first independent field and 45 on its return. [Session evidence](../2026-12-16/SESSION.md) · [Background diagnostics](../2026-12-16/session-monolayer-background.json)

The offline experiment fits one robust quadratic per RGB channel to native block medians from alternating frames of the archived 2.4 mm bare-oxide burst. It estimates a new field's oxide level from the median of substrate-colored blocks. The opposite frames from the same bare field gave native-to-corrected block P95–P5 spreads of **9.36 → 1.08% red, 8.39 → 2.33% green and 8.33 → 2.77% blue**. This replay measures temporal repeatability at one site. It does not establish transfer across stage positions or isolate vignetting from wafer structure. The fitted gain is scoped to the 2.4 mm profile. The 2.8 and 3.2 mm profiles use the available registered intermediate training frames and a field-level oxide estimate. [Fit audit](fit/oxide-fit.json) · [Profiles](fit/profiles.json)

| First 2.4 mm visit, separate field | Oxide recall | 1L recall | 1L assigned 2L |
|---|---:|---:|---:|
| Frozen December 15 profile | 0 / 2,500 (0.0%) | 1,240 / 1,296 (95.7%) | 2 / 1,296 (0.2%) |
| Experimental normalization and refit | 2,446 / 2,500 (97.8%) | 416 / 1,296 (32.1%) | 327 / 1,296 (25.2%) |

The return had 96.2% oxide recall and 37.0% 1L recall with the experimental method. The holdout supplied neither fit pixels nor a threshold. The change combines a spatial gain, a different field-level normalization and a retrained classifier. This comparison therefore cannot isolate their effects. The initial corrected oxide control still had 54.0% rejected pixels and 15 apparent false candidates in 0.344 mm² (43.7/mm²). This is the **same site used to learn the field**. It is not a transferable false-positive estimate. The current model fails the suggested release screen. Keep the 2.4 mm map exploratory. [Holdout confusion](holdout-confusion.csv) · [Same-field oxide counts](oxide-density-same-field.csv)

The minimum new 2.4 mm transfer check is five untouched native frames at each of two new nonoverlapping bare-oxide positions using the validation/mosaic exposure, with matching camera and optical metadata. Repeat those two fields at 2.8 and 3.2 mm for the aperture comparison. The separately verified 1L field is the independent class check at all three apertures. The small number of fields limits generalization to this chip and setup. The training replay uses spatial blocks from one field. Small oxide support makes its same-field oxide counts inadequate for an acceptance claim. Classes 3L and 4L lack clean supported interiors at 20×. The right-hand A/B labels stay provisional. [Acquisition and processing runbook](../../docs/lab/2026-12-17_CLASSIFICATION.md)

The [five-slide PDF](presentation/WSe2-supervisor-briefing.pdf) and separate PNGs use completed measurements. The map slide replays a 450 µm crop of **one archived native 20× field**. A new mosaic and actual 540 nm data await the lab session. The December 16 band originally recorded as 540 nm is shown at physical 560 nm. The spectral points are relative camera contrasts flagged for review. [Narrowband audit](../2026-12-16/NARROWBAND.md)

## Reproduce the fit from the archive

```powershell
$D = '../lab-data/2026-12-16'
$Layers = "$D/Layers and aperture/layers"
$Bare = "$D/Calibration/high-snr_20261216_130720_289441_2d50bf"
$R = 'results/2026-12-16'
$FitReplay = '.local/dec17-fit-replay'
python -m tools.lab.dec17_review fit "$Bare" ../lab-data/2026-12-15 "$Layers/annotated-intermediate-20261216-134817" "$R/session-field-registration.json" "$R/profiles.json" $FitReplay
python -m tools.lab.dec17_review review "$FitReplay/profiles.json" "$R/objective-matrices.json" .local/dec17-holdout "$Layers/verified-mono-20261216-124602" --kind holdout --mask "$D/Reviews/reviews/offline-20261216-131122/independent-mask.npy"
python -m tools.lab.dec17_review review "$FitReplay/profiles.json" "$R/objective-matrices.json" .local/dec17-oxide "$Bare" --kind oxide
python -m tools.lab.dec17_review mosaic "$FitReplay/profiles.json" "$R/objective-matrices.json" .local/dec17-single-field-replay "$Layers/verified-mono-20261216-124602"
```

Use the project Python executable if the Windows alias is unavailable. The replay writes into fresh directories. The native source images remain in the archive.
