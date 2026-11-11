# FlakeFinder

WSe2 optical-color exploration and layer-region analysis on a 90 nm SiO2/Si chip.

## Layout

```text
data/
  wse2/
    sample.json          # identities, checksums, calibration, colors
    images/
      reference.tif      # 100x reference view
      refocus.tif        # formerly WSe2 test03.tif
      survey_04.tif      # formerly WSe2 test04.tif
      survey_05.tif
      survey_06.tif
    masks/1L.tif ... 5L.tif
    annotations/layers.krz
  legacy_007/            # older image/mask; material metadata unconfirmed
flakefinder/             # Python analysis tools and shared dataset configuration
tests/                   # region and registration checks
docs/                    # method explanations
results/wse2/
  regions/               # background correction and useful enclosed regions
  views/                 # refocus and wider-view comparisons
  baseline/              # original color-only / mask-connected baseline
2d-finder/               # existing acquisition/detection project
```

All views show the same WSe2 sample on 90 nm SiO2/Si:
reference and refocus at 100x, survey_04 at 20x, survey_05 at 10x, and survey_06
at 5x. Only magnification was intentionally changed across this series.

Original image, mask, and annotation bytes are preserved. `sample.json` records
SHA-256 checksums and acquisition metadata. The survey views have wider fields and
lower effective magnification than the reference. Their scale estimates are
recorded in the manifest; survey_04 has stale embedded calibration. TIFF metadata
and the drawn scale bars were left unchanged.

## Run

Run from this repository with Python and NumPy, Pillow, Matplotlib, OpenCV,
SciPy, and scikit-image installed:

```powershell
python -m flakefinder.explore_colors
python -m flakefinder.region_layer_map
python -m flakefinder.compare_views --reuse-registration
python -m flakefinder.seeded_layer_map
python -m unittest discover -s tests -v
```

`explore_colors` opens the interactive plots. `region_layer_map` writes the pixel
classification and a separate map of useful regions. `compare_views` compares the
refocus and survey images; omit `--reuse-registration` to recompute transforms.
`seeded_layer_map` preserves the earlier baseline for comparison.

Layer mask paths, display colors, and view identities live in
[data/wse2/sample.json](data/wse2/sample.json).
[flakefinder/dataset.py](flakefinder/dataset.py) resolves paths relative to this
repository, rather than the current working directory. Add future datasets in
their own sample folders; the current experiment is selected there.

## Results

Start with `regions/region_comparison.png`, `regions/background_diagnostic.png`,
and `views/REPORT.md`. Colored `*_rgb.png` files are visible label maps. Numeric
TIFFs contain small integer IDs and look almost black in ordinary image viewers;
these and region settings are under `regions/data/` or `baseline/data/`.
CSV files contain region measurements and evaluation tables.

`regions/edge_comparison.png` compares the existing map with experimental
Gaussian-derivative boundary filtering. Yellow marks uncertain transitions or
clipping. `regions.csv` and `edge_regions.csv` also report interior RGB contrast,
uniformity and shape. The experimental map stays separate because filtering
can remove genuine narrow terraces; it does not automatically reject residue.

Default runs keep summary figures. Add `--details` to `compare_views` for
individual alignment/prediction previews in `views/details/`, or to
`region_layer_map` to export the full estimated background TIFF. Redundant
individual previews and interrupted-run snapshots have been removed. Results
are generated artifacts and ignored by Git; preserve them separately if needed.
The registration cache in `views/registration.json` is reused only when requested.

See [the region method](docs/layer_region_method.md) for thresholds, interpretation,
and limitations. Color/shape candidates can still include tape residue. Existing
masks train these models, so agreement on them is not independent accuracy.
