# December 15–18 operator commands

Run one command at a time from the repository root on BOLOTIN18. Keep the same campaign ID `winter-2026` throughout. Use new, stable site IDs for additional physical fields. Keep the mount unchanged through each specimen block. Keep all scientific frames on the lab acquisition drive. Do not copy the full archive into Git.

## Tuesday priority: WSe₂ at 20×

Start with `.\ff.cmd doctor`. In `.\ff.cmd manual`, select 20× brightfield, use Linear scene 80 and manual exposure, and center the annotated field with substrate and thin terraces. Record the physical chip, nominal or confirmed oxide, field identity and any damage in the [inventory](2026-12-15_INVENTORY.md). Close the viewer before running an acquisition command. Keep lamp power, gain and camera white balance fixed between apertures. At 20×, set the requested iris when prompted and confirm its actual readback. The acquisition measures focus at every condition, records exposure probes and keeps five native samples plus bursts at the first 1.2 mm and widest settings. The 1.2 mm return checks reproducibility.

Run a 10-second uncapped writer qualification first on the centered annotated field, with the same full RGB24, level-1 TIFF and statistics used by the long bursts. The rate report contains actual accepted and consumer rates, maximum pending frames, backlog wait and camera-ID gaps. The suggested cap leaves 20% headroom. Rerun the qualification if changing storage, compression, or camera profile substantially. If the qualification fails, use `$BurstFps = 2` as the fallback and review the burst counters.

```powershell
$DataRoot = ((.\ff.cmd doctor | Out-String) | ConvertFrom-Json).roots.data
$CampaignData = Join-Path $DataRoot 'research/winter-2026'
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

In the same 50× viewer use **Teach interior cross grid…** at three centered crosses. Record the origin, the far cross in the same row, and the far cross in the same column. Use spans of four cross spacings in each direction, so a 3×3 route samples every second cross and a 5×5 route samples every cross. Choose a distributed interior patch, verify Z clearance, and close the viewer. Dry-run the exact route before starting. The route records an additional center visit before and after the grid. It snapshots both perimeter models, keeps their parameters unchanged, and reports residuals, RMS and hull exclusions for each model. Check that each has nine or 25 independent sites after exclusions. A stopped route preserves its evidence. Use the same command for a new attempt or complete individual missing fields manually.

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

## Offline verification

On December 14, `pytest -q tests/instrument` passed 242 tests and 39 subtests. All 37 command examples passed their argument parsers, and the PowerShell blocks passed syntax validation. The nine- and 25-site routes were dry-run with an offline fixture. The BOLOTIN18 writer rate and physical focus residuals will come from the lab runs.

On December 15, the instrument suite passed 243 tests and 39 subtests. The Windows launcher ran 18 acquisition and mosaic examples in dry-run mode and replayed all eight saved Friday recovery commands. A simulated interruption verified that rerunning the 20× command resumes the stopped condition, preserves its previous attempt, and skips completed conditions.
