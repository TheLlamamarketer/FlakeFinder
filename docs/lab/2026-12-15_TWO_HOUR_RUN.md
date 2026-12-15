# December 15 · Two-hour microscope run

**Target for today:** matched 20× brightfield small-iris and wide-iris references on the annotated WSe₂ and independent monolayer chips, with darks taken while the light settings are still available.

| Elapsed | Work | Stop or switch |
| --- | --- | --- |
| 0–10 min | Check storage, find the annotated field, and qualify the writer once. | If only the independent chip is ready, run its block first. |
| 10–40 min | Annotated 20× short aperture series and matched darks. | At minute 40, protect the independent-chip slot. |
| 40–80 min | Independent 20× short aperture series and matched darks. | If there is time for just one condition, take the maximum-iris light and dark. |
| 80–105 min | Fill any missing dark, then run one exposure ladder. If the darks and ladder are complete, use the time for one bounded 20× defocus run. | Keep one field and placement through the chosen comparison. |
| 105–120 min | Verify the completed journals and record any missing or clipped conditions. | Run image-decoding review after releasing the microscope. |

The schedule assumes both chips are available. Record chip identity, mounting ID and field. Use the same ID when resuming the same physical placement. Use new IDs after a remount. Close NIS-Elements and close the manual viewer before each acquisition command.

## Setup · 0–10 min

Run in PowerShell from the repository root on BOLOTIN18. The checkout currently defaults to a network acquisition root. The session override below uses the existing lab-local `C:\src\flakefinder` directory. Run these setup lines in the same shell you will use for acquisitions. Restart only the idle service when switching the root, so its worker inherits the override. If an instrument job is active, finish it before switching.

```powershell
$env:FLAKEFINDER_DATA = 'C:\src\flakefinder'
.\ff.cmd service-status
.\ff.cmd service-stop
$DataRoot = ((.\ff.cmd doctor | Out-String) | ConvertFrom-Json).roots.data
$CampaignData = Join-Path $DataRoot 'research/winter-2026'
New-Item -ItemType Directory -Force -Path $CampaignData | Out-Null
$CampaignData
Get-PSDrive C | Select-Object Name,Free
$Placement = Get-Date -Format yyyyMMdd-HHmmss
$FlakeMount = "annotated-$Placement"
$MonoMount = "mono-$Placement"
$Annotated20 = "annotated-20x-short-$Placement"
$Independent20 = "independent-20x-short-$Placement"
$AnnotatedDarkPlan = Join-Path $CampaignData "reviews/dark-plan-$Annotated20"
$IndependentDarkPlan = Join-Path $CampaignData "reviews/dark-plan-$Independent20"
$BurstFps = 2
.\ff.cmd manual
```

In the viewer, center a field containing annotated terraces and adjacent bare oxide at 20× brightfield. Use Linear scene 80, RGB24 and a useful unclipped manual exposure. Record the actual iris, gain and white balance. Close the viewer, then qualify the storage writer. The subsequent commands use 2 fps or the qualified sustained rate if lower.

```powershell
$RateReport = Join-Path $CampaignData "writer-rate-$(Get-Date -Format yyyyMMdd-HHmmss).json"
.\ff.cmd camera-series high-snr --objective 20 --specimen annotated-wse2 --duration 10 --fps 0 --rate-report $RateReport --output-root $CampaignData
if (Test-Path -LiteralPath $RateReport) {
    $BurstFps = [Math]::Min(2, [double]((Get-Content -Raw -LiteralPath $RateReport | ConvertFrom-Json).suggested_sustained_fps))
}
$BurstFps = ([double]$BurstFps).ToString([System.Globalization.CultureInfo]::InvariantCulture)
```

If writer qualification fails, inspect the reported storage or camera fault before starting full bursts. If focus control is pending but the field is already usable, go straight to the stationary light/dark commands below.

## Annotated WSe₂ · 10–40 min

The short aperture sequence uses 1.2 mm, maximum, and a 1.2 mm return. It records 30-second bursts at the first two conditions. Keep the lamp, gain and camera white balance fixed between apertures. The workflow measures focus at each condition.

```powershell
.\ff.cmd research-acquire layers $Annotated20 --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,max' --burst-seconds 30 --burst-fps $BurstFps
.\ff.cmd research-export --campaign winter-2026 --dark-plan $Annotated20 --review-output $AnnotatedDarkPlan
```

The exporter prints a capture line for each completed light burst. Run those lines after matching the listed exposure, gain, white balance and iris, and blocking illumination. The generated commands use 2 fps. If the writer qualification requires less, substitute `$BurstFps` for `2` in the generated `--fps` argument. Reopen illumination after each dark. If a sequence stops, use its printed recovery command on the same placement.

## Independent monolayer · 40–80 min

Center a verified monolayer beside bare substrate at 20× brightfield. Record its own specimen and substrate information. Use the same light/dark procedure.

```powershell
.\ff.cmd research-acquire layers $Independent20 --campaign winter-2026 --specimen independent-monolayer --mounting-id $MonoMount --objective 20 --apertures '1.2,max' --burst-seconds 30 --burst-fps $BurstFps
.\ff.cmd research-export --campaign winter-2026 --dark-plan $Independent20 --review-output $IndependentDarkPlan
```

## Stationary light/dark pair · for a short slot or while focus control is pending

Use a field already in usable focus at 20×, maximum iris, Linear scene 80 and manual exposure. Set the specimen, mount and field labels for the actual placement. After the light burst, paste its printed directory. The dark command checks the actual light exposure, gain, white balance and iris. Block illumination before launching it and reopen afterward.

```powershell
$Specimen = 'independent-monolayer' # Or 'annotated-wse2'
$MountLabel = $MonoMount           # Use $FlakeMount for annotated WSe2
$FieldLabel = Read-Host 'Field label'
$Condition = "20x BF max iris; specimen=$Specimen; mount=$MountLabel; field=$FieldLabel"
.\ff.cmd camera-series high-snr --objective 20 --specimen $Specimen --illumination "$Condition; light" --duration 30 --fps $BurstFps --output-root $CampaignData

$LightDir = Read-Host 'Light burst directory'
$Light = Get-Content -Raw -LiteralPath (Join-Path $LightDir 'burst.json') | ConvertFrom-Json
$First = Get-Content -LiteralPath (Join-Path $LightDir 'frames.jsonl') -TotalCount 1 | ConvertFrom-Json
$Metadata = $First.metadata
$Invariant = [System.Globalization.CultureInfo]::InvariantCulture
$LightMs = ([double]$Metadata.exposure_us / 1000).ToString($Invariant)
$LightGain = $Metadata.gain
$LightWb = @($Metadata.recorded_camera_profile.white_balance_rgb)
$LightIris = ([double]$Light.context.optics.aperture_mm).ToString($Invariant)
.\ff.cmd camera-series high-snr --objective 20 --specimen $Specimen --illumination "$Condition; dark matched to $LightDir" --dark-reference --duration 30 --fps $BurstFps --expect-ms $LightMs --expect-gain $LightGain --expect-wb @LightWb --expect-aperture-mm $LightIris --output-root $CampaignData
```

## One follow-up · 80–105 min

Once the darks are complete, take the exposure ladder on the currently mounted chip at maximum iris. Set the labels for that chip before running it.

```powershell
$Condition = "20x BF max iris; independent-monolayer; mount=$MonoMount; same 20x field"
.\ff.cmd camera-series exposure --objective 20 --illumination "$Condition; exposure ladder" --ms 5 10 20 40 --frames 4 --output-root $CampaignData
```

If the ladder is already complete and the annotated specimen is mounted with the focus workflow available, this local defocus run adds one scientific reference with a ±1 µm series around its measured focus.

```powershell
.\ff.cmd research-acquire diffraction "annotated-defocus-20x-$Placement" --campaign winter-2026 --specimen annotated-wse2 --mounting-id $FlakeMount --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2' --defocus-half 1
```

## Closeout · 105–120 min

Confirm the files and journals closed. Record completed sites, light/dark pair paths, missing apertures, clipping and any interrupted acquisition. Leave longer 50× reference sets, mosaics and the cross-chip grid for a separate session. After releasing the microscope, run the image-decoding review against the same acquisition root.

```powershell
.\ff.cmd research-export --campaign winter-2026 --daily-review
```

[Full campaign commands](2026-12-15_OPERATOR_COMMANDS.md) · [Evidence inventory](2026-12-15_INVENTORY.md)
