# Map the focus height of a cross grid

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Start a new mounting with **one objective and three visits, A → B → A**. The pilot measures neighbor recovery, return position, focus repeatability and time per site. BOLOTIN18 has completed 50× four-cross and sparse mapping runs. [Copyable commands](LAB_WALKTHROUGH.md) · [23 November physical map results](reports/2026-11-23_AUTOMATIC_ABC_TEACH.md)

![Artificial 2 × 3 test grid with a missing cross, fitted plane and vertical error bars](../../tests/instrument/examples/artificial_cross_heights.png)

## What the November images establish

I replayed the 18:11:17 stack in the November 18 ZIP with the mapper's actual 50× template and tracker. All **186 real images** yielded a tracked ROI, with minimum tracking correlation 0.947. Using two frames per height, the 0.3 µm coarse pass fitted 638.883 µm. The 0.1 µm fine passes fitted **638.900 µm increasing** and **638.688 µm decreasing**. The 0.211 µm direction difference dominates the 0.029 µm forward fit-error estimate. The replay aligns the fine scan to archived 0.1 µm heights. It cannot test a new movement or a final verification exposure.

The verified 100× data peaked at the lower endpoint, 638.0 µm. The earlier nominal 10× field has no recorded objective slot and closely resembles the 50× image. Measuring an offset or a physical plane requires matched crosses with XY coordinates. The specific 5× → 10× turret test also changed reported Z by −10 µm. Select and focus each objective separately at A. [50× replay implementation](../../flakefinder/analysis/map_replay.py) · [Objective switch measurement](reports/2026-11-18_OBJECTIVE_SWITCH.md)

To reproduce the optical replay at home, open the repository folder in VS Code, select **Terminal → New Terminal**, and run this from the repository root using the project Python environment.

```powershell
python flakefinder/workflows/recover_map.py replay50 "$HOME\Documents\Uni\Bachelor\FlakeFinder_focus_stacks_2026-11-18_182200.zip"
```

## 1. Create the recipe and teach the field

On BOLOTIN18, set the local output root using the [terminal setup](LAB_WALKTHROUGH.md#set-up-the-terminal-once). Run the following once per mounting. Every acquisition prints its unique output directory.

```powershell
$lab = $out
$recipe = Join-Path $lab ('map50_{0:yyyyMMdd_HHmmss}.json' -f (Get-Date))
python -m flakefinder.workflows.recover_map init 50 "$recipe"
```

1. Mount the grid, select 50×, focus a distinctive cross **A** and center it. Select manual exposure, fixed gain and trigger off. Use the known Nikon controller startup sequence. Close the live viewer and release the camera and Tango port from other consumers before running an observation. Keep the same camera mode, illumination and orientation while teaching and scanning.
2. Run `python -m flakefinder.workflows.recover_map observe "$recipe" --save-frame --output-root $lab`. It reads Nikon slot, Z and native Tango XY, acquires a frame, prints the nearest matched cross pixel and saves `observation.json` plus one full PNG. Open the image and confirm which cross the pixel identifies. The bundled 336 × 336 template is a lossless crop at (1190, 916) from the archived 50× best frame. For another objective or a different mounting angle, make a fresh template. Crop a complete cross with equal margins around its center and a little background on all sides. Given pixel coordinates from your image, run the command below and put the output path in the recipe's `template` field. A path relative to the recipe folder works. For example, `"template": "my_cross.png"`.

   ```powershell
   python flakefinder/workflows/recover_map.py template "PATH_TO_OBSERVATION.png" X Y WIDTH HEIGHT "$lab\my_cross.png"
   ```

3. **Measure the signed pixel-to-stage matrix.** Take three `observe` readings of the *same physical cross*: at A, after a small approved X displacement and after an independent Y displacement. Use existing stage controls between observations. Keep the cross fully visible and closest to the image center in all three. Save the observation frames while teaching if needed to confirm identity. Use displacements large enough to measure a clear shift. The matrix includes sign, rotation, scale and reflection. Supply the paths printed for those observations.

   ```powershell
   python flakefinder/workflows/recover_map.py matrix "FIRST\observation.json" "SECOND\observation.json" "THIRD\observation.json"
   ```

   Copy the printed 2 × 2 array into `pixel_to_stage_um`. With the approved stage controls, recenter A. If the taught cross is clipped, ambiguous, or too large to fit, obtain a usable reference before scanning.
4. **Teach the lattice separately.** Record the native Tango XY in **mm** of centered A, its immediate column neighbor B, and its immediate row neighbor C using `observe` or the XYZ viewer. Put their three **absolute coordinate pairs** in `origin_mm`, `column_neighbor_mm`, and `row_neighbor_mm`. This measures pitch and in-plane rotation directly. Give the mounting and ordered landmarks a distinctive `grid_id` if comparing objectives later. Set `rows` and `columns` to the number of sites including A. Start with 2 × 2.
5. At A record the focused Nikon readback in **µm** as `seed_z_um`. Supply `xy_bounds_mm` as `[[xmin,xmax],[ymin,ymax]]` and `z_bounds_um` as `[low,high]`. Check sample/objective clearance throughout that rectangle at every approved height, including the paths taken by moving X then Y. Include the initial position and room for small centering corrections. The mapper sends movements within that volume and leaves the stage at its last position. Its host, port, objective, settings and readback checks run before motion. The operator verifies exclusive control, Tango mm units and physical clearance.

### When only one cross fits in the frame

At 100×, teach A, B and C in three separate views. Center A, record its stage XY, then manually bring B into view, center it and record its XY. Repeat for C, the row neighbor of A. Subtracting A’s coordinates from B’s gives one column step. Subtracting A’s coordinates from C’s gives one row step. Both steps include the chip’s rotation.

During a scan, the stage moves to the predicted XY first. The camera then searches the new frame for the expected cross and the stage corrects the remaining centering error. If the landing leaves the cross entirely outside the frame, the mapper records a skipped site and proceeds to the next planned position. The A → B → A pilot tests whether the taught step lands within view in both directions.

Even when several crosses are visible at lower magnification, each visit measures one height. The mapper searches the full frame, scores sharpness inside the tracked crop around the selected cross, and saves the full frame after focus verification.

## 2. Choose a Z interval for this objective

Each recipe has its own seed, coarse and fine half-widths, steps and template. The table gives the **initial trial settings** generated by `init`. The archive directly supports the 50× coarse spacing on one cross. Establish the other profiles using their own pilot. Start with a clearly focused reference at 100×.

| Objective | Coarse half-width / step (µm) | Fine half-width / step (µm) |
| --- | --- | --- |
| 5× | 12 / 3 | 4 / 1 |
| 10× | 8 / 2 | 3 / 0.5 |
| 20× | 4 / 1 | 1.5 / 0.25 |
| 50× | 1.5 / 0.3 | 0.8 / 0.2 |
| 100× | 1 / 0.2 | 0.5 / 0.05 |

The verified Nikon command scale is 20 raw units/µm, giving 0.05 µm per unit. The mapper reads Z in µm and uses the established 0.02 µm readback tolerance. The default Z dwell is 0.1 s for a 50× recipe and 0.4 s for other objectives. Recipes use two exposures per focus height by default. Tango uses the viewer's ±0.0005 mm arrival tolerance per axis, 0.2 s stable, and 4 s timeout. The archived SCANplus 75 × 50 datasheet gives <1 µm bidirectional repeatability, ±1 µm accuracy and 0.05 µm XY resolution under its stated conditions. Those are model specifications. The A–B–A pilot measures the installed system with this mounting and template.

## 3. Preview the plan, then run the pilot

```powershell
python -m flakefinder.workflows.recover_map plan "$recipe"
```

`plan` is offline. Review the listed stage positions in mm and their order. [Run the A–B–A pilot](LAB_WALKTHROUGH.md#plan-a-grid-from-a-taught-recipe) `pilot` authorizes a physical **A–B–A** sequence using the first two adjacent cells. Run it while attending the instrument after approving this controller path and the stated clearance. Each visit does the following.

1. Move each XY axis in sequence, settle, and move Z to the predicted focus neighborhood. Find one matching cross inside the expected cell. The allowed radius is 40% of the shortest stretch of the taught grid basis, which keeps neighboring cells separate. Correlate, move by the measured pixel offset, and reacquire until the residual is within three pixels or the XY readback tolerance on both axes.
2. Track the cross-sized ROI. Score the aligned frame pair in RAM using mean squared Laplacian-of-Gaussian response at sigma 1 pixel. Fit a coarse peak. For a distinct boundary maximum the mapper can shift the coarse interval once if approved heights exist beyond it. A missing cross, flat curve, ambiguous peak or lost track gets a site reason.
3. Sample a finer interval in both Z directions. Return to the fitted increasing-Z peak from below, rounded to a legal drive tick. Acquire a fresh full image and verify that its ROI score reaches at least 80% of the forward sampled maximum. Save that RGB image losslessly as a PNG. The site table distinguishes fitted height from image readback.
4. Seed the next site from the nearest accepted height. Once four suitable noncollinear sites support a plane, use the local plane prediction, limited to one coarse half-width from the neighbor estimate and to the approved Z interval. The return visit to A uses its original seed to test repeatability.

**Read the pilot before increasing the grid size.** Look at A, B, and the return PNG side by side. Confirm B is a different physical cross and that the same A returned. Open `products/summary.json`. It reports the A-return lateral separation, signed forward-height difference, and whether the latter is within one fine step. If A moves in the wrong direction during centering, inspect the matrix sign, orientation and units. If B is absent, inspect the taught neighbor, search seed, image contrast and template. For a boundary result, inspect the sampled curve and adjust the seed or interval within actual clearance. An instrument fault stops the run and records the attempted command. Inspect physical position before any new movement.

**Continuous two-frame sweeps.** The 50× mapper uses bounded blocks of up to six short moves at 40 ms/gain 100 or 60 ms/gain 200 in full-resolution RGB24, manual exposure, trigger off, with the recorded 22.933 ms shutter delay and the 0.1 s recipe settle setting. `--no-preview` keeps the same camera stream and removes the display. Stop a headless run with Ctrl+C. Each short move gets an in-range Z readback, then the camera supplies two distinct frames. The scorer tracks the cross in both and computes LoG on the averaged pixels. Controller checks bracket the block and adjacent blocks share their boundary check when fresh. If the previous Z read ages out, the journal records its refresh. Large moves, other camera profiles, and the final verification use stationary pair acquisition. Add `--rough-single-frame` only to trade coarse search quality for speed. The forward and reverse fine sweeps and the final original-size, pixel-averaged verification PNG still use two frames. Find `sweep_frame_selection` and `sweep_selection_reason` in `run.json`, and actual fast heights in `events.jsonl`. [Current timing procedure](LAB_WALKTHROUGH.md#measure-the-production-two-frame-path)

**Review unstable fits using the saved scores.** The sites table reports sampled maxima even for skipped sites. The `focus_scores.csv` file includes every scored frame with its measured Z and tracking correlation. The 50× grid review includes provisional heights from both alternating 0.2 µm replays. A targeted repeat can acquire missing reverse curves and verification images. [Replayed grid values](reports/2026-11-20_FAST_Z_AND_GRID_REVIEW.md)

## 4. Scan and read the map

```powershell
if ((Read-Host 'After reviewing the complete scan path, clearance and exclusive control, type YES to scan') -eq 'YES') {
    python -m flakefinder.workflows.recover_map scan "$recipe" --output-root $lab --approve-motion
}
```

The first row goes from A toward B, the next returns in reverse column order.

To sample every other cross in both directions, set the recipe's nominal `rows` and `columns` to 9 and pass `--stride 2`. This visits row and column indices 0, 2, 4, 6 and 8 in serpentine order for 25 visits. The taught A, B and C still describe immediately neighboring crosses. Use the same options for `plan` and `scan`. Add `--repeats 2 --sigma 2` for two frames at each focus height and LoG sigma 2 pixels. Final verification uses the same LoG sigma. The live 50× mode above uses block-verified pairs for short moves. Re-teach the lattice if the sample or rotary stage moves. After the 2 × 2 patch, inspect a further cross to test how well the predicted height and grid position transfer before expanding the measured area. Each run has a new folder.

| Output | What it tells you |
| --- | --- |
| `products/sites.csv` | One row for each planned visit with status, reason, commanded and measured geometry, fitted forward/reverse heights, error estimate, actual image Z, correlation, verification ratio, plane residual, image filename and elapsed time. |
| `products/heights.png` | Stage XY colored by measured height, and a 3D plot with vertical error bars. A fitted plane appears when four or more noncollinear accepted points support it. Gray crosses mark sites without an accepted height. |
| `products/summary.json` | Plane slopes in µm/µm, coefficient uncertainties, inliers, residuals, RMS and timing. `need_at_least_four_points` is expected in the pilot. |
| `products/mosaic.png` | Stage-registered color mosaic, up to 3072 pixels per side, with transparent gaps. The measured matrix orients each frame. In overlaps the pixel closest to its own focused cross wins. Focus was verified at the cross. A tilted surface can still put the frame corners out of focus. |
| `r*_c*.png`, `run.json`, `template.png` | Original full-resolution verified frames, exact recipe, objective/slot, camera metadata, per-site fitted curves and the template used. Intermediate stack exposures are discarded after scoring. |
| `events.jsonl`, `failure.json` if present | Flushed command, readback, frame, tracking and timing evidence. On an interrupted run, use the final commands and readbacks to distinguish a rejected optical result from an uncertain physical movement. |

The mapped height uses the **increasing-Z approach**. Its error bar combines the forward fit estimate and the full observed forward/reverse difference in quadrature. `direction_gap_exceeds_step` flags a difference larger than one fine step. A site with that flag can still supply a repeatable increasing-Z image. Treat the error as an empirical sensitivity estimate. Absolute Z accuracy, thermal drift, lateral calibration error and correlated systematic errors need separate measurements. Plane residuals describe departures from the fitted surface.

To evaluate prediction on the next cross, filter the CSV to `seed_source=plane`. Its `prediction_error_um` is the measured forward height minus the prediction made **before** collecting that cross. Compare this error with the coarse half-width to judge whether the search interval has enough margin.

For the full mosaic at the calibrated sampling, or to regenerate reports from a completed or interrupted run, use the run folder printed at acquisition. The tile export writes occupied 1024-pixel blocks, plus their pixel offsets and stage origin in `layout.json`. It can consume substantial disk space. Each export has a unique destination.

```powershell
python flakefinder/workflows/recover_map.py tiles "PATH_TO_SCAN_RUN"
python flakefinder/workflows/recover_map.py report "PATH_TO_SCAN_RUN"
```

## 5. Repeat at the next magnification

Select the objective using the established microscope controls, check clearance, and refocus at A. Run `init` with the new magnification and a new recipe name. Teach that objective's template, transform, focus seed and bounds. Keep the mounting, physical A/B/C landmarks, row/column indexing and `grid_id` consistent. Run its pilot and scan. To export signed per-cross differences **other minus reference**, with both heights, combined heuristic errors and lateral separation, use the following command. Pairs with a lateral discrepancy outside the capture radius are flagged for registration review.

```powershell
python flakefinder/workflows/recover_map.py compare "PATH_TO_50X_RUN" "PATH_TO_100X_RUN" "$lab\offset_100_minus_50.csv"
```

The two Z maps remain independently measured even when the displayed Z at one site happens to agree. The physical stage coordinate, objective slot, approach direction and matched cross ID together make that comparison interpretable.
