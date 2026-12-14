# December 15–18 operator commands

Run one command at a time from the repository root on BOLOTIN18. Keep the same campaign ID `winter-2026` throughout. Use new, stable site IDs for additional physical fields. Keep the mount unchanged through each specimen block. Keep all scientific frames on the lab acquisition drive. Do not copy the full archive into Git.

## Tuesday priority: WSe₂ at 20×

Start with `.\ff.ps1 doctor`. In `.\ff.ps1 manual`, select 20× brightfield, use Linear scene 80 and manual exposure, and center the annotated field with substrate and thin terraces. Record the physical chip, nominal or confirmed oxide, field identity and any damage in the [inventory](2026-12-15_INVENTORY.md). Close the viewer before running an acquisition command. Keep lamp power, gain and camera white balance fixed between apertures. At 20×, set the requested iris when prompted and confirm its actual readback. The acquisition measures focus at every condition, records exposure probes and keeps five native samples plus bursts at the first 1.2 mm and widest settings. The 1.2 mm return checks reproducibility.

```powershell
.\ff.ps1 research-acquire layers annotated-20x --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,2.4,4,max' --burst-seconds 60 --burst-post-focus
```

Allow 25–35 minutes including setup and approximately 5 GB of free storage at the default 2 frames/s cap. A completed manifest has five conditions and two burst summaries. If it stops, recover the same field and repeat the same command. Completed conditions are skipped. A partial burst stays in its original attempt. Use a new site ID for a different field or protocol. If time is short, use `--burst-seconds 30` with a different unused site ID. If this field is unavailable, go straight to the independent flake.

Center the confirmed independent thin flake with nearby substrate at 20×. Keep its specimen and oxide record separate. Use the same controls and success checks. Allow 20–25 minutes and approximately 5 GB.

```powershell
.\ff.ps1 research-acquire layers independent-20x --campaign winter-2026 --specimen independent-monolayer --mounting-id mono-winter --objective 20 --apertures '1.2,2.4,4,max' --burst-seconds 60
```

If only one hour is available, prioritize those two fields. If the writer cannot keep up, prefer a new site with `--burst-fps 1` for fewer accepted frames, `--burst-save-every 4` for full-frame moments plus a subset of originals, or record a verified sensor crop with `--burst-roi X Y W H`. Those four values are the visible native ROI coordinates, not stage travel. Review `burst.json` for accepted, saved, intentionally unretained, rejected, missing camera IDs and queue wait. Camera-ID gaps include frames bypassed by the explicit rate cap. Treat the reported throughput as evidence for the actual recorded mode.

## WSe₂ continuation: 50× and 100× references

Return to the same annotated terraces, then the independent flake. Switch objectives safely and identify the same feature. These commands acquire two selected 60-second high-SNR bursts and a 1.2 mm repeat per site, with an independent focus per aperture. Allow 15–25 minutes and about 5 GB per site. Use the 50× annotated field only for the missing high-SNR reference; the short Friday 50× aperture data already exist. Skip 100× if the region will not fit alongside substrate or clearance is uncertain. Resume by repeating the same command at the same field.

```powershell
.\ff.ps1 research-acquire layers annotated-50x-hsnr --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 50 --apertures '1.2,max' --burst-seconds 60
.\ff.ps1 research-acquire layers annotated-100x-hsnr --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 100 --apertures '1.2,max' --burst-seconds 60
.\ff.ps1 research-acquire layers independent-50x --campaign winter-2026 --specimen independent-monolayer --mounting-id mono-winter --objective 50 --apertures '1.2,max' --burst-seconds 60
```

For an oxide or dark control, hold the microscope stationary under the actual discovery profile. For darks, block illumination without changing exposure, gain or processing and reopen the shutter afterwards. Run `doctor` to locate the configured data root. Set `$CampaignData` from the configured root as shown below. The stationary camera command records pose, optics and the delivered profile at the current position. Focus manually before the start. Allow 1–3 minutes and about 2.5 GB per 60-second reference.

```powershell
$DataRoot = ((.\ff.ps1 doctor | Out-String) | ConvertFrom-Json).roots.data
$CampaignData = Join-Path $DataRoot 'research/winter-2026'
.\ff.ps1 camera-series high-snr --objective 20 --specimen bare-oxide --duration 60 --output-root $CampaignData
.\ff.ps1 camera-series high-snr --objective 20 --specimen matched-dark --dark-reference --duration 30 --output-root $CampaignData
```

## WSe₂ matched scans, transfers, and defocus

Once the current flake mount has a manual or automatic surface and a separate passing interior focus, center a flake-rich region at 20×. Use the verified objective offset and pixel-to-stage matrix. Set the iris to maximum for the first 750 µm square and 1.2 mm for the second. Return to the recorded start at the same rotation. The second grid reuses the first grid exactly. Both freeze the coefficients and one measured pre-scan focus correction. There is no routine per-tile autofocus. Use Pause or Stop if the previews show degradation; unstable pairs are flagged in the journal. Allow 10–20 minutes per mosaic as an allocation and up to 36 MB per planned tile before compression. Repeat with the same site and settings to resume. If the surface or transfer is unavailable, collect the same-field stationary A/C data instead. Cover a smaller subsection at higher magnification regardless of which candidates the first scan found.

```powershell
.\ff.ps1 research-mosaic discovery-wide --campaign winter-2026 --mount flake-chip --objective 20 --mode bf --size-um 750 750 --frozen --keep-frames
.\ff.ps1 research-mosaic discovery-small --campaign winter-2026 --mount flake-chip --objective 20 --mode bf --size-um 750 750 --frozen --keep-frames --match discovery-wide
.\ff.ps1 research-acquire objective-transfer transfer-flake-a --campaign winter-2026 --mount flake-chip
.\ff.ps1 research-acquire objective-transfer transfer-flake-b --campaign winter-2026 --mount flake-chip
```

On transfer, center the same feature after each prompted objective switch. Successful transfers have independent focus measurements and a return at two separated sites. Do not reuse a single-site offset as a qualified calibration. For independent small flakes and the 20× gap, acquire through-focus data at small and wide aperture. Start centered at best focus, with safe local Z clearance. Allow 8–15 minutes and 1–3 GB per two-aperture series. Repeat unchanged to resume.

```powershell
.\ff.ps1 research-acquire diffraction annotated-defocus-20x --campaign winter-2026 --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --objective 20 --apertures '1.2,max' --defocus-half 2
.\ff.ps1 research-acquire diffraction independent-defocus-50x --campaign winter-2026 --specimen independent-monolayer --mounting-id mono-winter --objective 50 --apertures '1.2,max' --defocus-half 1.5
```

The 20× command uses ±2 µm. Use ±3 µm only with a measured local interval supplied via `--verified-z-range` or the correctly qualified mounting scope. The captured Z values and rejection journals are the evidence for later tolerance estimates.

## Independent cross chip

Mount the new chip, label it in the inventory, and start near the chip center at 5× brightfield. Run the existing automatic selection once. Supply physical travel and switch clearances only as prompted. Stop debugging if the automatic attempt fails. Preserve its progress directory. At 50× in the manual viewer, record 8–12 distributed points with **Record perimeter point…**. Use **Review or remove perimeter point…** to discard misidentified points from the fit while preserving their images. Use the printed survey path. Allow 40–70 minutes for a complete block; prioritize the manual model and nine distributed holdouts if time is short.

```powershell
.\ff.ps1 research-init cross-chip --campaign winter-2026 --automatic
# If automatic initialization completed, freeze a second model on that same mounting:
.\ff.ps1 research-init cross-chip --campaign winter-2026 --manual-survey $Survey --model-label manual-perimeter
# If automatic initialization did not complete, activate the taught survey on the same recorded mount:
.\ff.ps1 research-init cross-chip --campaign winter-2026 --manual-survey $Survey
```

For the independent measurements, position manually at a distributed interior cross with 50× brightfield and sufficient local clearance. Run the following pattern for at least nine sites. Start and finish on the same central cross with distinct IDs. Prefer the existing cross-grid navigation recipe only if its physical grid, travel and mounting have been checked for this new chip. A pass records the independent focus and residual; the manual comparison model receives its own holdout residuals and hull status. Resume interrupted sites with the same ID. If no independent cross chip is available, group the remaining WSe₂ and spectral work instead.

```powershell
.\ff.ps1 research-acquire surface-verify central-before --campaign winter-2026 --mount cross-chip
# Repeat after positioning at a separate cross, using interior-02 through interior-09 or more:
.\ff.ps1 research-acquire surface-verify interior-02 --campaign winter-2026 --mount cross-chip
.\ff.ps1 research-acquire surface-verify central-after --campaign winter-2026 --mount cross-chip
```

## Stationary narrowband physics

For gold, mount the original cross, center a boundary with generous interiors, and set a fixed aperture and lamp at 50× brightfield. Select the gold candidate and two bare regions in the ROI picker. For WSe₂, use the annotated terraces and picker labels only where verified. Use Linear mode, keep the same exposure profile per matched dark/light condition, and record actual filter markings and placement. The runner reads pose, checks optics, brackets exposures, and takes broadband references before and after the filter series. Follow the prompts for filters and shutter. Allow 25–45 minutes per field and several GB. The preflight reports the actual free-space requirement. Successful evidence has unclipped light/dark slopes. A channel can remain rejected. Resume with the printed directory via `--resume $Spectrum`, keeping all original options and the field fixed. If a band fails, an interrupted attempt remains available and a fresh attempt uses a new directory.

```powershell
.\ff.ps1 spectra --output-root $CampaignData --specimen original-gold-cross --illumination '50x BF fixed iris and lamp' --fixed-profile --isolated --filters 500 520 540 560 600 620 --frames 3
.\ff.ps1 spectra --output-root $CampaignData --specimen annotated-wse2 --mounting-id annotated-winter --oxide-nm 90 --oxide-source nominal --illumination '50x BF fixed iris and lamp' --fixed-profile --filters 500 520 540 560 600 620 --frames 3
```

Add `--filter-placement` with the actual physical placement if known. Gold oxide in the audit is confirmed at 280 nm; Au thickness is provisional at 100–200 nm. WSe₂ oxide is nominal 90 nm. Record any new fabrication evidence separately. The saved ratios are detector-weighted measurements.

## Flat field, exposure ladder, and optional specimens

Use a homogeneous oxide area on a qualified mounting. Set the intended discovery iris and optical configuration; rerun at the other iris with a distinct site ID. The dither uses native tiles. For independent verification, collect the same configuration on a different oxide field and use both `validation-input.json` files with `py -3 -m flakefinder.workflows.flatfield_review evaluate $FitManifest $FitOutput --validation $HeldOutManifest`. The three paths are the fitting and held-out run manifests and a fresh output directory. Allow 10–15 minutes and up to 0.6 GB for each dither. Use the stationary exposure ladder at the same discovery aperture with the annotated field, then move to bare oxide and repeat on a new run. The exposure ladder saves repeated native samples; use the existing high-SNR references for offline detection tests. Optional materials and PDMS can use short `layers` sequences on a separately named specimen. Darkfield uses the qualified 100× path. If time is short, close out existing evidence first.

```powershell
.\ff.ps1 research-acquire flatfield oxide-20x-wide --campaign winter-2026 --mount flake-chip --objective 20
.\ff.ps1 research-acquire flatfield oxide-20x-small --campaign winter-2026 --mount flake-chip --objective 20
.\ff.ps1 camera-series exposure --objective 20 --ms 5 10 20 40 --frames 8 --output-root $CampaignData
.\ff.ps1 research-acquire bf-df bd-monolayer --campaign winter-2026 --mount flake-chip --objective 100 --specimen independent-monolayer --mounting-id mono-winter
```

## Closeout

Reserve 5–10 minutes. Check that results and burst journals close, that native TIFF counts match the saved counters, and that setup or stop evidence remains in the independent attempt directories. Keep the complete acquisition root as the full archive. `research-export` produces an archive of manifests, processed results, representative native evidence, checksums and compact burst moments; it does not duplicate the full native bursts. Export offline if lab time is short.

```powershell
.\ff.ps1 research-export --campaign winter-2026 --compact
```
