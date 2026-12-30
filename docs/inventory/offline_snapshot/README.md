# Measured offline inventory | 30 December 2026

[Query and rebuild instructions](../offline_index.md) | [Machine-readable totals](summary.json) | [By campaign](campaigns.csv) | [Scene codes](frame_modes.csv) | [Review flags](quality.csv)

Across all indexed roots the file manifest has **48,926 entries**. There are **43,946 files** in the measurement tree, spanning 14 dated campaigns from 20 November through 17 December 2026. **4,050 history folders** include 696 after 7 December. The 4,357 folders across all roots include related journals, calibration assets, analyses and external examples. A visit can have several folders. Never sum them to estimate the number of independent flakes.

## Answers checked against the snapshot

| Question | Result |
|---|---|
| Linear 20x WSe2 | 2,947 camera-linked files in 112 folders. 1,224 on 15 December, 1,723 on 16 December. This includes focus crops, saved full views, repeats and probes. Pair exposures by frame identity before estimating sample counts. |
| Independent monolayers | One independently selected 20x WSe2 field, 17 related folders and 317 Linear files. Use the operator ROI and registered mask. The 17 December 50x monolayer spectrum has separate field evidence. No automatic transfer of the independent mask or terrace thickness labels. |
| Same-field aperture comparisons | [Apertures by pose](apertures.csv) contains seven groups: three cross controls and [four WSe2 series](sweep_fields.csv). The verified field has 2.4 and 8.5 mm. The 16 December annotated field has 1.6, 2.0, 2.4, 2.8, 3.2 and 6 mm. Exact matching is conservative; these are series IDs, not seven distinct specimens. |
| PDMS and hBN | Zero PDMS focus stacks. The retired prototype has 716 PDMS-folder raster files including masks, with 77 outside mask paths. Folder labels provide no sample provenance or independent physical height. No confirmed hBN acquisition in the active history. |
| [Focus](focus.csv) | 338 stack journals, 298 metadata candidates including 44 WSe2 stacks. The remaining 40 need review. Candidate names refer to structural replay eligibility. An accepted historical focus fit is a decision, not a reference height. Use failed stacks as controls. |
| [Flat fields](flatfields.csv) | Six gain profiles with matching stored hashes and validation records. The verified 20x 2.4 mm high-SNR burst has 55 comparable readbacks. Both same-objective profiles fail the compatibility checks. Keep iris, placement, band and calibration purpose explicit. |
| Spectral correction | The December 16 terrace attempt at 17:54:52 has 31 linked files with nominal 540 nm and documented physical 560 nm. The 19 corresponding December 17 WSe2 files retain nominal 540 nm, physical identity unknown. These counts include controls. |
| [Missing files](missing.csv) | Zero unresolved references among checked sources. No recorded journal or header exceptions. This result is limited to declared and indexed references. |

## Campaign evidence

The 338 focus folders include 161 after December 7. Of the 45 WSe2 stacks, 44 pass the metadata screen: 13 at 20x on December 15, 31 at 20x the next day. Quantitative focus replay still needs an independent reference. The date comes from a journal timestamp or a marked directory inference. File modification times are excluded.

The local mask is linked to the independent field with operator boxes and registration evidence. No method for separately measuring thickness was reconstructed from a label alone. Numerical aperture is absent from the acquisition folders without an explicit value. Fourteen stage-matrix links and two calibration records preserve scale evidence. Exact camera and objective compatibility should be rechecked whenever a calibration is transferred.

## Coverage and limitations

Of 38,903 history raster entries, 24,901 link to exposure journals, including 11,357 Linear (80), 12,413 scene 16 and 1,131 without a verified scene. Another 14,002 are unlinked, including renderings, maps, snapshots and older data. There are 379 partially covered folders. Unknown readbacks, missing NA and unregistered masks remain unknown even if nearby controls are complete. No pixel values were changed or copied into the database.

All 540 legacy journal rows and all 1,268 browser rows cross-reference this snapshot. The 1,826 preserved file references and 18 retired-prototype records resolved, as did 3,482 unique gold and 6,682 unique WSe2 review sources. These overlap across manifests. The December 16 transfer lists 908 present paths, 2,723 size changes explained by TIFF recompression and 90 removed records accounted for by retained ZIP members or extracted readings. The index resolves 7,030 companion checks overall. A reference can occur in multiple checks.

Source file counts and per-day group counts are in summary.json. The external analysis, calibration, derived-cache and review roots are for locating evidence. Their plots, masks, prototype images and review copies do not count as additional physical acquisitions. The flat-field verified column describes digest and recorded validation scope only.

The offline suite passed 364 tests and 41 subtests. Two Tk tests were skipped due to missing Tcl initialization. The 19 catalogue tests use synthetic files for mixed camera modes, missing files, archived companions, optics, provenance, independent labels, calibration and export. SQLite quick_check returned ok.
