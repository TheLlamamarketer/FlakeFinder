# Wide defocus sweep and fast grid tests

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

20 November 2026, BOLOTIN18. Nikon DS-Fi3 at 2880 × 2048 RGB24, 60 ms exposure, gain 200, Nikon slot 4.

## Measured results

The 50× wide Z stack covered 600 to 700 µm in 2.5 µm steps in both directions. It retained 82 lossless 640 × 640 crops and returned to Z 625.40 µm. The whole cross visibly blurred at both ends. LoG at sigma 1 and Tenengrad both gave a sampled maximum at 625 µm in both directions.
On the same real pixels, LoG at sigma 2 kept the 625 µm sampled peak and reduced the endpoint scores to about 9–11% of peak, versus 53–63% at sigma 1. At sigma 3 and 4 the coarse sampled maximum moved to 627.5 µm. The metric replay includes per-image scores and direction summaries.

| Grid trial | Accepted | Time |
| --- | ---: | ---: |
| Original 3 × 3 | 6/9 | 11 min 52 s |
| Fast 3 × 3 | 9/9 | 5 min 07 s |
| Direct 2 × 2, five heights over ±0.4 µm, with fallback | 4/4 | 2 min 53 s |
| Direct 2 × 2, five heights over ±0.6 µm, with fallback | 4/4 | 2 min 25 s |

The fast 3 × 3 traversed the same nine cells in reverse order. It used 0.2 µm fine spacing and two frames per height. All forward/reverse peak differences were at most 0.062 µm. It retained 531 original 512 × 512 scored crops and the verified full-size image for each accepted site.
The narrow test accepted 0/4 directly. The wider run accepted 1/4 directly. It used the full sweep after optical rejection or a directional gap over 0.2 µm. The largest final directional gap in the wider run was 0.210 µm. These were short tests on the same patch.

The 6 sites shared by the original and fast maps had a median height change of +0.219 µm. The different acquisition orders and times leave stage drift and optical variability confounded. After subtracting the median shift, the largest discrepancy was 0.113 µm. Small-patch plane holdout errors had median 0.060 µm and maximum 0.094 µm.

## Scaling to a 50 by 50 grid

At the measured fast-grid rate 2,500 independently focused crosses would take about 23.7 hours of acquisition. The wider direct trial projects about 25.3 hours when scaled from its four visits including fallback. These projections exclude bulk export. Full-grid variability and long-run overhead are unmeasured.
For a focus surface, a 10 × 10 sampling grid across a 50 × 50 pattern would take about 57 minutes at the measured fast rate before adding holdouts and samples near large residuals. Wider-spacing prediction and interpolation still need validation across the full mount.

## Take-home files

- 01_wide_cross contains every original crop, the defocus contact sheet, the Z readings and the metric comparisons.
- 02_original_3x3 contains the original grid and reconstructed provisional heights.
- 03_fast_3x3 contains the faster grid, verified full-size images, the original scored crops and metric replays.
- 04a_direct_2x2_narrow and 04b_direct_2x2_wider contain the short-window trials and fallback evidence.
- 05_z_timing contains the real-image timing experiments, including their original crops.
- 06_reference contains the recipes, lab reports and walkthroughs.
- 07_comparisons contains side-by-side site heights, trial outcomes and acquisition-time projections.

The CSV and PNG files can be reviewed independently of the microscope. Capture protocols record the lab paths used during acquisition.
