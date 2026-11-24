# FlakeFinder progress figures · 25 November 2026

**Main sequence** · WSe₂ color plots → substrate removal → SiO₂ mask screen and
shape comparison → the missed terrace → one focus figure. Start the close-ups
with `monolayer_105.png` and `monolayer_122.png`.

| Figure | What to point out |
| --- | --- |
| [01 · WSe₂ reference and RGB fractions](01_wse2_reference_rgb.png) | The hand-labeled 1L–5L terraces form distinct groups on this flake. The RGB fractions divide out total intensity. Blue is implicit because the fractions sum to 100%. |
| [02 · Substrate removal](02_wse2_substrate_removal.png) | The 4.5% gate removed 82.4% of field pixels and retained every labeled interior pixel in this reference. Both density plots use equal bins and a shared logarithmic count scale. The remaining pixels include flakes and other sources of contrast. |
| [03 · Layer contrast](03_wse2_layer_contrast.png) | Red changes non-monotonically with annotated thickness. Joint RGB carries information that a single brightness cut drops. The ranges describe pixel variation within this reference sample. |
| [04 · Mask geometry](04_sio2_mask_screen.png) | Select reasonably broad, solid terraces. Image 109 is fragmented, while 122 passes the screen. Teal denotes qualifying shapes and gold denotes other annotation pixels. |
| [05 · Shape results](05_sio2_shape_results.png) | In 10 screened views, 19/22 shapes matched a contrast proposal. Whole-shape color kept 18/22, with 45 proposals instead of 765. Pixel-first color kept 13/22. The control counts refer to a separate set of 12 views labeled `no mono`. |
| [06 · Color failure](06_sio2_color_calibration.png) | Image 122 had proposals for both eligible terraces. The three-channel color cutoff rejected both, including the one with IoU 0.54. |
| [07 · Focus](07_focus_color.png) | Fine-scale grayscale peaked at a sampled height of 624.00 µm. The σ = 3 px curve picked 625.75 µm. The fitted blue-to-green spread was 1.47 µm at σ = 1.5 px. |
| [08 · Objective transfer](08_wse2_objective_transfer.png) | The same WSe₂ flake keeps similar RGB contrast on refocus at 100×. The frozen 100× classifier had zero correct predictions on the evaluated lower-magnification layer interiors. |

## Methods for questions

- **Color and substrate.** The automatic fit uses the median RGB in quiet image
  tiles and a robust quadratic surface to capture smooth spatial illumination.
  A 5 × 5 bilateral filter reduces noise while limiting mixing across sharp edges.
  The signed feature is (C_c = 100(I_c-B_c)/B_c) in each channel, with (I_c)
  the filtered recorded intensity and (B_c) the local fitted substrate.
  The gate removes pixels within ±4.5% of the substrate in all three channels.
  It can remove faint features elsewhere. Reported contrast is in camera
  digital levels, and the fit assumes bare substrate dominates the field.
  Labeled interiors exclude a narrow boundary margin to reduce mixed pixels.
- **Mask screen.** Use 8-connected shapes with area ≥300 px, maximum inscribed
  diameter ≥10 px and enclosed-hole fraction ≤12%. The image passes when those
  components account for ≥60% of its monolayer mask area. At the fixed area
  floor, width floors of 8, 10 and 12 px retain 10, 10 and 9 views. The 12 px
  floor excludes image 122. These exploratory criteria select masks suitable for
  comparing outlines. They use the 1440 × 1024 analysis grid and never enter
  the detector. Image 7 repeats the annotations in 123 and is counted once.
- **Shape-first comparison.** Ignore near-substrate pixels, group the remaining
  RGB contrasts into eight color groups, and find broad connected components.
  A minimum size and width reject speckles and thin bridges. The shape-first
  method compares each region’s median RGB contrast with a Gaussian color
  model learned on five separate SiO₂ images. The model cutoff is the 99th
  percentile of training-pixel squared distance to the model center.
  A score at or below 1 means the distance is within the cutoff. The
  best-overlap proposals in image 105 scored 0.43 and 0.53. Those in 122
  scored 1.24 and 1.48. The ellipses show 2D projections of the same 3D acceptance
  region. A one-to-one match requires intersection over union ≥0.50. The
  legacy masks label 1L only. The WSe₂ comparison at 100× is same-flake repeatability.
- **Focus.** The 50× data come from one recorded increasing-Z stack of a
  colored cross. A Laplacian of Gaussian measures image curvature at a chosen
  spatial scale. Each plotted score curve is divided by its own maximum in
  620–628 µm, and dots mark the sampled maxima. Channel peak offsets describe
  the target and imaging system together. The data establish behavior on this
  cross. [Dense stack measurements](../../calibration/2026-11-23_dense_stack/REPORT.md)

## Literature

- Li et al. measured RGB intensity differences relative to bare substrate for
  several materials, including WSe₂ on 90 and 300 nm SiO₂/Si, and checked thickness
  by AFM. Their paper says the contrast differences “were collected and
  tabulated, serving as a standard reference.” The local division by (B_c)
  is the normalization used in this project. [Li et al., ACS Nano (2013), equations 1–4 and Methods](https://arxiv.org/pdf/1310.6863)
- Sterbentz, Haley and Island kept all three digital color channels and fitted
  Gaussian mixture models for optical image segmentation. Our grouping uses
  k-means with a separate connected-shape step. [Sterbentz et al., Scientific Reports (2021)](https://pmc.ncbi.nlm.nih.gov/articles/PMC7970966/)

**Reproduce.** From the repository root, run
`python -m new_functions.presentation_figures`. The close-ups come from
`python -m new_functions.sio2_regions`. The CSV and JSON files record the
screen decisions, shape counts, proposal scores and layer contrast ranges.
