# Winter campaign evidence inventory

| Block | Status before December 15 | Evidence and priority |
|---|---|---|
| A — 20× WSe₂ iris | Missing matched dynamic sweep | December 11 retained one annotated 50× field, including the 1.2 mm return and a clipped 4 mm station. Run annotated and independent 20× fields first. |
| B — high-SNR references | Short bursts acquired; long reference library missing | December 4 contains stationary noise/exposure controls. Reuse A's first/max reference bursts. Prioritize darks and bare oxide matched to real settings. |
| C — magnification and size | Partial; independent flakes required | Historical 20× mosaics and the 50× annotated WSe₂ field are available. Match features across objectives and record oxide identity. Include small fields and substrate negatives. |
| D — matched scouting mosaics | Missing matched pair under a qualified mount | December 7 small-mosaic registration evidence and historical 20× whole-chip evidence do not supply identical wide/small coverage. Use stationary fallback if the mount is unqualified. |
| E — surface | Existing manual/automatic evidence; independent cross chip required | November 27 manual fit and 13 holdouts, December 2 anchored fit, December 7 automatic trial, December 11 A1 rejection. Keep the original algorithm frozen for the new-chip test. |
| F — objective transfer | Partial | No completed December 11 transfer series across objectives. Collect two or three distinct sites and return errors before using the offset automatically. |
| G — defocus | Partial | Friday gold ±10 µm at 2 and 8.5 mm and annotated WSe₂ 50× diffraction exist. Prioritize 20× and independent small WSe₂. |
| H — narrowband | Partial, profile incompatible | November 30 Wafer/IC data exist. Linear gold 500–540 nm and red holdouts plus WSe₂ terraces are the gaps. Preserve the 20 nm nominal FWHM and filter placement. |
| I — flat field | Partial, aperture transfer unverified | December 4 Linear dither across multiple objectives exists. A transferable flat field is not implied by a single uniform image. Acquire matched settings and an independent field. |
| J — exposure / averaging | Partial | December 4 exposure and short noise controls and 20× timing exist; no matched detection ladder across the current WSe₂ areas. Use A/B references instead of repeating long bursts. |
| K — additional materials, PDMS and BD | Optional; independent specimens where available | Preliminary BD evidence exists. Use matched BF/DF settings and substrate references only after the priority blocks. |

## Archive inspection

The checked lab-history root has folders through December 11. December 11 contains **38 stack journals**, **2 run journals** and **8 experiment manifests**, with **18 completed conditions**: 7 aperture-cross, 3 diffraction, 3 layers, 2 surface verification, 1 transfer and 2 wide-defocus. Historical stack journal counts for November 27, November 30, December 4 and December 7 were 72, 65, 17 and 67. Counts include partial and diagnostic journals. They do not imply comparable profiles. See [December results](2026-12-11_RESULTS.md) and [reflection and surface audit](reports/2026-12-11_REFLECTION_AND_MANUAL_SURFACE.md).

The checked-out base and local `origin/main` were `79d8364`. The requested `b83b21b` object was absent. The configured remote is the FU Berlin SSH repository. The SSH request was denied in this environment, so no remote-revision comparison was possible. Local changes to ZSTD and archived raster benchmarking were preserved.

## Physical specimen records to complete at the instrument

- **Annotated WSe₂:** nominal 90 nm SiO₂; record chip identifier, confirmed thickness if available and annotation/image ID.
- **Independent monolayer:** record chip identifier, certification evidence, substrate and thickness independently of the annotated chip.
- **Original gold cross:** 280 nm confirmed oxide used in the audit; Au thickness estimate 100–200 nm; adhesion and fabrication records remain unresolved.
- **New cross chip:** record unique specimen and mount, cross spacing, substrate, metal, visible damage and rotation before comparing models.

See the [operator commands](2026-12-15_OPERATOR_COMMANDS.md). Current measurements and runtime-dependent durations remain to be verified on BOLOTIN18.

## Offline daily review and validation

Run `ff.cmd research-export --campaign winter-2026 --daily-review` on a machine that can read the original acquisition directory. The report lists each incomplete or invalid condition, with the 20x WSe2 work first. It decodes the recorded science, focus, burst, mosaic and spectral images where these have journals. The report also checks returned apertures, focus brackets, matched geometry, and the known raw storage remaining in recorded plans. Friday's replay found 17 complete conditions and flagged the 4 mm WSe2 station for ROI clipping (48.30% in the most heavily clipped recorded channel). When reporting clipping as a scientific failure, retain the original data and reacquire a matched unclipped exposure.

### High-SNR evidence

Use `ff.cmd burst-review RUN --stats-roi X Y W H --output-root REVIEW_ROOT` with a stationary native patch. Coordinates are in the saved image, including when a native crop was acquired. For per-layer uncertainty, repeat `--layer-roi LABEL X Y W H` for verified terrace interiors and include an independently chosen bare-oxide `0L` box. The review compares registration on the same accepted frames and reports pair-difference noise, the independent-sample estimate, common-mode temporal correlations, illumination slope and measured XY displacement. A plot and lossless NPZ averages accompany the JSON. Registration interpolates nearby pixels and can change measured noise. The layer uncertainty is the variation between contiguous blocks of retained frames. Gaps between retained frames change their timing.

For dark-pattern estimates, use `--matched-dark-moments FILE` with a stationary shutter-closed burst recorded at the same delivered profile and native crop. The estimator subtracts the finite-average temporal variance from the spatial variance of the dark mean. Spatial variance in an illuminated field also contains specimen and illumination structure. The variance and pixel count distributions retain both masked and unconditional moment products. Put reviewed burst outputs under the campaign's `reviews` folder for inclusion in the compact export.

The 32-frame archive replay at 20x produced RGB noise of 2.316, 2.047 and 2.148 DN at one frame, and 0.853, 0.785 and 0.767 DN at eight frames. The eight-frame effective counts were 7.37, 6.80 and 7.84, estimated from two block pairs. This archive used scene 16. Use the new Linear bursts to characterize the campaign profile.

### Detection and defocus benchmark

Run `ff.cmd research-export --benchmark CASES.json --review-output OUTPUT`. Paths are relative to the JSON. Each case records `id`, physical `specimen`, `objective`, `aperture_mm`, `exposure_ms`, measured `defocus_um`, `pixel_um`, `coordinate_id`, ordered native `images`, a native uint8 NumPy `labels` map and `annotation_source`. Use label 0 for verified bare substrate, positive labels for independently identified layers, 254 for contamination, and 255 to exclude unverified pixels. Use an optional native `reference` image in the same coordinates to compare RGB contrast. A `prediction` NumPy map can contain a frozen detector's output. Alternatively provide frozen `contrast_centers` in the top-level spec and a per-case `substrate_roi` to exercise the existing RGB distance classifier. List all contributing `training_specimens` at the top level. With no prediction or classifier, the command measures interior statistics only.

Keep the sampling coordinates and validation specimen constant when comparing aperture, exposure, averaging or defocus on the same feature. Include verified negative fields and difficult boundaries. Results include size-stratified recall, with a 4-to-6 um bin, and boundary error only where the edge is inside independently labeled coverage. The historical WSe2 reference replay measured five annotated terraces. The unlabeled background was excluded from scoring. The independently defined synthetic case verifies small-object, contamination, layer and boundary scoring.

Optional top-level `focus_criteria` accepts `min_precision`, `min_recall`, `max_false_positives_per_mm2`, and `max_boundary_error_um`. The output is the tested passing range around zero at each objective, aperture, exposure, and averaging count. It provides no tolerance beyond the measured offsets. Establish acceptance criteria before inspecting the validation results. Verified masks supplied to the normal research export also produce per-height interior contrast, covariance, and edge and fringe measurements.

### Surface replay

Run `ff.cmd research-export --historical-surfaces HISTORY_ROOT --review-output OUTPUT` before using the independent cross. The November 27 replay gave 0.10087 um manual-plane RMS on 13 independent crosses, 0.13344 um with the robust manual perimeter fit and 0.39160 um with the archived edge-stack plane. The December 2 anchored fit had 0.00747 um fitted RMS and no independent holdouts.

Use `ff.cmd research-export --surface-grid ROUTE_DIR [EXTENDED_ROUTE_DIR] --review-output OUTPUT` for the upcoming cross chip. It scores the frozen perimeter models on accepted interior sites. The complexity comparison fits even grid rows and holds out odd rows. Same-cross returns estimate drift relative to the start of each route and are excluded from complexity fitting. The report lists hull coverage, residual maps, and RMS, MAE and maximum error. Paired 3-by-3 and 5-by-5 data report shared sites on the same mount; compare temporal references before pooling visits taken during different runs.
