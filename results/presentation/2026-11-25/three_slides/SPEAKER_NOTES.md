# FlakeFinder · 25 November 2026

[Three-slide PDF](FlakeFinder-three-slides.pdf) · [1. Color](01_layer_color.png) ·
[2. Candidates](02_monolayer_candidates.png) · [3. Focus and tilt](03_automation_focus_tilt.png) ·
[Separate WSe₂ outline comparison](WSe2_manual_vs_predicted_outlines.png)

## 1. WSe₂ layer color and local substrate contrast

**Message.** The earlier WSe₂ reference provides a measured optical fingerprint for five annotated layer classes.

**Say, about 50 seconds**

> This is our earlier 100× WSe₂ reference on 90 nanometers of oxide. The three images show the same crop. The middle image marks the manually annotated terraces, and the right image dims pixels that are close to the estimated substrate color. For this field, that removes 82.4 percent of pixels and keeps every annotated interior pixel. On the color plot, gray shows the complete pixel population, including mixed boundaries and unlabeled material. The outlines indicate where each annotated class tends to fall. Red and green fractions locate each color in the normalized RGB plane because the blue fraction is fixed by their sum. The plot below retains each channel’s signed contrast relative to the local substrate. The measured separation characterizes this reference flake.

- **Source and provenance.** `data/wse2/images/reference.tif` matches the Uni archive’s
  `20261106 WSe2/WSe2 test02.tif` byte for byte. Masks are `data/wse2/masks/1L.tif`
  through `5L.tif`. The 10 µm bar uses the reference calibration of 0.02934 µm/px.
  The earlier reference series is distinct from the 23 November Nikon runs on slide 3.
- **Reading the plots.** The previous scatter capped each group at 2,000 points.
  This plot counts 16,016,749 nonblack pixels in 0.10 percentage-point bins
  with logarithmic shading. The axes contain all but 102 of them. The colored
  outlines enclose bins containing 90% of each group’s smoothed histogram mass
  (Gaussian width one bin). The earlier ternary plot used equivalent coordinates
  in the same fraction plane. Dividing by total intensity discards overall brightness.
  Contrast uses (C_c=100(I_c-B_c)/B_c), with lightly filtered recorded intensity
  (I_c) and a quadratic local substrate estimate (B_c). The gate requires at
  least one channel to differ by 4.5%. Error bars span the 10th to 90th interior
  pixel percentiles. These are recorded RGB values and within-flake variation.
  Li et al. used per-channel substrate differences and checked thickness by AFM.
  [Li et al., ACS Nano (2013), equations 1–4 and Methods](https://arxiv.org/pdf/1310.6863)
- **Outline comparison.** The separate WSe₂ figure uses the original region IDs
  in `results/wse2/regions/data/region_instances.tif` and their layer labels
  in `regions.csv`. The predicted outlines use the same reference RGB and its
  hand masks to calibrate layer colors. This is a same-field comparison.

## 2. From optical contrast to monolayer candidates

**Message.** Whole-region color narrows the candidate list. It can retain a connected shape that merges two annotated terraces.

**Say, about 50 seconds**

> These are two existing, labeled SiO₂ images. Each row shows the same patch four ways. We group similar substrate-relative colors into connected candidates, then compare each shape’s median color with a model fitted on five separate images. In 105, the two thin hand-drawn terraces in the crop survive. In 115, one retained shape covers parts of both A and B. A passes our overlap threshold, while B remains unmatched as its own terrace. Across 22 selected annotations in 10 views, shapes alone matched 19. Applying color to whole shapes kept 18 matches and cut 765 proposals to 45. Pixel-first color gave 13 matches and 38 proposals. Full-chip recall remains to be measured.

- **Source and definitions.** Images `105.jpg` and `115.jpg` are from
  `2d-finder/Dataset/test/Test/SiO2/mono`. The matching hand annotations are in
  `2d-finder/Dataset/training/Training/SiO2/Mask/mono`. Acquisition settings and
  material provenance are unconfirmed in this legacy set. The crop scale bars
  come from each JPG’s embedded 10 µm bar, spanning approximately 208 and 211
  original pixels. The full-resolution RGB crops are shared across columns.
- **Limits.** Annotation IoU is intersection area / union area, evaluated
  one-to-one at ≥0.50. Usable geometry was screened independently of predictions.
  Both slides use the same local substrate normalization and 4.5% contrast
  gate. The candidate stage keeps shapes with a measurable color difference,
  including other terraces. In the displayed crops, 18% of retained pixels in
  105 and 21% in 115 fall outside the hand-drawn 1L masks. The annotations
  establish 1L locations only. Image 122, which stays in the screened
  benchmark, illustrates a different failure. The color cutoff rejects its
  proposal with IoU 0.54 and its weaker proposal with IoU 0.49. The earlier
  technical set records the mask criteria and unscreened controls.
  [Screened counts](../screened_shape_results.csv) · [Technical notes](../FIGURE_NOTES.md)

## 3. Automating acquisition and mapping focus

**Message.** The current Nikon system acquired repeatable focus data and measured a local tilt. The 9×9 run still required supervision and retries.

**Say, about 55 seconds**

> This is the current Nikon microscope. The three pictures are taken from the same 50× cross stack, and the numbered dots show their actual heights on the grayscale focus curve. The sampled peak is at 624 micrometers. The fitted blue and green peaks differ by roughly one and a half micrometers on this cross. On the right, we measured every other row and column of a 9-by-9 lattice. The 25 focus heights give a local tilt of 0.087 degrees. The error bars show the estimated uncertainty of the focus heights. The next milestone is reliably focused, consistently exposed autonomous acquisition, then a flake calibration specific to each objective.

- **Sources.** BOLOTIN18, 23 Nov 2026, Nikon DS-Fi3, 50× slot 4. Manual 40 ms,
  gain code 100 and full RGB24 are recorded in the lab archive. Under
  `FlakeFinder_2026-11-23/lab_results`, the files are
  `dense_z_20261123_172549_004375/frame_{026,036,048}.tiff`,
  and `sparse_9x9_final_20261123_164443_139816/products/{sites.csv,mosaic.png,summary.json}`.
  The archive recipe’s horizontal 50× pixel-to-stage scale supplies the cross bar.
- **Definitions and limits.** The curve is grayscale Laplacian-of-Gaussian energy
  at σ = 1.5 px, divided by its maximum over 620–628 µm. The RGB offsets use
  the recorded five-point local fits over that band and concern one colored cross.
  The 3D plot uses centered motor XY and increasing-Z fitted focus heights, with
  Z relative to the plane at the mean XY. Grid scoring used LoG σ = 2 px. Bars
  show the mapper's per-site `error_um`, the quadrature sum of its increasing-Z
  fit uncertainty and the forward/reverse height difference. This is a heuristic
  error estimate. The dense trace has one exposure at each height. The angle
  comes from the fitted slope magnitude after converting µm/mm to a unitless ratio. It describes an optical
  focus surface, with vertically exaggerated axes. The sparse run resumed after
  a Tango position-response interruption. Fully autonomous recovery, objective
  offsets beyond verified settings and repeatable exposure selection remain open.
  A verified earlier 5×→10× switch changed Z readback by −10 µm under that recipe.
  Separately, the earlier WSe₂ 100× model gave zero correct layer calls at
  20×, 10× or 5× in evaluated interiors because the measured color signatures
  shifted with imaging conditions.

## Reproduce

Run `python -m new_functions.presentation_slides` from the repository root.
Use `--archive "path/to/FlakeFinder_2026-11-23/lab_results"` if the archive is
stored elsewhere. The plot also reads the existing
`results/calibration/2026-11-23_dense_stack/{frames,scores,estimates}.csv`
and replays the existing region methods on images 105 and 115.
`measurements.json` records the color counts, example overlaps and plane fit.
