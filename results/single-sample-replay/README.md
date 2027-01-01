# Single-sample offline run

[Whole chip and ranked crops](review.jpg) · [Candidate table](candidates.csv) · [Scan settings and hashes](scan.json) · [Tile registration](matches.csv)

## December 2, 20× WSe2 on oxide

The integrated reader assessed all 620 fields from 1,240 original RGB files. Each pair was averaged in float and binned 2×2. The 117 s CLI run with two workers wrote 15.33 MB before the final summary. This includes decoding, storage and thumbnail composition. A four-worker replay took 64 s, with different concurrent system load. Neither measures microscope throughput.

| Offline pass | Ranked regions |
|---|---:|
| Reviewed scalar full-resolution gain, basic geometry, stage positions | 10 |
| RGB median substrate field, basic geometry, stage positions | 12 |
| RGB median, frozen extended-size exception and coherent interior checks, registered views | 7 |
| Published registered unions | 6 |

A rectangular stage-space query also found the isolated field in four overlapping views and yielded one ranked result. This checks selection after the full run.

The final pass produced 19 component records including four rejects. The 15 retained observations come from the same six zero-based fields as the earlier 15 observations. Four high-correlation links corrected overlap displacement. Distance matching on 12× thumbnails uses the inscribed center, whereas the historical pass compared registered masks and allowed pieces within the same tile to join. The new one-view 2L-like piece in field 228 remains separate. These counts do not measure false positive rate. The joint changes in the last pass prevent attributing the count difference to registration alone.

The isolated visual monolayer ranks first in four views. The main terrace has operator-reported PL evidence of monolayer and bilayer material. Both empirical color classes occur there. Its colors contributed directly to the profiles, so this is a repeatability check. No candidate receives automatic confirmation. The smaller nearby terrace remains missed. The prior [failure analysis](../chip20-reference/README.md) shows a narrow color trace lost during opening and an adjacent strip outside both color classes. The 20× data have nonlinear camera processing. The empirical similarities are uncalibrated. White balance and scene come from the plan, aperture is missing.

## Archived focus behavior

[Sampling](n.csv) · [Offset and stride](n-offset-stride.csv) · [Objective](n-objective.csv) · [Direction](n-direction.csv) · [Feature proxy](n-feature.csv) · [Flags](flags.csv) · [Surface holdouts](surface.csv)

Of 493 readable direction groups, 322 passed the full-sweep checks. The remaining 171 include 89 flagged only for a boundary maximum. The reader skipped 36 incompatible manifests. We used one recorded crop per position and the median Tenengrad score of multiple textured subregions. Feature tags derive from journal paths. Sweep comparisons use withheld scores relative to the accepted full curve from the same stack. The windows are overlapping and the offsets and strides count recorded positions. Acquisition time, missing stacks and independent surface truth cannot be inferred from those comparisons.

| Positions | Accepted / eligible | With accepted dense peak | Median absolute difference | P95 | Above 1 µm |
|---|---:|---:|---:|---:|---:|
| 3 | 121 / 2940 | 79 | 0.139 µm | 1.505 µm | 6 |
| 5 | 650 / 2604 | 574 | 0.022 µm | 0.276 µm | 13 |
| 7 | 706 / 1855 | 635 | 0.012 µm | 0.233 µm | 12 |

122 paired accepted forward/reverse sweeps differed by 0.051 µm median and 0.293 µm at P95. The dense focus acceptance rate on the flake family was 53/93. Sparse rejections make bounded recovery important. Agreement conditional on acceptance cannot establish the true focal surface.

The November 27 cross array used a seed and 13 subsequent visits. Predict each height before adding its accepted observation. The robust global plane had 0.131 µm median absolute discrepancy, with an 8.37 µm early miss. In a separate holdout exposing only the western side, the global and weighted local planes scored 0.127 and 0.141 µm median across seven eastern sites. The triangulator abstained on all seven. This planar control provides no PDMS validation.

## Checks and boundaries

The initial suite reported 390 passes and two skips. The integrated suite reported 402 passes, two skips and 41 subtests. The Qt offscreen browser opened this catalogue and exercised the mask and original-image controls. Stage tests used simulated feedback. Temporary output under .local/full-d includes a restorable catalogue and source pointers.

See [controls, profiles and commissioning](../../docs/single_sample.md).
