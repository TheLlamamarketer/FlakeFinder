# Microscope operation and data layout

For the December 15–18 winter campaign, use the [operator command file](lab/2026-12-15_OPERATOR_COMMANDS.md) and [evidence inventory](lab/2026-12-15_INVENTORY.md).

## Storage by workstation

| Workstation | Role | Storage |
|---|---|---|
| **Hematite**, the home computer | Review and replay copied lab sessions, run scientific analysis and retain larger datasets and references. | `history` points at the date-organized `FlakeFinder Data` collection. `data` is a separate writable root for analysis products. `archive` and `reference` hold the preserved repository snapshot and vendor files. |
| **BOLOTIN18**, the microscope computer | Acquire original frames and journals, review run status and do the checks needed during the experiment. | Set `data` to a writable lab-local volume with enough free space for the planned run. Use `history` for any lab-local collections you need to replay. Keep the working calibration and references needed for acquisition. |

Configure and verify `.local/workspace.json` separately on each computer. For a shared checkout, use `.local/workspace.<hostname>.json` with the lowercase hostname. This file takes precedence over the generic file on that host. Set `FLAKEFINDER_CONFIG` to select an explicit configuration file. The example uses checkout-relative sibling folders. Relative paths resolve against the configuration file's directory. `FLAKEFINDER_DATA`, `FLAKEFINDER_HISTORY`, `FLAKEFINDER_ARCHIVE` and `FLAKEFINDER_REFERENCE` override the corresponding roots. Run `ff.cmd doctor` on that computer and check the host and resolved paths before writing a run. Use the lab-local acquisition volume when a command asks for an explicit output path. Restart the idle service after changing its configuration.

After acquisition, copy the completed run and its journals, frame files and calibration dependencies to the date-organized collection on Hematite. Verify the copy while the lab originals are available. Each workstation has its own service database and each `data` root has its own `sessions.sqlite3`. Switching roots does not migrate sessions. `.local/scratch/` holds temporary outputs and `.local/transfer.json` tracks the home computer's measured transfers. [Repository and archive layout](repository_layout.md)

On Hematite, use `START HERE.html` or open a date's physical collections in Explorer. Filter the index across dates by scene, objective, aperture and band. Use the archive organizer on the verified copy of a completed session. It removes transport wrappers, groups related research and retains the original acquisition addresses in the path map. See [browsing and maintaining the archive](history_archive.md).

## Flat-field correction

Both live viewers resolve the calibration for each delivered preview using the latest fresh optical readback. Set `FLAKEFINDER_VIEW_BAND` for a fixed, verified illumination setup or pass `view --view-band broadband` for a confirmed unfiltered session. For a filter, supply the wavelength and `--view-filter-placement` (or `FLAKEFINDER_VIEW_FILTER_PLACEMENT`). Update the declaration and restart the viewer whenever a manually fitted filter changes. The camera cannot confirm it. Start a new viewer session after installing profiles. The viewer uses its existing stage monitor. Without fresh readback or a validated match it shows the native frame with the reason in the status line.

The status `applied` means gain was applied in sensor coordinates before the preview color preset. Snapshots retain the original PNG and record the preview status. A matching calibration also produces an 8-bit RGB copy in `flatfield-display/` with the gain digest. Focus, saturation and white balance checks use the original sensor values. A paused frame keeps its original calibration. Display-only rounding uses a fixed spatial threshold to prevent contour rings, independent of objective and exposure.

Save native frames and use the calibrated gain in sensor coordinates for every quantitative image measurement. The resolver is shared by campaign exports, spectra, layer analysis, stationary samples, bursts, and scan and focus archive previews. It looks under the configured `reference/flatfields` directory. Set `FLAKEFINDER_FLATFIELDS` to use a different local calibration directory. Give each qualified calibration a subdirectory containing its `profile.json` and gain file. WSe₂ layer profiles retain the gain checksum used in training so holdout and mosaic scoring use the same calibration.

The existing `qualify-flatfield` command in `flakefinder.analysis.dec04_followup` packages maps after independent overlap validation. To make a validated map eligible for automatic use, record the same `optics` object and `band` in the fit and validation manifests. The optical object contains the measured `observation_mode`, `aperture_mm` and `cassette_position`. Use `broadband` or the physical band label such as `560nm`. Filtered profiles also require the recorded `filter_placement`. Record an `exposure_range_us` only if gain-map transfer across that range was checked. The default matches the recorded exposure exactly along with the camera profile and optical setup.

Without a matching map, acquisition and analysis continue using native pixels and record the missing calibration. Clipping and camera and motion diagnostics use native pixels. Matching profiles use floating-point gain correction and bursts include corrected means and variances alongside the native statistics.

To derive intensities from an individual saved frame, use `python -m flakefinder.workflows.flatfield_profiles measure IMAGE JOURNAL OUTPUT.npz` with its acquisition journal. Add `--native-roi X Y W H` for a crop whose sensor coordinates were recorded separately. The output contains intensities, the native clipping mask and the calibration status.

## Start a session and register a mounting

1. Run `ff.ps1 doctor` to inspect the Python environment and destination paths. On the microscope, `ff.ps1 optics-status` requests a read-only accessory survey and `ff.ps1 tango-status` records controller identity, axis units, state and native position. Read the stored results.
2. Run `$session = .\ff.ps1 session-new --note "operator's session description"`. The identifier persists in the local sessions database.
3. On the microscope, use `ff.ps1 manual` for the established stage, objective, camera and focus controls within the approved bounds. Close the manual control window before acquiring a workflow reservation.
4. Use `ff.ps1 point --help` for stationary acquisition of a labeled feature and measured pose. Select an existing physical chip ID for a remount and give this placement a new mounting ID.
5. Register the pose using `.\ff.ps1 register $session $chip $mount $support --point $pointDirectory`. The point journal must name the same mounting. Alternatively use `--xy-mm X Y` for approximate manual registration. Optional substrate and material labels describe the physical chip.
6. Inspect `.\ff.ps1 session-show $session` for mounting geometry, surface evidence and the last recorded update. Prefix an experiment with `--session $session` to attach its journal and output references. For example, run `.\ff.ps1 --session $session optics-status` or `.\ff.ps1 --session $session capture`. Earlier optics readings are labeled as historical. The `capture --session` spelling also works.

## Boundaries and focus

For a 50× brightfield research mosaic, teach focus with the manual viewer and save the native XY and Z readbacks in a JSON survey. Use `method: "perimeter"` with `points` covering `left`, `right`, `top`, and `bottom`. Each point records `side`, `xy_mm`, and `z_um`. For the assisted remount method, use `method: "anchored"`, an `anchor` with `xy_mm`, `z_um`, and `sigma_um` from the local focus bracket, and at least three spatially separated `points` with `xy_mm` and `z_um`. Record `stage_rotation_deg` and the corresponding `stage_rotation_unit_code` from the Tango readback, and reuse the verified 50× motion interval as `z_bounds_um`. The taught positions determine XY coverage automatically.

Register the survey with `.\ff.ps1 research-init flake-chip --campaign CAMPAIGN --manual-survey survey.json`. This reads the survey and registers the plane without contacting the microscope. Use `--remount` for a new survey of a remounted chip. Verify the frozen plane at a separate, recognizable interior focus site with `.\ff.ps1 research-acquire surface-verify SITE --campaign CAMPAIGN --mount flake-chip` before requesting `research-mosaic`. Use `cross-chip` for the cross specimen. `research-init --automatic` runs the separate edge-selection benchmark.

Register reusable substrate JSON with `substrate-profile PROFILE.json`, then pass its ID to `register --substrate-profile ID`. The JSON uses `schema_version: 1` and requires `id` and `base_material`. Optional fields include oxide material, oxide thickness and its uncertainty in nanometres, surface treatment, fabrication notes, optical model references and default imaging profiles.

A bidirectional `stack` with a reviewed mount-, objective-, and rotation-specific `--envelope` automatically evaluates one extra acquisition. It can extend toward a shared boundary maximum by at most three original steps and stays inside the approved Z limits. With `--refine`, it can use that same budget for a representable finer grid around two already bracketed peaks. Ambiguous, flat, or multi-peak curves stop for review. The initial stack, `adaptive-focus.json`, and any follow-up stack are retained separately. Hardware failures stop the workflow.

Run `session-check MOUNT OBSERVATION` to compare a supplied recorded pose with the latest qualified surface. The command separately reports an unmeasured surface, mismatched mounting or optical profile, or XY outside the calibrated hull. A compatible observation supports an interpolated height in the recorded profile. Live commands validate travel limits and readbacks before moving. Starting a live command runs it directly once its inputs and instrument checks pass. The observer still pauses for physical setup changes, such as a filter swap.

The launcher also exposes `focus-stack`, `cross-map`, `surface-survey` and `camera-rate` through the attended service. Run `cross-map-plan` or `surface-survey-plan` offline to review a saved plan.

For a prepared optics calibration and marked edge images, run `.\ff.ps1 boundary $mount $points $optics --objective 5`. The analyzer checks the mounting, objective, optical profile and rotary pose. Two sufficiently separated marks per side support corner inference. Partial geometry remains visible in session status.

Use `chip-init-plan MOUNT OVERVIEW OUTPUT` for a registered approximate mounting and a completed saved overview. It calculates the footprint, groups primary and reserve perimeter candidates, and can propose interior crosses from a supplied template. Review `targets.png` and `initialization-plan.json` before using any candidate. The plan carries no motion approval.

Small mosaics now check and use corroborated image overlaps automatically during normal rendering. The layout records alignment evidence and identifies stage placement when matches are insufficient. Use `mosaic-repair --help` to reprocess a standalone saved grid. [7 December replay](lab/reports/2026-12-07_OFFLINE_REVIEW.md)

Use `edge-candidates OVERVIEW OUTPUT` to find perimeter candidates in a saved coarse overview. It reuses the measured image-to-stage transform and records whether the boundary came from the image fit or operator-confirmed corners. Review the output before using its edge targets. `objective-calibration`, `motion-envelope`, `raster-plan` and `route-plan` expose the existing preparation commands through the same launcher.

`ff.ps1 stack --help` exposes the established single-site stack protocol. It checks the observed point, motion envelope, objective and measured pose. The stack selects its acquisition timing from the objective, delivered camera settings and requested Z step. The qualified 50× setup uses the continuous two-frame acquisition. Other profiles use their required settling and frame checks. For two-frame heights, it saves the pixel average and records both source frame identifiers.

For the measured 50× two-frame speed, the exact settings behind it and the separate raster timing, see [Current acquisition performance](performance/README.md).

`ff.ps1 surface MOUNT LAYOUT.json` evaluates completed stacks offline. The layout fields are `mounting_id`, a prespecified `max_holdout_error_um`, and `sites`. Each site provides `role` (`edge` or `interior`) and `stack` (the path to its acquisition journal relative to the layout). Mark roles from physical feature identity before fitting. Alternatively, `ff.cmd surface MOUNT --evidence-dir ROOT --max-holdout-error-um TOLERANCE` reads `edge/SITE/stack.json` and `interior/SITE/stack.json` and records its generated layout. Put a run in a role directory only after identifying the physical feature. A completed stack with a rejected focus fit is recorded individually. A corrupt, incomplete, duplicate, or incompatible acquisition stops the fit for review. At least four distinct inlier perimeter positions and acceptable conditional prediction uncertainty are required for an edge-only estimate. A surface with an independent, strictly in-hull interior check within the prespecified tolerance can be marked interior-verified. A provisional estimate grants no compatible-observation prediction. The result stores source hashes, rejected measurements, residuals, inlier hull area, uncertainty and holdout checks. Session status reports the result for that recorded mounting and profile. Live clearance, pose and plan approval remain prerequisites for motion.

## Camera scene for quantitative acquisition

FlakeFinder accepts manual DS-Fi3 exposures from **0.1 ms through 30 s**. The manual viewer, `camera-series exposure --ms`, `camera-rate --ms` and `spectra --maximize-ms` take milliseconds. `capture --exposure-us` takes microseconds, so enter `30000000` for 30 s. The camera layer uses the delivered exposure to budget acquisition, and checks delivered metadata after a manual exposure request. A fresh acquisition at 30 s can take several minutes because it clears earlier integrations. Motion workflows still require the exposure in their measured profile or approved plan. [Nikon DS-Fi3 specifications](https://www.microscope.healthcare.nikon.com/products/cameras/ds-fi3/specifications)

`capture`, `camera-series`, `spectra` and `flatfield` select **Linear (scene code 80)** directly through DSCam when needed and verify it in a fresh delivered frame. FlakeFinder checks for changes to other recorded camera settings when applying the preset. If the scene fails to change or the preset alters the acquisition settings, the workflow stops before saving the measurement. Use `ff.cmd manual` to review the resulting settings before repeating.

For a deliberate SDK preset comparison, pass `--expect-scene wafer-ic` to `capture` or `camera-series`, or `--expect-scene 16` to `spectra` or `flatfield`. Use `capture --expect-scene current` for a diagnostic image whose scene may be unknown. Focus and raster workflows keep their recorded profiles and check for mismatches where they consume an observation or approved plan. Acquire a new matching Linear observation and calibration before using a Linear focus or raster plan.

Linear is the default for quantitative sensor response. Validate each intended optical profile with matched darks, repeat measurements at multiple unclipped exposures and residuals over the working interval. Record any clipping and keep illumination, gain, white balance and aperture fixed during the comparison. Calibrated reflectance, focus height and material thickness each need their own evidence. [Recorded camera response](scientific_evidence.md#camera-response-focus-and-spectral-contrast)

The Qt manual viewer starts with the **WSe₂ on 90 nm oxide** preview color based on the December 11 8.5 mm display. Use **Native camera RGB** in the Preview panel to see the camera output directly. This display adjustment leaves camera settings and saved image pixels intact.

## Run and observe experiments

| Command | Operation |
|---|---|
| `capture` | Fresh native image or stationary burst |
| `manual` | Existing interactive Qt/OpenCV viewer and qualified controls |
| `view` | Observe or reconnect to a service-managed workflow |
| `view --saved [PATH]` | Browse the configured history or open a saved measurement folder, image or journal |
| `optics-status`, `tango-status` | Save available Nikon accessory and Tango controller readbacks |
| `aperture MM` | Set and verify the epi aperture within Nikon readback limits at the attended 50x brightfield setup |
| `point`, `stack` | Mounted feature and local focus measurements |
| `camera-series` | Native camera exposure, gain, WB, stability and noise measurements |
| `spectra`, `flatfield` | Operator-confirmed filter sequence or manually positioned grid |
| `route`, `raster` | Existing prepared survey/revisit or predicted-raster plan |
| `service-status`, `service-stop` | Inspect the local owner or stop it while idle |

Pass `--help` to the chosen command for its required inputs. The camera and stage checks in the original workflows remain in effect. New raster plans select coordinated XY/Z acquisition where the objective, exposure and route qualify. Select `--unattended` for plans intended to proceed through the attended pilot to unattended acquisition. The service serializes live requests on the lab host. Commands and status use a local SQLite database. A spawned hardware worker inherits the reservation. Closing the observer leaves the service running. A missing observer requests a pause at the next instrumented checkpoint. The observer keeps its controls in a fixed toolbar. Continuous camera paths display a live preview, and stationary or sampled paths show the most recent acquired frame and its age. The viewer reports workflow phase and measured stage readbacks independently of the preview, including while images are being archived or a mosaic is being registered.

New area raster plans and research mosaics save one rounded pair mean per tile as **ZSTD level 5 TIFF with horizontal prediction**. They average pairs with matching manual camera settings that pass the stationary-pair screen and have at most 0.2% ceiling pixels per channel. If a pair fails these checks, both original frames are saved with the reason in the tile journal. Pair means embed both source camera records. Use `--tiff-level 1` when creating a `raster-plan` or running `research-mosaic` for faster encoding, or `--keep-frames` to save both original frames. Existing plans retain their recorded storage behavior. Standalone `capture` also defaults to ZSTD level 5 TIFF and saves each frame separately. It accepts `--tiff-level 1` or an explicit `--archive-png` for the older verified PNG output. [Codec benchmark](lab/reports/2026-12-11_STORAGE_BENCHMARK.md)

Pause and Stop run acknowledge the request while the workflow finishes its current operation and reaches a checkpoint. During an accepted capture resume the software starts a new numbered segment and records its settings. When a motion workflow requires fresh pose verification after a pause, the observer directs you to stop the paused run and start again from a reviewed pose. A software stop is a scheduling action. Use the instrument controls if physical motion continues. Operator prompts for filters or flat-field positions appear in the observer.

Use **Review saved files** in the observer to open the run directory independently of the live preview. For a workflow with a separate output path, open that path in the saved-data viewer. The same viewer can browse an archived session on a configured analysis computer. [Saved-data quickstart](quickstart.md#open-saved-measurements)

The primary launcher can also be used as `ff.cmd` on Windows with restricted PowerShell script execution. Set `FLAKEFINDER_PYTHON` to the lab interpreter if required.

Use the application commands above for live operation. Some specialist diagnostics open separate worker processes and use their own viewers or console protocols. Finish the active job and use `service-stop` before using those procedures. The current service, GUI integration and pause behavior require attended qualification on BOLOTIN18. [Hardware qualification](hardware_capabilities.md)
