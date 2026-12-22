# FlakeFinder documentation

| Task | Start here |
|---|---|
| Open the application, view a saved run or replay December data | [Quickstart](quickstart.md) |
| Find a launcher command or a PowerShell lab helper | [PowerShell command reference](powershell_commands.md) |
| Operate the instrument and attach data to a mounting | [Operating procedure](operation.md) |
| Check the verified two-frame focus speed and raster timing | [Current acquisition performance](performance/README.md) |
| Interpret the latest focus, camera, spectral, flat-field and raster measurements | [Scientific evidence](scientific_evidence.md) |
| Look up the equations used for imaging, focus, optics, and detection | [Scientific formulas and models](scientific_models.md) |
| Plan the next attended BOLOTIN18 verification | [Physical qualification sequence](qualification.md) |
| Check what the Nikon and Tango interfaces support and what has been verified experimentally | [Hardware evidence and qualification](hardware_capabilities.md) |
| Find source directories, preserved files and historical paths | [Repository layout](repository_layout.md) · [Application architecture](architecture.md) |
| Inspect the reconstruction status and remaining brief requirements | [Project state](project_state.md) · [Acceptance check](brief_acceptance.md) |
| Reproduce the WSe₂ region analysis and understand its limits | [Layer-region method](layer_region_method.md) |

## Historical records and archive lookup

[Lab procedures and reports](lab/INSTRUMENT_REPORTS.md) preserve the setup and interpretation from each run. They may refer to retired commands or lab-specific working directories. Use the operating procedure and the current scientific and performance summaries for ongoing work.

Use the `original_path` and `root` columns in the [archive manifest](inventory/archive.csv) to locate a preserved file. `python -m flakefinder doctor` prints the actual roots on this machine. The baseline files are under `e0f5e44` within their respective archive or reference roots. The [retired prototype manifest](inventory/retired-prototype.csv) locates files saved in a later snapshot. Date-named acquisitions live under `history` and their journals are listed in the [dataset catalogue](inventory/datasets.csv). See the [vendor audit](labview_analysis/OFFLINE_VENDOR_AUDIT.md) and [communication reference](labview_analysis/COMMUNICATION_REFERENCE.md) for Nikon and LabVIEW source evidence.
