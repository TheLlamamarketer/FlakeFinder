# FlakeFinder microscope plan for Friday, 4 December 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Run on BOLOTIN18 with Flake Chip A, WSe₂ on 90 nm SiO₂/Si. A and C on the reference flake are the operator-labelled monolayer regions and B is the bilayer. The new isolated site **20x-096986** is a provisional 1L-like candidate. Keep it independent of model fitting during the revisit.

| Order | Experiment | Time allowance | Decision |
|---|---|---:|---|
| 1 | Verify setup and make one bounded edge-plane attempt | 10–15 min setup, then 20 min for the edge trial | Stop launching routes when time expires. Continue stationary flake work if the plane is unresolved |
| 2 | **Required** Scene-16 candidate revisit and frozen detector check, then broadband candidate stacks at 20× and 50× | 30–45 min | Confirm the same feature, matched detector settings and bracketed focus |
| 3 | **Required** Same-profile 560 and 600 nm on the reference flake and isolated candidate | 25–45 min | Expand with 540, 500 and 440 nm on both specimens when the first pair passes |
| 4 | Camera response on the reference flake, including R-only and B-only exposure ladders if Linear works | 35–60 min | Decide from common unclipped levels, return drift, RGB signal and WSe₂ contrast |
| 5 | Short 20× raster and independent flat fields | 15–25 min raster, 20–35 min per flat field | Raster requires qualified focus. Qualify 50× and 20× separately if using scene 80 |
| 6 | Same-cross directional diffraction and matched scene 16/80 cross stacks | 25–45 min once a cross is accessible | Finish flake work before remounting. Compare centered repeats, then a controlled change |
| Queue | Select additional modules below as prerequisites and remaining time allow | 5–45 min per module | Prioritize matched spectra, independent candidate checks and complete data pairs |

These are planning estimates. A failed motion or loss of position feedback ends that motion test. Confirm controller identity, exclusive access, objective clearance and each reviewed XY/Z route before commands that move hardware. Leave the interlocks enabled. Reuse an envelope only for its recorded mounting, objective and rotary pose. Use unique local output directories. Preserve original frames and metadata.

Run sections **0 → 1 → 3B → 5 (broadband and 560/600 nm) → 3A** first. Then select section 2, section 4 or a continuation module. Leave the patterned chip until the exfoliated-chip work is complete if a remount is required.

## 0. Open the correct checkout and session

Use the working tree containing the December 3 changes, including any files absent from its recorded Git commit. Run from the repository root in the lab Python environment. Check the current mounting and read XYZ, rotary coordinate and unit code, objective, camera mode, delivered exposure, gain, WB, scene, lamp power, illumination aperture and filter. Use the Nikon automation server and DS-Fi3 direct acquisition. Close the other camera and stage clients when prompted. Keep the lamp and aperture fixed during matched tests.

~~~powershell
hostname
git status --short
. ([scriptblock]::Create((Get-Content -Raw -Encoding utf8 ./tools/lab/monday_lab.ps1)))
. ([scriptblock]::Create((Get-Content -Raw -Encoding utf8 ./tools/lab/dec04_experiments.ps1)))
Invoke-FFLab -m flakefinder.diagnostics doctor
~~~

Open the verified current mount and rotary pose, or create a session anchored to the lab calibration directory containing `optics-primary/objectives.json`.

~~~powershell
$session = Read-Host 'Existing verified session directory, or press Enter for a fresh mounting'
if ($session) { Open-FlakeSession -Session $session }
else { Start-FlakeSession -Reference (Read-Host 'Lab reference session directory containing optics-primary/objectives.json') }
Set-FlakeChip A
$work = Join-Path $MondayChip ('dec04-tests-' + (Get-Date -Format yyyyMMdd-HHmmssfff))
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
$archive = (Resolve-Path './results/calibration/2026-12-02_offline_analysis').Path
$detector20 = Join-Path $archive 'detection-20x/analysis.json'
$profile20 = Join-Path $archive 'flatfield-profile-20x/profile.json'
Get-Item -LiteralPath $detector20,$profile20,(Join-Path (Split-Path -Parent $profile20) 'shared-gain.npy') | Select-Object Name,Length
Get-PSDrive -Name (Get-Item -LiteralPath $work).PSDrive.Name | Select-Object Name,Used,Free
~~~

Allow at least 40 GB free for the optional two-specimen filter and stack set and check the per-run storage estimates. The [DS-Fi3 capability table](DSFI3_CAPABILITIES.md) lists the available SDK routes, which controls have been seen in saved frames, and the short live check. Record the installed camera module and version during normal setup. Time-box this check to 10 minutes and keep the original camera configuration available for restoration.

## 1. Viewer, chip dimensions and edge autofocus

At 5× verify the live image and stable stage readbacks. Turn **Preview rotation** enough to straighten a visible edge, click that edge for the focus ROI, then press **S**. The box should follow the clicked specimen feature and the original PNG should use the sensor orientation. Reset the preview angle before recording corner and ROI coordinates.

~~~powershell
Invoke-FFLab -m flakefinder.diagnostics view --backend qt --xyz --output-root "$work/viewer" --objective-exposure 20 16 --objective-exposure 50 60
# Close the viewer before running the acquisition commands below.
Initialize-FlakeChip -EdgeMinutes 20
~~~

The 16 and 60 ms presets are starting examples. Confirm useful signal and capture reported readbacks. At the first cleared 50×/20× transitions, check the exposure in both directions. The viewer should report two consecutive matching frames after Nikon confirms the objective. Read the log for requested and delivered exposure. If it fails, log the objective slot, camera mode and readback, set the exposure manually, and continue the stationary tests. Preview rotation requires no stage movement. Leave physical rotation for a separately approved range and test.

For a fresh mount, manually focus just inside the upper rim near four distributed sides at 5×, define chip bounds and review the four corners in the overview. Save the two mean opposite-side lengths and the target figure. At 50× use the same unfiltered brightfield configuration for the whole edge trial. Confirm visually that its ROI falls on the **upper chip surface**. The automatic workflow uses a two-site direction pilot before the full perimeter.

- **Pass.** Two accepted upward fits agree within 0.20 µm at each pilot site. The qualified plane uses eight fit sites and four independent middle-of-side checks. Each check must agree within 0.40 µm and each fit leave-one-out error within 0.60 µm. Save the latest `edge-review.json` and `edge-plane.json`.
- **If unresolved.** Start a reviewed wider bracket or a dirty-edge replacement only if it can fit within the 20-minute allowance. The command checks the deadline before starting another route. Let an active route finish and keep its journal. Log the limiting side, RGB strip and flags. Continue directly to the candidate stacks and stationary color work. Defer the predicted-plane raster. If initialization reused a current plane, confirm it came from the upper-edge held-out trial.

See the detailed [upper-edge trial](COLOR_AND_PLANE_LAB.md#flake-chip-a-edge-autofocus-pilot).

## 2. Short 20× raster, automatic stitch and storage timing

Run after the required candidate work and initial spectra. Use a textured region with a flake crossing a row seam and several ordinary X steps and row transitions in the first 16 tiles. Include clean substrate. Use the focus plane qualified for this mount and verify the live 20× start. Use matched manual exposure, WB, scene and gain across the modes.

~~~powershell
$targets = Get-MondayTargets
$area = Join-Path $work 'region20.json'
Invoke-FFLab -m flakefinder.workflows.monday_targets region (Split-Path -Parent $targets) $area
$pilotLabel = 'dec04-mosaic-pilot-' + (Get-Date -Format HHmmssfff)
$start20 = New-MondayStart 20 $pilotLabel
$plan20 = New-MondayPlan 20 $pilotLabel $start20 (Get-MondayPlane) @('--polygon', $area)
$pilotStart = Get-Date
Test-FlakeBackgroundProcessing -Plan $plan20
~~~

The last command compares TIFF-only and background PNG on the same approved start and route. If the camera, **recorded illumination**, and actual optics match all fields in the [validated 20× profile](../../results/calibration/2026-12-02_offline_analysis/flatfield-profile-20x/profile.json), add `-FlatfieldProfile $profile20` to that command before running it to include the third mode. Its recorded values include 16 ms, gain code 200, WB 322/100/98, and scene 16. Use a lab-accessible profile JSON with its companion gain file. If compatibility is uncertain, use the two-mode comparison.

~~~powershell
$pilot = Get-ChildItem -LiteralPath $MondayChip -Filter 'background-pilot-*' -Directory |
    Where-Object { $_.CreationTime -ge $pilotStart } |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $pilot -or -not (Test-Path "$($pilot.FullName)/tiff/run.json")) { throw 'No TIFF run from this pilot' }
Export-FlakeMosaic -Run "$($pilot.FullName)/tiff" -Output "$work/map20" -Native
~~~

- **Stitch.** Open the map and compare representative flake contours across horizontal and vertical seams with the two contributing original images. Read `registration.patch_validation` in `raster-review.json`. Check median and p90 on the same held-out pairs, counts and fallback status. The December 2 repair reached 0.41 µm median and 0.87 µm p90 at 20× on 271 held-out overlaps. Use that as a reference, and aim for roughly four native pixels or less at p90. If the short pilot has too little texture or support, try a slightly larger reviewed textured region. Prefer that over increasing the entire scan.
- **Timing.** Record mean and p95 tile time, PNG worker time, queue closeout, bytes and verified image count from `timing.csv` and the journals. Use background PNG routinely if mean tile cadence stays within 5% of the matched TIFF baseline, p95 does not show a sustained increase, and all archived images are verified. If either worker slows capture or accumulates a material closeout backlog, prefer TIFF during capture and compact after the run. The offline workstation was much closer to the 0.9 s tile budget when saving both PNG and flat-field display derivatives.
- **Smear.** Inspect both original frames on textured fields, especially near row turns and the longest exposures. Count smeared frames and tiles. If observed, compare with the existing one-extra-frame stationary screen on an identically reviewed supervised pilot using the `--retry-unstable-pair` plan option. Keep it only if the independent visual check improves and the cadence cost is acceptable. A clean 16-tile pilot gives a small-sample count.

## 3A. Camera response on the reference flake

Run the scene-16 candidate check and initial paired spectra first. At 50× center the same A/B/C and bare oxide field. Start with delivered WB **322/100/98** and gain **200**. Keep XY, Z, power and aperture fixed. Use five frames per setting and the same unclipped exposure ladder across both scenes. Begin light and dark captures at the same delivered baseline exposure. Enter the native boxes from each run’s `point/observation.png`. Close the camera panel before capture. The command matches each phase to its own light or dark `results.json` and requires delivered scene, WB and gain.

~~~powershell
$ms = @(Get-MondayNumbers 'Five common verified unclipped exposure settings in ms' 5)
$wafer = Invoke-Dec04Response -Scene wafer-ic -Ms $ms
# Select Linear in the camera panel, verify the baseline settings and close the panel.
$linear = Invoke-Dec04Response -Scene linear -Ms $ms
~~~

Use `roi-response.csv` for repeated baselines and one-knob cross-channel changes, and `linear-fits.json` for slopes, intercepts and residuals. Require at least three common unclipped levels per channel. If Linear works, **run both changed-WB ladders** with matching darks. Choose one supported R code with G/B fixed and one supported B code with R/G fixed. If the narrow sweep is indistinguishable from repeat scatter, select wider supported perturbations in the panel. Keep at least three common unclipped levels at all three settings. Shorten and rerun the common ladder if needed. Reopen the shutter and restore baseline WB afterward.

~~~powershell
$red = [int](Get-MondayNumbers 'Verified changed red WB code' 1)[0]
$blue = [int](Get-MondayNumbers 'Verified changed blue WB code' 1)[0]
Read-Host "Set WB $red/100/98 in Linear, then close the panel" | Out-Null
$redRun = Invoke-Dec04Response -Scene linear -Ms $ms -Wb @($red,100,98) -LadderOnly -Label red
Read-Host "Set WB 322/100/$blue in Linear, then close the panel" | Out-Null
$blueRun = Invoke-Dec04Response -Scene linear -Ms $ms -Wb @(322,100,$blue) -LadderOnly -Label blue
Invoke-FFLab -m flakefinder.analysis.dec04_followup white-balance "$work/wb-common-ladder.csv" `
    "$linear/exposure-review" "$redRun/exposure-review" "$blueRun/exposure-review"
~~~

For spectral work compare the unclipped signal headroom, dark-subtracted slopes and within-band SNR at fixed gain. For WSe₂ detection compare A and C against oxide **and** B on the common ladder, using temporal CNR, slope contrast, fit residual and baseline repeat scatter. Compare the two labelled 1L terraces separately and verify any production choice on an independent flake. Avoid generalizing a WSe₂ result to other materials, oxide thicknesses or filters. If Linear fails, restore scene 16 and report its measured WB effects and unresolved slope invariance.

## 3B. Revisit the isolated candidate

The [coordinate table](../../results/calibration/2026-12-02_offline_analysis/dec04-revisits/candidate-revisit-coordinates.csv) includes one primary and three distant alternatives. For **20x-096986** the direct 20× search center is **X 40.405827, Y 23.374484 mm**. The transferred 50× search center is **X 40.413509, Y 23.384960 mm**. These estimates use the original tile's measured stage position plus its native pixel displacement and the recorded objective offsets. The original component's squared covariance distance was 0.427 and its area was 168.69 µm². Four matched sightings agreed within about 12 µm of this search center. Original RGB crop (`results/calibration/2026-12-02_offline_analysis/dec04-revisits/20x-096986-rgb.png`, [archive manifest](../inventory/archive.csv)) · Frozen prediction mask (`results/calibration/2026-12-02_offline_analysis/dec04-revisits/20x-096986-mask.png`, [archive manifest](../inventory/archive.csv))

**Use these coordinates for search only on the verified December 2 mounting at rotary readback 52.6464, code 2.** On a remount, use the reference crop and current 5× overview to re-identify the feature, then record a new local center. Review the travel and approach before positioning. Find it at 20×, confirm the outline, center and record the actual pose. Revisit at 50×. Use 10× if it helps relocalize and 100× only after clearance and local geometry are established. Coordinates for the three distant proposals in the table are optional alternative searches. Keep negative outcomes against their IDs. Include an independent visually selected flake absent from detector proposals if one is encountered to look for misses.

**Required before a permanent scene switch.** At 20× reacquire in full RGB24, manual 16 ms, gain 200, WB 322/100/98, scene 16 and matching unfiltered optics. Verify the recorded illumination matches the profile's `camera.illumination`; use the recorded optical conditions, not just its label. Use the saved observation to select the candidate and oxide boxes. Leave the original detector and gain files in place.

~~~powershell
$detectorLight = (Get-Content -Raw -LiteralPath $profile20 | ConvertFrom-Json).camera.illumination
Read-MondayYes 'Type YES after verifying the physical optics match the archived unfiltered 20x profile'
$scene16 = Invoke-Dec04Candidate -Mag 20 -Scene wafer-ic -Exposure 16 -Detector $detector20 -Profile $profile20 -Light $detectorLight
~~~

Hold the detector fixed. Compare single frames and averages against the stored mask and measured contrast. The ROI table reports averages of 1, 2, 4, 8, 16 and 32 frames where available. Noise from paired averages needs at least two blocks and is unavailable for 32 from a single 32-frame burst. Record whether the independently acquired field shows the same physical feature, its RGB contrast, and disagreement with the original prediction. Use each objective's own settings and reference. Thickness remains provisional until independently supported.

The report under `candidate-20-wafer-ic-*/frozen/` preserves first-frame and 32-frame-mean components, area and score in the candidate box. If the profile differs, save the contrast burst as transfer evidence and restore the original profile before repeating the frozen check. A missing candidate or low-confidence result is a recorded outcome.

## 4. Independent 50× and 20× vignette and color tests

Run the stationary scene comparison below first. Keep Flake Chip A mounted. If scene 80 wins, acquire both grids under the verified scene-80 profile. Use an unfiltered fit region with mostly bare oxide and unclipped landmarks. Validate on a second region with a flake interior and nearby oxide. The isolated candidate works well if it is already located, with enough surrounding structure for alignment. A field around Cross A can supply fit texture if it has comparable backing and the same optics profile. Record actual readbacks and keep focus and camera settings fixed within each dither. Use a new profile directory so prior validated gain maps stay available.

~~~powershell
$linear50 = Invoke-Dec04Flatfield -Mag 50 -Scene 80
# At 20x use the original 16 ms, gain and WB if safely unclipped in Linear for a controlled scene comparison.
$linear20 = Invoke-Dec04Flatfield -Mag 20 -Scene 80
# If Linear fails, independently qualify the selected 50x scene-16 profile.
# $wafer50 = Invoke-Dec04Flatfield -Mag 50 -Scene 16
~~~

The command records fresh fit and validation centers, supplies all paths and captures each cleared grid manually. It packages `qualified/profile.json` only if independent median and corner overlap errors improve. Use `review/flatfield-report.json` for drift between repeated centers, R/G and B/G mismatch and clipping. Before treating a profile as color-qualified, compare the same registered terrace and bare substrate across the sensor. Use the placement module for 20×. For a 50× point check, run this once per placement on a saved original frame.

~~~powershell
$gain = Join-Path (Split-Path -Parent $linear50) 'shared-gain.npy'
$image = Read-Host 'Original 50x image path from this profile'
$signal = @(Get-Dec04Box 'same terrace')
$oxide = @(Get-Dec04Box 'same bare oxide')
Invoke-FFLab -m flakefinder.workflows.flatfield_review contrast $image $gain "$(New-Dec04Run 'contrast-50')/contrast.json" --signal @signal --background @oxide
~~~

**Provisional pass.** Independent median and corner mismatch improve, and RGB contrast spread across placements falls or stays within repeatability. Aim for mean contrast changes below 0.5 percentage point per channel. If repeat uncertainty is larger than that, report the color check as unresolved at 0.5 point. Keep raw RGB and the fitted shared gain. If the corner is uncovered, use a cleared wider dither or a separately approved corner placement. Leave stronger claims and per-channel correction for independent evidence. The 20× profile already passed independent testing. Schedule 10× next if needed, then 5×, and 100× when there is a specific measurement and cleared geometry.

## 5. Broadband stacks and spectral expansion

**Required broadband focus at the isolated candidate.** Use two ROI frames per Z height with an increasing-Z sweep. The stack helper requires fast paired capture and stops before motion if the objective, camera profile, or step size is unsupported. The 20? and 100? profiles still need fast-capture qualification. Record a fresh focus ROI at each objective with the flake and nearby bare oxide inside. The helper uses fresh verified starts, ±8 µm at 0.40 µm at 20× and ±4 µm at 0.20 µm at 50×. Check approach and return clearance and the actual bounds before approving. Use the existing stack options for a different approved bracket when necessary.

~~~powershell
$focus20 = Invoke-Dec04Stack -Mag 20
# Move to a cleared 50x view and reacquire the same feature.
$focus50 = Invoke-Dec04Stack -Mag 50
~~~

Run the crop analysis offline once per acquired stack. Use crop-relative coordinates from a saved original ROI frame and a boundary specified by two endpoints.

~~~powershell
$stack = Read-Host 'Acquired stack.json path'
$candidateCrop = @(Get-Dec04Box 'candidate in the saved crop')
$oxideCrop = @(Get-Dec04Box 'oxide in the saved crop')
$edgeCrop = @(Get-MondayNumbers 'Boundary in this crop x0 y0 x1 y1' 4)
Invoke-FFLab -m flakefinder.analysis.flake_focus_metrics $stack "$(New-Dec04Run 'focus-reviewed')/analysis" `
    --isolated --roi-repeats --roi @candidateCrop --roi @oxideCrop --boundary @edgeCrop
~~~

Require bracketed optical behavior before assigning a best Z. Compare channel LoG, candidate-to-substrate contrast and CNR, spatial and temporal noise, and the exported `edge-profiles.csv`. Select a boundary with enough surrounding pixels for the normal-profile strip. Report widths only for unique crossings. Retain the fringed profiles and explain rejected widths. If the end of the bracket wins, recentre or widen within the reviewed envelope. Treat these flake stacks as diagnostics alongside the upper-edge plane.

**Required 560 and 600 nm layer contrast.** At 50× run both specimens under the same verified WB, gain, scene, power and aperture. The command starts and ends unfiltered and varies exposure across bands, with four levels, matched darks and repeat frames. Select fresh native boxes interactively from the current image. Select A, B and C plus two bare oxide boxes for the reference, or the candidate interior plus two bare oxide boxes for the isolated site. Verify sharpness at each band. If a band needs refocusing outside the stationary protocol, document and acquire it separately at a fresh verified pose. Complete both specimens for the first pair before expanding.

~~~powershell
Invoke-Dec04Spectrum -Specimen reference -Bands 560,600
# Restore white light, verify the isolated-candidate 50x pose and use fresh boxes.
Invoke-Dec04Spectrum -Specimen isolated -Bands 560,600
~~~

When matching bands pass, run these individually on the correctly identified specimen. Complete both acquisitions for each wavelength before spending time on other bands.

~~~powershell
Invoke-Dec04Spectrum -Specimen reference -Bands 540,500,440
Invoke-Dec04Spectrum -Specimen isolated -Bands 540,500,440
~~~

Compare A/C and the isolated candidate using `band-summary.csv` slope contrast, repeat uncertainty and per-channel validity. Keep setpoints, measured pre/post Z and filter markings or model numbers. Record bandwidth where known. If a spectrometer is available, check for a lamp-only reference and a lamp-plus-filter transmission run using the same geometry and dark subtraction. Otherwise keep nominal labels. These images measure band-integrated substrate-relative reflection contrast. A physical reflectance or absorptance estimate needs additional references.

**Filtered focus.** Start with 440, 540 and 600 nm once usable exposure is established for those bands. Use the same physical field, fixed camera processing, and the same reviewed center and measured Z span for the bands on each specimen. Start with the unfiltered 50× bracket above where safe. Confirm each selected filter and its recorded manual exposure before recording a new start. Keep one complete sweep per band and specimen, plus stationary repeats at the selected focus from the spectral block. If time is limited, complete one matched band on both specimens before starting the next.

~~~powershell
$specimen = Read-Host 'Verified specimen, reference or isolated'
$band = [int](Get-MondayNumbers 'Installed filter wavelength in nm' 1)[0]
$condition = Read-Host 'Record filter marking, lamp and aperture at this pose'
Invoke-Dec04Stack -Mag 50 -Specimen $specimen -Label "$band-nm" -Light $condition
~~~

Require interior peaks with five-point support in the usable channels. Compare measured Z, RGB contrast and edge-profile shape. At an endpoint, adjust the next bracket within reviewed limits. Keep fringed curves even when edge width cannot be resolved.

## Directional diffraction at 50×

Use the **same patterned cross** for every pass. Use the center cross from the optical calibration if its pattern and current mounting can be verified. If a separate chip is needed, complete the flake work before the supervised change, teach the cross again, and use that one cross throughout. Record an unclipped sensor-oriented RGB image with the entire cross, both straight sides of each arm and nearby substrate. Record filter markings, camera mode, native frame dimensions and ROI offsets, delivered exposure/gain/WB/scene, stage rotation, lamp power and aperture setting. Keep preview rotation at zero and use native camera coordinates.

1. **Repeatability and common Z reference.** At the same XY and aperture, take two forward/reverse stacks in white light, then two at **560 nm**. Use the same reviewed center and measured Z grid in each pair. A half-span of 2.4 µm with 0.20 µm steps and two RGB frames per height is a starting point for the operator to verify. Require a clear, unclipped plateau on each side and two independent edges in each camera-normal direction. Before changing the filter, revisit the original reference height. Keep the two sweeps separate. If time is short, finish the 560 nm repeat before adding another color.
2. **Change illumination direction at fixed sample orientation.** At 560 nm, if the illuminator provides a reversible, repeatable control, compare centered illumination with equal and opposite small offsets along one axis. Keep the pupil extent, exposure, gain and pose fixed, and repeat the centered condition afterward. Save pupil or aperture images if available and record which camera axis maps to the control. Check whether the odd profile component reverses under opposite offsets and returns after centering. If the illuminator has no verified directional control, leave it centered and capture its pupil image or record the aperture configuration.
3. **Separate specimen-fixed from optical asymmetry.** If the operator has an independently cleared rotary route, re-image the same cross after an approximately 90° in-plane rotation, then return to the original orientation and repeat the centered reference. A cleared approximately 45° setting is more useful if the unresolved oblique astigmatism term is the priority. Verify XY, Z and clearance after each change. Match the same physical segments after rotation. Record whether the asymmetry follows the specimen or remains tied to camera axes. A software preview rotation supplies no physical check.
4. **Spectral controls if time remains.** Repeat 600 nm, then 540 nm, with the same cross and stationary bracket and a white or 560 nm revisit at the end. Include stationary unclipped flat and dark frames at the settings used if available. A pupil image, labeled aperture position or measured filter transmission carries more diagnostic value than another unmatched sweep.

After verifying optical clearance, permissions and the measured Z approach and return, use the existing bounded stack command. Choose a native `$crossRoi` that includes the full cross and at least 20 camera pixels of substrate margin. Use a distinct `$label` for each optical condition and pass. Save the raw frame pairs and journal.

~~~powershell
# On a separately mounted patterned chip, start a fresh verified session and use Set-MondayChip cross-A.
$label = Read-Host 'Unique cross acquisition label, for example cross-560-center-pass1'
$crossRoi = @(Get-MondayNumbers 'Native cross ROI X Y width height' 4)
$condition = Read-Host 'Record the physical filter marking, lamp/aperture settings and control position'
$crossSite = New-MondayStart 50 $label @('--illumination', $condition)
# Teach this envelope once per verified mounting and rotary pose.
if (-not $crossEnvelope) {
    $crossXY = @(Get-MondayNumbers 'Reviewed cross Xmin Xmax Ymin Ymax (mm)' 4)
    $crossZ = @(Get-MondayNumbers 'Reviewed Zmin Zmax (um), including approach and return' 2)
    $crossEnvelope = "$work/cross-envelope-$label.json"
    Invoke-FFLab -m flakefinder.workflows.friday envelope $crossSite $crossEnvelope --approved-by $MondayOperator --scan-xy @crossXY --scan-z @crossZ
}
Read-MondayYes 'Type YES after reviewing the focus bracket, approach, return, clearance and exclusive control'
Invoke-FFLab -m flakefinder.workflows.friday stack $crossSite "$work/$label" --scope scan --envelope $crossEnvelope --half 2.4 --step .20 --frames 2 --full-frames --target-type cross --require-five --roi @crossRoi --approve-motion
~~~

Record the second centered pass as `cross-560-center-pass2`, and the two white-light passes as `cross-white-center-pass1` and `cross-white-center-pass2`. Clear `$crossEnvelope` after a change of mounting or rotary pose, then teach the new envelope from the verified start. The stack retains both ROI originals at each height. The full-frame companion also records the sensor context for checking crop offsets and resampling. For comparison, use the four signed camera-normal groups and preserve the coordinates of both segments in each group. Compare the direction components and eight individual fringe profiles before and after each control. Clipping, loss of a fringe bracket, and a different physical cross invalidate the comparison. An asymmetry smaller than the centered-repeat scatter is unresolved in this session. The acquisition remains useful without a pupil camera or mechanical rotation. Keep rotated controls in separate run directories for matching the physical segments at their actual angles. The standard replay below expects an approximately camera-aligned cross.

**Matched scene control.** Use the same centered white-light cross, native ROI, direction, verified XY/Z, exposure, gain and WB. Choose an exposure that is unclipped in both scenes. Record delivered processing, especially the sharpness code. If scene 80 cannot be verified, keep the scene-16 reference. Reuse an existing scene-16 repeat only when its saved metadata, ROI and measured bracket match. Run before altering the aperture or rotating the specimen.

~~~powershell
$crossLight = Read-Host 'Record white-light power, aperture and centered illumination for the matched scenes'
$sceneCross16 = Invoke-Dec04Stack -Mag 50 -Cross -Specimen cross -Scene 16 -Label cross-white-scene16 -Light $crossLight
Read-Host 'Switch to Linear scene 80 at the same verified pose; preserve exposure, gain, WB, aperture and lamp; close the camera panel' | Out-Null
$sceneCross80 = Invoke-Dec04Stack -Mag 50 -Cross -Specimen cross -Scene 80 -Label cross-white-scene80 `
    -Light $crossLight -MatchStart $sceneCross16.Start -Roi $sceneCross16.Roi
~~~

Compare plateau-normalized fringe amplitudes and shapes for all eight edges at coincident measured Z, plus raw material contrast. Use centered repeat scatter as the comparison scale. A change with camera scene implicates delivered camera processing under this control. Record optical or focus shifts separately and treat them as confounds.

Run the optical replay after the session. These commands use the forward leg of each named acquisition for a matched same-direction repeat. Keep the reverse legs as independent evidence of Z approach and reference differences.

~~~powershell
Invoke-FFLab -m flakefinder.optics.prepare $work "$work/directional-input" --optics $MondayOptics --include 'cross-'
foreach ($band in @('560', 'white')) {
    $pass1 = "cross-$band-center-pass1"
    $pass2 = "cross-$band-center-pass2"
    if ((Test-Path "$work/$pass1/stack.json") -and (Test-Path "$work/$pass2/stack.json")) {
        Invoke-FFLab -m flakefinder.optics.directional_replay $work "$work/directional-input" "$work/directional-output/$band" --band $band --reference $pass1 --repeat $pass2
    }
}
Invoke-FFLab -m flakefinder.optics.directional_figures $work "$work/directional-input" "$work/directional-output" --image-focus
if ((Test-Path "$work/cross-white-scene16/stack.json") -and (Test-Path "$work/cross-white-scene80/stack.json")) {
    Invoke-FFLab -m flakefinder.optics.directional_replay $work "$work/directional-input" "$work/directional-output/scene-control" `
        --band white --reference cross-white-scene16 --repeat cross-white-scene80
}
~~~

The [offline directional diffraction results](../../results/calibration/2026-12-03_optical_model/directional/REPORT.md) show which comparisons already improve and why a pupil or specimen-rotation control is needed.

**Independent detector check.** If another independently labelled flake is already accessible at a cleared pose, save one or two original RGB fields and the identification evidence with `Save-MondayPoint`. Include a clean substrate control and, if already nearby, one residue-rich field. Keep these out of training. Save unlabeled candidates as unknown.

## Continuation queue on the exfoliated chip

Select modules individually. Complete these before a separate cross-chip remount. The time estimates include manual setup. Each module creates a unique local run under `$work`. Use a fresh verified start after changing the specimen, objective or filter. Review the saved data before repeating a failed test.

1. **High-signal ten-filter spectrum, 25–45 min per specimen.** Start on the WSe₂ reference, then repeat on the isolated candidate if time allows. Verify the initial camera profile and filter markings. Keep the same fixed delivered gain, WB, scene, power and aperture throughout. Pick the maximum verified exposure from the SDK-supported set up to 1000 ms, and start with eight original light frames per level. The search uses the longest tested exposure with zero clipping in the registered measurement ROIs and p99 at or below 245. The journal includes full-frame pilot clipping, all retained ROI clipping and matching darks. Inspect bright features outside the ROIs if they matter to the next experiment. Compare dark-subtracted slopes and repeat uncertainty across bands. Review channels whose signal is too low, clipped or nonlinear. Use a broad, measured WB profile for a second spectral run only if the WB experiment identifies a concrete headroom or SNR gain. A comparison with different WB profiles requires acquisition of the same filter and specimen on both profiles.

   ~~~powershell
   $cap = [double](Get-MondayNumbers 'Maximum verified manual exposure in ms, up to 1000' 1)[0]
   $spectralScene = [int](Get-MondayNumbers 'Verified scene code 16 or 80' 1)[0]
   $spectralWb = @(Get-MondayNumbers 'Fixed delivered R G B WB codes' 3)
   $allBands = @(440,460,480,500,520,540,560,580,600,620)
   Invoke-Dec04Spectrum -Specimen reference -Bands $allBands -MaxMs $cap -Frames 8 -Scene $spectralScene -Wb $spectralWb -Gain 200
   # After restoring white light and verifying the isolated site, use the same settings.
   # Invoke-Dec04Spectrum -Specimen isolated -Bands $allBands -MaxMs $cap -Frames 8 -Scene $spectralScene -Wb $spectralWb -Gain 200
   ~~~

2. **Nine 20× sensor placements, 12–20 min.** Center the candidate and a nearby oxide patch. Use the original detector-compatible scene-16 profile, then repeat under the qualified Linear profile only if useful. Review the 3×3 positioning plan and keep focus and camera settings fixed. It includes a repeated center to measure drift. Compare RGB contrast, detected area, squared classifier distance and mask intersection-over-union after registration. Use center-repeat scatter to judge position dependence. Keep unregistered and missed observations in the output, and repeat only the affected positions when a new cleared run is justified.

   ~~~powershell
   Invoke-Dec04Placements -Detector $detector20 -Profile $profile20 -Light $detectorLight
   ~~~

3. **Matched integration and 128-frame baseline, 5–10 min.** Set an unclipped short exposure such that four times that exposure also stays unclipped. Keep gain, WB, scene and the small textured region fixed. Retain the 128-frame sequence at the short exposure if about 2.4 GB each of RAM and local disk are available. The burst queues TIFF writes until after capture so they do not enter the measured frame spacing. Compare contrast and temporal CNR in the candidate and nearby oxide, noise, delivered integration, clipping and drift. If the long exposure clips, lower both exposures and rerun. Use the matched darks in the separate response test when interpreting background offsets.

   ~~~powershell
   $shortMs = [double](Get-MondayNumbers 'Verified short exposure in ms, with 4x exposure unclipped' 1)[0]
   Invoke-Dec04ExposureAveraging -Mag 50 -ShortMs $shortMs -Average 4 -Baseline128
   ~~~

4. **Matched scene-16 and scene-80 candidate regions, 8–15 min per pair.** Revisit the same native 20× field and use each scene's independently validated flat field. Use the same exposure, WB, gain and optics if both profiles support them. If profiles differ, record the comparison as a combined profile change. Use identical frozen scoring, registered candidate and oxide ROIs, masks, misses and rejected observations. Repeat on a second small labelled flake or clean control if available. Scene 80 is a detector transfer test. Keep its threshold and training data frozen.

   ~~~powershell
   Invoke-Dec04ScenePair -Detector $detector20 -Profile16 $profile20 -Profile80 $linear20
   ~~~

5. **Registered 0.50 × 0.50 mm multispectral region at 50×, 15–30 min.** Center on the isolated candidate. Record the center in the active 50× stage convention once. Use white, 560 and 600 nm in that order. Add 500 nm if useful. Keep coordinates, scene, gain and WB fixed. Set the verified exposure per band and record the actual filter and optics. Verify center and two opposite sides against the predicted focus under each filter. Skip a band if focus is outside tolerance and no qualified local focus model is available. Review every bounded route. Keep raw tiles and export registered maps offline. Compare contours at overlaps and band-to-white registration before comparing pixel-level contrast.

   ~~~powershell
   $center50 = @(Get-MondayNumbers 'Verified native 50x region center X Y mm' 2)
   $mapScene = [int](Get-MondayNumbers 'Verified scene code 16 or 80' 1)[0]
   $mapBand = Read-Host 'Installed filter, white, 560nm, 600nm or 500nm'
   $mapOptics = Read-Host 'Filter marking, lamp and aperture, and selected exposure for this band'
   Invoke-Dec04Region -Mag 50 -Center $center50 -Filter $mapBand -Condition $mapOptics -Scene $mapScene
   ~~~

6. **100× imaging and stack, 10–20 min.** At a cleared 100× approach, verify objective identity, physical clearance at the candidate and the complete Z path. The observation saves one full RGB frame. Start with ±1 µm and 0.10 µm steps only if reviewed, then inspect both sides of focus and compare contrast with 50×. If there is no verified transfer or clearance, keep the 50× result. A nominal working distance cannot establish clearance.

   ~~~powershell
   $focus100 = Invoke-Dec04Stack -Mag 100
   ~~~

## Closeout for the next analyst

Write a short report under `$work` with run paths and a pass, fail or unresolved result per test. Save the four side lengths and plane residuals, marked before/after seam crops, timing and smear counts, 50× validation statistics and ROI boxes, actual RGB/settings logs, and the next open question. Record any mismatch between the intended and delivered camera settings. Preserve source files. Keep any large OME-TIFF export in the data directory and use the canonical filename after verification.

Use the existing compact external handoff format once acquisitions finish. Keep `REPORT.md`, `RESULTS.csv`, `ACQUISITIONS.csv`, `analysis.json` and `figures.pdf` individually accessible. Include a small set of original RGB crops showing candidate successes and failures, matched darks where useful and representative in/out-of-focus images. Preserve the frozen pre-acquisition candidate packet separately from the new results.

References from the previous work include the [December 2 experiments](../../results/calibration/2026-12-02_offline_analysis/external_handoff/REPORT.md), [specific follow-up evidence](../../results/calibration/2026-12-02_offline_analysis/followup_handoff/REPORT.md) and [December 3 optical model validation](../../results/calibration/2026-12-03_optical_model/REPORT.md).
