# FlakeFinder

FlakeFinder acquires native Nikon DS-Fi3 images, records microscope observations and replays measurements of exfoliated materials. The lab acquisition path uses DSCam for pixels, the installed Nikon automation server for microscope readback, and the Tango interface for stage operations. The development computer can run the scientific analysis offline.

## Replay a saved field

Run `python -m flakefinder.analysis.stack_replay "path/to/stack.json"` on one fixed crop with measured Z in micrometres. Add `--stride 2` to compare both alternate-height subsets. Inspect each sweep's sampled peak, flags and source frames. A fit with clipping still needs review. [Offline audit and surface comparison](docs/offline_audit.md)

The first scan target is one PDMS sample on a glass slide. WSe2 controls and hBN visibility take priority over multiple-chip automation. Current colour evidence is specific to the measured profiles and samples.

## Start here

[Follow the standalone quickstart](docs/quickstart.md) to review saved measurements, replay a session or make a first stationary capture. The [PowerShell command reference](docs/powershell_commands.md) lists the launcher commands and lab scripts. The [documentation index](docs/README.md) points to current procedures, scientific results and historical reports.

From the checkout in PowerShell, use the existing scientific Python environment. Set `FLAKEFINDER_PYTHON` to its Python executable if the Windows launcher selects a different interpreter.

```powershell
.\ff.ps1 doctor
.\ff.ps1 --help
.\ff.ps1 methods
```

On Windows installations with PowerShell script execution disabled, use `.\ff.cmd doctor` and `.\ff.cmd --help`. The same commands work as `python -m flakefinder ...`. Doctor reports dependency availability, host and local storage roots. It opens no instruments. The checkout requires Python 3.11 or newer. The dependency list and optional lab packages are in [pyproject.toml](pyproject.toml).

## Use the microscope

On BOLOTIN18, close other camera consumers and check the instrument configuration. For a stationary acquisition, run the following command. The service opens or reuses the observer, captures one fresh frame and saves a lossless PNG archive, delivered metadata and a workflow journal in a unique directory. The TIFF is written first and reclaimed after the PNG is verified.

```powershell
.\ff.ps1 capture
```

Use `manual` for the established live microscope controls. Use `view` to reconnect to a running experiment. A capture burst accepts `--frames N` and requires constant manual camera settings. The observer displays a reduced preview. The TIFF writer receives the original pixel array. The operator guide covers mounting registration, boundary measurement, surface verification and the registered experiment commands. [Operator guide](docs/operation.md)

## Work with saved evidence

Hematite, the home computer, has local copies of nine acquisition dates. Configure `history` with `FLAKEFINDER_HISTORY` or the untracked `.local/workspace.json`. Set the microscope computer, BOLOTIN18, to its own writable local acquisition root. [Workstation storage](docs/operation.md#storage-by-workstation) · [Workspace configuration example](config/workspace.example.json)

```powershell
.\ff.ps1 view --saved
```

The saved-data viewer opens the configured history and displays images, journals and diagnostic plots. Follow the [quickstart replay](docs/quickstart.md#replay-an-existing-session) to write a catalogue and Friday results to Hematite's analysis root. The [archive manifest](docs/inventory/archive.csv) locates preserved images, masks, instrument manuals and SDK examples by checksum. Use the following commands to verify the external snapshot or recover a historical subtree for an older script.

```powershell
python -m tools.preserve_checkout verify
python -m tools.preserve_checkout restore results/calibration/2026-12-03_optical_model/profiles/
```

On another PC that already has the baseline Git objects, `python -m tools.preserve_checkout recover-git` rebuilds missing external files locally and verifies their manifest hashes. A relative path prefix limits the operation to one subtree. Raw microscope sessions acquired outside Git still need their own local data location.

## Repository guide

| Location | Responsibility |
|---|---|
| `flakefinder/` | Application entry point, local service, sessions and dataset catalogue |
| `flakefinder/hardware/` | DS-Fi3 acquisition, installed Nikon dispatch and optical readback |
| `flakefinder/workflows/`, `flakefinder/ui/` | Bounded laboratory workflows, interactive controls and attended observer |
| `flakefinder/imaging/`, `flakefinder/calibration/` | Native image I/O, focus scores, geometry and surface models |
| `flakefinder/detection/` | Experimental WSe₂ region analysis and registration |
| `flakefinder/optics/`, `flakefinder/analysis/` | Diffraction models, spectral fits, held-out comparisons and scientific replays |
| `Learning/` | Independent educational implementations |
| `docs/inventory/` | Source migration inventory, archive checksums, dataset catalogue and replay results |
| `docs/lab/`, `results/` | Historical procedures, analyses and numerical evidence |

The old `Nikon_test`, `2d-finder`, `new_functions` and `optical_model` directories have been retired from the active checkout. `flakefinder-archive` is a sibling directory for historical evidence and preserved prototypes. The checkout’s untracked `.local` folder holds machine settings, the transfer ledger and local review packages that may be costly to reconstruct. New measurements go to `flakefinder-data` or the configured acquisition root. [Workspace layout](docs/operation.md)

For example, `python -m flakefinder.detection.region_layer_map` analyzes the annotated WSe₂ reference using its archived images and masks. Layer assignments from that training sample need independent validation before transfer to new chips. [Scientific evidence](docs/scientific_evidence.md) · [Hardware qualification](docs/hardware_capabilities.md) · [Reconstruction state](docs/project_state.md)
