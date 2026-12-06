# Pixel maps and useful layer regions

`seeded_layer_map.py` keeps the original color-only baseline and the old
mask-connected expansion. `region_layer_map.py` adds background-relative
classification and a separate search for broad, useful regions. The new search
does not require a predicted region to touch a training mask. Masks supply
training colors and comparisons; their locations are not enforced at inference.

## Why the old bilayers had holes

Each pixel independently passed or failed a color-distance threshold and a
separation threshold between its two best layer matches. Sensor noise, local
illumination, contamination, and overlap with the 3L distribution could reject
isolated pixels inside a genuine 2L region. The old map had no spatial rule
saying that a small dropout surrounded by bilayer should belong to that region.

## Background and contrast

The bare chip occupies most of this image. Split the image into 96-pixel tiles,
take each tile's RGB median, discard the most textured 20% of tiles, and fit a
quadratic surface to each RGB channel. Twelve iterations of robust weighted
regression reject medians that disagree with the smooth substrate trend.
This estimates a spatially varying background B(x,y), including an interpolation
under the flakes. It does not directly observe the chip hidden under a flake.

For each recorded channel, the features are signed relative contrasts:

    C_c = (I_c - background_c) / background_c, for c in {R, G, B}

Here I_c is the recorded channel value. Zero contrast means matching the local chip.
Compared with subtraction alone, division also expresses a change relative to
local brightness. These are contrasts of camera RGB values; interpreting them
as calibrated reflectance requires knowing the camera's response/gamma.

A separate substrate-sample mask selects quiet pixels whose three channel
contrasts are within 4.5% of the estimate. It deliberately leaves uncertain
pixels out. It is not a proof that every accepted pixel is residue-free, or
that every rejected pixel contains a flake. Broad contamination, a field mostly
covered by flakes, or abrupt illumination changes can invalidate this fit.
A clean-chip reference image would give a stronger reference in those cases.

## Layer colors

An edge-preserving bilateral filter (diameter 5 pixels, color sigma 8 recorded
levels, spatial sigma 2 pixels) reduces small fluctuations before forming the
contrast features. Each layer is modeled by a 3D center and covariance learned
from eroded mask interiors, using at most 100,000 points. The acceptance cutoff
is the training distribution's 99th percentile of squared Mahalanobis distance.
The best normalized distance must be at most one and exceed the second choice
in separation by 0.10. These distances are not calibrated probabilities.

The resulting pixel map remains available independently of the region map.
Zero means unknown/unassigned, including substrate and possible unmodeled
layers. The substrate-sample mask is a separate output.

## Region geometry

The source scale bar is 10 micrometers over approximately 341 pixels between
tick centers: about 0.0293 micrometers per pixel. Magnification alone does not
determine this conversion; sensor sampling and resizing also matter.

| Setting | Source-image default | Approximate pixel equivalent |
| --- | --- | --- |
| Minimum usable region area | 2 square micrometers | 2,326 pixels |
| Minimum interior width / narrow-neck scale | 0.30 micrometers | 10 pixels |
| Largest enclosed dropout to fill | 0.05 square micrometers | 58 pixels |

For each predicted layer:

1. Fill only small enclosed unknown holes; preserve pixels assigned to another
   layer and cracks that remain open to the outside.
2. Erode by half the width setting to find broad interior cores. Discard tiny
   cores. This removes specks and breaks narrow connections.
3. Dilate those cores within the original support to recover the outer shape.
   A distance-transform watershed keeps separate core regions separate even
   when their recovered supports meet across a short neck. Its automatic
   markers are unrelated to the hand masks.
4. Keep regions above the minimum area and reject regions cut by the image
   boundary. Give each retained region its own integer ID and CSV row.

The width setting is a morphological scale, not a claim that every chord of a
retained object exceeds that width. Very thin layers or small genuine flakes
can deliberately disappear from the useful-region output. Their pixel-level
evidence remains in the pixel map. Large smooth residue can survive these
geometry rules; reliable material identification still needs residue examples
and independent validation.

## Run and inspect

    python -m flakefinder.detection.region_layer_map
    python -m flakefinder.detection.region_layer_map --min-area-um2 1 --min-width-um 0.2
    python -m flakefinder.detection.region_layer_map --target another_image.tif --um-per-pixel 0.0293

The target command still learns layer colors from reference.tif, estimates a new
background on the target, and uses no target masks. Another exposure, camera
setting, substrate, or sample can still require retraining/calibration.

Outputs are in `analysis/wse2/regions` under the configured `data` root (or a target-name subdirectory). Open that folder with `ff.cmd view --saved PATH` to review the comparison PNGs and CSV tables.

- `region_comparison.png`: source, contrast pixel map, substrate samples, and
  numbered useful regions. IDs correspond to `regions.csv`.
- `background_diagnostic.png`: background estimate, selected substrate samples,
  and RGB difference from that estimate.
- `contrast_pixel_labels_rgb.png` and `region_layer_labels_rgb.png`: visible
  layer maps. Green=1L, cyan=2L, orange=3L, magenta=4L, red=5L; black=unknown.
- TIFFs in `data/` contain numerical layer IDs, which look dark in an ordinary
  grayscale viewer. `data/region_instances.tif` instead contains unique region IDs.
- `regions.csv`: region ID, layer, area, position, and size measurements.
- `data/settings.json`: calibration, spatial thresholds, and background-fit metadata.

## Evidence and limits

### Boundary uncertainty and interior measurements

The standard pixel and region maps retain their existing behavior. Each run now
also writes `edge_comparison.png`: the existing useful regions, Gaussian RGB
contrast derivative strength, uncertain transitions highlighted in yellow, and
an experimental region map that excludes those transitions. Numerical results
are in `data/edge_region_labels.tif` and `data/edge_region_instances.tif`;
`data/boundary_uncertainty.png` records the exclusion mask. These are diagnostic
alternatives, not automatic replacements for the existing region map.

For each RGB contrast channel, differentiate a Gaussian with sigma 1.2 pixels
along x and y. Combine all six derivatives as the square root of their summed
squares. This detects color changes even when grayscale brightness stays
similar. The threshold is the larger of 0.01 contrast/pixel or the median plus
six robust standard deviations of the derivative strength on confident substrate
samples. If fewer than 100 samples exist, use the fixed 0.01 floor instead.
Pad detected transitions by one pixel and flag any channel clipped at 255.
Neither the noise estimate nor boundary detection uses mask locations.
`--edge-sigma-px` controls the derivative scale; it needs checking with focus,
resolution and objective changes. The detector cannot identify every mixed pixel.

The experimental extraction cannot fill or bridge the excluded pixels. That
helps prevent an intermediate color at a blurred boundary from becoming a
spurious layer region. It can also erode or split a real narrow terrace, so a
high gradient must not be interpreted as proof that material is absent.

Both `regions.csv` and `edge_regions.csv` contain area, perimeter, solidity,
fraction of uncertain/clipped pixels, and interior RGB contrast statistics.
Interior pixels must be more than ceil(2*sigma), at least two pixels, from the
region boundary and outside uncertainty/clipping. Means use recorded RGB
contrast; medians and robust sigmas describe typical color and its variation.
`interior_uniformity` is the norm of the three robust sigmas: lower means more
uniform. It is not a material score or calibrated confidence. Blank statistics
mean no eligible interior exists. Shape and uniformity are measured, not used
as unvalidated dust-rejection thresholds. `data/settings.json` records the
threshold and scale. `--details` additionally exports `data/edge_strength.tif`.

On the current reference image, the existing map contains 28 regions and the
experimental map 27. Relative to correctly labeled mask pixels retained by the
existing map, the experiment retains 99.67% for 1L, 99.91% for 2L, 95.62% for 3L,
77.21% for 4L, and 99.57% for 5L. The substantial loss in narrow 4L regions is
why this remains separate. These masks trained the classifier, so these figures
describe a same-image tradeoff, not independent accuracy or verified artifact
rejection. Controlled tests additionally check blurred-edge false strips,
equal-brightness color boundaries, clipping, preservation of excluded holes,
and interior statistics unaffected by contaminated edges.

On the current reference masks, bilayer interior agreement rose from 96.9% in the old
color-only map to 99.5% in the new contrast pixel map (interiors eroded by 11x11
pixels). There were 2,011 old detections in the checked left tape strip, two
contrast-pixel detections, and zero retained useful-region pixels. These are
same-image diagnostics, not independent accuracy estimates. Layer colors were
learned from these masks; masks may also contain annotation mistakes.

Controlled tests check a narrow bridge between broad regions, small internal
holes versus competing layers and open cracks, cropped objects, and background
fitting around a minority foreground object. Future validation should hold out
entire flakes/images and include labeled tape/background, reporting false
regions per field as well as layer confusion and missed usable area.

Related methods: [background normalization for optical layer segmentation](https://www.nature.com/articles/s41598-021-85159-9),
[RGB optical contrast](https://www.nature.com/articles/s41598-018-23922-1), and
[distance-transform watershed](https://scikit-image.org/docs/stable/auto_examples/segmentation/plot_watershed.html).
