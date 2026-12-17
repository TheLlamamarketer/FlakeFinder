# December 17 classification preparation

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
$D = '../lab-data/2026-12-16/research/winter-2026'
$R = 'results/2026-12-16'
$FitReplay = '.local/dec17-fit-replay'
python -m tools.lab.dec17_review fit "$D/high-snr_20261216_130720_289441_2d50bf" ../lab-data/2026-12-15 "$D/layers/annotated-intermediate-20261216-134817" "$R/session-field-registration.json" "$R/profiles.json" $FitReplay
python -m tools.lab.dec17_review review "$FitReplay/profiles.json" "$R/objective-matrices.json" .local/dec17-holdout "$D/layers/verified-mono-20261216-124602" --kind holdout --mask "$D/reviews/offline-20261216-131122/independent-mask.npy"
python -m tools.lab.dec17_review review "$FitReplay/profiles.json" "$R/objective-matrices.json" .local/dec17-oxide "$D/high-snr_20261216_130720_289441_2d50bf" --kind oxide
python -m tools.lab.dec17_review mosaic "$FitReplay/profiles.json" "$R/objective-matrices.json" .local/dec17-single-field-replay "$D/layers/verified-mono-20261216-124602"
```

Use the project Python executable if the Windows alias is unavailable. The replay writes into fresh directories. The native source images remain in the archive.
