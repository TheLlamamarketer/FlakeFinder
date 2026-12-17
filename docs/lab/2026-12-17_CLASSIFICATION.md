# December 17 WSe₂ classification session

Use this sequence on BOLOTIN18. The same chip contains the annotated multilayer training field and the separate verified 1L holdout. Use one specimen and one placement ID. Keep the 1L mask and both new oxide sites outside fitting and threshold selection.

| Minutes from start | Work |
|---|---|
| 0–10 | Controller, clearance, setup and local data destination |
| 10–35 | 20× independent validation at 2.4, 2.8 and 3.2 mm |
| 35–55 | Surface qualification if feasible. Stop after 15 minutes by default and 20 minutes at the latest, including teaching. |
| 55–75 | 450 µm 2.4 mm mosaic or manual overlapping tiles. Matched 8.5 mm only with spare time. |
| 75–90 | 50× A/B, independently supported 2L and 3L where available |
| 90–110 | Physical 540, 500 and 580 nm on the best documented interiors |
| Final 45 min | End acquisition and process/export figures and slides |

Set the processing cutoff from the actual lab end time. If running late, capture the 2.4 mm holdout and oxide pair first, use manual tiles, capture one 50× evidence field and run actual 540 nm first. Drop 8.5 mm before cutting core work.

## 1. Start and identify the current placement

```powershell
git status --short
$env:PYTHONIOENCODING = 'utf-8'
$Py = if ($env:FLAKEFINDER_PYTHON) { $env:FLAKEFINDER_PYTHON } else { 'py' }
$PyArgs = if ($env:FLAKEFINDER_PYTHON) { @() } else { @('-3') }
$Info = (.\ff.cmd doctor | Out-String) | ConvertFrom-Json
if ($Info.host -ine 'BOLOTIN18') { throw 'Acquisition requires BOLOTIN18.' }
$Tag = Get-Date -Format yyyyMMdd-HHmmss
$Placement = Read-Host 'Current WSe2 placement ID (use a new ID after a remount)'
$Cutoff = ([datetime]::Parse((Read-Host 'Lab end time today, HH:mm'))).AddMinutes(-45)
$Cal = 'results/2026-12-16/objective-matrices.json'
$CampaignData = Join-Path $Info.roots.data 'research/winter-2026'
$Today = Join-Path $CampaignData "classification-$Tag"
New-Item -ItemType Directory -Path $Today | Out-Null
.\ff.cmd optics-status
.\ff.cmd tango-status
```

Confirm microscope and Tango identity/axis units, position feedback, free space and exclusive hardware control. Record initial XY/Z/R, objective, cassette and camera settings. Leave rotation fixed. Confirm the current-placement XY envelope, safe transit Z, local focus intervals and clearance for every path and objective change using the instrument and its protective limits. Close the viewer before running a separate acquisition. Stop on lost readback, unexpected motion or unsafe state.

## 2. Capture the 20× independent validation

Set brightfield, Linear scene 80, WB 246/100/195, gain 200, manual exposure, trigger off and the training cassette, sensor mode and lamp. Use native preview. Center verified 1L with nearby clean oxide. Keep XY and rotation fixed across iris changes and check local focus visually. Pick protected 1L and oxide boxes in full-sensor coordinates. Starting exposures are **30 / 23 / 17 ms** for **2.4 / 2.8 / 3.2 mm**. Adjust on today's light. Aim for roughly 50–100 DN in oxide red/green, with blue headroom, minimal near-floor pixels and zero clipping in 1L, oxide and accessible bright 5L. Review the protected ROI reports and use a new take name when repeating. These settings are starting points, since the archived intermediate training exposures were 10/10/5 ms.

```powershell
function Save-Burst {
    param([string]$Name,[string]$Iris,[string]$Ms,[int]$Frames=5,
          [int]$Objective=20,[int]$Seconds=10,[string[]]$Extra=@())
    if ((Get-Date) -ge $Cutoff) { throw 'Processing cutoff reached.' }
    $Dest = Join-Path $Today $Name
    if (Test-Path -LiteralPath $Dest) { throw 'Use a fresh take name.' }
    .\ff.cmd camera-series high-snr --objective $Objective --specimen wse2-chip `
      --illumination "$Name; mount=$Placement; iris=$Iris mm" --duration $Seconds `
      --frames $Frames --fps 0.87 --expect-aperture-mm $Iris --expect-ms $Ms `
      --expect-gain 200 --expect-wb 246 100 195 --output-root $Dest @Extra | Out-Host
    if ($LASTEXITCODE) { throw "Review the acquisition journal for $Name." }
    $Burst = @(Get-ChildItem -LiteralPath $Dest -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'burst.json') })
    if ($Burst.Count -ne 1) { throw 'Expected one native burst directory.' }
    $Record = Get-Content -Raw (Join-Path $Burst[0].FullName 'burst.json') | ConvertFrom-Json
    if ($Record.saved -ne $Frames -or $Record.status -ne 'complete') { throw 'Inspect the partial burst and retain its frames.' }
    $Burst[0].FullName
}
.\ff.cmd manual
$OxBox = (Read-Host 'Holdout oxide box X Y W H') -split '\s+'
$MonoBox = (Read-Host 'Verified 1L box X Y W H') -split '\s+'
$Protected = @('--exposure-roi') + $OxBox + @('--exposure-roi') + $MonoBox
# Set the iris, exposure and focus in the viewer before each line. Close the viewer before capturing.
$M24 = Read-Host 'Reviewed exposure at 2.4 mm in ms'
$H24 = Save-Burst mono-24 2.4 $M24 -Extra $Protected
$M28 = Read-Host 'Reviewed exposure at 2.8 mm in ms'
$H28 = Save-Burst mono-28 2.8 $M28 -Extra $Protected
$M32 = Read-Host 'Reviewed exposure at 3.2 mm in ms'
$H32 = Save-Burst mono-32 3.2 $M32 -Extra $Protected
```

Choose **two separate, nonoverlapping bare fields** away from the December 16 map-fit site and away from the holdout and training fields. Choose one near the proposed mosaic and one on the opposite side of the local area. Verify that the native fields are clean oxide across the sensor. Record XY/Z/R, lamp and any impurity. The minimum transfer check for the 2.4 mm correction is **two positions × five native frames at 2.4 mm**. For the three-aperture comparison use the same positions and each corresponding holdout exposure, six bursts total. Separate fields are the replicate units. If time is uncertain, collect the oxide pair at 2.4 mm immediately after the 2.4 mm holdout. Keep all frames and journals losslessly at 2880 × 2048.

```powershell
# Position at oxide A, then oxide B. Reopen the viewer and set/refocus each iris before its line.
$A24 = Save-Burst oxideA-24 2.4 $M24
$A28 = Save-Burst oxideA-28 2.8 $M28
$A32 = Save-Burst oxideA-32 3.2 $M32
$B24 = Save-Burst oxideB-24 2.4 $M24
$B28 = Save-Burst oxideB-28 2.8 $M28
$B32 = Save-Burst oxideB-32 3.2 $M32
```

If the field shifts with iris, update the exposure-check boxes. Offline registration rejects unsupported shifts. Score such a burst separately against its own native annotation of the same verified feature.

## 3. Acquire the 2.4 mm mosaic

Start the 15–20 minute clock at the first new surface step. Reuse a current qualified placement/surface and objective-transfer record if available. The December 16 plane failed independent checks. If no current perimeter exists and the clock is tight, go directly to manual tiles. Otherwise teach the cleared perimeter at 50× as described in the [operating procedure](../operation.md#boundaries-and-focus). Register it and run near and far checks on textured interior sites across the chosen footprint. Open the viewer and visually recenter the same physical feature through each objective prompt. Confirm clearance before switching. A rejected bracket, failed transfer or expired clock ends this qualification attempt.

```powershell
$Survey = Read-Host 'Current-placement perimeter survey JSON'
.\ff.cmd research-init flake-chip --campaign winter-2026 --manual-survey $Survey --remount
# Omit --remount on the first registration.
# Center and focus each site at 50x first. Close the viewer before each command.
.\ff.cmd research-acquire surface-verify "near-$Tag" --campaign winter-2026 --mount flake-chip
.\ff.cmd research-acquire objective-transfer "near-$Tag" --campaign winter-2026 --mount flake-chip --transfer-20-50
.\ff.cmd research-acquire surface-verify "far-$Tag" --campaign winter-2026 --mount flake-chip
.\ff.cmd research-acquire objective-transfer "far-$Tag" --campaign winter-2026 --mount flake-chip --transfer-20-50
```

If qualification passes, choose a flake-rich **450 × 450 µm** square inside the qualified hull. Record center XY and R, set 20× and check protected exposure. A full sensor field is about 685 × 500 µm, so the planner can legitimately acquire a single tile for this footprint. Save both original native frames. Review the route clearance and terminal status. Start the optional wide pass only after the 2.4 mm run completes and when time permits.

```powershell
$Mid = "classification-mid-$Tag"
$Wide = "classification-wide-$Tag"
.\ff.cmd research-mosaic $Mid --campaign winter-2026 --mount flake-chip --objective 20 `
  --mode bf --size-um 450 450 --frozen --keep-frames --tiff-level 1 --calibration $Cal `
  --aperture 2.4 --expect-ms $M24 --expect-gain 200 --expect-wb 246 100 195
# Optional. Restore the exact recorded origin and R, then set the reviewed wide exposure.
$WideMs = Read-Host 'Reviewed 8.5 mm exposure in ms (historical starting value 6)'
.\ff.cmd research-mosaic $Wide --campaign winter-2026 --mount flake-chip --objective 20 `
  --mode bf --size-um 450 450 --match $Mid --frozen --keep-frames --tiff-level 1 --calibration $Cal `
  --aperture 8.5 --expect-ms $WideMs --expect-gain 200 --expect-wb 246 100 195
```

### Manual overlapping-tile route

Use the established viewer and hand-controlled stage/focus within the cleared envelope, with a safe transit Z for each individual XY leg and visually confirmed local focus before each exposure. Do not pass an unqualified surface to the scanner. Plan four centers around the recorded footprint center, roughly ±60 µm in X and ±60 µm in Y relative to it. These offsets are for planning overlap. Check each segment and actual readback against site-specific clearance before any jog. Review landmarks in the overlap and record the actual tile XY/Z/R. If only one center can safely be approached, preserve its full field and describe the result as single-field coverage.

```powershell
.\ff.cmd manual
$Center = (Read-Host 'Recorded footprint center X Y in stage mm') -split '\s+'
# Place and refocus at each tile with constant aperture/exposure. Close viewer before each line.
$T1 = Save-Burst tile-1 2.4 $M24 -Frames 2
$T2 = Save-Burst tile-2 2.4 $M24 -Frames 2
$T3 = Save-Burst tile-3 2.4 $M24 -Frames 2
$T4 = Save-Burst tile-4 2.4 $M24 -Frames 2
```

For an optional manual wide comparison, use the same centers and rotation and confirm clearance again before each leg. Select 8.5 mm and a reviewed wide exposure, starting around 6 ms. Save `$W1 = Save-Burst wide-tile-1 8.5 $WideMs -Frames 2` and repeat in the original order as `$W2` through `$W4`. Skip the wide route if it would displace 50× evidence, the priority bands or processing time.

The map uses calibrated stage geometry. Verify that landmarks agree through overlaps before using candidate coordinates. Overlap label conflicts become unknown. If readback or overlap is suspect, show individual tile overlays and leave the questionable seam out.

## 4. Record 50× terrace evidence

Use the archived [terrace reference](../../results/2026-12-16/terrace-reference.png) to find the right-hand fragment. At 20× save native context, center the fragment and confirm objective clearance before manually moving to 50×. Check clearance at local focus. In `.\ff.cmd manual` use **Save original PNG** or **S** to save native images with stage metadata. Keep clean A and B interiors, boundaries, adjoining thick material and two nearby clean oxide patches in view. Save a separate verified 2L interior and any independently supported 3L interior, with the original verification record and linkage to the 20× image. Where color is the only evidence, label A/B or unknown. Use 100× only for a specific unresolved interior with confirmed clearance and time remaining.

## 5. Acquire three priority bands

On the best available 50× field, keep BF, 2.4 mm, Linear, gain 200, WB 246/100/195, lamp, XY/Z and cassette fixed. Prefer verified 2L/3L interiors if independently supported and broad enough. Otherwise use verified 1L or provisional A/B. Put two nearby clean oxide ROIs on opposite sides of the measured interiors. The old folder marked 540 nm is **physical 560 nm**. Check the physical marking on every change and record the holder. Run physical **540 → 500 → 580 nm**, with unfiltered start and return. A 5 s cap allows more than one second. Prior tests support about 5 s for weak 500 nm, and approaching 4 s at 580 nm with verified headroom. The quick runner selects a delivered exposure, retains three light frames and one same-setting repeat.

```powershell
$Holder = Read-Host 'Physical filter holder or placement'
$Labels = @('A','B')  # Set @('1L') or @('2L','3L') only where independently supported.
$RoiArgs = @()
foreach ($Label in ($Labels + @('oxide-near','oxide-far'))) {
    $RoiArgs += @('--roi') + ((Read-Host "$Label native X Y W H") -split '\s+')
}
# At the spectral field block light, set 5000 ms, and retain the exact camera profile.
$Dark = Save-Burst spectral-dark 2.4 5000 -Frames 2 -Objective 50 -Seconds 30 -Extra @('--dark-reference')
& $Py @PyArgs -m tools.lab.dec17_review dark $Dark @RoiArgs |
    Tee-Object -FilePath (Join-Path $Today 'spectral-dark-check.json')
$DarkOK = $LASTEXITCODE -eq 0
$DarkMode = if ($DarkOK) { @('--native-zero') } else { @() }
# Reopen shutter and restore a suitable unfiltered preview exposure. Close viewer.
$Spectral = Join-Path $Today 'spectrum'
.\ff.cmd spectra --output-root $Spectral --specimen wse2-chip --mounting-id $Placement `
  --oxide-nm 90 --oxide-source nominal --illumination '50x BF iris 2.4 mm' `
  --filter-placement $Holder --fixed-profile --quick --maximize-ms 5000 --frames 3 `
  --expect-gain 200 --expect-wb 246 100 195 --filters 540 500 580 `
  --layer-labels @Labels @RoiArgs @DarkMode
```

Confirm the full camera signature matches between the dark and light profiles. If it differs, do a new shared dark screen or leave out `--native-zero`. The screening limit is 0.05 DN per measured ROI channel at the longest delivered exposure. If the check fails, the quick runner requests one matched dark exposure per band. When `--quick` is unavailable, acquire one filter at a time with the same marked ROIs, full native stationary bursts and one matched return saved separately. Use `Save-Burst` at 50× and retain actual filter marking in the name, e.g. `Save-Burst band-500-light 2.4 5000 -Frames 3 -Objective 50 -Seconds 30 -Extra @('--band','500nm','--filter-placement',$Holder)`. Repeat with a fresh name at the same delivered exposure. Save a matched shutter-closed burst if the shared screen failed.

## 6. Final 45 minutes on saved data

Keep the original burst folders, native TIFF/PNG, pose, exposure, filter marking and source masks. Working products go in new output subfolders. The fitted profiles are already exported, so the lab computer does not need the home archive. If opening a new shell, set the captured folder variables to the corresponding burst or run paths.

```powershell
$Fit = 'results/2026-12-17/fit/profiles.json'
$Old = 'results/2026-12-16/profiles.json'
$Review = Join-Path $Today 'review'
New-Item -ItemType Directory -Path $Review | Out-Null
$Mask = Join-Path $Review 'holdout-mask.npy'
& $Py @PyArgs -m tools.lab.dec17_review pick $H24 $Mask
$Holdouts = @($H24,$H28,$H32) | Where-Object { $_ }
& $Py @PyArgs -m tools.lab.dec17_review review $Fit $Cal (Join-Path $Review 'holdout') @Holdouts --kind holdout --mask $Mask
$Oxides = @($A24,$B24,$A28,$B28,$A32,$B32) | Where-Object { $_ }
& $Py @PyArgs -m tools.lab.dec17_review review $Fit $Cal (Join-Path $Review 'oxide') @Oxides --kind oxide
# Use the completed automated run or manually saved tile bursts.
$MidRun = Join-Path $CampaignData "mosaics/$Mid/run.json"
$Map = Join-Path $Review 'mosaic'
& $Py @PyArgs -m tools.lab.dec17_review mosaic $Fit $Cal $Map $MidRun
# Manual alternative. Use only completed native bursts.
$Tiles = @($T1,$T2,$T3,$T4) | Where-Object { $_ }
& $Py @PyArgs -m tools.lab.dec17_review mosaic $Fit $Cal $Map @Tiles --center @Center
# Cross-check the 2.4 mm candidate list with the frozen profile.
# Use the source that applies to the actual route.
& $Py @PyArgs -m tools.lab.dec17_review mosaic $Old $Cal (Join-Path $Review 'mid-baseline') $MidRun --legacy
# Manual alternative for the comparison.
& $Py @PyArgs -m tools.lab.dec17_review mosaic $Old $Cal (Join-Path $Review 'mid-baseline') @Tiles --center @Center --legacy
# Optional 8.5 mm, using the existing wide profile. Use one of these two lines.
$WideRun = Join-Path $CampaignData "mosaics/$Wide/run.json"
& $Py @PyArgs -m tools.lab.dec17_review mosaic $Old $Cal (Join-Path $Review 'wide-baseline') $WideRun --legacy
$WideTiles = @($W1,$W2,$W3,$W4) | Where-Object { $_ }
& $Py @PyArgs -m tools.lab.dec17_review mosaic $Old $Cal (Join-Path $Review 'wide-baseline') @WideTiles --center @Center --legacy
# Include only the products actually saved.
$SlideArgs = @()
if (Test-Path (Join-Path $Map 'mosaic-layer-map.png')) { $SlideArgs += @('--mosaic',(Join-Path $Map 'mosaic-layer-map.png')) }
if (Test-Path $Spectral) {
    $SpectralRuns = Get-ChildItem -LiteralPath $Spectral -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'band-summary.csv') }
    foreach ($Run in $SpectralRuns) { $SlideArgs += @('--spectrum',$Run.FullName) }
}
& $Py @PyArgs -m tools.lab.dec17_slides (Join-Path $Review 'presentation') @SlideArgs
```

The review writes native-geometry float-DN TIFFs, categorical TIFFs, holdout overlays and confusion CSV, oxide pixel/rejection rates and false candidates per imaged mm², and an optical map with stage-coordinate candidates. The 2.4 mm gain is exploratory. The 2.8/3.2 mm profiles use field-level oxide normalization only and their native intensity TIFFs use unity gain. Read the confusion matrix alongside oxide density. As a suggested screening gate, look for at least 95% labeled oxide accepted in **each** new field, at most one false candidate per native oxide field, at least 90% 1L recall and at most 5% 1L → 2L on the separate field. Record each field and its sampled area. Failing any gate keeps the result exploratory. Preserve visual candidate evidence and verified thickness provenance.

If no usable mosaic is available, present the archived single-field map demonstration and label the mosaic pending. For a partial spectrum, report completed band-summary rows with quality flags. Use the prepared base presentation at the cutoff and preserve the new acquisitions for follow-up.

[December 16 session](../../results/2026-12-16/SESSION.md) · [Narrowband audit](../../results/2026-12-16/NARROWBAND.md) · [Correction replay](../../results/2026-12-17/README.md)
