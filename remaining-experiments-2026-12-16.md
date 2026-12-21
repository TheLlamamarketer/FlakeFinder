# December 16 remaining experiments

Run in one PowerShell window on BOLOTIN18. Keep the current WSe2 mounting until the gold-cross step.

```powershell
Set-Location 'Z:\PO BOX\Alexander\flakefinder'
$env:FLAKEFINDER_DATA = 'C:\src\flakefinder'
$Campaign = Join-Path $env:FLAKEFINDER_DATA 'research\winter-2026'
$Tag = Get-Date -Format yyyyMMdd-HHmmss
$WSe2 = 'wse2-chip-2026-12-16'
$Gold = "gold-$Tag"
$Spectrum = @('--output-root', $Campaign, '--all-filters', '--fixed-profile', '--maximize-ms', '1000', '--frames', '3', '--expect-scene', '80', '--expect-gain', '200', '--expect-wb', '246', '100', '195')
$Terrace = @('--specimen', 'wse2-chip', '--mounting-id', $WSe2, '--oxide-nm', '90', '--oxide-source', 'nominal', '--layer-labels', 'A', 'B', '--illumination', '50x BF; iris 2.4 mm')
$Cross = @('--specimen', 'original-gold-cross', '--mounting-id', $Gold, '--oxide-nm', '280', '--oxide-source', 'confirmed', '--isolated')
$At24 = @('--illumination', '50x BF; iris 2.4 mm')
$At85 = @('--illumination', '50x BF; iris 8.5 mm')
$Mono = "verified-mono-$Tag"
$MonoArgs = @('layers', $Mono, '--campaign', 'winter-2026', '--specimen', 'wse2-chip', '--mounting-id', $WSe2, '--oxide-nm', '90', '--oxide-source', 'nominal', '--objective', '20', '--automatic-iris', '--apertures', '1.6,2,3.2,4', '--verified-z-range', '0', '10000', '--focus-roi', '928', '512', '1024', '1024', '--fast-focus', '--exposure-roi', '1635', '1050', '50', '50', '--exposure-roi', '1464', '991', '36', '36')
```

**Limits of the existing commands.** `spectra` still caps automatic exposure at **1000 ms**. Its three frames are **per light group**, plus its own repeat and matched darks. It automatically brackets all ten filters (440–620 nm) with broadband. Fresh spectra require one visual ROI selection and shutter prompts. Standalone `capture` supports longer exposures but needs a fixed exposure chosen by the operator.

## 1. WSe2 terrace spectra

At 50x BF, center and focus the large terrace at **46.2067, 23.9707 mm**. Start unfiltered, Linear scene 80, manual exposure at or below 1000 ms, trigger off, WB 246/100/195 and gain 200. Close the manual viewer. On the first prompt, mark A, B and two clean oxide areas. Keep the terrace labels provisional. Change filters and block light when prompted. Restore light for each new light acquisition.

```powershell
.\ff.cmd aperture 2.4
.\ff.cmd spectra @Spectrum @Terrace
```

If interrupted, use the exact same arguments and append `--resume 'FULL_RUN_DIRECTORY'` to the spectra command. Use the directory printed at startup. Preserve the same field, iris, and camera profile.

For a band that needs more than 1 s, while still on that field and with that filter in place, the following is a separate **fixed 5 s** light/dark pair. Set the two variables to identify the actual field and filter before running. Start with light on and close the manual viewer.

```powershell
$Field = 'wse2-terrace'  # or original-gold-cross-2p4 / original-gold-cross-8p5
$Nm = 440              # replace with the installed filter's wavelength
.\ff.cmd capture --frames 3 --exposure-us 5000000 --expect-scene linear --output (Join-Path $Campaign "$Field-$Tag-${Nm}nm-5s-light")
```

Block illumination without changing the filter or camera profile, then run:

```powershell
.\ff.cmd capture --frames 3 --exposure-us 5000000 --expect-scene linear --output (Join-Path $Campaign "$Field-$Tag-${Nm}nm-5s-dark")
```

Restore illumination. Restore manual exposure to **≤1000 ms** before starting or resuming `spectra`.

## 2. Independent monolayer and its missing darks

At **20x BF**, return to **43.8194, 21.5948 mm** at the saved rotation. Use the same native framing as the saved 20x preview so the recorded oxide and 1L boxes align. Focus, keep baseline WB/gain, and close the viewer. This saves five native science frames at each aperture without high-SNR bursts.

```powershell
.\ff.cmd research-acquire @MonoArgs
```

On interruption, run that same line in the same PowerShell window. If reopening PowerShell, use the exact recovery command from the run journal, preserving the original site ID and mounting.

**Before swapping chips**, print the new matched exposures from the saved light results:

```powershell
$MonoPath = Join-Path $Campaign "layers\$Mono"
$Manifest = Get-Content -Raw (Join-Path $MonoPath 'manifest.json') | ConvertFrom-Json
$Darks = foreach ($Step in $Manifest.steps.PSObject.Properties.Value) {
    if ($Step.status -eq 'complete') {
        $Light = Get-Content -Raw (Join-Path $MonoPath "$($Step.attempt)\result.json") | ConvertFrom-Json
        [pscustomobject]@{ Iris = $Light.context.optics.aperture_mm; Ms = $Light.exposure_us / 1000 }
    }
}
$Darks | Format-Table
```

For each listed setting, match iris/exposure in the 20x viewer, keep gain 200 and WB 246/100/195, then close the viewer and block illumination. Restore illumination after each dark. The older 2.4 and 8.5 mm darks are already saved.

```powershell
foreach ($D in $Darks) {
    Read-Host "Match iris $($D.Iris) mm and $($D.Ms) ms, close viewer, block light, then press Enter" | Out-Null
    .\ff.cmd camera-series high-snr --objective 20 --specimen wse2-chip --duration 30 --dark-reference --frames 5 --fps 2 --expect-ms $D.Ms --expect-aperture-mm $D.Iris --expect-gain 200 --expect-wb 246 100 195 --illumination "Dark for $Mono; mount=$WSe2" --output-root $Campaign
    if ($LASTEXITCODE -ne 0) { break }
}
```

## 3. Original gold cross on 280 nm SiO2

Swap chips once. Identify the **original** gold cross, center and focus at 50x BF, set the same camera profile as in step 1, start unfiltered, and close the viewer. Select the cross and two oxide references in the prompted preview. Follow filter and shutter prompts.

```powershell
.\ff.cmd aperture 2.4
.\ff.cmd spectra @Spectrum @Cross @At24
```

## 4. Optional wide-iris gold cross

Keep the same chip and feature. Verify focus at 8.5 mm before the run. Start unfiltered and follow the same prompts.

```powershell
.\ff.cmd aperture 8.5
.\ff.cmd spectra @Spectrum @Cross @At85
```

Resume either gold run with its original spectra arguments and `--resume 'FULL_RUN_DIRECTORY'`. Include the original `$Gold` value if restarting PowerShell.

## 5. Preserve data

Restore illumination. The spectra runs already collect their own matched darks. Keep native TIFFs and partial attempts. Export the daily index and copy the campaign to its configured archive without mirroring or deleting.

```powershell
.\ff.cmd research-export --campaign winter-2026 --daily-review --review-output (Join-Path $Campaign "reviews\closeout-$Tag")
$ArchiveRoot = ((.\ff.cmd doctor | Out-String) | ConvertFrom-Json).roots.archive
robocopy $Campaign (Join-Path $ArchiveRoot "winter-2026-$Tag") /E /XJ /R:1 /W:2 /NFL /NDL /NP
if ($LASTEXITCODE -ge 8) { throw 'Archive copy failed; keep all local originals.' }
```

