# 20× Wafer/IC · source-only color audit and mask fusion

[Five fields: contrast, pixel calls and surviving interiors](subdivision.png) · [RGB transfer and cross-view agreement](consistency.png) · [Ranked review](shortlist.csv) · [Secondary queue](secondary.csv) · [Every original proposal](audit.csv)

**Only sites 138 and 1 have a supported layer interior among the five priorities.** Keep 11, 63 and 145 for inspection. No label establishes that they are false positives. At 63 the nearest retained mask in any corresponding view is 20.32 µm from the proposal center. At 11 and 145 the respective views have no surviving mask. [Local evidence](shortlist-support.csv) measures a roughly 10 µm square around each proposal. A segment-like color triggers subdivision only. It never gives a thickness or material fraction.

## What changed

All four ZIP inputs matched the archived CSVs after line-ending normalization. The supplied reranker was independently run in local storage. Its site order **138, 1, 11, 63, 145** and scores agree with this implementation to within 0.00000005. Frozen candidates and their scores are retained. The old ten visits include two of these sites, leaving eight lower-priority visits. Together they give thirteen sites. The [sensitivity sweep](sensitivity.csv) gives two, five, five and six groups for 1, 1.5, 2 and 2.5 pp RMS tolerance. The default is 2 pp RMS. The color distances in audit.csv are three-channel Euclidean norms in percentage points. The priority score describes search quality, not probability. The gap between competing distances measures class separation.

| Class centers | Region-balanced error (pp RMS) | Separate mono (pp RMS) | Nearest matches |
|---|---:|---:|---:|
| Frozen 50× Linear | 3.732 | 4.174 | 2/7 |
| Tone-only mapping | 3.228 | 3.493 | 2/7 |
| Archived 50× scene 16 | 1.540 | 1.634 | 7/7 |
| Archived 20× scene 16 | 0.449 | 0.556 | 7/7 |

The empirical centers use the earlier 20× A/C mean and B profile alone. The linear and tone estimates both favor 2L in all five known monolayer windows. RGB contrasts on seven small windows are in [controls](controls.csv), with RMS over channels, then equal weighting per region. This is post hoc. A, B and C are repeated views of the same training terrace. The separate monolayer was known from the original frozen evaluation. Neither new whole-chip accuracy nor a physical thickness calibration follows.

## Whole-chip result

The 620 cached frame pairs took 26.1 seconds to classify and extract, excluding decoding, calibration, figures and registration. Search processes every field before joining any discovery records or control coordinates. The pixel map distinguishes oxide-like (0), mono-like (1), bi-like (2) and unknown (255). 28.75% of samples were unknown including boundaries and unsupported substrate. [Counts](coverage.csv) include repeated views. The 2×2 binning and background estimates are from the frozen experiment. The same 12 pp² color threshold, class-wise opening and 5 µm inscribed diameter reproduce all **15** prior empirical observations. The extended shape alternative (≥5 µm length, ≥25 µm² area and ≥2.4 µm inscribed diameter) added none. [Area comparison](repeat-comparison.csv). Subdivision rescued the annotated terrace for review, but supplied no additional physical discovery beyond the prior region pass.

The algorithm erodes interiors, checks robust median color and scatter and separately counts oxide, unknown pixels and high excursions in each ring. It retains multiple neighboring classes even at high halo. The candidate reference holds 92% mono-like coverage. A/C are mono-like and B bi-like throughout their annotated windows in both views. The neighboring debris, fragments and unlabeled oxide population still lack independent verification. [Window coverage](window-fractions.csv) · [View-level evidence](components.csv).

The same 15 observations form **six registered layer regions** at two principal locations. Multiple views can split one connected mask. Fuse registered same-layer masks with at least 25% coverage of the smaller mask. Opposite cores overlapping by 15% of the smaller core cause abstention for the affected groups. No conflict passed this threshold. Registration used red texture in the overlap before mask fusion, with a 24-cell search and correlation above 0.5. [Four links](texture-links.csv) moved by up to 18.1 native pixels. Median mask intersection/union across 12 overlapping pairs rose from **0.672 to 0.888**. The isolated field union shrank from 678.5 to 548.5 µm². This measures registration consistency. The shift does not establish an absolute boundary. [Registered unions](texture-unions.csv) · [Paired residuals](texture-agreement.csv) · [Archive-only comparison](agreement.csv). The 0-based tile index is distinct from the 1-based acquisition ID.

Run from the checkout after the [20× cache and baseline](../chip20/README.md) are available.

```powershell
python -m tools.lab.chip20_refine
python -m pytest -q tests/test_chip20.py tests/test_chip20_refine.py
```

Per-tile labels and sparse interiors remain under .local/field20/subdivision. The ZIP is unnecessary for replay with the published baseline inputs. No scene-80 thickness threshold, new fit or sample motion is involved.

