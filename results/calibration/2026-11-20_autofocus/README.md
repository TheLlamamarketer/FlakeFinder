# Offline autofocus replay

[Frame inventory](frames.csv) · [Per-frame scores](scores.csv) · [Peak estimates](estimates.csv) · [Paired comparisons](comparisons.csv) · [Reduced sampling](resampling.csv)

| Run | Frames | Measured Z available | Image sizes | Exposure records (µs) | Median image load (ms) |
| --- | ---: | ---: | --- | --- | ---: |
| fast | 531 | 531 | 512×512 | 60000 | 3.66 |
| narrow | 296 | 296 | 512×512 | 60000 | 3.68 |
| outer | 320 | 320 | 512×512 | 60000 | 3.35 |
| settled_0p1 | 44 | 44 | 512×512 | 60000 | 3.46 |
| wide | 82 | 82 | 640×640 | 60000 | 4.05 |
| wider | 249 | 249 | 512×512 | 60000 | 3.37 |

Image load includes decoding. Metric runtime includes the derivative and ROI reduction. Grayscale conversion, disk read and fixed-mask construction are outside metric runtime.

Curve estimates, including rejected fits and single-position records: 8565. Raw scores are in native metric units. Frame-index curves preserve manifest order within each sweep.

[Raw grayscale curves](focus_curves_all.pdf) · [Example focus curves](focus_curves.png) · [RGB comparison](rgb_focus_curves.png) · [Image overview](image_overview.png) · [ROI placement](roi_placement.png) · [Peak fits](peak_fits.png)
