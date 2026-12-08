# Run FlakeFinder from PowerShell

See the [PowerShell command reference](powershell_commands.md) for all launcher commands, lab helpers, inputs and outputs.

Open PowerShell in the repository folder. If the machine has several Python installations, set `FLAKEFINDER_PYTHON` to the full executable path of the environment you want to use.

```powershell
.\ff.cmd doctor
.\ff.cmd --help
.\ff.cmd methods
```

Doctor reports the host, selected Python, dependency availability and all four data roots. On Hematite, use `history` for the copied lab sessions and a separate `data` folder for analysis products. On BOLOTIN18, set `data` to a writable local acquisition volume. The lab environment also needs the dependencies in the `lab` group. [Workstation storage](operation.md#storage-by-workstation) · [Configuration example](../config/workspace.example.json) · [Dependencies](../pyproject.toml)

If you need to create the machine-local configuration, run these once and edit the copy.

```powershell
New-Item -ItemType Directory -Force .local | Out-Null
if (-not (Test-Path .\.local\workspace.json)) {
    Copy-Item .\config\workspace.example.json .\.local\workspace.json
}
notepad .\.local\workspace.json
```

Keep using the existing lab Python if Doctor reports the required modules. For an empty environment, `python -m pip install ".[lab]"` from the repository folder installs the lab dependencies into the selected interpreter. This setup can require downloads.

## Open saved measurements

Run this on Hematite to browse the local copies of the lab sessions.

```powershell
.\ff.cmd view --saved
```

In the left pane, double-click `2026-12-04`, then `flakefinder`, then `dec04-candidate`. Select `RESULTS.md` for the session summary. Open `remaining-20261204-181014/BF-stack` to inspect individual brightfield frames, `focus_curves.png` and `stack.json`. Open `final-raster-20x/stiched` to see the mosaic folders and `source-tiles.json`; the spelling matches the preserved archive. The mosaic is a visual overview and the registration journal reports whether the overlaps qualified.

Use **Up** to move back a folder. You can also pass a saved folder, image or journal explicitly with `.\ff.cmd view --saved "PATH"`. The viewer displays one image or document at a time, reads the files in place and leaves the instrument service offline. TIFF and PNG previews report the source geometry and bit depth where available. Use the original arrays for quantitative work. Use a spreadsheet or editor for large documents, since the text pane shows up to 512 KiB per file.

## Background PNG archival

`capture`, `stack`, `focus-stack` and TIFF-based `raster` runs write TIFFs during acquisition and queue them for background PNG encoding. At successful closeout, the workflow waits for verification, updates journal paths and reclaims the temporary TIFFs. If acquisition is interrupted or conversion fails, the TIFFs remain available. Use `--no-archive-png` on these commands to retain TIFFs.

## Convert a saved image folder to PNG

The command scans subfolders and uses parallel workers. Without a mode flag, it reports how many TIFFs it found and their size. Apply mode verifies that each PNG can reconstruct the exact TIFF, preserves the TIFF metadata and export checksums, and updates operational journals. The folder's `PNG_CONVERSION` directory indexes the hashes and preserves the original versions of changed journals.

```powershell
.\ff.cmd compact-images "PATH_TO_DATA_FOLDER" --apply --jobs 6
.\ff.cmd compact-images "PATH_TO_DATA_FOLDER" --verify
```

Use `--keep-tiff` to save checked PNG copies alongside the TIFFs, or `--restore PATH_TO_A_NEW_FOLDER` to reconstruct the original TIFF files.

## Replay an existing session

```powershell
$data = (.\ff.cmd doctor | ConvertFrom-Json).roots.data
$out = Join-Path $data "analysis\replay-$(Get-Date -Format yyyyMMdd-HHmmssfff)"
New-Item -ItemType Directory -Force -Path $out | Out-Null
.\ff.cmd catalogue "$out\catalogue.csv"
.\ff.cmd review-friday "$out\dec04-review.json"
```

Open the CSV in a spreadsheet. Filter by date, objective, mounting, illumination, scene code, sensor mode, or trigger mode. The `camera_metadata_scope` field identifies the metadata source for the row. For example, `initial_camera` describes the starting point of a sweep. Compare that with the per-setting records in the source journal when analyzing the whole sweep. The JSON replay reports focus fits, rejected edge measurements, raster coverage and overlap evidence.

## Start a microscope session on BOLOTIN18

Run `doctor` to confirm the host and writable local acquisition root. The default capture selects Linear (scene 80) through DSCam and verifies the preset from the delivered frame. [Camera settings](operation.md#camera-scene-for-quantitative-acquisition) Close other camera and stage clients, check the installed objective and sample clearance, then create a session.

```powershell
$session = (.\ff.cmd session-new --note "My microscope session").Trim()
.\ff.cmd --session $session optics-status
.\ff.cmd --session $session tango-status
.\ff.cmd --session $session capture
.\ff.cmd session-show $session
```

The service opens the experiment viewer for these jobs. `optics-status` records available Nikon accessory readbacks. `tango-status` records the Tango identity, axis units, state and native position. `capture` archives one native RGB frame as a lossless PNG and saves its metadata. Each run prints its output directory. Use **Review saved files** to open that directory in the viewer. If you close the observer, reopen it with `.\ff.cmd view`. The service and observer still need an attended qualification on BOLOTIN18. [Hardware qualification](hardware_capabilities.md)

Use `.\ff.cmd manual` for interactive preview and instrument controls. Close the manual viewer before submitting a separate experiment. For a registered mounting, start with `.\ff.cmd point --help` and follow the mounting and motion-envelope steps in the operator guide.

| I want to… | Command |
|---|---|
| Record a labeled point and the stage pose | `point --help` |
| Review and acquire a bounded focus stack | `motion-envelope --help`, then `stack --help` |
| Measure edge candidates in a saved overview | `edge-candidates --help` |
| Compare an observation with a recorded chip surface | `session-check --help` |
| Review a cross-grid or surface-survey recipe | `cross-map-plan --help` or `surface-survey-plan --help` |
| Run a previously reviewed raster or revisit plan | `raster --help` or `route --help` |
| Check or stop the idle service | `service-status` or `service-stop` |

Use the movement commands only after checking the exact mounting, objective, clearance and approved bounds. [Operator guide](operation.md)
