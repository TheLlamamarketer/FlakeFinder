# December 17 supervisor briefing

## Result to present

The December 15 20× sweep found a stronger monolayer-to-oxide red signal at maximum aperture. The three-box red contrast moved from −5.45% at 1.2 mm to −12.45% at 8.5 mm. The registered full-mask replay supports a useful adjacent-layer comparison at both 2.4 and 8.5 mm. Its 1L-to-2L mean red gap was 8.00 percentage points at 2.4 mm and 6.77 at 8.5 mm. The pooled spatial Mahalanobis distance was 3.99 and 5.69, respectively. Raw channel gap and covariance-weighted separability capture different properties of the distributions. [December 15 measurements](../2026-12-15/README.md) · [Full-mask profiles](mask-profiles.png) · [Adjacent-layer statistics](adjacent-separation.csv)

| Same-field spatial holdout | Correct 1L pixels | Correct 2L pixels |
|---|---:|---:|
| 2.4 mm, one frame | 79.3% | 92.2% |
| 2.4 mm, five frames | 89.9% | 93.8% |
| 8.5 mm, one frame | 73.7% | 94.2% |
| 8.5 mm, five frames | 92.2% | 94.7% |
| 2.4 plus 8.5 mm, five frames each | 92.8% | 95.0% |

These are pixel recall figures on separated 40-pixel blocks of the annotated field. Unknown pixels count as misses. The five-frame model and the one-frame comparison use the same acquisitions and fixed spatial split. The evaluation set contains 3,035 1L pixels, 1,669 2L pixels and just 72 verified oxide pixels. Mosaic false-positive density, independent-monolayer transfer and 3L classification performance await measurement. [Classification replay and confusion counts](classification-replay.csv)

## Where the thickness claims stop

The replay projects all 1–5L masks with the saved annotation transform. It retains whole-mask distributions and measures class covariance after excluding a three-pixel band near boundaries and unusable pixels. The 3L and 4L masks project to 115 and 264 pixels. Both have zero usable interiors after erosion. Their whole-mask values and boundary samples are exported, and the certified training classes in this replay are 0L, 1L, 2L and 5L. A new, wider native 3L interior verified at higher magnification is the next scientific requirement. The separate verified monolayer on the same physical chip is reserved completely for transfer evaluation. [Mask support](mask-support.csv) · [Boundary plot](boundary-profile.png)

## Acquisition readiness

- Recovery checks the saved focus crop independently of the science ROI. Shortened defocus is explicit and budgets the upward approach inside the verified interval. On the archived wide-iris geometry, the 1.0 µm half-range would have been reduced to 0.8 µm, with nine heights and a 1053.40 µm approach.
- The full 20× reference replay accepted 9 of 10 annotated brackets. Keeping all positions with one frame per height accepted the same 9, with a maximum 0.020 µm difference against the full fit. In the five cropped cases, the every-other-position single-frame replay accepted four. The maximum difference among accepted cropped replays was 0.044 µm. Median retained-operation time was 51.4 s versus 98.8 s for the full crop bracket. The sparse bracket is opt-in and falls back on a rejection. The time figures are estimates from saved frame and movement timings. [Focus replay](focus-brackets.json)
- Native mosaic scoring reuses the region contrast models, keeps substrate and unknown explicit, reports physical dimensions and a score margin, and marks approximate cross-tile duplicates. Combined scoring requires matched routes and a supported image translation. The exposure and camera profile are traced per aperture. Independent geometry, real mosaic accuracy and the automated iris sequence in a live mosaic still need hardware verification.
- Offline verification passed 255 instrument tests and 39 subtests. The 21 operator examples passed parser checks, including nine launcher dry runs. A synthetic matched-mosaic test exercised the 20× iris switch, delivered camera profile checks and route reuse.

## Run and reproduce

- [December 16 operator command sequence](../../docs/lab/2026-12-16_COMMANDS.md)
- `python -m tools.lab.dec16_focus_replay ../lab-data/winter-2026 results/2026-12-16`
- `python -m flakefinder.analysis.layer_profiles replay ../lab-data/winter-2026 results/2026-12-16`
- [Profiles for original-tile evaluation](profiles.json) · [Archived native pixel-to-stage matrices](objective-matrices.json)
