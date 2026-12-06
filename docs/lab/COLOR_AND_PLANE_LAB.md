# Color, focus planes and objective tests

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

The [27 November lab plan](FRIDAY_LAB_PLAN.md) is the active sequence. The
50× local 9×9 and the ten-anchor prediction result below have been
[demonstrated](reports/2026-11-25_UNATTENDED_RESULTS.md). Reuse their evidence.
Use this document for command reference and optional follow-up.

## Stationary response and saved-image analysis

Keep the field, illumination and aperture fixed. Run `color_test exposure`
over at least three different unclipped levels. Use `--stats-roi` to select
an original-pixel neutral patch. The delivered 8-bit ROI slope/intercept and
residuals describe this acquisition path. A separately captured dark reference
at matching settings gives the dark offset. Difference noise estimates repeat
noise for the stationary ROI and includes any illumination changes between pairs.
Use a uniform neutral field for the 5 × 5 tile statistics. Use clipped fractions
and the ratio of dark-subtracted signal to repeat noise to identify the usable
exposure/gain range for that field.

`white-balance` perturbs R and B separately. `gain` holds exposure and WB fixed.
`one-push` uses the documented no-argument DS-Fi3 command and records the
subsequent WB codes. It is intended for a neutral field, with no motion.
Every changed setting is restored and verified against fresh delivered metadata.
Green WB is read from frames and the public Fi3 setter exposes only R/B.
If a one-push run changes a code that the public setter cannot restore, the
restore check fails and the live profile must be confirmed before continuing.
`stability` defaults to 120 measured frames per stream. Use `--duration 75`
to sample a time window, `--interval .5` to space samples, or `--reopen`
to compare two streams. It saves every measured frame ID and settings record
and representative original RGB frames. Report ROI mean and peak-to-peak
drift, slope, temporal noise, clipping and settings consistency.
Use short `dark` and `flat` acquisitions with a suitable blocked-light
reference or neutral uniform field. Compare at matching camera settings.
Supply the live XYZ/R and illumination record when known. Gamma is recorded
if shown by an operator interface. The public DS-Fi3 frame layout has no
documented user-gamma field.

```powershell
# Offline after setting $out to a local evidence directory and selecting actual source paths.
python -m flakefinder.workflows.color_test replay-stack $stackJson --output-root $out
python -m flakefinder.workflows.color_test review $colorResults --output-root $out
python -m flakefinder.workflows.color_test analyze $rgbImage --dark $darkImage --stats-roi @neutralRoi --output-root $out
python -m flakefinder.workflows.color_test analyze $rgbImage --flake-roi @flake --substrate-roi @substrate --output-root $out
```

For a future material, align a clean flake ROI with adjacent substrate ROIs in
the same original RGB image; exclude edges, dust, reflections and clipped pixels.
Review per-channel signed contrast (flake − substrate)/substrate, pooled spatial
ROI contrast-to-noise and their variability across frames/neighboring substrate
ROIs. Use repeated acquisitions for a separate temporal noise estimate. A gold
cross qualifies the acquisition profile, while WSe₂, WS₂ and hBN each require
contrast measurements on representative samples.

Run each section in PowerShell from the FlakeFinder checkout with the project environment active. Keep the same terminal open. Hardware sections are for **BOLOTIN18**. Use the existing Nikon and Tango controls and release the camera and COM7 from other software before a measurement.

```powershell
if (-not (Test-Path -LiteralPath 'flakefinder/workflows/color_test.py' -PathType Leaf)) {
    throw 'Open a terminal at the FlakeFinder checkout before running these blocks.'
}
$out = Join-Path $env:LOCALAPPDATA ('FlakeFinder\Runs\color-plane-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $out -ErrorAction Stop | Out-Null

function Read-LabPath([string]$Prompt) {
    (Resolve-Path -LiteralPath ((Read-Host $Prompt).Trim().Trim('"')) -ErrorAction Stop).Path
}

function Read-StartPose {
    $values = (Read-Host 'Live X Y Z, space-separated, XY in mm and Z in um').Trim() -split '\s+'
    if ($values.Count -ne 3) { throw 'Enter three readbacks separated by spaces.' }
    $values
}
```

## Flake Chip A edge autofocus pilot

Test the physical perimeter at 50× before using a focus plane for a mosaic.
The 5× overview supplies XY candidates. The 50× focus score comes from a
strip on the upper silicon chip just inside the rim. Use the same brightfield
holder and color profile as the December 1 acquisition so the red-minus-blue
transition can distinguish chip from holder.

Run on BOLOTIN18 from the checkout. Open the live lab session if the chip is
still mounted as recorded. For a fresh mounting, start a new session with
`Start-FlakeSession -Reference $reference` using the calibration session on
the lab PC. Select the chip before preparing its overview.

```powershell
. .\flakefinder\monday_lab.ps1
Open-FlakeSession -Session $session
Set-FlakeChip A
# Run Invoke-MondayOverview at 5x if this mounting has no overview.
Find-MondayTargets -ConfirmCorners -EdgeReserves 3
# Review the targets.png overlay before switching manually to 50x.
Test-FlakeChipEdges
```

Set `$session` to the current session folder. The 5× overview creates
`provisional-plane.json`. If it has a different filename, use
`Test-FlakeChipEdges -SeedPlane $path` with that same-mount plane. The first
50× pause asks for a visually focused upper-chip edge. Its observed height
anchors the initial Z bracket. Close the viewer before recording the pose.
Review the live XY/Z envelope, the objective clearance and each displayed
route using the existing approval prompts.

The pilot measures two separated perimeter sites. Each uses paired images
at 0.20 µm steps over an initial ±2.4 µm bracket. The pilot also repeats the
upward sweep and records the downward result. Require two accepted upward
fits within 0.20 µm before expanding to the rest of the chip. Weak or
competing landmarks can be replaced by reviewed reserve positions. An
endpoint peak can trigger a wider ±4.0 µm bracket within the approved
limits. The script stops on acquisition or motion faults.

Use the outer two sites on each side for fitting and hold out the middle
site on each side. The pilot cutoffs are 0.60 µm for fit leave-one-out
error and 0.40 µm for each independent holdout. A distant holdout remains
in the record if a reserve is measured. Inspect `edge-review.json` for the
attempts, updated positions and errors. Only a qualified result is copied
to the mosaic workflow's `edge-plane.json` location. These cutoffs are
provisional for the physical trial. Perimeter checks qualify perimeter
prediction at 50×. More evidence is needed for an interior surface or
another objective.

## Follow-up after the edge trial

The commands here are supervised diagnostics for the labelled flake. Keep
the edge workflow as the source of the raster focus plane.

- Use the stationary camera tests at 50× on the same flake and oxide field.
  Run the WB sweep and exposure sweep in the current scene and compare with
  Linear once code 80 is verified in delivered frames. For the dark series,
  block the beam while leaving the camera and exposure ladder unchanged.
  Use the absolute live XYZ/R readbacks and keep XY, Z and aperture fixed.
  The existing `Run-ColorCalibration.ps1` launcher captures 16 originals
  per condition, independent R/B changes, and a return to the start.
- After registering the flake at its current objective, use
  `Invoke-FlakeDiagnosticStack -Objective 20 -Roi $roi` and repeat at 50×.
  The stationary trial captures a ±4.0 µm bracket at 20× and ±3.2 µm at
  50× using 0.25 and 0.20 µm steps respectively. Transfer the flake ROIs
  separately for each objective. Inspect the preview and verified bounds.
- For the targeted wavelength stacks, use the same 50× field and fixed
  approved profile. Swap 540, 560 or 600 nm filters manually, check
  exposure without changing WB/gain across a stack, and invoke
  `Invoke-FlakeDiagnosticStack -Objective 50 -Band 540nm -Roi $roi`
  with the matching band label. Compare profile readbacks before comparing
  amplitudes between stacks.

The offline `flakefinder.analysis.flake_focus_metrics` module takes the
saved stack, an output directory, four `--roi X Y W H` boxes in A, B,
C, bare oxide order, and `--boundary X0 Y0 X1 Y1` for one straight
terrace boundary. Its CSV reports both RGB LoG scales, the local terrace
contrast, layer separability and the 20–80% edge width when there are
unique crossings. Use coordinates in the actual saved image. The report
records endpoint and weak peaks as unresolved.

## 1. Change white balance on a stationary field

**Offline simulation.** Choose a saved RGB PNG with a flake and some bare SiO₂. Each ROI is four space-separated original-image coordinates `X Y width height`. This deliberately multiplies the saved 8-bit channels by 1.3, 1.0 and 0.7. Review the clipping and contrast changes in `results.json`. The simulated image is marked as such by its output folder.

```powershell
$png = Read-LabPath 'Path to a saved RGB PNG'
$flake = (Read-Host 'Flake ROI, X Y width height').Trim() -split '\s+'
$substrate = (Read-Host 'Adjacent bare substrate ROI, X Y width height').Trim() -split '\s+'
python -m flakefinder.workflows.color_test simulate "$png" --rgb 1.3 1.0 0.7 --flake-roi @flake --substrate-roi @substrate --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Color simulation failed.' }
```

On the repository's saved `2d-finder/Dataset/test/Test/SiO2/mono/122.jpg`, those same multipliers raised full-frame red saturation from **1.71% to 8.75%**. The blue 99th percentile fell from **212 to 148 DN**. That is a test of what happens when gain is applied to saved 8-bit data. The live test below measures how the Nikon pipeline actually responds.

**Live A/B test.** At 50×, keep the field, illumination, gain and manual exposure fixed. Trigger must be off. Close the viewer and run this full-frame comparison. It reads the starting white balance from the camera, captures three frames at each setting, and verifies restoration of the starting codes. Choose a different test pair only if the live camera is already at red 272 and blue 174. The objective is an operator-supplied label. The test sends no stage moves.

```powershell
python -m flakefinder.workflows.color_test white-balance --objective 50 --rb 272 174 --confirm-exclusive-control --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Inspect results.json and confirm the live camera settings before continuing.' }
```

The default comparison reports full-frame RGB means, percentiles and clipping. To measure one flake's contrast, include both optional arguments, `--flake-roi X Y WIDTH HEIGHT` and `--substrate-roi X Y WIDTH HEIGHT`, using original-image pixels. The saved frames can also be analyzed with those regions later.

Success means the expected codes appear in fresh frames, gain and exposure stay fixed, and the starting codes are confirmed after restore. If Nikon rejects the feature IDs or the delivered codes fail to change, keep the failed run and its error. If restoration fails, inspect the live settings before another test. Compare `mean_rgb`, `ceiling_fraction`, and `floor_fraction` per channel across the repeated frames. If you supplied both regions, also compare `contrast_rgb`. Repeat on another flake or neutral reference before choosing a fixed profile. To check reproducibility after a camera reopen, repeat the same command and compare the delivered codes and contrast. This is the test for deciding whether to make the explicit profile the startup default.

## 2. Test exposure and focus at 5×, 10× and 20×

Select one objective in the viewer and focus **the same physical cross A** where practical. Set manual exposure and trigger off. Close the viewer. Start with the candidate exposures below and repeat the block after selecting and focusing the next objective. Use each objective's actual result. The stationary command captures a baseline, tests exposures at unchanged gain and white balance, then verifies restoration of the starting exposure.

```powershell
$mag = Read-Host 'Selected objective (5, 10 or 20)'
$ms = switch ($mag) {
    '5'  { 5, 10, 20, 40 }
    '10' { 10, 20, 40, 60 }
    '20' { 10, 20, 40, 60, 80 }
    default { throw 'Select 5, 10 or 20.' }
}
python -m flakefinder.workflows.color_test exposure --objective $mag --ms @ms --confirm-exclusive-control --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Inspect results.json before proceeding.' }
```

Inspect the saved PNGs and per-channel p99 and clipping. Choose the shortest exposure with a clear, unclipped cross and enough signal in the channels you will score. Set that exposure manually in the viewer before the Z sweep. Record the actual gain code and exposure separately for each objective.

With A centered and approximately focused, run one bidirectional Z sweep at each selected exposure. These are **trial spacings**. Enter the cleared absolute Z limits for the current objective and verify that the entire proposed bracket fits. At a boundary peak, obtain a new bracket around the feature within clearance. For a broad or poorly resolved peak, inspect the crops and try a smaller step before teaching a grid.

```powershell
$pair = switch ($mag) {
    '5'  { 12, 3 }
    '10' { 8, 2 }
    '20' { 4, 1 }
    default { throw 'Run the objective exposure block first.' }
}
$half, $step = $pair
$zMin = Read-Host 'Approved absolute lower Z (um)'
$zMax = Read-Host 'Approved absolute upper Z (um)'
if ((Read-Host "Review the +/- $half um sweep at $($mag)x. Type YES only after checking clearance") -eq 'YES') {
    python -m flakefinder.workflows.run_focus_stack --objective $mag --half-range $half --step $step --settle 0.4 --z-min $zMin --z-max $zMax --crop-only --allow-motion --output-root "$out"
    if ($LASTEXITCODE -ne 0) { throw 'Inspect the stack and check the actual position.' }
}
```

Once A produces interior peaks in both directions, teach one 2×2 recipe per objective with the same A/B/C crosses and `grid_id` so the planes can be compared. Teach a fresh template and signed XY calibration for each objective. The initial fine spacings from `recover_map init` are **1, 0.50 and 0.25 µm** for 5×, 10× and 20×. Use the one-site peak shape and repeatability to decide whether to change them. Put the chosen numerical `expected_exposure_us` and `expected_gain` in each recipe. The map checks these against the first frame before moving. [Recipe teaching instructions](RECOVER_MAP.md#1-create-the-recipe-and-teach-the-field)

```powershell
$small = Read-LabPath 'Path to the taught 2x2 recipe for the active objective'
python -m flakefinder.workflows.recover_map plan "$small"
if ($LASTEXITCODE -ne 0) { throw 'Check the recipe.' }
if ((Read-Host 'At taught A, after reviewing the A-B-A route and clearance type YES') -eq 'YES') {
    python -m flakefinder.workflows.recover_map pilot "$small" --output-root "$out" --approve-motion
    if ($LASTEXITCODE -ne 0) { throw 'Inspect the pilot before trying the 2x2 scan.' }
}
```

Check that the pilot completed all three visits and that the A return agrees within one fine step. At A, with the same exposure and gain, review the four-cell path before running:

```powershell
if ((Read-Host 'After reviewing the four-cell route and clearance type YES') -eq 'YES') {
    python -m flakefinder.workflows.recover_map scan "$small" --output-root "$out" --approve-motion
    if ($LASTEXITCODE -ne 0) { throw 'Inspect the saved 2x2 run.' }
}
```

To quantify different focal planes, compare completed run folders on the same mounting. Use the reported Z offset and its variation across the four matched sites.

```powershell
$firstMap = Read-LabPath 'First completed 2x2 run folder'
$secondMap = Read-LabPath 'Second completed 2x2 run folder at a different objective'
$comparison = Join-Path $out ('objective-offset-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.csv')
python -m flakefinder.workflows.recover_map compare "$firstMap" "$secondMap" "$comparison"
if ($LASTEXITCODE -ne 0) { throw 'Check that both maps use the same grid ID and cell identities.' }
Import-Csv -LiteralPath $comparison | Format-Table -AutoSize
```

## 3. Historical 50× 9×9 procedure

Teach a named stride-1 **9×9** recipe for the current mounting with actual XY/Z clearance bounds and the 50× profile selected in the viewer. Use fixed illumination and camera settings through the full scan, anchor pass and prediction scans. Use `sigma_px: 2.0` to reproduce the 24 November grid's LoG setting and keep two-frame fine sweeps and verification. First take the independent autofocus reference map. An incomplete map can supply scores for the cells it measured. For full coverage, require 81 accepted cells. [Recipe teaching instructions](RECOVER_MAP.md#1-create-the-recipe-and-teach-the-field)

```powershell
$grid = Read-LabPath 'Path to the taught 50x 9x9 recipe'
$startPose = @(Read-StartPose)
python -m flakefinder.workflows.plane_trial plan "$grid" --start @startPose
if ($LASTEXITCODE -ne 0) { throw 'Grid plan failed.' }
python -m flakefinder.workflows.plane_trial run "$grid" --start @startPose --review --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Grid run failed. Inspect its output and the physical position.' }
$reference = Read-LabPath 'Path to run.json in the autofocus reference folder printed above'
```

Sentinel points cover all four sides. The minimum separate acquisition is **ten perimeter crosses**. Reuse the autofocus reference heights as starting guesses. You can also fit the ten chosen cells directly from the reference run if they all passed and your aim is to minimize travel.

```powershell
$startPose = @(Read-StartPose)
python -m flakefinder.workflows.plane_trial plan "$grid" --start @startPose --anchors --reference "$reference"
if ($LASTEXITCODE -ne 0) { throw 'Anchor plan failed.' }
python -m flakefinder.workflows.plane_trial run "$grid" --start @startPose --anchors --reference "$reference" --review --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Anchor run failed. Check the physical position before continuing.' }
$anchorRun = Read-LabPath 'Path to run.json for the ten-anchor run, or to the reference run to reuse its anchors'
$anchorRuns = @($anchorRun)
python -m flakefinder.workflows.plane_trial fit-grid "$grid" @anchorRuns --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Fit failed.' }
```

The fit uses the increasing-Z heights and reports each leave-one-out error, direction gap and point ID in `plane.json`. Review an anchor when its held-out error exceeds **0.30 µm** or its forward/reverse gap exceeds one fine step. Inspect its focus curves first. To remeasure individual flags, enter only their two-digit cell codes, for example `04 68`. After a verified motion fault, stop and inspect the physical pose. Repeated optical deviations at the same points are evidence about the plane.

```powershell
$cells = (Read-Host 'Flagged two-digit cells separated by spaces').Trim() -split '\s+'
$startPose = @(Read-StartPose)
python -m flakefinder.workflows.plane_trial plan "$grid" --start @startPose --cells @cells --reference "$reference"
if ($LASTEXITCODE -ne 0) { throw 'Targeted plan failed.' }
python -m flakefinder.workflows.plane_trial run "$grid" --start @startPose --cells @cells --reference "$reference" --review --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Targeted run failed.' }
$anchorRuns += Read-LabPath 'Path to run.json for the targeted repeat'
python -m flakefinder.workflows.plane_trial fit-grid "$grid" @anchorRuns --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Refit failed.' }
```

## 4. Scan the other crosses using only the frozen plane

Choose the latest ready `plane.json`. The first run can use a few interior cells to confirm that the predicted frames show the intended crosses. The full command visits all **71 non-anchor cells**. It moves XY to the taught lattice positions and commands just the predicted Z at each site. It takes one fresh two-frame pair and saves its original-size RGB image. It performs no Z sweep or image-based XY correction. Unidentified crosses remain visible in the results as skips. Reference validation requires matching acquisition settings, so restore the camera settings used in section 3 first.

```powershell
$plane = Read-LabPath 'Path to the ten-anchor plane.json'
$startPose = @(Read-StartPose)
python -m flakefinder.workflows.plane_trial plan "$grid" --start @startPose --fit "$plane" --reference "$reference"
if ($LASTEXITCODE -ne 0) { throw 'Review the fit, recipe and reference.' }
python -m flakefinder.workflows.plane_trial run "$grid" --start @startPose --fit "$plane" --reference "$reference" --review --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Prediction run failed. Inspect the saved output and actual pose.' }
```

For the small pilot add `--cells 33 44 55` to both commands. If clean repeats leave the plane flagged and you explicitly want to diagnose its limits, add `--allow-flagged-fit` to both commands. Check `summary.json` for coverage and the number of matched sites at **90% or more** of their best-focus verification score. Inspect the lowest-ratio rows and skips in `sites.csv`. Missing reference scores reduce the coverage. Template detection can fail from defocus or XY landing error, so review the per-site outcomes when interpreting that rate.

## 5. Extended edge-focus procedure

Friday uses the shorter optically taught chip-edge experiment in the [lab plan](FRIDAY_LAB_PLAN.md). The extended edge-plane procedure below is available for a later independent comparison.

Use 50× and the same mounting and camera settings as the 9×9 reference. This is a separate test of whether **edge focus predicts interior cross focus**. Choose three separated positions per physical edge, avoiding the shared corners and damaged or bevelled features when possible. With approved controls, bring each edge into view, center it in the ROI, and visually focus. Touch no XY controls during its Z stack. Record the actual XY readback in mm. The edge stack uses the center 512×512 crop, so keep the edge inside it. Acquire one point at a time.

```powershell
$edgeCsv = Join-Path $out 'silicon-edge-anchors.csv'
'edge,point,x_mm,y_mm,forward_um,reverse_um,source' | Set-Content -LiteralPath $edgeCsv -Encoding UTF8
```

Run this block once per point. Use `top`, `right`, `bottom` or `left`, and number `1` to `3`. Preserve the viewing direction used to name the edges. For a targeted repeat use the same edge and number. Each stack retains its own folder.

```powershell
$edge = Read-Host 'Physical edge: top right bottom or left'
$point = Read-Host 'Point on that edge: 1 2 or 3'
if ($edge -cnotin @('top','right','bottom','left') -or $point -notin @('1','2','3')) {
    throw 'Enter a listed edge and point.'
}
$x = Read-Host 'Live X in mm'
$y = Read-Host 'Live Y in mm'
$zMin = Read-Host 'Approved lower Z in um'
$zMax = Read-Host 'Approved upper Z in um'
if ((Read-Host 'Confirm clearance for +/- 0.8 um around the current edge focus and type YES') -ne 'YES') {
    throw 'Edge stack skipped.'
}
python -m flakefinder.workflows.run_focus_stack --objective 50 --half-range 0.8 --step 0.2 --sigma 2 --z-min $zMin --z-max $zMax --crop-only --allow-motion --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Edge stack failed. Inspect the physical pose.' }
$stackPath = Read-LabPath 'Path to stack.json for the edge stack just acquired'
$stack = Get-Content -Raw -LiteralPath $stackPath | ConvertFrom-Json
$peaks = $stack.focus.log_energy
if ($stack.status -ne 'complete' -or $stack.objective -ne 50 -or -not $peaks.forward.accepted -or -not $peaks.reverse.accepted) {
    throw 'An edge anchor needs two accepted interior LoG peaks. Inspect the focus curves.'
}
$rows = @(Import-Csv -LiteralPath $edgeCsv | Where-Object { $_.edge -ne $edge -or $_.point -ne $point })
$rows += [pscustomobject]@{ edge=$edge; point=$point; x_mm=$x; y_mm=$y; forward_um=$peaks.forward.z_um; reverse_um=$peaks.reverse.z_um; source=$stackPath }
$rows | Export-Csv -LiteralPath $edgeCsv -NoTypeInformation -Encoding UTF8
```

Fit the 12 points. If an individual point is flagged, inspect its edge ROI and the two sweeps, then repeat that point before refitting. If the resulting plane still misses center cross focus, the edge fit or the optical edge features are insufficient for this mounting.

```powershell
python -m flakefinder.workflows.plane_trial fit-edges "$grid" "$edgeCsv" --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Check the edge point table.' }
$edgePlane = Read-LabPath 'Path to plane.json for the 12 edge stacks'
$middle = @('33','34','35','45','44','43','53','54','55')
$startPose = @(Read-StartPose)
python -m flakefinder.workflows.plane_trial plan "$grid" --start @startPose --fit "$edgePlane" --reference "$reference" --cells @middle
if ($LASTEXITCODE -ne 0) { throw 'Review the edge fit and reference before movement.' }
python -m flakefinder.workflows.plane_trial run "$grid" --start @startPose --fit "$edgePlane" --reference "$reference" --cells @middle --review --output-root "$out"
if ($LASTEXITCODE -ne 0) { throw 'Center prediction run failed. Inspect its output and physical pose.' }
```

Compare the nine center ratios and Z errors with the same cells from section 4. Inspect `run.json`, `sites.csv` and `summary.json` for partial results or missing matched scores. Keep both plane folders, the edge table, all edge stacks and the reference map when copying the session home.
