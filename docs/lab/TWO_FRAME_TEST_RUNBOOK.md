# Two-frame acquisition test runbook

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Run the PowerShell blocks in order. Use **BOLOTIN18** for the hardware section and either computer for the offline section. The main test measures the current two-frame path against a **300 ms per-height budget**, including block checks. It also compares the fast pairs with stationary pairs at the same Z. Keep the generated run folders together.

## 1. Set up PowerShell

Use your current PowerShell prompt at the FlakeFinder checkout root, for example `Z:\PO BOX\Alexander\flakefinder` on the lab PC. Activate the Python environment you use for the microscope and keep the same terminal open for all blocks. The setup leaves your prompt in that checkout and creates a separate local folder for the results.

```powershell
if (-not (Test-Path -LiteralPath 'flakefinder/diagnostics/__main__.py' -PathType Leaf)) {
    throw 'Start in the FlakeFinder checkout root and paste this block again.'
}

$sessionRoot = Join-Path $env:LOCALAPPDATA ('FlakeFinder\Runs\pair-test-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $sessionRoot -ErrorAction Stop | Out-Null

function New-FlakeTestRoot([string]$label) {
    $path = Join-Path $sessionRoot ($label + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Path $path -ErrorAction Stop | Out-Null
    $path
}

function Get-FlakeTestRun([string]$root, [string]$prefix) {
    $runs = @(Get-ChildItem -LiteralPath $root -Directory -Filter "$prefix*")
    if ($runs.Count -ne 1) { throw "Expected one $prefix run in $root. Found $($runs.Count)." }
    $runs[0].FullName
}

python -m flakefinder.diagnostics doctor
if ($LASTEXITCODE -ne 0) { throw 'Check the active project Python environment.' }
$sessionRoot
```

## 2. Set up the cross on BOLOTIN18

Release the camera and COM7 from NIS-Elements, LabVIEW, and other controller clients. Start the viewer, center one isolated cross at **50×**, and focus it. Use **2880 × 2048 RGB24**, manual exposure and trigger off. Read the **Gain code** in the viewer status line. Set manual exposure to **60 ms for gain 200** or **40 ms for gain 100** and click **Apply exposure**. Check both numbers in the status line before closing the viewer. The test accepts those exact pairs. For example, 40 ms at gain 200 will fail preparation. For color comparisons, keep the illumination and white balance fixed across runs. If you use **White balance once**, take it on a neutral reference before starting the series and keep that setting for every run.

```powershell
if ($env:COMPUTERNAME -ine 'BOLOTIN18') { throw 'Continue the hardware section on BOLOTIN18.' }
python -m flakefinder.diagnostics view --backend qt --xyz --output-root "$sessionRoot"
```

Leave the cross, objective, illumination and pose fixed through the stationary and motion tests. Use the verified physical controller stop if motion becomes uncertain.

## 3. Measure the stationary Nikon and camera costs

The first command takes 40 samples of the direct Nikon getters. It checks whether direct Position readback stays consistent while the stage is stationary. Stop here if it errors or the position changes.

```powershell
$comRoot = New-FlakeTestRoot 'com'
python -m flakefinder.diagnostics.performance com --repeats 40 --confirm-exclusive-control --output-root "$comRoot"
if ($LASTEXITCODE -ne 0) { throw "Direct Nikon read failed. Inspect $comRoot before motion." }
$comRun = Get-FlakeTestRun $comRoot 'com_'
$com = Get-Content -LiteralPath (Join-Path $comRun 'results.json') -Raw | ConvertFrom-Json
$com | Select-Object initial_z_um, final_z_um, units
$com.times_ms.position_invoke | Select-Object n, median, p95, max
$com.times_ms.name_lookup | Select-Object n, median, p95, max
```

The camera test requests 120 full frames. Check the recorded exposure and gain, the interval between frames, and the skipped-frame count. Transfer or order errors need investigation before motion.

```powershell
$cameraRoot = New-FlakeTestRoot 'camera'
python -m flakefinder.diagnostics.performance camera --frames 120 --confirm-exclusive-control --output-root "$cameraRoot"
if ($LASTEXITCODE -ne 0) { throw "Camera test failed. Inspect $cameraRoot before motion." }
$cameraRun = Get-FlakeTestRun $cameraRoot 'camera_'
$camera = Get-Content -LiteralPath (Join-Path $cameraRun 'results.json') -Raw | ConvertFrom-Json
$camera.initial_camera | Select-Object width, height, color_format, exposure_mode, exposure_us, gain, trigger_mode, shutter_delay_us
$camera.delivered | Select-Object delivered_fps, skipped, duplicate_or_reordered
$camera.delivered.host_ms | Select-Object n, median, p95, max
```

## 4. Measure the two-frame motion block

Read the live pose and print the exact route. These commands acquire a stationary frame and plan the motion. The plan proposes the same six moves twice, once for timing and once for stationary optical references. Both passes start and end at the taught Z. XY stays fixed.

```powershell
$prepareRoot = New-FlakeTestRoot 'prepare'
python -m flakefinder.diagnostics.performance prepare --confirm-exclusive-control --output-root "$prepareRoot"
if ($LASTEXITCODE -ne 0) { throw "Preparation failed. Inspect $prepareRoot." }
$prepareRun = Get-FlakeTestRun $prepareRoot 'prepare_'
$recipe = (Resolve-Path -LiteralPath (Join-Path $prepareRun 'recipe.json') -ErrorAction Stop).Path
python -m flakefinder.diagnostics.performance plan "$recipe"
if ($LASTEXITCODE -ne 0) { throw 'The recipe is outside the supported test settings or route bounds.' }
```

For the first move with the direct Nikon binding, check controller identity, exclusive control, starting position and sample/objective clearance over the displayed path. Run the following while attending the instrument. Type **YES** only after reviewing both passes. On a fault, keep the folder and verify the actual pose before another command.

```powershell
$motionRoot = New-FlakeTestRoot 'pair'
python -m flakefinder.diagnostics.performance motion "$recipe" --review --confirm-exclusive-control --output-root "$motionRoot"
if ($LASTEXITCODE -ne 0) { throw "Motion test stopped. Preserve $motionRoot and check the physical pose." }
$motionRun = Get-FlakeTestRun $motionRoot 'motion_'
$motionRun
```

## 5. Read the result

The budget field uses the mean across all six timed heights **including** their block checks. The per-height median and p95 exclude the checks outside each height. The stationary reference pass is outside both timing measurements. Score errors compare each timed pair with the stationary pair at the same target.

```powershell
$result = Get-Content -LiteralPath (Join-Path $motionRun 'results.json') -Raw | ConvertFrom-Json
$summary = Get-Content -LiteralPath (Join-Path $motionRun 'trace_summary.json') -Raw | ConvertFrom-Json
$plan = Get-Content -LiteralPath (Join-Path $motionRun 'approved_plan.json') -Raw | ConvertFrom-Json
$timed = $summary.cycles.timed_pair.timing_ms

[pscustomobject]@{ Start_Z_um = $plan.start_z_um; Return_Z_um = $result.final_z_um; Delta_Z_um = [math]::Round(($result.final_z_um - $plan.start_z_um), 3) } | Format-List
$result | Select-Object status, final_z_um, mean_height_ms_including_block_checks, pair_target_ms, block_budget_pass, image_quality_pass, pair_error_pct | Format-List
'wall_ms','command_ms','com_getter_ms','frame_wait_ms','roi_ms','metric_ms' | ForEach-Object {
    $row = $timed.$_
    [pscustomobject]@{ Component = $_; Samples = $row.n; Median_ms = $row.median; P95_ms = $row.p95; Max_ms = $row.max }
} | Format-Table -AutoSize
```

To check the **200–250 ms first-frame target**, paste the next block. It measures the start of each timed height through the first frame's return to the mapper. It also gives the host time from Z command to in-range readback, from readback to first frame, and between the two frame returns. Callback arrival alone gives no proof of exposure start after settling.

```powershell
$events = @(Get-Content -LiteralPath (Join-Path $motionRun 'trace.jsonl') | ForEach-Object { ConvertFrom-Json -InputObject $_ })
$heights = @($events | Where-Object { $_.name -eq 'cycle.height' -and $_.phase -eq 'timed_pair' -and -not $_.error })
if ($heights.Count -ne 6) { throw "Expected six completed timed heights. Found $($heights.Count)." }
foreach ($height in $heights) {
    $spans = @($events | Where-Object {
        $_.thread -eq $height.thread -and $_.start_ns -ge $height.start_ns -and $_.end_ns -le $height.end_ns
    })
    $move = $spans | Where-Object name -eq 'motion.relative_command' | Select-Object -First 1
    $readback = $spans | Where-Object name -eq 'motion.first_in_tolerance' | Select-Object -First 1
    $frames = @($spans | Where-Object name -eq 'cycle.frame_selection' | Sort-Object start_ns)
    if (-not $move -or -not $readback -or $frames.Count -ne 2) {
        Write-Warning "Incomplete timing spans at Z $($height.target_um)."
        continue
    }
    [pscustomobject]@{
        Z_um = $height.target_um
        Command_to_in_range_ms = [math]::Round(($readback.end_ns - $move.start_ns) / 1e6, 1)
        In_range_to_first_ms = [math]::Round(($frames[0].end_ns - $readback.end_ns) / 1e6, 1)
        Height_to_first_ms = [math]::Round(($frames[0].end_ns - $height.start_ns) / 1e6, 1)
        First_to_second_ms = [math]::Round(($frames[1].end_ns - $frames[0].end_ns) / 1e6, 1)
        Height_total_ms = [math]::Round(($height.end_ns - $height.start_ns) / 1e6, 1)
    }
}
```

- **Optical pass and budget pass.** All six score differences are at most 2%, the pose returned correctly, and the block mean is under 300 ms. Run one repeat from the reviewed starting pose to check reproducibility, or test the other supported camera mode.
- **Optical pass and budget miss.** Use the command-to-in-range and first-to-second columns to identify the larger cost. The stationary tests tell you whether direct Nikon readback or camera cadence accounts for it.
- **Optical failure or controller fault.** Preserve the data and check pose, settings and frame identities before another motion run. A fault ends this run.

To compare **60 ms / gain 200 and 40 ms / gain 100**, use the same cross and pose. Reopen the viewer to set and confirm the alternate mode. Close it and repeat the camera portion of step 3, then steps 4–5. Each run gets its own directory and its own recipe. Compare timing and each run's stationary optical reference. Exposure and gain change together in this comparison.

## 6. Optional production map and XY check

Use this after a successful optical check with the new binding and separate approval for the XY route. Use a **50× 2 × 2 recipe taught for the current mounting** with a completed A–B–A pilot. Return to its taught A before scanning. [Teach a current recipe](RECOVER_MAP.md#1-create-the-recipe-and-teach-the-field)

```powershell
$map = (Resolve-Path -LiteralPath ((Read-Host 'Path to the current 2x2 map recipe JSON').Trim().Trim('"')) -ErrorAction Stop).Path
$mapRecipe = Get-Content -LiteralPath $map -Raw | ConvertFrom-Json
if ($mapRecipe.objective -ne 50 -or $mapRecipe.rows -ne 2 -or $mapRecipe.columns -ne 2 -or $mapRecipe.stride -gt 1 -or $mapRecipe.rough_single_frame) {
    throw 'Use a current 50x 2x2 recipe with stride 1 and two frames by default.'
}
python -m flakefinder.workflows.recover_map plan "$map"
if ($LASTEXITCODE -ne 0) { throw 'Map plan failed. Check the recipe and template paths.' }
```

```powershell
if ((Read-Host 'After reviewing the complete XY and Z route and clearance, type YES to run the 2x2 map') -eq 'YES') {
    $mapRoot = New-FlakeTestRoot 'map'
    python -m flakefinder.workflows.recover_map scan "$map" --output-root "$mapRoot" --approve-motion
    if ($LASTEXITCODE -ne 0) { throw "Map stopped. Preserve $mapRoot and check the physical pose." }
    $mapRun = Get-FlakeTestRun $mapRoot 'cross_map_scan_'
    $mapResult = Get-Content -LiteralPath (Join-Path $mapRun 'products\summary.json') -Raw | ConvertFrom-Json
    $mapResult | Select-Object run_status, accepted, planned
    $mapResult.timing_s | Select-Object continuous_height, xy_settled, site, accepted_site | Format-List
    if ($mapResult.run_status -ne 'complete') { throw "Map ended early. Partial results are in $mapRun." }
}
```

Check that all four sites pass and that `sweep_frame_selection` in `run.json` is **continuous_pair**. The map adds centering, XY travel and final images to the fixed-cross benchmark. If you specifically want to test coarse search speed, repeat the approved map from the same taught A with `--rough-single-frame` added to the scan command. Its fine and verification steps still use pairs. Compare time per accepted site and skipped-site reasons.

## Offline commands

Run from the repository root with the Python environment active. These commands never start the camera or move a stage.

```powershell
python -m pytest flakefinder/tests tests -q
```

To inspect the 23 November trace, use this block on the computer with the Uni copy. The `fast_2` result describes the archived paired policy. Use the `timed_pair` result in step 5 for the current path.

```powershell
$archive = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Uni\Bachelor\FlakeFinder_2026-11-23\lab_results'
$tracePath = Join-Path $archive 'motion_20261123_155254_726978_05487d\trace.jsonl'
if (-not (Test-Path -LiteralPath $tracePath -PathType Leaf)) { throw "Saved trace not found at $tracePath." }
$archiveSummary = python -m flakefinder.diagnostics.performance trace-report "$tracePath" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "Replay failed for $tracePath." }
$archiveSummary.cycles.fast_2.timing_ms.wall_ms
```

To review a new test back home, copy its complete session folder, including the matching camera and COM runs. Paste the path to the copied `motion_...` folder at the prompt, then run step 5 in the same terminal.

```powershell
$motionRun = (Resolve-Path -LiteralPath ((Read-Host 'Path to the copied motion_... folder').Trim().Trim('"')) -ErrorAction Stop).Path
```

[Timing rationale and acceptance criteria](reports/2026-11-24_TWO_FRAME_LATENCY.md)
