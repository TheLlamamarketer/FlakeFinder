# Monday 30 November · microscope campaign

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

This is the historical 30 November campaign plan. For the current experiment order, use the [Friday, 4 December lab plan](DECEMBER_04_LAB_PLAN.md). The existing PowerShell helper is shared by both sessions.

Tuesday’s presentation needs the two patterned chips and the exfoliated SiO₂ sample. Use Friday’s originals for Cross A. Acquire Cross B independently and protect the complete real-sample 5× overview. Three supervised hours precede lunch, with another 30 supervised minutes afterward. Finish experiments early when their acceptance criteria are met and advance to the next ready experiment.

## Start once on BOLOTIN18

Open the lab Python environment in PowerShell at the repository root. Review the local helper and load it in that terminal. If the host requires approval for scripts, follow facility policy. The alternate session-local form below loads the same reviewed function definitions without changing PowerShell policy. Use one of the first two lines and then run `Start-Monday`. For a different archive path use `Start-Monday -Friday 'D:/path/to/Friday-session'`.

```powershell
. ./tools/lab/monday_lab.ps1
# Session-local alternate when permitted by the lab:
# . ([scriptblock]::Create((Get-Content -Raw -LiteralPath ./tools/lab/monday_lab.ps1)))
Start-Monday
```

The helper creates one timestamped local session. It generates all plan, run, profile, target, stack and figure paths. The operator supplies only observations, reviewed bounds, optical marks where needed, and approvals. The functions are defined only in the current terminal. Default storage is `C:/src/flakefinder/monday-20261130-*`. One approved XY/Z envelope is reused per mounting, objective and verified rotation. On mount or rotation changes use a new session or chip identity. Original RGB pairs and frame metadata stay in each acquisition directory.

Before moving, confirm exclusive control, usable Nikon/Tango readbacks, actual clearance over the whole X-then-Y corridor and Z interval, and physical stopping provisions. Check working distance against the holder, adjacent material and turret sweep. The focal-plane span alone supplies no clearance measurement. Close the viewer or NIS camera stream before each run. Use supervised manual turret changes and inter-chip transfers. Start with 39.6/39.3/12.5/58.6 ms at 5×/10×/20×/50×, gain 200, WB R322/G100/B79, full RGB24, manual exposure and trigger off. The established 60 ms/gain 200 profile can be used for 50× fast focus stacks when a matched exposure measurement is unnecessary.

## Open a mosaic for Flake Chip A

After starting or opening a session, select the mounted chip and call the mosaic helper with the desired objective.

```powershell
Set-FlakeChip A
Initialize-FlakeChip
Invoke-FlakeMosaic 5
Invoke-FlakeMosaic 20 -Region -Native
```

On a new mounting, `Start-FlakeSession -InitializeChip A` also starts this setup. The helper creates or resumes the 5× overview using four upper-rim focus marks and reviewed chip bounds. Review the four visible corners. The result records each side length and the mean of each opposite pair in millimetres. At 50× the edge trial checks a separated pilot, measures the perimeter and rechecks failed sites at reviewed alternatives. The plane must pass the independent perimeter checks. A higher-objective mosaic invokes this setup if the outline or plane is missing. Use `-Region` to select part of the overview.

The live viewer opens during raster acquisition with Pause and Stop. Switch objectives manually and review each route at the existing prompts. The helper stitches the selected frames from a completed run and opens the corrected overview when shading correction qualifies. The mosaic directory is printed in PowerShell. Use `-Native` to include the native-resolution tiled mosaic.

### Build a color-analysis map offline

Load the same PowerShell helper on the analysis PC. `Export-FlakeMosaic` reads only saved data. Supply `-ImageRoot` if the original frames are alongside a separate copy of the run journal. If the Python command resolves to the Windows Store alias, set `$env:FLAKEFINDER_PYTHON` to the lab Python executable.

```powershell
Export-FlakeMosaic -Run $run -Output $map -Native
# Optional large single image from the existing blocks:
Invoke-FFLab -m flakefinder.analysis.monday_products full-png "$map/native" "$map/mosaic-full.png"
# Exact camera pixels at a chosen map point in stage mm:
Invoke-FFLab -m flakefinder.analysis.monday_products source-crop $map "$map/crop-01" --xy $stageX $stageY --size 512 512
# After the run closes, make and verify lossless PNG copies:
Compress-FlakeArchive -Archive $run
# Add -ReclaimTiff only when you intend to migrate the archive and remove verified TIFF copies.
```

If reclaiming TIFF space, run that step before exporting so the map indexes the PNG archive paths. The previews are about 3072 pixels on their longest side. The native map is a set of lossless PNG blocks with stage origin, pitch and positions in `native/layout.json`. Its pixels are interpolated onto a stage-aligned grid. Use `source-tiles.json` to locate the original 2880 × 2048 RGB field for quantitative work. It records each original pair, selected image, actual pose, registered center and pixel-to-stage matrix. Map a camera pixel `uv` to stage mm as `center + matrix @ (uv - (frame_wh-1)/2) / 1000`. Use the original camera pixels, optionally apply the saved shared float32 gain in camera coordinates, and compute `I/B - 1` against nearby bare substrate at the same objective and profile. Exclude saturated pixels and uncertain overlap or focus. The corrected display PNG rounds to 8 bits and caps its common gain wherever it would saturate a channel. Keep the gain and original raster journal with the data.

Review `raster-review.json` for held-out overlap alignment, RGB flat-field improvement and within-attempt frame cadence. The surface fit and its per-objective focus checks are separate evidence. Valid overlaps establish relative image registration, and the stage readings give the coordinate datum. A large single PNG can exceed viewer limits. Use native blocks for browsing and original camera frames for extraction.

The mosaic exporter matches several patches in each textured overlap before
stitching the preview and native blocks. A finer placement must improve both
median and 90th-percentile error on held-out overlaps. See
`registration.patch_validation` in `raster-review.json` for the selected method,
residual errors and tiles with no verified overlap. If texture or overlap is
insufficient, the export reports the available fallback. A visible seam in that
case is a reason to check the source fields and coverage.

Use `-ArchivePng` on a supervised mosaic or diagnostic stack to test background compression. Use `-FlatfieldProfile $profile` to add separate corrected display tiles or stack images when the saved profile matches the camera and optics. Compare the same pilot with both options omitted. Read the capture cadence and `background_processing` in the run or stack journal, including queue closeout time. The ordinary TIFF-only mode and the closed-run converter remain available. [Flat-field timing and color checks](FLATFIELD_WALKTHROUGH.md)

### Supervised mosaic pilot on 2 December 2026

Run on BOLOTIN18 in the lab Python environment. Start a new session if Flake Chip A was remounted or rotated. To continue a verified current mounting, open its existing session with `Open-FlakeSession -Session $session`. The loader above also provides the session-local alternative for PowerShell installations that disable script loading.

```powershell
. ./tools/lab/monday_lab.ps1
Start-FlakeSession -InitializeChip A
Test-FlakeMosaic
```

For the 20× pilot, select a region containing visible flake detail and a bare patch, with enough rows to include ordinary X travel and a row transition. Use the manually verified profile. The 1 December 20× mosaic used 16 ms, gain code 200 and white balance R/G/B 322/100/79. Read the plan’s capture mode and use its existing route approval before movement.

`Test-FlakeMosaic` acquires at most 16 fields at 20× and opens the stitched pilot mosaic. It prints mean, median and p95 seconds per committed tile and the count of pairs where frame 2 scores at least 20% higher. Compare the cadence with the observed 1.024 s/tile from 1 December and the roughly 1.09 s/tile projection with the discarded frame. Inspect both originals in the textured fields for directional streaks and compare the selected frames around a row turn. Use the mosaic’s registered coverage and any reported shading residuals to check stitching. Preserve the plan, run journal, original pairs and selection report. Resolve focus, blur, or landing failures on the pilot before resuming the raster.

### Choose and recheck focus-plane sites

The 5× outline review looks for supported color transitions near roughly 22%, 50%, and 78% along each side. It ranks locations within each neighborhood by transition strength, competing transitions and distance from the neighborhood center. Review the resulting 12 proposed positions and their alternatives for clean, separated landings on the physical chip. At 50× the existing RGB check verifies the local transition before measuring an upward focus stack.

```powershell
Prepare-FlakeFocusPlane
# If the review lists follow-up sites, review the new route before running:
Prepare-FlakeFocusPlane -Retry
# To run only named follow-ups from the printed list:
# Prepare-FlakeFocusPlane -Retry -Only top_2_alt,right_1_alt
```

The review uses site residuals relative to the plane, leave-one-out prediction errors and average residual by side. A large raw Z span can come from real tilt. The automatic plane requires at least two measured stations per side, site residuals within 0.40 µm, leave-one-out errors within 0.60 µm and side bias within 0.25 µm. A poor bracket, a discrepant station or a side with sparse support or bias can trigger a nearby alternate. Each retry creates a separate reviewed run and uses the existing wider bracket, subject to the approved envelope. A replacement from the same neighborhood keeps the spatial coverage and both original measurements remain in the journal.

If reviewed alternatives run out or a side stays systematically high or low, inspect the images and compare an independent interior flake. Verify that the ROI actually follows the upper substrate surface. `Prepare-FlakeFocusPlane -Visual` can record visual choices during a primary run. `Prepare-FlakeFocusPlane -Manual` teaches a visually focused point on each side for the separate fallback. Persistent structure across the chip is evidence for an optical target mismatch or a surface that needs local focus checks.

## Acquisition order and stop points

| When | Execute in this order |
| --- | --- |
| Start supervised | Optional E14 at the first cleared transfer, then Cross B E01/E02 5× overview and targets, E04 edge stacks and plane, E05 independent crosses. Freeze the plane before E05. If the primary work finishes early, run E06 and E07/E08 while Cross B is still mounted. |
| While still supervised | Switch to the actual sample for E10 and E09. At roughly the midpoint start the real sample even if Cross B has unvisited targets. Capture the entire 5× overview and an edge plane, then 10× and a 20× pilot. First use of an objective gets a representative pilot. |
| Before lunch | Prepare and inspect one exact-mode E12 pilot and compute the budget. Use the continuation queue if time remains. |
| Lunch | Finish 20× sample coverage, or use a registered 50× region. A qualified fixed-objective E05 validation continuation or another useful approved raster is next. No automatic turret changes or inter-chip travel. |
| Final 30 minutes | Verify coverage, complete missing critical tiles, capture E11 50× flakes and RGB stacks. Record any incomplete objectives or runs. Build E03, E09 and E13 offline. |

Friday’s old 5× run spanned 139.75 s across 48 fields, with median interval 2.94 s and a 63 ms median separation between the individual frames in a pair. All 47 transitions changed both XY axes, with a 2.25 µm median within-row Z move. At that pace 700 fields would take about 34 minutes before reserve. This is baseline evidence. Measure the new route and test where time can be reduced. On the archived outline, the stage-axis grid changes the planned route from 48 fields/94 XY legs to 54 fields/53 legs. Local PNG encode-and-write measurements on six archived pairs were 1.11 s at compression 3, 0.56 s at level 1, and 0.27 s at level 0. The microscope PC pilot measures the combined effect with actual controller and disk behavior. [Friday image and stage evidence](../../results/calibration/2026-11-27_cross_experiment_analysis/REPORT.md)

## E01 · Throughput and speed improvement at 5×, 10×, 20×, 50×

**Question.** Which factors limit the full two-frame tile cycle, and can we reduce them while preserving the original images and optical quality? The first 12–20 fields of each objective’s normal overview or raster are its exact-mode pilot. Use 16 by default. Include ordinary row transitions and representative XY and Z steps. A tiny complete region can finish supervised. For a separate throughput pilot on that lens, choose a useful larger cleared region.

The pilot records XY and Z, position and frame checks, writes, row transitions, setup, shutdown, and committed tile cadence. Subsecond is a performance objective. Reliable slower routes qualify for useful acquisition when they fit the measured time, variability and space budget. Use stage-axis serpentine traversal, the persistent stream and two uncompressed TIFF originals per field. The helper checks the actual local drive for all planned original pairs before the pilot, including stack estimates where applicable. Budget about 35.8 MiB per full RGB24 raster tile with overhead plus 512 MiB reserve. If space is insufficient, compact an earlier closed run or choose a smaller useful plan and check again. Keep `run.json` and `events.jsonl` for component attribution.

`Test-FlakeMosaic -RetryUnstablePair` enables an experimental screen on a fresh supervised plan. It compares the two frames for LoG energy, RMS RGB difference and channel mean drift. On disagreement it gets one more stationary frame, rechecks pose and metadata, and keeps the last two images. If disagreement persists, review the field and the journal before proceeding after the pilot. The offline exporter averages only pairs accepted by the screen and otherwise selects a single frame. Review throughput and quality during the same pilot. The option remains supervised.

Only if useful acquisition timing exposes a bottleneck and the primary work is secure, choose one representative objective. After its baseline pilot, return under separate supervised clearance to the displayed exact start. Run a matched speed trial of the same fields, objective, exposure and coordinates. The pinned-profile variant removes one initial camera publication wait and retains the exposure guard and post-guard frame discards. Compare saved pairs and timing before adopting it. Accept a candidate only if mean improves by at least 5%, at least four textured fields qualify, their retained LoG is ≥90%, channel means differ by ≤5 DN, and physical pairs show normal landings and no blur or added clipping. If speed does not improve, use the baseline and use medians/p95 to choose the next lever. A valid measured improvement may be used on a new exact-mode raster at the same profile.

```powershell
# Optional matched speed diagnostic at one representative objective:
Compare-MondaySpeed scan20
# Aggregate useful acquisition timings offline:
Invoke-FFLab -m flakefinder.workflows.monday_campaign throughput $MondayRoot "$MondayRoot/throughput-$(Get-Date -Format HHmmssfff)"
```

The live acquisition preview provides Pause and Stop run. Space toggles pause and Esc stops the run. The raster saves two original TIFFs per field. For ordinary supervised 10x and 20x routes within the measured step and exposure limits, the planner selects simultaneous XY and Z moves, one discarded early frame after stable position readback, followed by two saved frames and background TIFF writes. The first positioning move is sequential. The plan review prints the selected mode. Use `Invoke-MondayRaster 20 -PilotOnly -ForLunch` to create a guarded plan that can continue through the later unattended workflow.

The timing JSON preserves both runs and score comparisons. A fresh plan with `Invoke-MondayRaster 20 -Pinned` is available after the matched profile passes. It gets its own pilot and approval. Retain the conservative camera guard for fault recovery. Lower motion/stability waits, compensated Z changes or new coordinated moves require their own reviewed optical and controller experiment; the matched trial does not change those settings.

## E02 · Cross B overview, outline and targets

**Question.** Can a low-power map locate physical edges, alternative edges and independently distributed crosses accurately enough to land in the 50× field? At 5× teach four coarse visual focus sites distributed around the chip and enter approximate bounds with visible exterior margins. Those observations seed the overview only. The overview uses 20% overlap, two original RGB frames per tile, and a 16-field pilot. The detector fits four registered RGB transitions, proposes three separated sites and three alternatives per side where the image supports them, and distributes 16 cross candidates with the recorded 5× template. It records source image, pixel, inferred native-world XY, boundary residual and competing contrast.

```powershell
Set-MondayChip cross-B
Invoke-MondayOverview
Find-MondayTargets -Patterned
```

Inspect `target-review*/targets.png` on the complete mosaic. Accept at least twelve plausible clean edge sites across all four sides, with alternatives where possible, and 13–20 distinct crosses across the patterned footprint. The choice is independent of high-power measured focus. If the outline is ambiguous, use `Find-MondayTargets -Patterned -ConfirmCorners` and click the four boundaries in order. If the chip has a different cross shape or orientation, center one clean cross, run `New-MondayTemplate 5`, then redo target selection. `Invoke-MondayCrosses -Only` and `Invoke-MondayEdges -Only` accept visually confirmed target IDs. The high-power runner stores the actual landing and rejects an ambiguous cross or unsupported edge. Use manually taught high-power observations only for unrecoverable sites. The presentation overlay preserves low-power detections even if the high-power fit fails.

## E03–E05 · Edge optics, consistency and independent validation

**E03 — Which optical feature represents the upper surface?** The Friday comparison covers all 12 sites and six wider rechecks. It uses R/G/B and grayscale, orientation-corrected normal profiles, ±14/22/32 px windows, error-function and Gaussian gradient fits, interpolated 20–80% widths, and LoG σ=1/2. Profiles retain contrast, fit residuals, block support and failures. Blue produced a cleaner step at `left_2`. Forward blue 20–80%, ±32 px, local quadratic had 0.149 µm MAE with ten sites across four sides. Blue error-function at ±32 px yielded 0.175 µm across eleven. The grayscale ±32 px direct-width result gave 0.108 µm on only six sites, with single-side support on two sides. The frozen operational method is paired upward grayscale LoG σ=1 on the original physical edge strip, which achieved 0.106 µm MAE and 33/33 within 0.40 µm across independent archived crosses. Freeze the two blue recipes as alternate comparisons. Evaluate absolute intercept and side offsets alongside slopes. Inspect halos, holder transitions and low contrast where width fits fail. [Archived LoG and manual validation](../../results/calibration/2026-11-27_cross_experiment_analysis/edge_only_focus/summary.json) · [RGB edge-width replays](../../results/calibration/2026-11-27_cross_experiment_analysis/edge_only_focus/direct_width/summary.json)

**E04 — Do all four sides recover one plane?** Switch manually to 50× and record a reviewed start and scan envelope. Run the automatic targets at 0.20 µm spacing, ±1.2 µm, with paired increasing-Z captures and a .30 µm final approach. The high-power RGB strip check verifies a single supported transition before the stack. Review inlier and leave-one-out errors, side bias and rejected brackets. The offline model requires at least two automatic measurements per side, ≤0.40 µm site residual, ≤0.60 µm leave-one-out and ≤0.25 µm side bias for primary use. Obtain an independent visual focus baseline from the saved contact stacks or separately taught manual 50× positions. Each reviewed follow-up uses available nearby alternate edge positions and ±2.4 µm if the envelope clears it. If no edges can be qualified, teach one manually focused upper-surface site per side for the fallback plane. Preserve every earlier attempt and the different coordinate targets.

```powershell
Invoke-MondayEdges -Visual
# If edge-review.json lists recoverable alternatives and travel is clear:
Invoke-MondayEdges -Repeat -Visual
# If automatic evidence remains inconsistent or independent manual heights are needed:
Invoke-MondayEdges -Fallback
```

`-Visual` presents numbered contact images independently of the automatic fit and lets the operator choose or pass. A physical manual point is the better fallback for an unbracketed stack. `edge-review*/edge-plane.json` is the freeze artifact. It logs the selected model and alternate evidence. Keep the report from both the initial and follow-up runs. If a different plane is later proposed, give it a separate validation and leave the original plan intact.

**E05 — How well does the frozen plane predict independent focus?** Use the E02 cross targets at 50×. Each point gets two predicted-height images, a separate upward stack at 0.20 µm spacing across ±1.2 µm, and two images at the fitted height when accepted. The runner checks the local cross against the 50× template. Accept each independent fit when its peak is bracketed, the signed target error has magnitude ≤0.40 µm, and the physically acquired pair retains ≥90% LoG versus the physically refocused pair. Keep misses and unvisited sites. An optional designated intercept uses one measured cross and scores only the others. Compare all estimates on the same holdouts, including balanced 4/8/12 edge subsets offline.

```powershell
Invoke-MondayCrosses
# Alternate E12 preparation: supervise the first 16 and preserve the exact route for lunch.
# Invoke-MondayCrosses -PilotOnly
# Supervised fallback when individual predicted landings cannot be used:
# Invoke-MondayCrosses -Manual
# Offline comparison using the predesignated first target as the intercept datum:
# Review-MondayCrosses -Intercept
```

`Export-MondayPresentation` builds the 3D plane with signed vertical lines, per-method and subset diagnostics, and `predicted-vs-refocused.pdf` with actual images. Camera-frame sharpness and interpolated score predictions have separate meanings. If a cross misses its bracket, keep the pair and rejection. A new targeted plan is warranted only if the optical identity remains certain and the new endpoints are approved.

## E06–E08 · Direction, optical registration and exposure transfer

**E06 — Can one predictive Z target work with ordinary arrival direction?** Use six distributed E02 cross sites, two upward observations and a reverse sweep, plus physical pairs from ordinary arrival and from a .30 µm upward final approach at the same Z. The fitter estimates numerical compensation on alternating training sites and evaluates it on the held-out sites. Preserve explicit ordinary and controlled pairs and both stack journals. Accept ordinary arrival for the tested route if the physically captured pairs retain ≥90% of refocused LoG and the signed errors remain within 0.40 µm. Consider a consistent increasing approach if physically sharper or more repeatable. A numerical shift that reduces held-out residuals is a candidate for a separate run. Report its fitted result separately from actual captured pairs. Report the direction effect without assigning its mechanical cause.

```powershell
Set-MondayChip cross-B
Invoke-MondayCrosses -Direction
```

**E07 — Does the same optical feature return after two complete turret cycles? E08 — Does exposure scaling preserve brightness at that feature?** On Cross B, start with one centered 50× cross beside a recognizable bare patch. The helper visits 20×, 10×, 5× and 50× twice under supervised manual switching. It records each raw XYZ before manual correction, predicts exposure from the shared reference and verifies delivered settings, then uses the approved compensation and an objective-specific upward bracket inferred from the archived offsets. Cycle 1 starts at the calibrated 58.6 ms 50× reference. Cycle 2 raises that delivered reference to 1.3×, about 76.2 ms, and propagates its measured value through the other objectives. The runner verifies every requested/delivered exposure. At ≥1% full-frame clipping in any channel it saves the rejected frame, restores the preceding exposure and stops the cycle. It preserves raw and compensated fields. Manual recentering beforehand would invalidate residual estimates. A measured neutral patch is selected once offline from the source image and mapped into each compensated field. Use unique matches and independently bracketed Z. Report signed X/Y and radial optical errors in µm before and after compensation. Compare each 50× return with the historical roughly 2–4 µm landing errors and investigate any result above 4 µm. Record unresolved raw matches separately. For color, use mean luminance within 5% on the common patch and under 1% clipping as the brightness gate. Report RGB channels individually even when luminance agrees. If a template or profile fails, hold the raw evidence, verify that specific lens, and repeat only a diagnostic visit.

```powershell
Invoke-MondayTransfer
```

Use the printed landing errors and delivered settings for decisions in the lab. The offline exporter generates `switch-errors.csv`, `transfer.json` and `objective-transfer.pdf`, with the measured exposure ratio to cycle 1 for each objective. The viewer, point command, raster plans and autofocus journals share the calibrated exposure range and predictions. Profile changes are explicitly delivered by point capture; autofocus and raster runs freeze and check their active delivered setting. Keep illumination, gain and white balance fixed across both cycles. The matched calculation refuses unqualified or out-of-range inputs.

## E09–E11 · Actual sample and nested real images

**E10 — Can we map an exfoliated chip without a cross feature?** The real-sample overview is mandatory. At 5× use four physical locations for the provisional plane, then use exactly the same 5× raster, with physical edges and no cross template. Build its independent 50× edge plane with the frozen method and manual baseline. If the outline transition is ambiguous, click four corners and use the reviewed alternatives, then manually focus the four physical sides if needed. Leave the real plane labelled predicted until actual flake refocus is measured. At least the complete 5× map, the physical outline, and a spanning plane are required presentation coverage.

```powershell
Set-MondayChip sample
Invoke-MondayOverview
Find-MondayTargets
Invoke-MondayEdges -Visual
# Use Invoke-MondayEdges -Repeat -Visual or Invoke-MondayEdges -Fallback if needed.
```

**E09 — Can the same physical region be compared across magnifications?** Run the actual 10× full polygon and 20× pilot at 20% overlap. For unavoidable time/coverage limits use `-Region`, click two opposite corners in the registered overview, and keep the common reference coordinates. For a 50× throughput/coverage pilot use a real region containing several interesting sites. On each switch verify channel clipping, actual focus on the pilot and current bounds. Keep partial registered extent if the session ends. Export will label available magnifications and collect nested views centered at the real flake marks.

```powershell
Invoke-MondayRaster 10
Invoke-MondayRaster 20 -PilotOnly -ForLunch
# If 20x is complete, or for the 50x fallback candidate:
Invoke-MondayRaster 50 -Region -PilotOnly
```

**E11 — What changes with Z across real flake boundaries?** Select four recognizable flakes by clicking visible boundaries in the best completed 20×, 10× or 5× mosaic. At 50× capture a predicted pair, two original RGB crops at each 0.20 µm height in a ±1.2 µm upward stack, and an independently refocused pair if accepted. Keep fields near the center and frame a bare patch beside the flake. Offline, click one flake-interior and one adjacent bare patch in each crop. Review grayscale and RGB LoG, RGB optical contrast, pooled ROI contrast-to-noise, and direct edge width for isolated edges; report width rejections for irregular or competing edges. Accept visible same-region registration, a bracketed independent peak, and two unsaturated original frames per height. For an uncertain bracket retain the pair and raw curve, and choose a reviewed targeted rerun or another flake.

```powershell
Invoke-MondayFlakes -Count 4
Invoke-FFLab -m flakefinder.workflows.monday_campaign flakes "$MondayRoot/sample/flakes50" "$MondayRoot/sample/flake-analysis"
```

Run the second command offline. It generates the RGB curves, contrast/CNR figures, edge width evidence and saved ROI marks. The nested product uses the same reviewed flake coordinates at all acquired scales.

The offline RGB replay automatically uses the Learning-derived row-buffer LoG for larger crops when Numba is available, and cached OpenCV for small crops or when Numba is unavailable. The acquisition commands use the same validated OpenCV score with cached kernels. For saved pairs, `paired_score_noise.csv` reports the signed score difference and `paired_focus.csv` compares the two independently fitted peak series and estimates a conditional noise contribution to the edge-model peak. The estimates model frame-to-frame variation and keep the fit width fixed. Drift, stage repeatability and absolute focus require separate evidence. [Backend checks](reports/2026-11-27_RGB_FOCUS_AND_BACKENDS.md#30-november-learning-update)

## E12 · Sustained acquisition during lunch

**Question.** Which approved acquisition adds the most useful coverage in the remaining unattended window? Choose in order: complete a real-sample 20× route; extend a useful registered 50× region; complete a previously piloted cross-validation route; or continue an approved missing 10×/20× region. The objective and current mount must already be the one for the selected run. A full 20× run with a slower trustworthy pilot can be preferable to a small fast route. Review reported capacity from measured variability, storage and reserve. Choose a contiguous approved prefix only when that partial output is valuable. The helper limits elapsed time to a 55-minute window, reserving at least 60 s and actual setup/shutdown overhead. A physical pilot must cover the same implementation, objective and profile. Watch at least one row transition when the geometry allows. The scope includes all intermediate motions and positions. A pilot with unrepresentative fields needs a new representative supervised pilot.

```powershell
Set-MondayChip sample
Invoke-MondayLunch scan20
# Instead, choose the applicable prepared route while its mount and objective are verified:
# Invoke-MondayLunch scan20-pinned
# Invoke-MondayLunch region20
# Invoke-MondayLunch region50
# Invoke-MondayLunch scan10
# For a qualified E05 continuation on Cross B:
# Set-MondayChip cross-B
# Invoke-MondayLunch crosses50
```

Obtain rule-based facility permission, operator clearance approval and independent physical stopping provisions before launch. Leave the objective fixed. On controller, camera, disk, pose, envelope or timing fault, the runner stops dispatching moves and preserves pairs already committed. It does not retry uncertain movements. A controller call stalled in native software may defeat the software timer; the lab stop/core interlock remains necessary. On finish or handled failure, the helper prints status and committed coverage. Process the saved tiles offline. When supervised again, resolve the fault, verify actual pose, recover to the last committed position under clearance, then use `Resume-MondayRun scan20` or the applicable label. A new route or expanded bounds always gets a new plan and approval.

### Continuation queue

Advance in this order as time and the current mounting permit. Avoid remounting Cross B solely for optional work.

If a bare SiO₂ patch is already centered at the scan settings, take the quick stationary noise burst with `Invoke-MondayNoiseBurst 20` (substitute the active objective). The default is 64 frames. Frame delivery is about four seconds at the previously observed cadence. Lossless PNG writes follow the burst. `results.json` contains the time series, lag differences and measured noise for averages of 1, 2, 4 and 8 frames. Use a uniform, unclipped patch and leave the stage still.

1. Actual-flake stacks and independently refocused pairs with `Invoke-MondayFlakes -Count 4`.
2. Complete sample 20× coverage with `Resume-MondayRun scan20` or the qualified lunch route.
3. Registered sample 50× regions with `Invoke-MondayRaster 50 -Region`.
4. Multiscale Cross B maps with `Invoke-MondayRaster 10 -Region`, then equivalent 20× and 50× regions if Cross B is still mounted.
5. Additional independent focus checks with `Resume-MondayRun crosses50` or a fresh reviewed `Invoke-MondayCrosses -Manual` route.

## E13–E14 · Illumination products and physical chip transfer

**E13 — Do overlap measurements support an objective-specific shading correction?** Use the unchanged-profile raster overlaps at each objective. No independent sweep is needed if enough quiet overlaps already exist. The offline exporter estimates a correction separately at each objective and preserves the stage-placement original and registered images. Require at least ten quiet overlap pairs, diverse support, plausible gains, and improvement on held-out overlaps. Sparse or weak fields keep the original and registered products and the correction rejection. Use a cleared region containing overlapping bare substrate if extra illumination data are needed. Keep the microscope settings fixed between the pilot and continuation.

**E14 — Can two independent physical chip registrations be used across a supervised transfer?** Compare the independently identified boundaries and chip coordinate bases. If both mounts and the corridor are safe, record A→B→A at 50× using the same optically unique A reference on return. This is an optional physical transfer, ideally when that corridor is already being traversed. Confirm boundary residuals and axis handedness independently for both. Report return XYZ and native rotation as measured; plan fresh envelopes when mechanical alignment changes. Skip the physical transfer when mount geometry is uncertain and retain the independent registration comparison.

```powershell
Invoke-MondayHandoff
```

The handoff result is `handoff/review.json`. The presentation exporter derives chip registration directly from the overview boundary data, including the available historic Cross A overview.

## Export Tuesday figures and data

During microscope access calculate only results needed to select the next acquisition. In the same session, or after restoring it with `Open-Monday`, run the full export, including E06 analysis, outside microscope time. It derives lists and locations directly from each completed manifest. When prompted offline for the E08 neutral patch, select the bare area adjacent to the original 50× fiducial. The exporter marks missing inputs and retains available product families.

```powershell
Export-MondayPresentation
```

Review `presentation-*` for three 5× mosaics and focus-plane figures, edge and validation overlays, signed residuals, predicted/refocused actual captures, RGB profile comparisons, measured pilot throughput, and original, registered and qualifying illumination-corrected fields. For the two patterned chips keep the independently observed focus points and the validation coverage visible. For the actual sample keep the predicted plane labelled as such and show any measured flake sites alongside nested views. Preserve all originals under the acquisition run directories.
