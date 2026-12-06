# Microscope operation and data layout

## Storage

The checkout holds source and documentation. Its untracked `.local/workspace.json` holds path settings, `.local/transfer.json` holds the transfer ledger, and `.local/scratch/` holds temporary development work. Open `flakefinder-archive` for historical files, `hardware-reference` for preserved vendor material, and `flakefinder-data` for new runs. Your dated lab data stays at the configured `history` location.

By default, the checkout's parent contains `flakefinder-data` for new runs, `flakefinder-archive` for historical files, and `hardware-reference` for reference copies. The archived checkout is under `e0f5e44` in the latter two roots. A separate `history` location points at date-named lab acquisitions. Copy `config/workspace.example.json` to `.local/workspace.json` and edit the paths for each computer. Relative values resolve against the configuration file's directory. Environment variables `FLAKEFINDER_DATA`, `FLAKEFINDER_HISTORY`, `FLAKEFINDER_ARCHIVE` and `FLAKEFINDER_REFERENCE` override individual values. Restart an idle service after changing its configuration.

## Start a session and register a mounting

1. Run `ff.ps1 doctor` to inspect the Python environment and destination paths. On the microscope, `ff.ps1 optics-status` requests a read-only accessory survey and `ff.ps1 tango-status` records controller identity, axis units, state and native position. Read the stored results.
2. Run `$session = .\ff.ps1 session-new --note "operator's session description"`. The identifier persists in the local sessions database.
3. On the microscope, use `ff.ps1 manual` for the established stage, objective, camera and focus controls within the approved bounds. Close the manual control window before acquiring a workflow reservation.
4. Use `ff.ps1 point --help` for stationary acquisition of a labeled feature and measured pose. Select an existing physical chip ID for a remount and give this placement a new mounting ID.
5. Register the pose using `.\ff.ps1 register $session $chip $mount $support --point $pointDirectory`. The point journal must name the same mounting. Alternatively use `--xy-mm X Y` for approximate manual registration. Optional substrate and material labels describe the physical chip.
6. Inspect `.\ff.ps1 session-show $session` for mounting geometry, surface evidence and the last recorded update. Prefix an experiment with `--session $session` to attach its journal and output references. For example, run `.\ff.ps1 --session $session optics-status` or `.\ff.ps1 --session $session capture`. Earlier optics readings are labeled as historical. The `capture --session` spelling also works.

## Boundaries and focus

Register reusable substrate JSON with `substrate-profile PROFILE.json`, then pass its ID to `register --substrate-profile ID`. The JSON uses `schema_version: 1` and requires `id` and `base_material`. Optional fields include oxide material, oxide thickness and its uncertainty in nanometres, surface treatment, fabrication notes, optical model references and default imaging profiles.

Run `session-check MOUNT OBSERVATION` to compare a supplied recorded pose with the latest qualified surface. The command separately reports an unmeasured surface, mismatched mounting or optical profile, or XY outside the calibrated hull. A compatible observation supports an interpolated height in the recorded profile. Motion approval and clearance follow the existing workflow.

The launcher also exposes `focus-stack`, `cross-map`, `surface-survey` and `camera-rate` through the attended service. Run `cross-map-plan` or `surface-survey-plan` offline to review a saved plan.

For a prepared optics calibration and marked edge images, run `.\ff.ps1 boundary $mount $points $optics --objective 5`. The analyzer checks the mounting, objective, optical profile and rotary pose. Two sufficiently separated marks per side support corner inference. Partial geometry remains visible in session status.

Use `edge-candidates OVERVIEW OUTPUT` to find perimeter candidates in a saved coarse overview. It reuses the measured image-to-stage transform and records whether the boundary came from the image fit or operator-confirmed corners. Review the output before using its edge targets. `objective-calibration`, `motion-envelope`, `raster-plan` and `route-plan` expose the existing preparation commands through the same launcher.

`ff.ps1 stack --help` exposes the established single-site stack protocol. It checks the observed point, motion envelope, objective and measured pose. Select `--stationary` for a stationary acquisition policy at an objective outside the qualified fast-capture profile.

`ff.ps1 surface MOUNT LAYOUT.json` evaluates completed stacks offline. The layout fields are `mounting_id`, a prespecified `max_holdout_error_um`, and `sites`. Each site provides `role` (`edge` or `interior`) and `stack` (the path to its acquisition journal relative to the layout). Mark roles from physical feature identity before fitting. Supply at least four distinct perimeter sites and an independent interior site within the fitted inlier hull. Both focus directions must be accepted. The fit stores source hashes, residuals, inliers, optical profile and holdout errors. Session status reports the result for that recorded mounting and profile. Live clearance, pose and plan approval remain prerequisites for motion.

## Run and observe experiments

| Command | Operation |
|---|---|
| `capture` | Fresh native image or stationary burst |
| `manual` | Existing interactive Qt/OpenCV viewer and qualified controls |
| `view` | Observe or reconnect to a service-managed workflow |
| `view --saved [PATH]` | Browse the configured history or open a saved measurement folder, image or journal |
| `optics-status`, `tango-status` | Save available Nikon accessory and Tango controller readbacks |
| `point`, `stack` | Mounted feature and local focus measurements |
| `camera-series` | Native camera exposure, gain, WB, stability and noise measurements |
| `spectra`, `flatfield` | Operator-confirmed filter sequence or manually positioned grid |
| `route`, `raster` | Existing prepared survey/revisit or predicted-raster plan |
| `service-status`, `service-stop` | Inspect the local owner or stop it while idle |

Pass `--help` to the chosen command for its required inputs. The camera and stage checks in the original workflows remain in effect. The service serializes live requests on the lab host. Commands and status use a local SQLite database. A spawned hardware worker inherits the reservation. Closing the observer leaves the service running. A missing observer requests a pause at the next instrumented checkpoint. Preview frames show their age. The readback display includes only fields reported by the running hardware path.

Pause and cancel take effect at operation boundaries. During an accepted capture resume the software starts a new numbered segment and records its settings. Motion workflows require a fresh start after a pause when the complete prior pose and optical state cannot be reverified. A software stop is a scheduling action. Use the instrument controls if physical motion continues. Operator prompts for filters or flat-field positions appear in the observer.

Use **Review saved files** in the observer to open the run directory independently of the live preview. For a workflow with a separate output path, open that path in the saved-data viewer. The same viewer can browse an archived session on a configured analysis computer. [Saved-data quickstart](quickstart.md#open-saved-measurements)

The primary launcher can also be used as `ff.cmd` on Windows with restricted PowerShell script execution. Set `FLAKEFINDER_PYTHON` to the lab interpreter if required.

Use the application commands above for live operation. Some specialist diagnostics open separate worker processes and use their own viewers or console protocols. Finish the active job and use `service-stop` before using those procedures. The current service, GUI integration and pause behavior require attended qualification on BOLOTIN18. [Hardware qualification](hardware_capabilities.md)
