# Cross focus archive and the first height map

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Source archive `FlakeFinder_focus_stacks_2026-11-18_182200.zip` from BOLOTIN18.
Reviewed 16 stack manifests, including the settling comparison, and inspected the
saved images. The earlier low-Z examples show textured edges. The last three
completed evening runs show the cross marking. The ZIP was read in place.

![Archived cross crops and forward/reverse LoG curves](2026-11-18_CROSS_FOCUS_CURVES.png)

| Local run time | Recorded objective | Sweep, µm | LoG forward / reverse, µm | Result |
| --- | --- | --- | --- | --- |
| 18:05:27 | Labeled 10×, slot absent | 630–650 by 0.5 | 638.892 / 638.468 | Both peaks interior. The 0.424 µm gap passes the original spacing check. Magnification needs review. |
| 18:11:17 | 50×, slot 4 | 637–640 by 0.1 | 638.903 / 638.691 | Both peaks interior. The 0.211 µm gap exceeds one sampled spacing, so `cross-height` withholds a single height. |
| 18:19:01 | 100×, slot 5 | 638–640 requested | — | Initial Z was 636 µm, outside this run's approved interval. Acquisition stopped before collecting samples. |
| 18:20:08 | 100×, slot 5 | 638–640 by 0.1 | Both sampled maxima at 638.000 | Lower-endpoint maxima in both LoG and Tenengrad. A bracketed 100× peak is still needed. |

In the best full frames, the earlier cross labeled 10× and the verified 50×
cross measure approximately 313 pixels across, with the same distinctive shape
and image position. The verified 100× cross is approximately 625 pixels across.
These dimensions were measured from the largest connected component after
thresholding the red channel near the cross. Review the 18:05 objective label
before using that run for a magnification comparison. The stack manifests contain
Nikon Z and frame metadata. A map still needs Tango XY and a physical cross ID
for each site.

## Offline replay

- Recomputed sigma-1 LoG and Tenengrad from all 558 original ROI PNGs in the three
  completed evening runs. The recomputed scores matched the manifest values.
  Both saved Z readbacks matched each commanded target at the recorded
  precision. The focus curves retain direction dependence despite this agreement.
- At 50×, Tenengrad fits were 639.146 and 638.955 µm. Sigma-2 LoG fits were
  639.155 and 638.955 µm. They moved the estimates by about 0.24–0.26 µm
  relative to sigma-1 LoG. Hold the metric, sigma and ROI rule fixed across
  sites. The 100× replay at sigma 2 still peaks at the lower endpoint.
- Subsampled the 50× sigma-1 LoG curves at all phase offsets. At 0.3 µm spacing
  all six fits passed with at most 0.017 µm change from the corresponding
  0.1 µm fit. At 0.5 µm all ten passed with at most 0.067 µm change. This replay
  supports trying a coarser **search** sweep on this cross. New acquisitions and
  different crosses still need validation.
- Used the existing cross detector with a 336 × 336 pixel template cut from the
  50× best frame at full-image coordinates (1190, 916), one scale, zero rotation
  and the default threshold of 0.65.
  It found exactly one cross in each of the other 185 saved crops. Correlation
  ranged from 0.937 to 0.995 and detected centers spanned 2 pixels in X. This
  tests one field through focus. Template transfer to neighboring crosses is
  the next test.

## First lab experiment

**Question.** Can we identify an adjacent cross and recover a repeatable focus Z
after leaving and returning to the reference cross?

**Experiment.** Use verified 50×, the same sample mounting and a fixed camera
setting and sigma-1 LoG. Have the operator center and label A, an adjacent B,
and A again using the established controls within verified clearance. Record
native Tango X/Y and Nikon Z before and after each fixed-site sweep, plus the
objective slot, cross ID, and stack folder. Use the [viewer](../VIEWER_LAB.md) or
the existing readback tools for coordinates and the
[bounded stack workflow](../FOCUS_STACK_WALKTHROUGH.md) for the sweep. Record
both approach directions. The archived 50× sweep used 0.1 µm steps and a 0.4 s
settle; the shorter-settle trial at 5× had flat curves.

**Review.** Require a visible cross edge in the ROI and an interior peak in each
direction. Compare A's fitted peaks separately by direction on both visits.
Agreement within one 0.1 µm sampled step is an initial repeatability check at the
archived step size. Use `cross-height` for its existing direction-agreement
check. If a peak lands at a boundary, review the ROI and obtain an approved
bracket. If directions disagree or A fails to repeat, retain the two fits and
test a consistent approach before adopting a single site height.

**After A–B–A.** Measure a 2 × 2 patch of labeled crosses to establish the row
and column vectors. Use the existing [offline grid plan](../CALIBRATION.md) to
lay out candidate XY positions. With four or more suitable measurements, test
the repository's plane fit and check it on an additional cross. Use the fitted
surface to seed local Z searches and record a measured height or a review flag
for each cross. Treat coordinated travel as a separate commissioning step.
