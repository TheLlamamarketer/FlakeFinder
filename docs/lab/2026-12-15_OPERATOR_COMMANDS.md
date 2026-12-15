# December 15–18 operator commands

Use the [December 16 single-chip command sequence](2026-12-16_COMMANDS.md) for the next laboratory session. It supersedes the older two-chip examples below for that day.

Run one command at a time from the repository root on BOLOTIN18. Keep the same campaign ID `winter-2026` throughout. Use new, stable site IDs for additional physical fields. Keep the mount unchanged through each specimen block. Keep all scientific frames on the lab acquisition drive. Do not copy the full archive into Git.

## Start or resume from a fresh PowerShell session

Run this block from the repository root each day. It uses the newest saved writer qualification for new sites, or 2 fps when no report exists. For an interrupted site, copy its printed recovery command so the saved numeric rate and other settings are preserved.

```powershell
$DataRoot = ((.\ff.cmd doctor | Out-String) | ConvertFrom-Json).roots.data
$CampaignData = Join-Path $DataRoot 'research/winter-2026'
$PreviousRate = Get-ChildItem -LiteralPath $CampaignData -Filter 'writer-rate-*.json' -File -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
$BurstFps = 2
if ($PreviousRate) { $BurstFps = (Get-Content -Raw -LiteralPath $PreviousRate.FullName | ConvertFrom-Json).suggested_sustained_fps }
$BurstFps = ([double]$BurstFps).ToString([System.Globalization.CultureInfo]::InvariantCulture)
```

Record a stable specimen ID for the physical chip. If the chip is removed and placed again, retain its specimen ID and assign a new mounting ID and new acquisition site IDs. Register any mount-scoped surface again with the new survey and `--remount` where applicable. The example mounting IDs below refer to the first placements.

## Next session: 150 minutes, broadband only

Run the fresh-session setup above, then initialize the new placement IDs below. Use 20x brightfield, Linear scene 80, manual exposure and trigger off. Start each stationary block centered on the indicated feature; close the manual viewer before submitting a command. Keep lamp power, gain, and white balance fixed within each comparison. These blocks use local focus on today's placements.

Reserve the last **15 minutes** for the bare-substrate evidence that still fits and closeout. Protect **40 minutes** for the independent chip. If the annotated 20x work uses more than about 60 minutes, move to the independent chip and defer the annotated 50x block. The archive already has short annotated 50x aperture samples. Preserve the independent 20x pair and capture its 50x references before returning to any deferred annotated 50x work.

Allocate **15 minutes** for the dedicated WB block after preserving the two primary 20x series. If the schedule is tight, trade the optional annotated 50x repeat for that block. Fit display presets offline after capture.

```powershell
$Placement = Get-Date -Format yyyyMMdd
$FlakeMount = "annotated-$Placement"
$MonoMount = "mono-$Placement"
$Annotated20 = "annotated-20x-$Placement"
$Annotated50 = "annotated-50x-hsnr-$Placement"
$Independent20 = "independent-20x-$Placement"
$Independent50 = "independent-50x-hsnr-$Placement"
$AnnotatedDarkPlan = Join-Path $CampaignData "reviews/dark-plan-$FlakeMount"
$IndependentDarkPlan = Join-Path $CampaignData "reviews/dark-plan-$MonoMount"
```

### 1. Annotated WSe2 chip

**20x writer qualification and aperture sweep (about 25 to 35 minutes together).** Center the annotated terrace field with nearby substrate. Run the 10-second qualification at a useful unclipped manual exposure. The aperture program takes five stationary samples per condition and full 60-second bursts at the initial 1.2 mm and maximum stops. It revisits 1.2 mm for the aperture-return comparison. Before retrying an interrupted run, use its printed recovery command on the same placement.

```powershell
$RateReport = Join-Path $CampaignData ("writer-rate-" + (Get-Date -Format yyyyMMdd-HHmmss) + ".json")
.\ff.cmd camera-series high-snr --objective 20 --specimen annotated-wse2 --duration 10 --fps 0 --rate-report $RateReport --output-root $CampaignData
$BurstFps = 2
if (Test-Path -LiteralPath $RateReport) { $BurstFps = (Get-Content -Raw -LiteralPath $RateReport | ConvertFrom-Json).suggested_sustained_fps }
$BurstFps = ([double]$BurstFps).ToString([System.Globalization.CultureInfo]::InvariantCulture)
.\ff.cmd research-acquire layers $Annotated20 --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,2.4,4,max' --burst-seconds 60 --burst-fps $BurstFps --burst-post-focus
.\ff.cmd research-export --campaign winter-2026 --dark-plan $Annotated20 --review-output $AnnotatedDarkPlan
```

**Matched 20x darks, defocus and exposure ladder (allow about 20 to 25 minutes combined).** The dark-plan command prints one copyable dark command for each completed light burst. Each command checks the delivered exposure, gain, white balance, Linear scene and iris. It also writes `matched-darks.json` and `matched-darks.csv` in the printed directory, with the original light path, camera processing, sensor geometry and aperture. For each light, use the manual viewer to dial in its listed exposure and iris, confirm the same camera mode, processing, gain and white balance, and block illumination. Close the viewer, run that dark line, then reopen illumination. Run the darks while the matching setup is still available. If settings have changed between light and dark, preserve both journals and resolve the match in review.

At the same feature and 20x brightfield, establish local focus and verified clearance. Capture the small and maximum through-focus series, then set the iris to maximum and run the fixed-position ladder with illumination restored.

```powershell
.\ff.cmd research-acquire diffraction "annotated-defocus-20x-$Placement" --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,max' --defocus-half 2
.\ff.cmd camera-series exposure --objective 20 --illumination "20x BF maximum; annotated-wse2; mount=$FlakeMount; same terrace field" --ms 5 10 20 40 --frames 4 --output-root $CampaignData
```

**50x references (allow about 15 to 25 minutes, conditional on the independent-chip reserve).** Safely switch objectives and find the same terrace field. Use two 60-second high-SNR endpoints. The short return samples are part of the reproducibility check. Take profile-matched darks before switching chips if time permits.

```powershell
.\ff.cmd research-acquire layers $Annotated50 --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 50 --apertures '1.2,max' --burst-seconds 60 --burst-fps $BurstFps
.\ff.cmd research-export --campaign winter-2026 --dark-plan $Annotated20 $Annotated50 --review-output $AnnotatedDarkPlan
```

### 2. Independent monolayer chip

Record the independent specimen identity and placement, and choose a field with confirmed monolayer and neighboring substrate. **At 20x, allow about 20 to 25 minutes** for the aperture sweep and 60-second endpoint bursts. If this block starts late, choose the shorter `'1.2,max'` aperture list before starting, keeping the 60-second bursts. Use one protocol per site ID. Capture matching darks from the printed list while the settings can be reproduced.

```powershell
.\ff.cmd research-acquire layers $Independent20 --campaign winter-2026 --specimen independent-monolayer --mounting-id $MonoMount --objective 20 --apertures '1.2,2.4,4,max' --burst-seconds 60 --burst-fps $BurstFps
.\ff.cmd research-export --campaign winter-2026 --dark-plan $Independent20 --review-output $IndependentDarkPlan
```

**At 50x, allow about 15 to 25 minutes.** Recenter the same independent feature and record two matched endpoint references. If the remaining time covers only one independent 50x endpoint, set maximum aperture manually and use the standalone command below the two-endpoint block. Record which endpoint is missing.

```powershell
.\ff.cmd research-acquire layers $Independent50 --campaign winter-2026 --specimen independent-monolayer --mounting-id $MonoMount --objective 50 --apertures '1.2,max' --burst-seconds 60 --burst-fps $BurstFps
.\ff.cmd research-export --campaign winter-2026 --dark-plan $Independent20 $Independent50 --review-output $IndependentDarkPlan
```

```powershell
.\ff.cmd camera-series high-snr --objective 50 --specimen independent-monolayer --illumination "50x BF maximum iris; mount=$MonoMount; same independent flake" --duration 60 --fps $BurstFps --output-root $CampaignData
```

### 3. Bare substrate and remaining matched darks

Choose an adjacent homogeneous bare-oxide field on the chip currently mounted. Give priority to a **20x maximum-aperture control matched to that chip's discovery burst**. Use that chip's dark-plan JSON, select its 20x row with the largest aperture, and dial in the listed settings before running the command. If the substrate field is on the independent chip, set `$ControlSite = $Independent20` and `$ControlPlan = $IndependentDarkPlan` before selecting the row. When reproducing a dark later, use the printed command for the exact light source and record whether it was acquired on the same day. Reuse an existing dark only when its delivered camera profile, ROI and session conditions match.

```powershell
$ControlSite = $Annotated20
$ControlPlan = $AnnotatedDarkPlan
$Control = ((Get-Content -Raw -LiteralPath (Join-Path $ControlPlan 'matched-darks.json') | ConvertFrom-Json).rows |
    Where-Object { $_.site -eq $ControlSite -and $_.objective -eq 20 } |
    Sort-Object aperture_mm -Descending | Select-Object -First 1)
if (-not $Control) { throw "No completed 20x light profile for $ControlSite" }
$ControlWb = @($Control.wb_rgb)
$ControlMs = ([double]$Control.exposure_ms).ToString([System.Globalization.CultureInfo]::InvariantCulture)
$ControlIris = ([double]$Control.aperture_mm).ToString([System.Globalization.CultureInfo]::InvariantCulture)
.\ff.cmd camera-series high-snr --objective 20 --specimen $Control.specimen --illumination "20x BF bare oxide; matched light $($Control.source)" --duration 30 --fps $BurstFps --expect-ms $ControlMs --expect-gain $Control.gain --expect-wb @ControlWb --expect-aperture-mm $ControlIris --output-root $CampaignData
```

### 4. Data verification and closeout

Reserve the final **10 minutes** to confirm that the journal has closed, check saved versus retained-frame counts and record any missing or clipped condition. Preserve native burst and frame journals and both dark-plan directories. Record specimen, placement, field and aperture in the inventory. Keep the final physical setup safe and reopen illumination after dark acquisition. Run the file-decoding review after transfer or after vacating the microscope.

```powershell
.\ff.cmd research-export --campaign winter-2026 --daily-review
```

## WSe2 white balance and display contrast: 15-minute block

Use the annotated 20x multilayer field at **one fixed aperture**, preferably the widest discovery setting. Give this block its own saved run and keep the main aperture sweep on its original WB profile. In the manual viewer, record the original exposure, gain and R/G/B codes. Select native full-frame boxes inside verified bare oxide, 1L and 2L terraces. Keep lamp power, scene 80, gain, exposure, field and aperture fixed during the WB comparison. Start with headroom in the protected boxes for the blue-code increase. If access is tight, complete the independent WSe2 aperture work first.

The December 11 display stretch used separate black points and gains. Its 8.5 mm 1L contrast moved from red/green -18.54%/-4.80% to -46.87%/-17.94% when recalculated from display RGB. The December 4 Linear test at 50x measured an 18% red slope decrease for R 322 to 260 and a 37% blue slope increase for B 98 to 135. Other channel slopes changed by less than 0.6% in those conditions. Use these codes as test points and measure the 20x response independently. [December 11 display comparison](2026-12-11_RESULTS.md#display-color-and-quantitative-contrast) | [December 4 camera evidence](../scientific_evidence.md#camera-response-focus-and-spectral-contrast)

### Camera acquisition profile

Allow about 5 minutes for the one-channel sweep, 5 minutes for the baseline and combined-profile bursts, and the final 5 minutes for restoring the original profile and recording the outcome. Close the manual viewer before each command. The sweep changes red alone and blue alone, records a return group, and verifies restoration. Enter the printed run directory after the sweep.

```powershell
$ZeroBox = (Read-Host 'Native 0L substrate box X Y W H') -split '\s+' | ForEach-Object { [int]$_ }
$MonoBox = (Read-Host 'Native verified 1L box X Y W H') -split '\s+' | ForEach-Object { [int]$_ }
$BiBox = (Read-Host 'Native verified 2L box X Y W H') -split '\s+' | ForEach-Object { [int]$_ }
.\ff.cmd camera-series white-balance --objective 20 --red-codes 260 360 --blue-codes 80 135 --frames 4 --return-baseline --stats-roi @ZeroBox --exposure-roi @ZeroBox --exposure-roi @MonoBox --exposure-roi @BiBox --output-root $CampaignData
$SweepRun = Read-Host 'Printed white-balance run directory'
$SweepJournal = Join-Path $SweepRun 'results.json'
$Sweep = Get-Content -Raw -LiteralPath $SweepJournal | ConvertFrom-Json
$BaseWb = @($Sweep.initial_white_balance_rgb)
$BaseGain = $Sweep.initial_camera.gain
$BaseExposure = ([double]$Sweep.initial_camera.exposure_us / 1000).ToString([System.Globalization.CultureInfo]::InvariantCulture)
if ($Sweep.status -ne 'complete' -or ($Sweep.restored_white_balance_rgb -join ',') -ne ($BaseWb -join ',')) { throw 'WB sweep did not verify restoration. Restore the original camera profile before proceeding.' }
$WbIris = Read-Host 'Fixed iris readback in mm, using a decimal point'
$WbRecipe = Join-Path $SweepRun 'wb-review-input.json'
$LayerBoxes = [ordered]@{'0L'=$ZeroBox; '1L'=$MonoBox; '2L'=$BiBox}
@{sweep=$SweepJournal; layer_rois=$LayerBoxes} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $WbRecipe -Encoding utf8
.\ff.cmd research-export --campaign winter-2026 --wb-review $WbRecipe
```

Open `wb-response.png`, `wb-roi-response.csv` and `wb-pair-separation.csv` from the printed review directory. Compare usable DN headroom, fractional clipping, changes in the other channels, paired temporal noise, substrate-relative layer contrast and noise-scaled separation. Compare each endpoint to the restored baseline and prefer a combination with headroom in all protected ROIs. If the sweep or restoration fails, restore the original settings and leave the combined profile for another session.

With the original profile still delivered, capture a baseline burst. Open the viewer and set the proposed combined R/B codes, preserving gain, exposure, field and aperture. Close it and capture the proposed-profile burst. Restore the original R/B codes in the viewer afterward. The final two-frame check verifies the restored exposure, gain, WB and Linear scene before resuming the aperture work.

```powershell
.\ff.cmd camera-series high-snr --objective 20 --specimen annotated-wse2 --duration 30 --fps $BurstFps --expect-ms $BaseExposure --expect-gain $BaseGain --expect-wb @BaseWb --expect-aperture-mm $WbIris --exposure-roi @ZeroBox --exposure-roi @MonoBox --exposure-roi @BiBox --illumination "WB baseline; annotated mount=$FlakeMount; fixed iris" --output-root $CampaignData
$BaseBurst = Read-Host 'Printed baseline high-SNR directory'
$TrialR = [int](Read-Host 'Combined red code set in the viewer')
$TrialB = [int](Read-Host 'Combined blue code set in the viewer')
$TrialWb = @($TrialR,$BaseWb[1],$TrialB)
.\ff.cmd camera-series high-snr --objective 20 --specimen annotated-wse2 --duration 30 --fps $BurstFps --expect-ms $BaseExposure --expect-gain $BaseGain --expect-wb @TrialWb --expect-aperture-mm $WbIris --exposure-roi @ZeroBox --exposure-roi @MonoBox --exposure-roi @BiBox --illumination "WB combined; annotated mount=$FlakeMount; fixed iris" --output-root $CampaignData
$TrialBurst = Read-Host 'Printed combined-profile high-SNR directory'
# Restore the original R/B in the manual viewer before running this verification.
.\ff.cmd camera-series high-snr --objective 20 --specimen annotated-wse2 --duration 10 --frames 2 --fps 2 --expect-profile $SweepJournal --expect-aperture-mm $WbIris --illumination "WB restored; annotated mount=$FlakeMount; fixed iris" --output-root $CampaignData
$CombinedRecipe = Join-Path $SweepRun 'wb-combined-input.json'
@{bursts=[ordered]@{baseline=$BaseBurst; combined=$TrialBurst}; layer_rois=$LayerBoxes} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $CombinedRecipe -Encoding utf8
.\ff.cmd research-export --campaign winter-2026 --wb-review $CombinedRecipe
```

Use the combined profile only as a candidate. Repeat the matched original/candidate comparison on an independently verified flake before changing the campaign WB. If pursuing more usable signal, test the candidate's higher unclipped exposure in a separate block after the equal-exposure comparison. Record the optical settings and the native noise-aware metrics from that repeat. Pairwise CNR uses the variation of simultaneous ROI-mean differences across frames, so it measures the sampled ROIs and delivered frame sequence. Gain alone can change DN contrast and noise together.

For the main aperture series, pass the same verified thin-layer and substrate boxes as repeated `--exposure-roi X Y W H` options when the field contains bright bulk or debris. For example, append `--exposure-roi @ZeroBox --exposure-roi @MonoBox --exposure-roi @BiBox` to a new annotated run using those native coordinates. Use the same options on its recovery command. Exposure selection and QA use the protected regions, while full native frames and whole-image clipping evidence are retained. The protected boxes must still cover the same regions at every aperture.

### Discovery and classification display

These offline presets act on substrate-relative RGB before making a display-only PNG. Discovery fits a robust symmetric range using substrate and selected thin layers when labels are present. Classification fits separate channel ranges to the selected verified neighboring layers. Both accept individual channel gains and offsets. Exclusion boxes or a native boolean `exclude_mask` keep bulk, dust and unrelated bright material out of range fitting. These pixels stay in the rendered image. Native clipping is recorded separately.

Use a native TIFF or a high-SNR `temporal-moments.npz` with unconditional means. Supply a native uint8 layer label map for classification, using 0 for oxide, 1?5 for verified terraces and 255 for unknown pixels. A verified same-geometry gain map may be supplied as `flatfield_gain` for offline shading correction. The optional live preset uses the same fixed LUT for previews without a spatial gain map. Load a `*-preset.json` through **Load contrast preset?** and switch back to **Native camera RGB** to inspect the camera colors.

Example JSON recipe, using coordinates and filenames from the chosen native image:

```json
{
  "image": "temporal-moments.npz",
  "substrate_roi": [90, 110, 30, 30],
  "labels": "verified-layer-mask.npy",
  "exclude_rois": [[1700, 1300, 480, 430]],
  "discovery": {"percentiles": [1, 99], "thin_layers": [1, 2], "gains": [1.2, 1, 0.8], "offsets": [0, 0, 0]},
  "classification": {"percentiles": [2, 98], "classification_layers": [1, 2], "gains": [1, 1, 1], "offsets": [4, 0, -4]}
}
```

```powershell
$DisplayRecipe = Read-Host 'Display recipe JSON path'
.\ff.cmd research-export --campaign winter-2026 --display-contrast $DisplayRecipe
```

Keep acquisition claims in the native WB report. The output `display-vs-native.csv` explicitly separates camera contrast from display-code means and saturation. A prettier preview is evidence about visualization.

## Choose a session that fits

Allow time to find the field and verify the optical setup. These are planning estimates, so keep the last few minutes for closing journals and recording the mounting and any missing conditions.

| Microscope time | Choose from the remaining work |
|---|---|
| About 15 minutes | At a field already centered at 20x, acquire one 30-second high-SNR light reference and its matched 30-second dark. Use the independent specimen if its wide-aperture reference is the outstanding item. If the light and dark already exist for the current placement and delivered profile, choose the exposure ladder or local focus stack. |
| About 30 minutes | Run one short 20x 1.2 mm / maximum / 1.2 mm sequence with 30-second bursts at the first and widest stops. Use the annotated specimen first if both specimens are missing, or go straight to the independent specimen if it is already mounted. Add one matched dark if setup and time permit. A single spectral band with its broadband references is an alternative if the gold field and filters are ready. |
| About 60 minutes | Target one short sequence on each specimen, including their high-SNR references. If the first specimen is already complete, give the time to the independent specimen and add one local defocus or exposure series. If only gold or the cross chip is available, choose the selected spectral bands or the fresh manual plane and 9-site cross route. |
| About 120 minutes | Use the first hour to close the missing 20x controls on both specimens. Use the rest for one substantial block: 20x defocus plus selected stationary spectra, a fresh manual cross-chip fit plus distributed holdouts, or the WSe2 mosaics if there is enough time for same-placement surface qualification and objective transfer. Prioritize a matched pair on one placement over starting an unmatched reference scan. |

### Tuesday through Friday priorities

The last available quality replay covers Friday, December 11. It found 17 completed conditions and flagged the annotated 50x WSe2 4 mm condition for clipping. No winter-campaign acquisitions were present in the checked archive. Update this queue from the newest `reacquire.csv` and the acquisition drive at each session.

The default daily report tracks the full-protocol example site IDs. Check the completed rows and journals for the date-qualified short runs before acting on a missing full-protocol ID. Mark a priority satisfied when the actual specimen, field, aperture, and evidence meet it. Match a short light reference to its dark by the delivered profile and placement label.

1. **Tuesday, December 15:** Start the missing annotated 20x small/wide comparison, then acquire the independent 20x reference when available. Start with one standalone high-SNR pair if access is brief.
2. **Wednesday, December 16:** Finish the independent specimen and matched dark or bare-oxide controls that remain. Add an exposure ladder if one usable aperture pair is already in hand.
3. **Thursday, December 17:** Fill the missing 20x defocus or independent small-flake comparison, or collect the selected gold or WSe2 bands if that specimen is available. If only a 50x WSe2 field is available, reacquire the clipped 4 mm condition at a usable exposure. Include a short same-placement 1.2 mm reference if comparing the two apertures directly.
4. **Friday, December 18:** Close the highest-priority missing or scientifically invalid condition. Use a longer slot for the new cross-chip manual fit and distributed holdouts or the matched mosaics. Leave the extended 25-site route, 100x references, and optional BD measurements until the priority gaps are closed.

These are priorities, so start any independent block for the specimen and setup available. Consult the [evidence inventory](2026-12-15_INVENTORY.md) for existing results. The historical 50x WSe2 aperture returns and gold wide-defocus stacks can be reused as historical comparisons.

## Daily remount and continuation rules

Each day's placement is a **new physical mounting**. The stable specimen ID identifies the chip. The new mounting ID identifies where and how that chip sits today. Keep the field label in the inventory so the same terrace can be recognized across dates. Use the setup block at the top of this file, then initialize the placement IDs below. For a second placement of the same chip on one day, append `-r2` to `$Placement` before rebuilding the IDs. For an unchanged placement later the same day, keep the same IDs.

```powershell
$Placement = Get-Date -Format yyyyMMdd
$FlakeMount = "annotated-$Placement"
$MonoMount = "mono-$Placement"
$GoldMount = "gold-$Placement"
```

- **Unchanged physical placement:** For a partial aperture series or mosaic, return to its saved field and copy its printed recovery command. Use the saved options and site. For spectra use the saved directory with `--resume` and the original arguments. Completed conditions are skipped. Before startup, `--dry-run` on a research acquisition shows the recorded plan and pending steps.
- **New daily placement:** Start a new mount label and new site ID for additional evidence. Keep earlier data and acquire only the missing measurement where an independent standalone result is valid. For a direct aperture comparison, establish both endpoints on today's placement if earlier data supply only one endpoint from a different placement. Keep spectral runs separate so the before/after broadband references and light/dark exposures describe one physical setup. To continue a missing spectral band after remounting, run only that band in a new directory.
- **Stationary local measurements:** Center the feature and focus locally in the manual viewer. A stationary burst, matched dark, exposure ladder, local stack, short aperture series or spectrum can start on the new placement without a chip-wide plane. Close the viewer before the acquisition command takes control.
- **Surface-dependent work:** On each remount, teach today's 50x perimeter and refit the plane before mosaics, positional flat-field dithers or distributed cross routes. Register the new survey using `--remount` where a prior mount is recorded, then obtain independent interior validation and the required objective-transfer observations for today's scan. Use the viewer's manual perimeter workflow for normal scanning. Automatic edge selection is a separate cross-chip comparison. The imaging pixel-to-stage calibration can be reused in its verified configuration. Plane coefficients, hull, objective Z offsets and mosaic routes belong to the placement that produced them.

For a new flake-chip placement with a previous registration, teach a fresh `surface-survey.json` in the viewer as described in the mosaic section. Close the viewer, then use these placement-specific IDs:

```powershell
$FlakeSurvey = Read-Host "Fresh 50x flake-chip surface-survey.json for $FlakeMount"
.\ff.cmd research-init flake-chip --campaign winter-2026 --manual-survey $FlakeSurvey --remount
.\ff.cmd research-acquire surface-verify "flake-interior-a-$Placement" --campaign winter-2026 --mount flake-chip
# Center a different feature toward the far side of the planned region before the next check.
.\ff.cmd research-acquire surface-verify "flake-interior-b-$Placement" --campaign winter-2026 --mount flake-chip
# Center a distinct well-resolved transfer feature before each command.
.\ff.cmd research-acquire objective-transfer "transfer-flake-a-$Placement" --campaign winter-2026 --mount flake-chip
.\ff.cmd research-acquire objective-transfer "transfer-flake-b-$Placement" --campaign winter-2026 --mount flake-chip
```

For the cross chip, teach a fresh manual survey with the same viewer procedure. While in the viewer, teach today's grid on the new placement as described in the cross-chip section. After closing the viewer, use the printed paths:

```powershell
$Survey = Read-Host 'Fresh 50x cross-chip surface-survey.json path'
$Grid = Read-Host 'Fresh cross-chip interior-grid.json path'
.\ff.cmd research-init cross-chip --campaign winter-2026 --manual-survey $Survey --remount
.\ff.cmd research-init cross-chip --campaign winter-2026 --interior-grid $Grid --grid-size 3 --dry-run
.\ff.cmd research-init cross-chip --campaign winter-2026 --interior-grid $Grid --grid-size 3
```

For either chip's first registration, omit `--remount`. For a qualified new flake-chip mount, use distinct mosaic names and match only to today's wide run:

```powershell
.\ff.cmd research-mosaic "discovery-wide-$Placement" --campaign winter-2026 --mount flake-chip --objective 20 --mode bf --size-um 750 750 --frozen --keep-frames
.\ff.cmd research-mosaic "discovery-small-$Placement" --campaign winter-2026 --mount flake-chip --objective 20 --mode bf --size-um 750 750 --frozen --keep-frames --match "discovery-wide-$Placement"
.\ff.cmd research-mosaic "reference-50x-subsection-$Placement" --campaign winter-2026 --mount flake-chip --objective 50 --mode bf --size-um 250 250 --frozen --keep-frames
```

## Standalone and short-sequence commands

Keep Linear scene 80. For each command center the appropriate physical field and set the objective and aperture in the manual viewer. Record the field, actual iris and delivered settings. Close the viewer before capture. The 2 fps option is available if a saved qualification is unsuitable for today's configuration.

### Light, matched dark and exposure ladder

This example is the independent specimen at 20x with the iris at maximum. To capture the annotated specimen instead, set `$Specimen = 'annotated-wse2'` and `$MountLabel = $FlakeMount` before running the commands. Choose a stable field label and keep it for the light/dark pair. For the dark, block illumination after the light run without changing the camera settings or the iris. Reopen illumination before the exposure ladder. The `--illumination` description carries the placement and field label for the standalone camera commands.

```powershell
$Specimen = 'independent-monolayer'
$MountLabel = $MonoMount
$FieldLabel = 'central-thin-flake'
$Condition = "20x BF max iris; specimen=$Specimen; mount=$MountLabel; field=$FieldLabel"
.\ff.cmd camera-series high-snr --objective 20 --specimen $Specimen --illumination "$Condition; light" --duration 30 --fps $BurstFps --output-root $CampaignData
.\ff.cmd camera-series high-snr --objective 20 --specimen $Specimen --illumination "$Condition; shutter closed" --dark-reference --duration 30 --fps $BurstFps --output-root $CampaignData
.\ff.cmd camera-series exposure --objective 20 --illumination "$Condition; exposure ladder" --ms 5 10 20 40 --frames 4 --output-root $CampaignData
```

### Short aperture runs and local focus

Choose one or both short series. Each automatically returns to 1.2 mm after the maximum stop and retains a 30-second burst at each of the first and widest conditions. Use the single 4 mm command only if the historical clipped condition remains a priority. The bounded 20x stack samples around the current manually centered focus. Verify local clearance over +/-1 um using the current placement and objective. The stack command takes its own forward and reverse sweeps. Use the final command for a one-aperture scientific defocus series with its own focused reference.

```powershell
.\ff.cmd research-acquire layers "annotated-20x-short-$Placement" --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,max' --burst-seconds 30 --burst-fps $BurstFps
.\ff.cmd research-acquire layers "independent-20x-short-$Placement" --campaign winter-2026 --specimen independent-monolayer --mounting-id $MonoMount --objective 20 --apertures '1.2,max' --burst-seconds 30 --burst-fps $BurstFps
.\ff.cmd research-acquire layers "annotated-50x-4mm-$Placement" --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 50 --apertures '4'
.\ff.cmd focus-stack --objective 20 --half-range 1 --step 0.2 --repeats 1 --target-type flake --illumination "20x BF; annotated-wse2; mount=$FlakeMount; local focus" --output-root $CampaignData
.\ff.cmd research-acquire diffraction "annotated-20x-local-$Placement" --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2' --defocus-half 1
```

### Selected stationary spectral bands

These groups start independently at a centered 50x brightfield field with fixed iris and lamp. Each group includes before/after broadband references and filter-specific light/dark samples. Choose one line. The final line assumes verified 0L, 1L and 2L regions in the field in addition to the two substrate reference boxes. Use only labels available on the actual field.

```powershell
.\ff.cmd spectra --output-root $CampaignData --specimen original-gold-cross --mounting-id $GoldMount --oxide-nm 280 --oxide-source confirmed --illumination '50x BF fixed iris and lamp' --fixed-profile --isolated --filters 620 --frames 3
.\ff.cmd spectra --output-root $CampaignData --specimen original-gold-cross --mounting-id $GoldMount --oxide-nm 280 --oxide-source confirmed --illumination '50x BF fixed iris and lamp' --fixed-profile --isolated --filters 600 620 --frames 3
.\ff.cmd spectra --output-root $CampaignData --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --illumination '50x BF fixed iris and lamp' --fixed-profile --layer-labels 0L 1L 2L --filters 520 --frames 3
```

## Full-session reference commands

The remaining blocks retain the original first-placement example IDs. On later placements use the date-qualified examples above, or carry the same placement suffix into every site and matching reference in the block.

### WSe₂ at 20×

Start with `.\ff.cmd doctor`. In `.\ff.cmd manual`, select 20× brightfield, use Linear scene 80 and manual exposure, and center the annotated field with substrate and thin terraces. Record the physical chip, nominal or confirmed oxide, field identity and any damage in the [inventory](2026-12-15_INVENTORY.md). Close the viewer before running an acquisition command. Keep lamp power, gain and camera white balance fixed between apertures. At 20×, set the requested iris when prompted and confirm its actual readback. The acquisition measures focus at every condition, records exposure probes and keeps five native samples plus bursts at the first 1.2 mm and widest settings. The 1.2 mm return checks reproducibility.

Run a 10-second uncapped writer qualification first on the centered annotated field, with the same full RGB24, level-1 TIFF and statistics used by the long bursts. The rate report contains actual accepted and consumer rates, maximum pending frames, backlog wait and camera-ID gaps. The suggested cap leaves 20% headroom. Rerun the qualification if changing storage, compression, or camera profile substantially. If the qualification fails, use `$BurstFps = 2` as the fallback and review the burst counters.

```powershell
$RateReport = Join-Path $CampaignData ('writer-rate-' + (Get-Date -Format yyyyMMdd-HHmmss) + '.json')
.\ff.cmd camera-series high-snr --objective 20 --specimen annotated-wse2 --duration 10 --fps 0 --rate-report $RateReport --output-root $CampaignData
if (Test-Path -LiteralPath $RateReport) { $BurstFps = (Get-Content -Raw -LiteralPath $RateReport | ConvertFrom-Json).suggested_sustained_fps } else { $BurstFps = 2 }
$BurstFps = ([double]$BurstFps).ToString([System.Globalization.CultureInfo]::InvariantCulture)
```

```powershell
.\ff.cmd research-acquire layers annotated-20x --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,2.4,4,max' --burst-seconds 60 --burst-fps $BurstFps --burst-post-focus
```

Allow 25–35 minutes including setup and up to `2.2 × accepted fps` GB for the two bursts at the uncompressed size. A completed manifest has five conditions and two burst summaries. If it stops, return to the same field and copy the printed recovery command. It includes the original numeric burst rate. Append `--dry-run` to check the saved configuration and pending conditions before resuming. Completed conditions are skipped. A partial burst stays in its original attempt. Use a new site ID for a different field or protocol. If time is short, use `--burst-seconds 30` with a different unused site ID. If this field is unavailable, go straight to the independent flake.

Center the confirmed independent thin flake with nearby substrate at 20×. Keep its specimen and oxide record separate. Use the same controls and success checks. Allow 20–25 minutes and up to `2.2 × accepted fps` GB.

```powershell
.\ff.cmd research-acquire layers independent-20x --campaign winter-2026 --specimen independent-monolayer --mounting-id mono-winter --objective 20 --apertures '1.2,2.4,4,max' --burst-seconds 60 --burst-fps $BurstFps
```

If only one hour is available, prioritize those two fields. If the writer cannot keep up, prefer a new site with `--burst-fps 2` for the standard fallback or `--burst-fps 1` if 2 still exceeds capacity, `--burst-save-every 4` for full-frame moments plus a subset of originals, or record a verified sensor crop with `--burst-roi X Y W H`. Those four values are the visible native ROI coordinates, not stage travel. Review `burst.json` for accepted, saved, intentionally unretained, rejected, missing camera IDs and queue wait. Camera-ID gaps include frames bypassed by the explicit rate cap. Treat the reported throughput as evidence for the actual recorded mode.

## WSe₂ continuation: 50× and 100× references

Return to the same annotated terraces, then the independent flake. Switch objectives safely and identify the same feature. These commands acquire two selected 60-second high-SNR bursts and a 1.2 mm repeat per site, with an independent focus per aperture. Allow 15–25 minutes and up to `2.2 × accepted fps` GB per site. Use the 50× annotated field only for the missing high-SNR reference; the short Friday 50× aperture data already exist. Skip 100× if the region will not fit alongside substrate or clearance is uncertain. Resume by repeating the same command at the same field.

```powershell
.\ff.cmd research-acquire layers annotated-50x-hsnr --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 50 --apertures '1.2,max' --burst-seconds 60 --burst-fps $BurstFps
.\ff.cmd research-acquire layers annotated-100x-hsnr --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 100 --apertures '1.2,max' --burst-seconds 60 --burst-fps $BurstFps
.\ff.cmd research-acquire layers independent-50x --campaign winter-2026 --specimen independent-monolayer --mounting-id mono-winter --objective 50 --apertures '1.2,max' --burst-seconds 60 --burst-fps $BurstFps
```

For an oxide or dark control, hold the microscope stationary under the actual discovery profile. For darks, block illumination without changing exposure, gain or processing and reopen the shutter afterwards. Use the campaign path initialized in the first block. The stationary camera command records pose, optics and the delivered profile at the current position. Focus manually before the start. Allow 1–3 minutes and up to 1.1 GB per accepted fps for a 60-second reference.

```powershell
.\ff.cmd camera-series high-snr --objective 20 --specimen bare-oxide --fps $BurstFps --duration 60 --output-root $CampaignData
.\ff.cmd camera-series high-snr --objective 20 --specimen matched-dark --dark-reference --duration 30 --output-root $CampaignData
```

## WSe₂ matched scans, transfers, and defocus

First qualify the annotated flake chip at **50× brightfield**. Open the manual viewer, use **Set Z bounds** to record the physically verified travel interval, then focus and record 8–12 rim points across all four sides with **Record perimeter point…**. Use **Review or remove perimeter point…** to correct mistaken points. Keep the same physical mounting and rotation. Copy the viewer's printed survey path, close the viewer, and register it. Next, center an independent interior feature outside the training locations and record its focus. A failed holdout leaves the surface provisional. Complete transfer at two distinct, well-resolved features before any 20× frozen scan.

```powershell
.\ff.cmd manual
$FlakeSurvey = Read-Host 'Printed flake-chip surface-survey.json path'
.\ff.cmd research-init flake-chip --campaign winter-2026 --manual-survey $FlakeSurvey
.\ff.cmd research-acquire surface-verify flake-interior-a --campaign winter-2026 --mount flake-chip
.\ff.cmd research-acquire objective-transfer transfer-flake-a --campaign winter-2026 --mount flake-chip
.\ff.cmd research-acquire objective-transfer transfer-flake-b --campaign winter-2026 --mount flake-chip
```

For wider coverage, make a second independent interior check near the far side of the planned region. Use the same `surface-verify` command with a distinct site ID and a new centered feature. Check the right-side interior on the cross chip, where Friday showed a systematic discrepancy. Check focus verification reports `qualified` before using the surface for a mosaic. A failed check preserves the evidence and blocks frozen scanning. The qualification limit is 0.50 µm. Passing one site establishes agreement there.

At 20×, use a flake-rich region and the verified transfer. The code looks for the verified archived objective calibration at the correct slot and frame size. If needed, provide an existing verified `objectives.json` through `--calibration` on the first scan. Set the iris to maximum for the first 750 µm square and 1.2 mm for the second. Return to the recorded start at the same rotation. The second grid reuses the first exactly. Both freeze the coefficients and one measured pre-scan focus correction. For the 50× reference, use a fixed 250 µm square inside those fields, chosen before examining the discovery candidates. Review safe travel when prompted. If qualification or calibration fails, collect matched stationary fields. Allow 10–20 minutes per mosaic and up to 36 MB per planned tile before compression.

```powershell
.\ff.cmd research-mosaic discovery-wide --campaign winter-2026 --mount flake-chip --objective 20 --mode bf --size-um 750 750 --frozen --keep-frames
.\ff.cmd research-mosaic discovery-small --campaign winter-2026 --mount flake-chip --objective 20 --mode bf --size-um 750 750 --frozen --keep-frames --match discovery-wide
.\ff.cmd research-mosaic reference-50x-subsection --campaign winter-2026 --mount flake-chip --objective 50 --mode bf --size-um 250 250 --frozen --keep-frames
```

On transfer, center the same feature after each prompted objective switch. Successful transfers have independent focus measurements and a return at two separated sites. Do not reuse a single-site offset as a qualified calibration. For independent small flakes and the 20× gap, acquire through-focus data at small and wide aperture. Start centered at best focus, with safe local Z clearance. Allow 8–15 minutes and 1–3 GB per two-aperture series. Repeat unchanged to resume.

```powershell
.\ff.cmd research-acquire diffraction annotated-defocus-20x --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,max' --defocus-half 2
.\ff.cmd research-acquire diffraction independent-defocus-50x --campaign winter-2026 --specimen independent-monolayer --mounting-id mono-winter --objective 50 --apertures '1.2,max' --defocus-half 1.5
```

The 20× command uses ±2 µm. Use ±3 µm only with a measured local interval supplied via `--verified-z-range` or the correctly qualified mounting scope. The captured Z values and rejection journals are the evidence for later tolerance estimates.

## Independent cross chip

Mount the new chip, label it in the inventory, and start near the chip center at 5× brightfield. Run the existing automatic selection once. Supply physical travel and switch clearances only as prompted. Stop debugging if the automatic attempt fails. Preserve its progress directory. At 50× in the manual viewer, record 8–12 distributed points with **Record perimeter point…**. Use **Review or remove perimeter point…** to discard misidentified points from the fit while preserving their images. Use the printed survey path. Allow 40–70 minutes for a complete block; prioritize the manual model and nine distributed holdouts if time is short.

```powershell
.\ff.cmd research-init cross-chip --campaign winter-2026 --automatic
# After the automatic attempt, open the viewer and teach the manual survey before either registration below.
.\ff.cmd manual
$Survey = Read-Host 'Printed cross-chip surface-survey.json path'
# If automatic initialization completed, freeze a second model on that same mounting:
.\ff.cmd research-init cross-chip --campaign winter-2026 --manual-survey $Survey --model-label manual-perimeter
# If automatic initialization did not complete, activate the taught survey on the same recorded mount:
.\ff.cmd research-init cross-chip --campaign winter-2026 --manual-survey $Survey
```

In the same 50× viewer use **Teach interior cross grid…** at three centered crosses. Record the origin, the far cross in the same row, and the far cross in the same column. Span a broad interior rectangle with a multiple of four cross spacings in each direction. The route must span at least 35% of the calibrated hull area. The 3-by-3 and 5-by-5 routes share nine locations when taught from the same three points. Keep the same survey for the paired offline comparison. Verify Z clearance and close the viewer. Dry-run the exact route before starting. The route records an additional center visit before and after the grid. It snapshots both perimeter models, keeps their parameters unchanged, and reports residuals, RMS and hull exclusions for each model. Check that each has nine or 25 independent sites after exclusions. A stopped route preserves its evidence. Use the same command for a new attempt or complete individual missing fields manually.

```powershell
$Grid = Read-Host 'Printed interior-grid.json path'
.\ff.cmd research-init cross-chip --campaign winter-2026 --interior-grid $Grid --grid-size 3 --dry-run
.\ff.cmd research-init cross-chip --campaign winter-2026 --interior-grid $Grid --grid-size 3
# Extended route, if time permits:
.\ff.cmd research-init cross-chip --campaign winter-2026 --interior-grid $Grid --grid-size 5 --dry-run
.\ff.cmd research-init cross-chip --campaign winter-2026 --interior-grid $Grid --grid-size 5
# Manual fallback at individually centered crosses; use one distinct site ID per cross:
.\ff.cmd research-acquire surface-verify interior-02 --campaign winter-2026 --mount cross-chip
```

### Cross-chip high-SNR references on the future surface session

Keep the automatic/manual perimeter comparison and the distributed 9-site or 25-site interior route on the same recorded mounting. Capture the references at a single verified 50x BF interior cross with adjacent bare substrate, preferably one of the held-out crosses. Keep gain, white balance, lamp and field fixed. Set the iris to 1.2 mm for the first command and the maximum for the second. Confirm the maximum readback, locally refocus if necessary, and set a usable unclipped exposure at each endpoint.

```powershell
.\ff.cmd camera-series high-snr --objective 50 --specimen independent-cross-chip --illumination "50x BF 1.2 mm; cross-chip placement=$Placement; same interior cross" --expect-aperture-mm 1.2 --duration 60 --fps $BurstFps --output-root $CampaignData
.\ff.cmd camera-series high-snr --objective 50 --specimen independent-cross-chip --illumination "50x BF maximum; cross-chip placement=$Placement; same interior cross" --duration 60 --fps $BurstFps --output-root $CampaignData
```

Record the mount ID from registration and the cross ID beside the two output paths. For a standalone light, the dark-plan command accepts its printed directory basename. This also covers a standalone 50x WSe2 endpoint from the 150-minute block.

```powershell
$LightRun = Split-Path -Leaf (Read-Host 'Printed high-snr light run directory')
.\ff.cmd research-export --campaign winter-2026 --dark-plan $LightRun
```

### Optional WS2 and MoS2 reference fields

After the primary WSe2 work, center one independently identified flake and nearby oxide at 20x BF. Record the chip, mounting and oxide evidence in the inventory. These runs keep short 10-second high-SNR references at 1.2 mm and maximum and a short return check. The commands use no thickness prior.

```powershell
.\ff.cmd research-acquire layers "ws2-20x-reference-$Placement" --campaign winter-2026 --specimen ws2-reference --mounting-id "ws2-$Placement" --objective 20 --apertures '1.2,max' --burst-seconds 10 --burst-fps $BurstFps
.\ff.cmd research-acquire layers "mos2-20x-reference-$Placement" --campaign winter-2026 --specimen mos2-reference --mounting-id "mos2-$Placement" --objective 20 --apertures '1.2,max' --burst-seconds 10 --burst-fps $BurstFps
```

See the [DS-Fi3 exposure audit and future matched-integration protocol](DSFI3_CAPABILITIES.md#long-exposure-qualification-and-matched-integration). The 150-minute session uses the existing 1-second setting limit.

## Stationary narrowband physics

For gold, mount the original cross, center a boundary with generous interiors, and set a fixed aperture and lamp at 50× brightfield. Select the gold candidate and two bare regions in the ROI picker. For WSe₂, use the annotated terraces and include only verified labels in `--layer-labels`. Select the labeled regions in the listed order, followed by two bare-oxide reference regions. Use Linear mode, keep the same exposure profile per matched dark/light condition, and record actual filter markings and placement. The runner reads pose, checks optics, brackets exposures, and takes broadband references before and after the filter series. Follow the prompts for filters and shutter. Allow 25–45 minutes per field and several GB. The preflight reports the actual free-space requirement. Successful evidence has unclipped light/dark slopes. A channel can remain rejected. Resume with the printed directory via `--resume (Read-Host 'Printed spectrum directory')`, keeping all original options and the field fixed. If a band fails, an interrupted attempt remains available and a fresh attempt uses a new directory.

```powershell
.\ff.cmd spectra --output-root $CampaignData --specimen original-gold-cross --mounting-id gold-winter --oxide-nm 280 --oxide-source confirmed --illumination '50x BF fixed iris and lamp' --fixed-profile --isolated --filters 500 520 540 560 600 620 --frames 3
.\ff.cmd spectra --output-root $CampaignData --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --layer-labels 0L 1L 2L 3L 4L 5L --illumination '50x BF fixed iris and lamp' --fixed-profile --filters 500 520 540 560 600 620 --frames 3
```

Add `--filter-placement` with the actual physical placement if known. Gold oxide in the audit is confirmed at 280 nm; Au thickness is provisional at 100–200 nm. WSe₂ oxide is nominal 90 nm. Record any new fabrication evidence separately. The saved ratios are detector-weighted measurements.

## Flat field, exposure ladder, and optional specimens

Use a homogeneous oxide area on a qualified mounting. Set the intended discovery iris and optical configuration; rerun at the other iris with a distinct site ID. The dither uses native tiles. For independent verification, collect the same configuration on a different oxide field and use the offline command below. The three paths are the fitting and held-out run manifests and a fresh output directory. Allow 10–15 minutes and up to 0.6 GB for each dither. Use the stationary exposure ladder at the same discovery aperture with the annotated field, then move to bare oxide and repeat on a new run. The exposure ladder saves repeated native samples; use the existing high-SNR references for offline detection tests. Optional materials and PDMS can use short `layers` sequences on a separately named specimen. Darkfield uses the qualified 100× path. If time is short, close out existing evidence first.

```powershell
.\ff.cmd research-acquire flatfield oxide-20x-wide --campaign winter-2026 --mount flake-chip --objective 20
.\ff.cmd research-acquire flatfield oxide-20x-small --campaign winter-2026 --mount flake-chip --objective 20
# For independent wide-aperture validation, move to a separate homogeneous field at the same settings:
.\ff.cmd research-acquire flatfield oxide-20x-wide-check --campaign winter-2026 --mount flake-chip --objective 20
$Flat = Join-Path $CampaignData 'flatfield'
$FitManifest = Join-Path $Flat 'oxide-20x-wide/validation-input.json'
$HeldOutManifest = Join-Path $Flat 'oxide-20x-wide-check/validation-input.json'
$FitOutput = Join-Path $Flat ('wide-independent-' + (Get-Date -Format yyyyMMdd-HHmmss))
py -3 -m flakefinder.workflows.flatfield_review evaluate $FitManifest $FitOutput --validation $HeldOutManifest
.\ff.cmd camera-series exposure --objective 20 --ms 5 10 20 40 --frames 8 --output-root $CampaignData
.\ff.cmd research-acquire bf-df bd-monolayer --campaign winter-2026 --mount flake-chip --objective 100 --specimen independent-monolayer --mounting-id mono-winter
```

## Closeout

Reserve 5–10 minutes. Check that results and burst journals close, that native TIFF counts match the saved counters, and that setup or stop evidence remains in the independent attempt directories. Keep the complete acquisition root as the full archive. `research-export` produces an archive of manifests, processed results, representative native evidence, checksums and full-precision burst moments; it does not duplicate the full native bursts. Export offline if lab time is short.

```powershell
.\ff.cmd research-export --campaign winter-2026 --compact
```

To export a time series for a specific feature, read its native `X Y W H` box from the image. Keep the box inside every saved frame of that site. The values come from the image, in pixels.

```powershell
$Box = (Read-Host 'Native ROI coordinates X Y W H for annotated-20x') -split '\s+' | ForEach-Object { [int]$_ }
.\ff.cmd research-export --campaign winter-2026 --compact --burst-site annotated-20x --temporal-roi @Box
```

Full floating-point statistics can make this export large. Keep it on the acquisition drive. The temporal ROI contains every retained frame in journal order, including full 8-bit RGB values and its frame-path index.

## Offline review after each laboratory day

```powershell
.\ff.cmd research-export --campaign winter-2026 --daily-review
```

Open the printed folder and read `README.md` and `reacquire.csv` before planning the next day. Review this on the analysis workstation after transferring the journals and native files when lab time is short.

## Offline verification

On December 14, `pytest -q tests/instrument` passed 242 tests and 39 subtests. All 37 command examples passed their argument parsers, and the PowerShell blocks passed syntax validation. The nine- and 25-site routes were dry-run with an offline fixture. The BOLOTIN18 writer rate and physical focus residuals will come from the lab runs.

On December 15, the instrument suite passed 243 tests and 39 subtests. The Windows launcher ran 18 acquisition and mosaic examples in dry-run mode and replayed all eight saved Friday recovery commands. A simulated interruption verified that rerunning the 20× command resumes the stopped condition, preserves its previous attempt, and skips completed conditions.

The short-session revision passed PowerShell syntax checks and the actual argument parsers for all 59 launcher examples after variable expansion. The four short acquisition examples also passed launcher dry runs. Session durations are estimates and depend on physical setup and delivered frame rate.
