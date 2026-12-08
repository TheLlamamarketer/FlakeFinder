# FlakeFinder PowerShell command reference

Reviewed against the checkout on 8 December 2026. This page covers every command exposed by the FlakeFinder launcher, the functions and alias defined by the PowerShell lab scripts, and the module commands used for common offline reviews. For a first run, see the [quickstart](quickstart.md). For clearance, motion approval, and acquisition procedures, see [microscope operation](operation.md).

## Run the commands

Open PowerShell in the checkout. Both launchers use the checkout as their working directory, so prefer absolute paths for data outside it. Both use `FLAKEFINDER_PYTHON` when set and otherwise invoke `py -3`. Use `ff.cmd` if PowerShell script execution is restricted. Direct `python -m flakefinder` calls use the Python selected by your current shell.

~~~powershell
.\ff.cmd --help
.\ff.cmd doctor
.\ff.cmd stack --help
.\ff.ps1 raster --help
~~~

Replace capitalized arguments such as `POINT_DIR` and `OUTPUT_DIR` with actual paths. Put paths with spaces in quotes. `X Y W H` denotes a rectangle in original camera pixels, measured from the top left. The acquisition workflows take XY in stage millimetres and Z in micrometres unless the command specifies different units. Rotary values must use the recorded Tango unit code. Some lab journals call a field `stage_rotation_deg` even when its unit code identifies native rotary units.

On **Hematite**, use saved-data commands with the copied sessions, and send new analysis products to a writable analysis folder. On **BOLOTIN18**, send acquisitions to the configured lab-local data volume. `doctor` prints the four resolved roots. `FLAKEFINDER_CONFIG` can select a config file, and `FLAKEFINDER_DATA`, `FLAKEFINDER_HISTORY`, `FLAKEFINDER_ARCHIVE` and `FLAKEFINDER_REFERENCE` override individual paths. A lab helper that asks for an explicit output uses that path.

## Environment, viewer, and service

| Command | What it does |
|---|---|
| `doctor` | Prints the host, Python executable details, configured data roots and module availability. Use it on either PC. |
| `methods` | Prints the repository's recorded scientific method selections and evidence references as JSON. |
| `view --saved [PATH]` | Opens the offline viewer on the configured history or a specified folder, image or journal. It reads in place. |
| `view` | Opens the observer for the local service. Shows active experiment state, previews when available, operator prompts and saved files. |
| `manual [OPTIONS]` | Opens the BOLOTIN18 interactive camera viewer. It can save original PNG snapshots and use a selected focus ROI. `--xyz` requests stage readback. `--allow-jog` needs approved `--xy-bounds` or `--z-bounds`. Objective control and rotary options use the Qt backend. Close the manual viewer before submitting a separate experiment. |
| `serve` | Runs the local BOLOTIN18 instrument owner. It accepts and serializes hardware requests from FlakeFinder. Normal live commands can start the owner when needed. |
| `service-status` | Prints the status of the local service and current workflow. |
| `service-stop` | Stops the local instrument owner when idle. Use the observer's controls for an active workflow. |

An observer pause or cancel is applied at workflow checkpoints. A run can still be waiting on an in-progress controller operation. Use the physical instrument controls if motion needs an immediate stop.

## Sessions, chip geometry, and focus evidence

These commands read or update local records without driving the instrument. A session, physical chip and mounting are separate identities. Use a fresh mounting ID when placing a chip again.

| Command | Inputs and outputs |
|---|---|
| `session-new [--note TEXT]` | Creates a session in the local sessions database and prints its ID. Capture the ID with `$session = (.\ff.cmd session-new --note "Session note").Trim()`. |
| `register SESSION CHIP MOUNT SUPPORT --point POINT_DIR` | Registers a chip placement and its support or holder ID, using XY from an observation that names the same mount. Use `--xy-mm X Y` for approximate manually recorded coordinates. Optional `--substrate`, `--material` and `--substrate-profile ID` link sample details. Prints the recorded session as JSON. |
| `substrate-profile PROFILE.json` | Registers a versioned substrate description with its ID, base material and any supplied oxide parameters. Prints the registered record. |
| `session-show SESSION` | Prints the recorded chips, mountings, geometry and surface evidence for a session. |
| `session-check MOUNT OBSERVATION` | Checks a saved observation against the latest qualified surface for that mounting. Reports profile or mounting mismatches, coverage limits, or a predicted Z for a compatible in-hull observation. |
| `boundary MOUNT POINTS_DIR OBJECTIVES.json --objective N` | Uses marked edge observations and matching optics to measure chip sides. Two suitably separated marks per side support corner inference. Updates the mounting's boundary evidence. |
| `chip-init-plan MOUNT OVERVIEW_DIR OUTPUT_DIR` | Uses a completed overview from that registered mounting to estimate the outline and rank perimeter positions using multichannel image evidence. `--edge-reserves 1..3` controls reserves and `--template PNG` adds interior cross candidates. Writes `initialization-plan.json`, `targets.json` and a review image. The output is advisory. |
| `surface MOUNT LAYOUT.json` | Fits the perimeter surface and evaluates independent interior stacks named by the layout. Alternatively pass `--evidence-dir DIR --max-holdout-error-um TOLERANCE` for an organized `edge/` and `interior/` tree. Records the qualification, rejected sites, residuals and validated coverage in the session database. |

To attach a live workflow to a session, put `--session $session` before the command. `capture --session $session` also works. A capture attached to a session uses session-managed storage. Use a standalone `capture --output DIR` for an explicit new capture destination.

## Plan before acquiring

| Command | Inputs and outputs |
|---|---|
| `motion-envelope POINT_DIR ENVELOPE.json --approved-by NAME` | Records reviewed limits for the observed mount, objective and rotation. Supply `--local-xy XMIN XMAX YMIN YMAX --local-z ZMIN ZMAX`, `--scan-xy ... --scan-z ...`, or both scopes. Writes a new envelope. The operator supplies the cleared limits. |
| `objective-calibration OBSERVATIONS_DIR OUTPUT_DIR --magnifications 5 20 50` | Fits image-to-stage matrices, objective offsets and focus evidence from saved same-feature observations and stacks. Include 50× as the reference. Writes `objectives.json` and review figures. |
| `edge-candidates OVERVIEW_DIR OUTPUT_DIR` | Detects chip sides and edge sites in a saved coarse raster. `--confirm-corners` opens the interactive image for manual corner confirmation. `--template PNG` adds cross matching. Writes `targets.json` and the plotted targets. |
| `raster-plan START_POINT_DIR OBJECTIVES.json PLANE.json PLAN.json` | Builds a TIFF-first raster or target list with predicted Z from the measured pose, objective geometry and mounting surface. Supply the reviewed envelope and exactly one area or target input, such as `--rect XMIN XMAX YMIN YMAX`, `--polygon FILE`, `--points DIR ...` or `--candidates FILE`. Options include `--focus-half` for local checks, `--overlap` and `--unattended` to prepare for an attended pilot. |
| `route-plan START_DIR OBJECTIVES.json FOCUS_DATA TEMPLATE.png PLAN.json` | Writes a predicted-Z survey or candidate-revisit plan. Supply `--model`, `--pitch` and reviewed XY/Z limits or an envelope. Use `--tile X Y` for survey targets or `--survey RUN_DIR` with optional `--ids` for selected revisits. |
| `cross-map-plan RECIPE.json` | Reads a cross-grid recipe and prints the proposed cells and acquisition settings. Optional `--stride N` previews a coarser subset. |
| `surface-survey-plan PLAN.json` | Loads and checks an existing surface-survey recipe, including taught sites and planned geometry, then prints the route preview. |

Raster plans have separate offline tools to show the route and obtain the approval code, estimate storage, and estimate how many remaining tiles fit the time window.

~~~powershell
python -m flakefinder.workflows.predicted_raster show "PLAN.json"
python -m flakefinder.workflows.predicted_raster storage "PLAN.json" "OUTPUT_PARENT"
python -m flakefinder.workflows.predicted_raster budget "RASTER_RUN_DIR" --minutes 30
~~~

## Acquire on BOLOTIN18

| Command | What it does and what to inspect |
|---|---|
| `optics-status` | Reads installed Nikon accessory properties and writes `optics.json`. The broad survey has a recorded native-access failure in one lab run. Stationary points can supply targeted aperture, mode and cassette readback for imaging profiles. |
| `optics-compare BEFORE.json AFTER.json [--restored RESTORED.json]` | Compares saved Nikon survey readbacks offline and prints differences as JSON. |
| `tango-status [--port COM7] [--baud 9600]` | Reads Tango identity, axis units, controller state and native positions. Saves `tango-status.json`. |
| `aperture [MM]` | Sets and verifies the Nikon epi aperture at the attended 50× brightfield setup. Default opening is 2.0 mm. Uses the controller's allowed range. |
| `illumination bf\|df --point POINT_DIR --envelope ENVELOPE.json --confirm-bd-and-clearance` | Applies the demonstrated preset on the mounted 100× BD objective, slot 5. Checks the recorded pose, interlock, preset, cassette and aperture and writes `illumination.json`. Record a fresh point after the change. |
| `capture [--frames N] [--exposure-us US] [--output DIR]` | Takes a fresh stationary native RGB frame or burst. Default is one frame and Linear scene code 80. When requested, manual exposure must match delivered metadata. Saves numbered images and JSON sidecars. `--raw` adds the complete SDK buffer, and `--expect-scene current` preserves the currently selected scene for diagnostic capture. |
| `point N OUTPUT_DIR --mounting ID --feature NAME --illumination TEXT --exclusive` | Records a stationary image and measured XYZ/R, objective and delivered camera profile in `observation.png` and `observation.json`. `--pixel X Y` marks a feature, `--box X Y W H` saves a template, and `--template PNG` locates a matching cross. These options are alternatives. `--exposure-us` or `--exposure-from` optionally changes and verifies exposure. |
| `stack POINT_DIR OUTPUT_DIR --half UM --step UM --envelope ENVELOPE.json --approve-motion` | Runs a verified Z bracket at the recorded XY. Default is a bidirectional stack with two frames averaged per height and source frame IDs recorded. Timing switches to stationary capture when continuous measurement does not qualify. A reviewed envelope allows one bounded adaptive follow-up. `--surface-seed` requires a compatible verified in-hull prediction. Inspect `stack.json`, `measurements.csv`, the saved ROI or full frames, and `adaptive-focus.json` for acceptance. |
| `focus-stack --half-range UM --step UM --allow-motion` | Bounded standalone Z sweep with measured initial pose and camera data. Alternatively use `--start-z UM --end-z UM`. `--z-min` and `--z-max` specify cleared endpoints, and `--roi` explicitly selects the native focus crop. Writes a local stack run under `--output-root` when supplied. |
| `cross-map RECIPE.json --approve-motion` | Visits a reviewed cross grid, centers targets, measures focus height and writes site journals, focus products and mosaic evidence. `--stride` acquires a subset. |
| `surface-survey PLAN.json --approve-motion` | Executes the reviewed surface route from the prepared recipe, saving focus evidence, holdout comparisons and reports under its run directory. |
| `raster PLAN.json OUTPUT_DIR --approve CODE` | Executes the approved plan, saves tile pairs and measured poses in `run.json`, and renders regular mosaic products after a complete run with at least four tiles. `--pilot N` limits an attended pilot and `--preview` shows acquisition. `--resume` uses the same plan and a verified last committed pose. |
| `route PLAN.json OUTPUT_DIR --approve-motion` | Runs an approved predicted-Z survey or revisit with measured pose and profile checks. Writes visited-site images, focus evidence and results to the run folder. |
| `camera-rate [--ms MS ...] [--seconds N] [--output-root DIR]` | Measures delivered frame cadence at each manual exposure. Writes `rate.json` with rate, interval statistics and skipped frame numbers. Attempts to restore the starting exposure. |
| `camera-series MODE --objective N --output-root DIR --confirm-exclusive-control` | Runs a stationary quantitative camera measurement and writes native frame files plus `results.json`. Choose the mode below and use its help for required choices, exposure settings and ROIs. |
| `spectra --output-root DIR --pose X Y Z R --illumination TEXT --confirm-exclusive-control` | Runs an operator-guided filter sequence at 50×. The operator switches filters and blocks or restores illumination at the prompts. Light, dark and return measurements support relative band contrast against bare substrate. Writes `run.json`, individual burst metadata and `band-summary.csv`. |
| `flatfield GRID.json OUTPUT_DIR --mounting ID --illumination TEXT --region NAME --exclusive` | Captures a stationary field at each manually positioned dither site. Checks the camera profile and recorded positions and saves frames and `manifest.json` for later gain fitting and independent validation. |

### Camera-series modes

| Mode | Measurement |
|---|---|
| `exposure --ms MS ...` | Exposure ladder with delivered-frame checks and an exposure-response fit over usable unclipped settings. |
| `gain --codes CODE ...` | Fixed-scene gain sweep with delivered metadata and statistics per setting. |
| `white-balance --rb RED BLUE` | Measures the effect of red and blue WB choices separately. Alternatively use the `--red-codes` and `--blue-codes` sweeps. |
| `one-push` | Measures the camera's one-push white-balance result against its baseline. |
| `stability` | Records streaming stability for a frame count or duration. `--save-every` controls retained images and `--reopen` checks camera settings after reopening. |
| `noise-burst --stats-roi X Y W H` | Captures consecutive frames of a uniform patch for stationary noise analysis. Keep the patch and illumination stable. |
| `dark` | Measures a manually blocked light path, including per-tile RGB statistics. |
| `flat` | Measures an illuminated substrate or flat reference and reports spatial RGB variation. |

### Background PNG archival

`capture`, `stack`, `focus-stack` and TIFF-based `raster` runs write TIFFs first and queue lossless PNG encoding while acquisition continues. At successful closeout, FlakeFinder verifies the PNG against the original TIFF, updates image references and removes verified temporary TIFFs. Incomplete acquisitions keep their TIFFs, even if a background PNG copy already exists. Use `--no-archive-png` on these four commands to retain TIFFs deliberately. TIFF-based raster storage preflight accounts for space during conversion.

## Review and export saved data

| Command | Inputs and outputs |
|---|---|
| `catalogue OUTPUT.csv [--root DIR]` | Indexes saved acquisition journals to a CSV. Defaults to the configured history. Includes available camera, optics and run metadata. |
| `review-friday OUTPUT.json [--root DIR]` | Replays the **4 December** archive using saved evidence, writing a new review JSON outside the source dataset. |
| `mosaic-repair LAYOUT.json MATRIX.json OUTPUT_DIR` | Rebuilds a saved 4–16 tile grid using overlap matches and held-out alignment checks. `--nominal-scale` is for an explicitly documented calibration scale factor, such as the December 7 5× seed used at 50×. |
| `compact-images DIR` | Recursively lists how many TIFFs are present and their total size. |
| `compact-images DIR --apply --jobs N` | Writes reversible PNGs in parallel, changes operational journals to point to them, retains original journal versions and checksums, and removes only verified TIFFs. |
| `compact-images DIR --keep-tiff --jobs N` | Makes verified PNG copies while keeping the original TIFFs and journal references. |
| `compact-images DIR --verify` | Reconstructs TIFFs in memory and checks their original byte hashes. |
| `compact-images DIR --restore NEW_DIR` | Reconstructs the original TIFFs in a separate directory. |

Common specialist module calls below use saved data. They are entered in PowerShell through Python, rather than as standalone PowerShell functions.

| Call | What it does |
|---|---|
| `python -m flakefinder.analysis.dec07_session OUTPUT_DIR [--root DEC07_DIR]` | Replays the 7 December angular, aperture, BF/DF, layer-color and candidate analyses. Exports SVG/PNG figures plus numeric JSON and fitted angular coefficients. |
| `python -m flakefinder.detection.region_layer_map --output OUTPUT_DIR` | Runs the region classifier on the labeled WSe₂ reference. A `--target` needs `--um-per-pixel`. Add a matched `--optical-profile` and `--target-optics` for a comparison against recorded settings. |
| `python -m flakefinder.analysis.monday_products raster RUN_DIR OUTPUT_DIR` | Builds a registered mosaic from a saved raster, with geometry and tile references. `--native-tiles` or `--full-png` exports at native mosaic sampling. |
| `python -m flakefinder.workflows.recover_map report RUN_DIR` | Rebuilds cross-grid review products from a saved acquisition. The `tiles` subcommand exports a stitched raster as native tiles, and `compare REFERENCE OTHER OUTPUT.csv` compares accepted cells on the same recorded grid across different objectives. |
| `python -m flakefinder.workflows.sample_surface report RUN_DIR` | Rebuilds plots and the surface report from a saved run. Use `compare DATASET.json OUTPUT.json` for separately prepared training and holdout evidence. |
| `python -m flakefinder.workflows.friday lvsetup XML OUTPUT.json` | Extracts settings from a current or archived LabVIEW configuration XML file. The same module's `edges`, `overview`, `transfer-review` and `route-evidence` commands analyze saved measurements. |
| `python -m flakefinder.workflows.flatfield_profiles package-20x ARCHIVE_DIR OUTPUT_DIR` | Packages an already verified 20× gain profile from archived evidence. The module's `apply` command renders a saved image using a matching profile. |

## PowerShell lab helpers

The scripts below preserve specific lab workflows. Dot-sourcing defines their functions in the current PowerShell session. Helper state and old date-specific default paths belong to these scripts. Use the live and offline launcher commands above for new standalone work.

~~~powershell
. .\tools\lab\monday_lab.ps1
. .\tools\lab\dec04_experiments.ps1
Get-Command -Name Invoke-FlakeMosaic -Syntax
~~~

### `tools/lab/monday_lab.ps1`

| Function or alias | What it does |
|---|---|
| `Invoke-FFLab` | Runs the chosen Python module through `FLAKEFINDER_PYTHON` or `python` on PATH. Translates supported live module calls to their service-managed launcher equivalents and throws on nonzero exit. |
| `Compress-FlakeArchive -Archive DIR [-ReclaimTiff]` | Runs offline PNG conversion with two workers. By default it keeps the TIFFs. `-ReclaimTiff` updates references and removes verified TIFFs. |
| `Read-MondayYes` | Prompts for `YES` and stops the helper if the operator defers. |
| `Get-MondayNumbers` | Reads a fixed number of decimal values from the operator, checking count and numeric syntax. |
| `Start-Monday -Friday REF -Destination DIR` | Exports recorded optics from the Friday reference into a new helper session and saves the operator and illumination in `session.json`. |
| `Open-Monday -Session DIR` | Loads an existing helper session and clears the previously selected chip and targets in the shell. |
| `Set-MondayChip cross-A\|cross-B\|sample` | Selects a named working folder and derives the mounting ID for these helpers. Creates the folder when needed. |
| `Start-FlakeSession -Reference REF -Destination DIR [-InitializeChip A\|B]` | Opens a new helper session via `Start-Monday`. The optional parameter selects a chip and starts attended initialization. |
| `Open-FlakeSession -Session DIR` | Calls `Open-Monday` to load a saved helper session. |
| `Set-FlakeChip A\|B` | Selects the flake chip folder and mounting identity. It can reuse a historical `sample` folder for chip A. |
| `Save-MondayPoint` | Calls the stationary point workflow with the current helper mounting and illumination and any supplied flags. |
| `New-MondayStart` | Prompts for objective, clearance and exclusive control, then saves a new starting point with controller readback. |
| `Get-MondayEnvelope` | Returns the chip's existing objective-specific envelope or prompts for reviewed scan bounds and creates one. |
| `Get-MondayCode` | Displays the saved raster plan and extracts its approval code. |
| `New-MondayPlan` | Builds a raster plan from a start observation, the helper's optics and plane, and the supplied route options. |
| `Confirm-MondayPlan` | Displays proposed sites, target Z and approaches before asking for approval. |
| `Invoke-MondayPilot` | Checks disk space and runs a 16-tile attended pilot with preview. Unless `-PilotOnly` is set, asks for approval to resume a successful pilot. |
| `Invoke-MondayTargets` | Verifies storage and plan approval and executes a targeted route. `-PilotOnly` uses the helper pilot pathway. |
| `Get-MondayTemplate` | Finds a local objective-specific template or returns the appropriate Friday reference location. |
| `New-MondayTemplate` | Prompts for a native cross box and saves a corresponding point and template. |
| `Invoke-MondayOverview` | Records four manual 5× focus seeds, computes a provisional plane, and plans and runs an overview pilot. |
| `Find-MondayTargets` | Extracts perimeter candidates and, with `-Patterned`, interior cross candidates. Options include interactive corner confirmation and reserve count. Opens the target review image. |
| `Get-MondayTargets` | Gets the selected target file or the newest applicable review, optionally returning empty if unavailable. |
| `Get-MondayPlane` | Finds a qualified edge plane compatible with the selected mounting and target rotation. |
| `Invoke-MondayEdges` | Runs 50× edge focus checks. `-Repeat` revisits reviewed alternatives, `-Only` restricts IDs, and `-Fallback` records manually focused sides. Writes edge and follow-up reviews. |
| `Invoke-MondayCrosses` | Measures independent 50× cross focus. `-Manual` collects individually taught sites and `-Direction` enables the directional acquisition comparison. |
| `Review-MondayCrosses` | Compares saved interior cross heights with the edge plane. `-Intercept` checks a reference offset and `-Manual` selects the manually taught run. |
| `Invoke-MondayRaster` | Plans and pilots a 10×, 20× or 50× raster on the outline or a manually selected region. `-ForLunch` prepares a plan for a later attended qualification and unattended run. |
| `Get-MondayMosaicRecord` | Reads the run journal, checks mounting and objective, and checks tile completeness for a run marked complete. |
| `Export-FlakeMosaic -Run DIR [-Output DIR]` | Renders a saved raster using selected or verified averaged pairs. `-ImageRoot` points to relocated tiles; `-Native` and `-FullPng` request native mosaic products. |
| `Invoke-FlakeMosaic [-Objective N]` | Acquires or resumes a 5× overview or supported higher-power raster, prepares initialization if required, and renders and opens the mosaic. `-Region` and `-PilotOnly` apply to supported higher-power modes. |
| `Invoke-MondayMosaic` | Alias for `Invoke-FlakeMosaic`. |
| `Prepare-FlakeFocusPlane` | Runs the edge workflow with optional retries, visual review or manually focused edge points. |
| `Invoke-FlakeEdgeTrialRoute` | Internal helper that creates and runs a reviewed 50× route for selected edge targets and requires a complete run. |
| `Test-FlakeChipEdges` | Starts an attended edge experiment from a manually verified anchor, reviews a diagnostic pilot and may request reviewed alternative sites before the supplied deadline. Saves the qualification and rejection evidence. |
| `Initialize-FlakeChip` | Completes or resumes the 5× overview, reviews corners and reserves, and qualifies an edge plane if needed. `-EdgeMinutes` limits the edge experiment window. |
| `Test-FlakeMosaic` | Runs the helper's native 20× region pilot and exports its mosaic products. |
| `Test-FlakeBackgroundProcessing` | Runs repeated attended raster pilots labeled TIFF, PNG and optionally PNG plus flat field, then writes `timing.csv`. The TIFF-labeled branch currently inherits automatic PNG archival. For a true TIFF-retention timing baseline, use the same reviewed plan through `raster --no-archive-png`. |
| `Invoke-FlakeDiagnosticStack` | Acquires a bounded 20× or 50× flake stack at a selected filter, with a supplied native ROI, recorded fixed camera settings and a reviewed Z bracket. |
| `Invoke-MondayFlakes` | Uses a saved overview to mark a requested number of flakes interactively and plans attended 50× focus revisits. |
| `Invoke-MondayTransfer` | Measures an operator-led 50× reference transfer through 20×, 10×, 5× and back to 50×, recording raw and compensated landings under two exposure conditions. |
| `Invoke-MondayLunch` | Budgets a time-limited continuation using a prior guarded pilot. Prints the exact remaining prefix and requires facility permission and operator confirmation before unattended execution. |
| `Resume-MondayRun` | Displays the last committed pose and resumes the same route after fault review and physical verification. |
| `Invoke-MondayNoiseBurst` | Prompts for a uniform substrate ROI and records a stationary noise burst at the selected objective. |
| `Invoke-MondayHandoff` | Records a manually supervised A–B–A chip transfer and writes the saved-pose review. |
| `Export-MondayPresentation` | Builds presentation figures and mosaic products from the helper's archived and current saved runs. |

### `tools/lab/dec04_experiments.ps1`

Load this after `monday_lab.ps1` and set `$work` to the current experiment folder. These helpers use the saved mounting and optical settings from the lab session.

| Function | What it does |
|---|---|
| `New-Dec04Run` | Creates a timestamped experiment folder under `$work`. |
| `Get-Dec04Point` | Saves a stationary point and returns its observation plus the recorded XYZ/R values. |
| `Get-Dec04Box` | Prompts for a nonnegative original-pixel box with positive width and height. |
| `Invoke-Dec04Stationary` | Dispatches a camera-series acquisition and returns the path of its single completed `results.json`. |
| `Invoke-Dec04Response` | Measures matched light and dark exposure ladders and optional WB sweeps, then evaluates their dark-subtracted camera response. |
| `Invoke-Dec04Candidate` | Measures candidate and oxide contrast from a stationary burst at 20×, 50× or 100×, with an optional frozen-detector comparison against a compatible gain profile. |
| `Invoke-Dec04Stack` | Records a marked feature and runs the reviewed flake or cross focus stack. Can check scene, matching start pose, and a supplied ROI or cross envelope. |
| `Invoke-Dec04Spectrum` | Runs fixed-profile reference or isolated-flake spectra with selected filter bands and an optional exposure cap. |
| `Invoke-Dec04Flatfield` | Plans and captures independent 3×3 fit and validation grids at 20× or 50× and returns the qualified profile path when evaluation succeeds. |
| `Invoke-Dec04Placements` | Acquires nine manually positioned observations of the same candidate and compares it with a frozen detector and gain profile. |
| `Invoke-Dec04ExposureAveraging` | Compares short exposures averaged in software against a matched longer exposure, with an optional longer baseline burst. Writes `matched-integration.csv`. |
| `Invoke-Dec04ScenePair` | Captures the same 20× field in Wafer/IC and Linear with their recorded settings, then compares results using the supplied detector and profiles. |
| `Invoke-Dec04Region` | Plans and acquires a cleared square region around a supplied XY center with a verified scene, filter and focus plane. Saves a raster for offline mosaic export. |

### `tools/lab/Run-ColorCalibration.ps1`

This is a directly executable attended 50× calibration script. It calls `python -m flakefinder camera-series` using Python on PATH. Set `-Mode WhiteBalance`, `-Mode Exposure` or `-Mode DarkExposure`, and specify `-Scene`, `-OutputRoot`, `-Pose`, `-Illumination`, `-FlakeRoi`, `-SubstrateRoi` and `-ConfirmExclusiveControl`. `-RedCodes` and `-BlueCodes` set the WB ladder. `-ExposureMs` sets the exposure ladder. The script saves 16 frames per setting and records a return to the baseline. For `DarkExposure` the operator blocks the beam while keeping the recorded camera and focus settings fixed. Results go to a mode-and-scene subdirectory of the given root.

