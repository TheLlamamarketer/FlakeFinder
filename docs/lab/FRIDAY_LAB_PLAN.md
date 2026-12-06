# FlakeFinder cross-calibration · Friday, 27 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Use **BOLOTIN18** and one PowerShell window at the deployed checkout. The required optical pair is **20× survey → 50× revisit**. The previous local 9×9 already qualified the two-frame mapper locally. Friday tests transfer across a fresh mounting and different objectives. [Evidence through 25 November](reports/2026-11-26_FRIDAY_EVIDENCE.md)

| Elapsed | Block | Deliverable |
| --- | --- | --- |
| 00:00–00:20 | 1. Controller and clearance | Live pose, settings and reviewed local clearance |
| 00:20–01:06 | 2. Reference 50× and survey 20× | Eight observations and four stacks, including manual XY translations and one turret switch |
| 01:06–02:02 | 3. Sparse 50× surface | Fourteen taught points, eighteen visits, independent comparison |
| 02:02–02:44 | 4. Survey and revisit | Two or three survey fields and two or three automatic revisits |
| 02:44–03:06 | 5. Camera stability and blank SiO₂ | Profile check on the survey objective and a usable SiO₂ focus strategy |
| 03:06–03:45 | 6. Reserve or additional objective | Use for an essential recovery first. Otherwise choose 5× with physical edges, 10×, or a locally cleared 100× |
| 03:45–04:00 | 7. Close and record | Preserve results, record pending work and final pose |

Keep the last 15 minutes for closeout. Completing all five objectives would add twelve observations, six stacks and additional turret checks after the required pair. Use Monday for any remaining objectives and the two-chip pilot. Figure builds can finish after microscope access ends.

## 1. Controller and clearance · 20 min

Inspect the physical lenses, mounting, holder high points, live LVSetup, Nikon interlocks, controller units and pose. Photograph labels, holder and displayed limits. Verify the retraction direction at a cleared pose. Shut down other camera/controller clients after their setup work. Preserve the Nikon interlocks. Set manual exposure, trigger off and full RGB24. At 50× use **60 ms, gain 200** with a recorded fixed WB. Allow the illumination to stabilize.

```powershell
if ($env:COMPUTERNAME -ine 'BOLOTIN18') { throw 'Use the microscope PC for hardware blocks.' }
if (-not (Test-Path 'flakefinder/workflows/friday.py' -PathType Leaf)) { throw 'Open the deployed checkout.' }
$env:PYTHONUTF8 = '1'
function ff { python @args; if ($LASTEXITCODE -ne 0) { throw "FlakeFinder exited $LASTEXITCODE. Inspect the run output." } }
function Read-Numbers([string]$label, [int]$count) {
    $parts = (Read-Host $label).Trim() -split '\s+'
    if ($parts.Count -ne $count) { throw "Expected $count numbers in the stated units." }
    [double[]]$parts
}
$out = Join-Path 'C:\src\flakefinder' ('friday-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $out -ErrorAction Stop | Out-Null
$mount = Read-Host 'Unique chip and physical mounting ID'
$operator = Read-Host 'Operator approving motion limits'
$illum = Read-Host 'Live 50x illuminator / power / aperture / optical path'
$illuminationByMag = @{ 50 = $illum }
$opt = Join-Path $out 'objective-points'
$surface = Join-Path $out 'surface-points'
$edgeDir = Join-Path $out 'edge-points'
$local50 = Join-Path $out 'envelopes/50-local.json'
$scan50 = Join-Path $out 'envelopes/50-scan.json'
$loMag = 20
git rev-parse HEAD | Set-Content "$out/git-head.txt"
git status --short | Set-Content "$out/git-status.txt"
Get-ChildItem flakefinder -Recurse -File -Filter '*.py' |
    Get-FileHash -Algorithm SHA256 | ConvertTo-Json | Set-Content "$out/source-hashes.json"
ff -m flakefinder.diagnostics doctor
ff -m flakefinder.workflows.friday lvsetup 'hardware_reference/glovebox/ECON.xml' "$out/archived-lvsetup.json"
function Point([int]$mag, [string]$path, [string]$feature, [string[]]$extra) {
    $light = $illuminationByMag[$mag]
    if (-not $light) { $light = $illum }
    ff -m flakefinder.workflows.friday point $mag $path --mounting $mount --feature $feature --illumination $light --exclusive @extra
}
function Save-Envelope([string]$point, [string]$file, [string]$scopeType) {
    $xy = @(Read-Numbers "Approved $scopeType XMIN XMAX YMIN YMAX in mm" 4)
    $z = @(Read-Numbers "Approved $scopeType ZMIN ZMAX in um" 2)
    ff -m flakefinder.workflows.friday envelope $point $file --approved-by $operator "--${scopeType}-xy" @xy "--${scopeType}-z" @z
}
Point 50 "$out/start-50" setup @('--controller')
$lvExport = Read-Host 'Path to live LVSetup export, or blank if photographed'
if ($lvExport) { ff -m flakefinder.workflows.friday lvsetup $lvExport "$out/live-lvsetup.json" }
```

**Acceptance and fallback.** Confirm a stationary physical instrument, active objective, correct units and exclusive control. Save photos, live/archived exports and geometry/sign/clearance notes under the session root. If direction is unresolved, an authorized manual check in cleared space can be logged with `ff -m flakefinder.diagnostics z-watch --output "$out/z-direction" --seconds 30`. If status, feedback or clearance is unresolved, suspend motion in the affected region and keep stationary work available.

**Envelope use.** Approve limits from observed clearance, fixture geometry, controller limits and reserve. Nominal working distance is optical context. Use local XY/Z for the short stacks at a taught feature and a separate XY/Z box for chip travel, X-then-Y paths, centering and full search brackets. Save each box once with its objective, slot, mounting ID, rotary value and units. The helpers below reuse the records. Existing live pose checks and per-route approval still apply. Reapprove after changing the mounting, rotation, fixture, controller configuration or clearance conditions. Review turret sweeps and inter-chip corridors independently and operate them manually. On unexpected motion or loss of feedback, stop and re-establish actual position before authorizing further movement.

## 2. Calibrate 50× and 20× · 46 min

Allow about 20–23 minutes per objective for four stationary observations, two bidirectional stacks, manual translations, focus verification and a cleared switch. Use the **same physical reference cross A**. At A0, center and visually focus A. Record a tight cross template box at original image resolution. At AX and AY, translate the cross in two independent directions while keeping the entire cross visible. Return to visually centered A for A1. At 20× use approximately 20 ms as a starting point and set a clear, unclipped profile before A0. Confirm the active slot, Z and illumination after each manually approved turret change.

```powershell
function Objective-Series([int]$mag, [double]$half, [double]$step) {
    $base = Join-Path $opt $mag
    $envelope = Join-Path $out "envelopes/$mag-local.json"
    $illuminationByMag[$mag] = Read-Host "Live $mag x illuminator / power / aperture / optical path"
    $box = @(Read-Numbers 'Centered A0 template box X Y WIDTH HEIGHT in original pixels' 4)
    Point $mag "$base/A0" center (@('--box') + $box)
    Save-Envelope "$base/A0" $envelope local
    ff -m flakefinder.workflows.friday stack "$base/A0" "$base/A0_stack" --half $half --step $step --envelope $envelope --approve-motion
    $template = Join-Path $base 'A0/template.png'
    Read-Host 'Manually teach X translation while keeping A in view, then Enter' | Out-Null
    Point $mag "$base/AX" center @('--template', $template)
    Read-Host 'Manually teach an independent Y translation, then Enter' | Out-Null
    Point $mag "$base/AY" center @('--template', $template)
    Read-Host 'Return to centered A, visually focus and press Enter' | Out-Null
    Point $mag "$base/A1" center @('--template', $template)
    ff -m flakefinder.workflows.friday stack "$base/A1" "$base/A1_stack" --half $half --step $step --envelope $envelope --approve-motion
}
Objective-Series 50 1.2 .2
# Park at the approved turret pose, switch to 20x and set the profile at A.
Objective-Series $loMag 4 .5
ff -m flakefinder.workflows.friday objectives $opt "$out/optics-primary" --magnifications 50 $loMag
$optics = Join-Path $out 'optics-primary/objectives.json'
$t50 = Join-Path $opt '50/A0/template.png'
$tLow = Join-Path $opt "$loMag/A0/template.png"
(Get-Content $optics -Raw | ConvertFrom-Json).objectives | ConvertTo-Json -Depth 4
```

**Acceptance and fallback.** Require two independent image shifts, held-out A1 registration within max(1 µm, 3 px), accepted interior bidirectional peaks, a bracketed 90%-LoG width, and direction/return Z gaps within max(one sampled step, 0.10 µm). Inspect `ready` for both objectives. Outputs are under `objective-points`, `envelopes` and `optics-primary`. Keep failed acquisitions. If 20× cannot qualify and 10× can, set `$loMag = 10`, run `Objective-Series $loMag 10 1.25`, and use a fresh output directory for the combined objective analysis. If the 50× geometry or profile cannot be established, finish stationary work and keep predicted motion pending.

Friday stacks average two RGB crops before focus scoring and retain both originals. Use `--frames 1` for a deliberate single-frame timing run. At 50× the tested 40 ms/gain 100 and 60 ms/gain 200 profiles use the continuous short-move path for consecutive moves up to 0.30 µm. The collector checks pose at block boundaries. The default stops before motion if the live profile or sweep spacing cannot use the continuous path. Initial positioning and return still use checked moves. Pass `--stationary` for an intentional reference run. Original crops are TIFFs, and the best sample is a PNG. Add `--full-frames` to retain one full-frame TIFF at every height.

After a successful 10× substitution, use `ff -m flakefinder.workflows.friday objectives $opt "$out/optics-fallback" --magnifications 50 $loMag`, set `$optics = Join-Path $out 'optics-fallback/objectives.json'`, and set `$tLow = Join-Path $opt "$loMag/A0/template.png"`.

## 3. Sparse 50× surface · 56 min

Switch back to 50× at a cleared pose and restore its exact profile. Teach four corner crosses, four distinct interior anchors, five distinct interior holdouts distributed across the search area, and a center reference. Teach the reference last and start from that pose. Allow 30–40 min to identify and teach 14 sites, around 10–15 min for 18 automated visits and analysis, and the balance for route review. The rate estimate comes from the prior 50× two-frame measurements and live positioning can vary. Fixture coordinates and software approvals must come from the current mount.

**LoG scale.** Use σ=2 px for Friday’s stacks, surface and revisit comparison. It matches the recent 50× grid and wide-area measurements. On the recorded wide stack σ=2 retained the same sampled peak as σ=1 and lowered blurred endpoint scores to about 9–11% of peak, compared with 53–63% at σ=1. On the dense single-cross stack both scales had the same sampled maximum but differently shaped curves. The selected scale is continuity with the recent validated protocol and a useful broad-search response. It makes no claim about the best scale for every material or objective. Use one scale throughout each model fit and optical comparison. [Wide-stack replay](reports/2026-11-20_WIDE_STACK_AND_GRID_SPEED.md), [dense-stack evidence](reports/2026-11-23_DENSE_CROSS_Z_STACK.md)

```powershell
$siteNames = @('top_left','top_right','bottom_right','bottom_left','anchor_west','anchor_east','anchor_north','anchor_south',
               'holdout_1','holdout_2','holdout_3','holdout_4','holdout_5','center')
foreach ($site in $siteNames) {
    Read-Host "Manually center and approximately focus $site at 50x, then Enter" | Out-Null
    Point 50 "$surface/$site" $site @('--template', $t50)
}
$pitch = @(Read-Numbers 'Fresh nearest neighboring cross spacing, mm' 1)[0]
Save-Envelope "$surface/center" $scan50 scan
$surfacePlan = Join-Path $out 'sparse-plan.json'
ff -m flakefinder.workflows.friday surface-plan $surface $optics $t50 $surfacePlan --pitch $pitch --envelope $scan50
# Review the printed path, centering margin, possible shifted searches and initial Z before each XY leg.
ff -m flakefinder.workflows.sample_surface capture $surfacePlan --approve-motion --output-root $out
$surfaceRun = (Get-ChildItem $out -Directory -Filter 'sample_surface_*' | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
$focus = (Get-ChildItem $surfaceRun -Recurse -Filter 'comparison.json' | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
(Get-Content $focus -Raw | ConvertFrom-Json).models | ConvertTo-Json -Depth 4
```

**Acceptance and fallback.** Compare the static plane, time-corrected plane and piecewise interpolation on the same eight anchors/five holdouts. Five interleaved visits to the same center bracket the measurements. Causal correction uses the prior reference available during the run. The offline bracketed result quantifies what both time neighbors explain. Use 5/5 at ≥90% LoG and ≤0.40 µm causal Z error as the full-area gate. If none passes and one model passed three or more noncollinear holdouts, use the restricted route in block 4. If motion fails, preserve partial data and check live state. If there is no qualified area, use block 6 for a targeted check of the local failure or finish stationary calibration.

**Outputs and offline replay.** The run contains timestamps, positions, motion and readback events, paired RGB crops at sampled heights and original full-size predicted/focused pairs. Re-score from preserved camera pixels with `ff -m flakefinder.analysis.autofocus_benchmark --map-crops "$surfaceRun/cross_crops.json" --output "$out/sigma-map-replay"`. For a saved objective stack use `ff -m flakefinder.workflows.color_test replay-stack "$opt/50/A0_stack/stack.json" --log-sigmas 1 2 --output-root $out`. Select and report the same ROI when comparing scales. Qualified model and figures are in `sparse_review_*/comparison.json` and its parent.

## 4. Predicted-Z survey and automatic revisit · 42 min

Use the validated model on two overlapping fields within the training hull. Choose fields containing recognizable crosses away from the high-objective field edge. Use the most recent verified center reference. For drift-corrected predictions when it is old, record a fresh center stack with the 50× scan envelope before switching.

```powershell
$model = Read-Host 'Qualified model: static_plane, drift_plane or piecewise_linear'
$localValidation = Read-Host 'Passing holdout IDs for a restricted route, space-delimited, or blank'
$localArg = if ($localValidation) { @('--local-validation') + ($localValidation.Trim() -split '\s+') } else { @() }
$refArg = @()
# When needed, return to the verified 50x center before running these three lines.
# Point 50 "$out/center-before-survey" center @('--template', $t50)
# ff -m flakefinder.workflows.friday stack "$out/center-before-survey" "$out/center-before-survey_stack" --half .8 --step .2 --envelope $scan50 --scope scan --approve-motion
# $refArg = @('--reference', "$out/center-before-survey_stack")
# Switch manually from the cleared turret pose and restore the qualified low-power profile.
Point $loMag "$out/survey-start" survey_start
$scanLow = Join-Path $out "envelopes/$loMag-scan.json"
Save-Envelope "$out/survey-start" $scanLow scan
$tile1 = @(Read-Numbers 'First overlapping survey center X Y in mm' 2)
$tile2 = @(Read-Numbers 'Second overlapping survey center X Y in mm' 2)
ff -m flakefinder.workflows.friday route-plan "$out/survey-start" $optics $focus $tLow "$out/survey-plan.json" --model $model @localArg @refArg --pitch $pitch --envelope $scanLow --tile @tile1 --tile @tile2
# Review and approve the printed paths and targets first.
ff -m flakefinder.workflows.friday route-run "$out/survey-plan.json" "$out/survey" --approve-motion
(Get-Content "$out/survey/run.json" -Raw | ConvertFrom-Json).candidates | Format-Table id,xy_at_50_mm
# Park and switch manually to 50x at the approved turret pose. Confirm live Z and profile.
Point 50 "$out/revisit-start" revisit_start
$ids = (Read-Host 'Two or three separated candidate IDs').Trim() -split '\s+'
ff -m flakefinder.workflows.friday route-plan "$out/revisit-start" $optics $focus $t50 "$out/revisit-plan.json" --model $model @localArg @refArg --pitch $pitch --envelope $scan50 --survey "$out/survey" --ids @ids
# Review and approve the printed path and full bounded search before executing.
ff -m flakefinder.workflows.friday route-run "$out/revisit-plan.json" "$out/revisit" --approve-motion
(Get-Content "$out/revisit/run.json" -Raw | ConvertFrom-Json).sites | Format-Table id,status,landing_error_um,sharpness_ratio
```

**Acceptance and fallback.** Require two identified candidates and two automatic 50× revisits with an in-field first capture and ≥90% retained LoG versus local autofocus verification. Inspect both paired prediction images and Z/XY errors in `survey/run.json` and `revisit/run.json`. On a qualified 50× profile, expect `sweep_frame_selection: continuous_pair` for the revisit and `continuous_height` events for its short autofocus moves. Site transfers and final verification use stationary captures. For an unexpected stationary selection, check `sweep_selection_reason` and the recorded camera profile. A prediction miss is retained with raw evidence. Use the restricted area or an additional reviewed tile if appropriate. If a new plan is needed, give both plan file and run folder a new suffix and use an updated start observation from the actual pose.

## 5. Camera stability and blank SiO₂ · 22 min

At the qualified survey objective, use a stationary neutral field or neutral ROI on the cross chip. Record a live pose, illumination and camera settings. Use **120 frames/stream**, with a half-second pause between samples and an optional second stream after reopen as below. Keep representative original RGB frames and save every measured frame ID and metadata. For a time-based alternative replace `--frames 120` with `--duration 75`. Use short bursts for exposure and gain. Stable settings, first-to-last and peak-to-peak RGB drift, fitted slope, adjacent-frame noise and clipping are reported.

```powershell
Point $loMag "$out/neutral-$loMag" neutral
$p = Get-Content "$out/neutral-$loMag/observation.json" -Raw | ConvertFrom-Json
$xyzr = @($p.stage_mm[0], $p.stage_mm[1], $p.z_um, $p.stage_rotation_deg)
$roi = @(Read-Numbers 'Neutral ROI X Y WIDTH HEIGHT in original pixels' 4)
$camArgs = @('--objective', $loMag, '--pose') + $xyzr + @('--illumination', $p.illumination, '--confirm-exclusive-control', '--output-root', $out)
ff -m flakefinder.workflows.color_test stability @camArgs --stats-roi @roi --frames 120 --interval .5 --reopen
$levels = if ($loMag -eq 20) { @(5,10,20,40) } else { @(3,6,12,24) }
ff -m flakefinder.workflows.color_test exposure @camArgs --stats-roi @roi --ms @levels
# If the existing gain results need an extra comparison, hold exposure and illumination fixed.
# ff -m flakefinder.workflows.color_test gain @camArgs --stats-roi @roi --codes 100 150 200
# If a suitable uniform neutral field is already available at the recorded stationary pose:
# ff -m flakefinder.workflows.color_test flat @camArgs --frames 3
# With a suitable shutter/cap and matching stationary profile, record the blocked illumination:
# ff -m flakefinder.workflows.color_test dark @camArgs --frames 3
$stabilityRun = (Get-ChildItem $out -Directory -Filter 'stability_*' | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
ff -m flakefinder.workflows.color_test review $stabilityRun --output-root $out
```

Use a new `Point` and update pose/illumination arguments if an optional reference needs a different field. The flat run reports the full-frame 5×5 tile levels and relative spread. The dark run reports offset levels and repeat noise. Skip either reference if suitable optical hardware or an appropriate field is unavailable. For the reported 5× anomaly, replay the original local stack first if available. A stationary 5× series at the newly observed comparable field is optional.

For blank SiO₂, use a verified same-plane edge or fiducial, within its reviewed XY/Z envelope, to establish optical focus. Record the blank field at that height. If the existing 50× local envelope covers that fiducial, use the commands below. If it lies in the approved scan envelope, pass `--envelope $scan50 --scope scan` instead.

```powershell
# Switch to 50x at the cleared pose and restore the calibrated profile first.
Point 50 "$out/sio2-reference" sio2_reference
ff -m flakefinder.workflows.friday stack "$out/sio2-reference" "$out/sio2-reference_stack" --half 1.2 --step .2 --envelope $local50 --approve-motion
# Manually move at the verified safe height to the nearby blank region.
Point 50 "$out/sio2-blank" blank_sio2
```

**Acceptance and fallback.** Start with ≤2% neutral-ROI drift and <0.1% ceiling fraction in each channel. Inspect `reopened_profile_matches` and per-run noise. If profiles change or drift is high, inspect warmup, illumination and frame metadata before using the profile. If the blank field has no usable contrast, use a nearby same-plane reference plus a qualified local height model. Keep the distance and reference assumptions explicit in the session notes.

## 6. Reserve or extra objective · up to 39 min

Finish any essential recovery first. Otherwise take **one** additional objective in about 20–30 min, with four observations and two stacks. At 5×, budget another 10–15 min to inspect physical chip boundaries. Select a single block below. Review each turret move and use a fresh local envelope. At 100×, proceed only after confirming short-working-distance clearance at the single reference pose. For any completed optional optic, keep the primary results available.

```powershell
# Choose one. Select the lens at the reviewed turret pose, focus A and set exposure first.
# Objective-Series 10 10 1.25
# Objective-Series 100 .6 .10
# Objective-Series 5 15 2.5
$extra = [int](Read-Host 'Extra objective actually completed')
ff -m flakefinder.workflows.friday objectives $opt "$out/optics-extended" --magnifications 50 $loMag $extra
$opticsExtended = Join-Path $out 'optics-extended/objectives.json'

# Only if 5x has qualified and the manual boundary path is cleared:
# foreach ($edge in @('x_low','x_high','y_low','y_high')) {
#     Read-Host "Visually center the physical $edge boundary, then Enter" | Out-Null
#     Point 5 "$edgeDir/${edge}_1" "${edge}_1" @('--pixel','1439.5','1023.5')
# }
# ff -m flakefinder.workflows.friday edges $edgeDir $opticsExtended "$out/edges-review" --objective 5
```

An original marked frame verifies each visible physical edge. Capture two distinct `_1` and `_2` positions per side for corner/transform estimation. Record unavailable boundaries or additional objectives as pending. Use center fiducials if an edge remains uncertain.

### Minimal manual chip-edge focus check

Teach three distinct positions on each physical edge at 50×. Center the boundary, roughly focus it, wait for fresh XYZ and save one original PNG with S at each site. Import each batch with `python -m flakefinder.workflows.chip_edge_focus teach SIDE OPTICS RUN PNG1 PNG2 PNG3` and inspect the three crops. Starting at each taught pose, use the approved local envelope and `python -m flakefinder.workflows.friday stack POINT STACK --half 1.2 --step .2 --roi X Y W H --envelope ENVELOPE --approve-motion` to acquire two frames at each Z in both directions. Use the four stack_roi values in the site's observation.json and a stack folder under RUN/stacks named for the site. Keep cropped edges straight and clear of chips or corners. Use the recorded mount and restore the same 50× profile throughout.

Run `python -m flakefinder.workflows.chip_edge_focus review RUN INTERIOR_COMPARISON` to fit the edge-only plane and score it against the original interior anchor and holdout crosses. Keep rejected stacks and compare manual Z, fitted Z, edge residuals and independent cross errors. Two accepted stacks on each side provide a redundancy check. A same-cross before/after reference helps assess any drift between the edge and interior runs.

## 7. Close and record · 15 min

Record the final safe pose, optics, and results for each block. Keep all raw files in the session root. Save signed clearances, deployment hashes, focus models, candidate IDs and exclusions. Use the last minutes for session notes and preserve incomplete runs. A valid local focus strategy and a qualified survey-to-revisit sequence support release to a small supervised region of a real sample.

```powershell
# Run offline after closing camera/control clients. Skip a command if its source has no saved images.
ff -m flakefinder.workflows.friday route-evidence "$out/survey" "$out/survey-evidence"
ff -m flakefinder.workflows.friday route-evidence "$out/revisit" "$out/revisit-evidence"
# If the sparse review needs a rebuild:
# ff -m flakefinder.workflows.sample_surface report $surfaceRun
```

Plots, mosaics and GIFs link back to the original runs through the presentation manifests. Existing archived plots are in [preparation evidence](../../results/presentation/2026-11-27_preparation).

### RGB focus evidence from the planned stacks

The existing objective stacks, sparse surface sweeps and revisit autofocus
sweeps save lossless RGB crops with both original exposures at each paired
height. Keep the PNGs, camera metadata and `stack.json` or `cross_crops.json`
together. Run channel scoring after acquisition to avoid competing for CPU
with the camera or changing the controlling focus metric.

```powershell
$rgbStacks = @(Get-ChildItem $opt -Recurse -Filter stack.json | ForEach-Object { $_.FullName })
ff -m flakefinder.analysis.rgb_focus --stack @rgbStacks --output "$out/rgb-objectives"
# Optional replay of the already-acquired surface and revisit stacks.
ff -m flakefinder.analysis.rgb_focus --stack "$surfaceRun/cross_crops.json" --output "$out/rgb-surface"
ff -m flakefinder.analysis.rgb_focus --stack "$out/revisit/cross_crops.json" --output "$out/rgb-revisit"
```

The replay uses fixed sensor ROI geometry, camera settings and original DN.
It reports each frame and channel at σ=1 and 2, direction-specific curves,
sampled and fitted peaks, widths, residuals, conditional uncertainty and
chromatic offsets. An endpoint maximum remains unbracketed. Record that
coverage and keep the approved motion limits. Representative σ=2 channel
maxima have separate forward and reverse figures and original RGB PNGs.

The [offline comparison report](reports/2026-11-27_RGB_FOCUS_AND_BACKENDS.md)
documents a replay from the measured dense-stack tables, fitting assumptions
and backend benchmark commands. The optional Numba backend is for offline
comparison. Keep the physical camera contention probe outside the required
acquisition sequence and run it only with the camera released and explicit
exclusive control at a verified stationary pose.

## Monday · independently mounted chips A and B

Allow **at least 2–3 hours** for two fresh mount checks, two teaching and acquisition passes, edge observations, supervised transfer and return. Use one Monday root, two distinct mounting IDs and a shared holder record. Set the holder to one verified rotation before starting. Record a common low-power overview if both chips fit a safe image. When needed, take overlapping fields with a verified common optical profile and stitch the stored observations with `ff -m flakefinder.workflows.friday overview $holderOptics "$monday/overview" $leftPoint $rightPoint`.

For each chip, record its own pose and approved local/scan envelope, take two marked positions per side using the edge workflow, and execute block 3 in separate directories. Use each chip’s valid 50× optical record for surface planning. When reusing a camera matrix on the second mount, confirm the same optics/settings and refit or verify the registration with that chip’s observations. Keep its own `comparison.json` and `edges.json`. If only one chip qualifies, retain that result and investigate the second independently.

Park and transfer on a separately approved, manually driven corridor with actual clearance from both fixtures. Record **A→B→A** using the same 50× optical settings and the same A fiducial on return. At each landing use `Point 50` with the current `$mount` and save the stack beside it with the `_stack` suffix. Set `$monday` to the common session root, `$holderOptics` to the verified optical calibration and `$monoTemplate` to the current 50× template. Set `$comparisonA` and `$comparisonB` to the respective measured comparison files.

```powershell
# At A, after setting $mount to chip A's current ID:
Point 50 "$monday/A-first" transfer_A @('--template', $monoTemplate)
$envA = Join-Path $monday 'envelopes/A-50-local.json'
Save-Envelope "$monday/A-first" $envA local
ff -m flakefinder.workflows.friday stack "$monday/A-first" "$monday/A-first_stack" --half .8 --step .2 --envelope $envA --approve-motion
# After the cleared manual transfer and setting $mount to chip B:
Point 50 "$monday/B" transfer_B @('--template', $monoTemplate)
$envB = Join-Path $monday 'envelopes/B-50-local.json'
Save-Envelope "$monday/B" $envB local
ff -m flakefinder.workflows.friday stack "$monday/B" "$monday/B_stack" --half .8 --step .2 --envelope $envB --approve-motion
# After the approved return and restoring chip A's $mount:
Point 50 "$monday/A-return" transfer_A @('--template', $monoTemplate)
ff -m flakefinder.workflows.friday stack "$monday/A-return" "$monday/A-return_stack" --half .8 --step .2 --envelope $envA --approve-motion
ff -m flakefinder.workflows.friday transfer-review $holderOptics "$monday/transfer.json" "$monday/A-first" "$monday/B" "$monday/A-return" --surfaces $comparisonA $comparisonB
```

The review reports relative Z at the two stated fiducials, A’s XY/Z return errors and the two slopes in common Tango axes. Use the established registration and Z-repeatability thresholds for the A return and keep per-chip bounds and status. Any unsafe or uncertain transfer stops subsequent motion. A single successful chip can still supply useful independent results.
