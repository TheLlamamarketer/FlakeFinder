# Active code and retired paths

| Former entry | Current owner |
|---|---|
| `Nikon_test` camera ABI, SDK DLL and microscope control | `flakefinder/hardware` |
| `Nikon_test` camera and motion experiments | `flakefinder/workflows`, selected by `ff.ps1` or `ff.cmd` |
| `Nikon_test` focus metrics, profile and geometry helpers | `flakefinder/imaging` and `flakefinder/calibration` |
| `Nikon_test` preview, live controls and experiment observer | `flakefinder/ui` |
| `Nikon_test` reports and PowerShell procedures | `docs/lab`, `tools/lab`, and `flakefinder/analysis` for repeatable analyses |
| `Nikon_test` tests | `tests/instrument` |
| `optical_model` and `new_functions` | `flakefinder/optics` and `flakefinder/detection` |
| `2d-finder` prototype | External snapshot `prototype-8ecf1ab/2d-finder` under the archive root |
| Nikon sample SDK and LabVIEW/Nikon references | External snapshot `e0f5e44` under the hardware-reference root |

The superseded camera probe loop, stationary stack/grid acquisition, and legacy throughput suite were removed from the application and test collection. Their original code is available in the local baseline Git commit. The tests for real saved measurements, SDK ABI, active camera stream, bounds, viewer and orchestration are still present. The old `2d-finder` archive paths for annotated SiO₂ images remain input data for one offline analysis. [Retired prototype checksums](inventory/retired-prototype.csv)

## Files outside the active source tree

- `.local/workspace.json` holds this machine’s paths. `.local/transfer.json` records measured transfers. Scratch products under `.local` can be removed after the process that wrote them exits.
- On BOLOTIN18, set `data` to a lab-local acquisition volume. On Hematite, `history` points to the date-organized copy of the microscope data and `data` receives offline analysis products. [Workstation storage](operation.md#storage-by-workstation)
- On Hematite, `flakefinder-archive` and `hardware-reference` hold larger historical files and preserved vendor material. The archive manifest records their original locations and hashes. [Baseline archive manifest](inventory/archive.csv)

The largest historical focus comparison, frame index, and scene profile tables are available through the baseline archive manifest. Their active-checkout copies matched the preserved files byte for byte before removal. See the operator guide for current commands. The dated lab reports preserve the circumstances and outcomes of each run, including failed attempts. [Operator guide](operation.md)
