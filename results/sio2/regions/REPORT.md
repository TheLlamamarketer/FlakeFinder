# Connected flake shapes in the SiO₂ images

The WSe₂ workflow transferred as a way to **find connected optical terraces**.
With no masks or learned layer colors, it found at least one annotated monolayer
shape in every positive image and matched **40 of 54** individual shapes. It
also found hundreds of other regions. Calibrating the median color of each
whole shape on five separate SiO₂ training images kept **39 of those 40** matches
and removed most proposals. The frozen WSe₂ layer colors gave zero matches.

## Shape benchmark

A match requires one predicted region and one annotated region to share at least
the stated fraction of their combined area (intersection over union, or IoU).
One large outline cannot get credit for several smaller annotations. Counts
include annotations of at least 60 analysis pixels.

| Method | Shapes matched at IoU ≥ 0.50 | Shapes matched at IoU ≥ 0.25 | Regions in 13 positive images | Regions in 12 `no mono` controls |
| --- | ---: | ---: | ---: | ---: |
| Mask-free contrast groups, then connected shapes | 40/54 | 50/54 | 1,146 | 731 across 12 images |
| Mask-free shapes, then classify median color with SiO₂ calibration | **39/54** | 47/54 | 77 | 11 across 5 images |
| SiO₂ calibration per pixel, then connected shapes | 27/54 | 35/54 | 51 | 6 across 3 images |
| SiO₂ calibration per pixel, every disconnected piece counted | 36/54 | 49/54 | 2,563 | 1,483 across 12 images |
| Frozen WSe₂ 1L–5L model, then connected shapes | 0/54 | 0/54 | 0 | 0 |

The mask-free run captured 98.9% of annotated area somewhere in its proposals.
The 40 individual matches are a more demanding result because the test checks
the outline and distinguishes separate objects. Whole-shape color kept 95.2% of
annotated area in the calibrated proposals and reduced the control count from
731 to 11. Applying color before shape removed more control detections and also
lost more useful monolayer outlines.

The larger terrace in `mono/105` splits into several contiguous color regions.
Whole-shape calibration keeps the thin annotated terrace along its lower edge
and matches all four annotations in that field, compared with two for the
pixel-first method. In `mono/122`, mask-free proposals overlap all three
annotations at IoU ≥ 0.25, while both calibrated approaches miss them. The
median blue contrast there is +13.1%, compared with +9.0% to +10.7% in the five
training interiors. `no mono/108` accounts for four calibrated detections with
either approach, so a coherent shape with a compatible color can still trigger
the classifier on a control image.

The frozen WSe₂ models rejected every pixel inside the evaluated SiO₂
annotations before shape filtering. The WSe₂ reference 1L center has −17.9%
green contrast. The SiO₂ calibration-field medians range from +6.5% to +13.8%.
The set provides labels for monolayers. The colored terraces visible alongside
them have unknown thickness, and the comparison cannot verify 2L, 3L, or higher.

## Images and scoring

- The run processed all 14 JPGs in `Test/SiO2/mono` and all 13 JPGs in
  `Test/SiO2/no mono`. The 1800 × 1200 PNGs beside the JPGs are rendered figures.
  The corresponding test annotations are in `Training/SiO2/Mask/mono` at
  1440 × 1024. The five calibration images use the full-size labeled PNGs
  directly under `Training/SiO2/Mask`.
- The source JPGs are 2880 × 2048. Analysis ran at half resolution to match the
  test mask grid. The region extractor used 8-connected cores, a 60-pixel
  minimum area, a 4-pixel width setting, and filled enclosed holes up to 20
  pixels. It splits thin bridges and excludes shapes touching the frame border.
  The thresholds are in analysis pixels. Field scale and acquisition conditions
  are unconfirmed across the legacy corpus.
- The mask-free run used the earlier robust background fit and signed local RGB
  contrast. It ignored pixels within 4.5% of substrate in every channel and
  clustered the remaining contrasts into eight groups per image before extracting
  shapes. The calibrated comparisons share one color model fitted to eroded
  annotation interiors in the five separate calibration JPGs. Each test mask
  was read only after prediction. The median-color comparison was added after
  inspecting the first-pass results and evaluated on the same fields.
- SIFT registration identified overlapping views 6, 7, and 123. Warping the
  annotations from image 7 to 123 gave IoUs of 0.80 and 0.77 for the same two
  shapes. Image 6 contains different annotated shapes and stays in the table.
  Controls 124 and 125 show the same view. Image 7 and control 125 are omitted
  from the totals above and remain in the CSVs. The control results
  rely on the supplied `no mono` labels. Unmatched proposals in positive images
  may be other terraces, artifacts, or incomplete annotations.

## Outputs

The close-ups show the supplied binary mask and whole-shape prediction on
the same crop, with an overlap map on the microscope image. Teal shows
agreement, gold shows annotation only, and purple shows prediction only.

- [Image 3 · strong match](closeups/monolayer_003.png)
- [Image 105 · narrow terrace](closeups/monolayer_105.png)
- [Image 115 · partial overlap](closeups/monolayer_115.png)
- [Image 122 · missed terraces](closeups/monolayer_122.png)

- [Per-field counts](fields.csv), [per-annotation overlap](annotation_shapes.csv),
  [region geometry and color](regions.csv), and [settings and contrast measurements](settings.json)

Run the full benchmark from the repository root with
`python -m new_functions.sio2_regions`. To generate connected contrast
proposals from an image alone, run
`python -m new_functions.sio2_regions --image "path/to/field.jpg" --out "path/to/output"`.
The single-image run writes an overlay and a region table.
