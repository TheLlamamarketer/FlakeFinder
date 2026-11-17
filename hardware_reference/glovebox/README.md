# Preserved glovebox hardware reference

Preserved on 18 November 2026 from `Glovebox v5-3/`. This is reference material, not a new hardware-control implementation. No vendor program, driver, LabVIEW VI, installer or microscope command was executed.

## What was kept

All 41 LabVIEW VIs and the control definition; all macros, batch files, XML and text configuration, historical position/log data, screenshots, manuals, shortcuts, drivers and vendor-specific software distributions. The original relative layout is retained. Old VI versions and both different QuickPosAB-G VIs are intentionally preserved: their differences may matter later.

The LinLab archive has been unpacked beside its former location: its manual, icon and both vendor installers are retained. Those installers may contain useful interfaces; their internal implementation has not been inspected. Removing the bundled generic .NET runtime means this is not an unchanged offline installation CD.

There were no exposed C/C++ source/header files, Python sources or LabVIEW project/library files in the remaining original tree. Binary VIs are the actual LabVIEW source artifacts available here; extracted strings are not a substitute for opening their diagrams in LabVIEW. No claim is made that all their internal functions have been recovered.

## What was removed

- Redundant SwitchBoard ZIP packaging. Every file in that ZIP was verified byte-identical to its retained unpacked counterpart.
- LinLab ZIP packaging after extracting its unique hardware-specific contents.
- The LinLab ZIP's generic Microsoft `.NET 4` redistributable (`dotNetFx40_Full_x86_x64.exe`, 50,449,456 bytes). It is a general runtime installer, not microscope/stage protocol source.

The 1.78 GB Nikon installer recorded in the earlier inventory was already absent before this preservation operation. It was not deleted by this operation. No remaining unique vendor driver or vendor-specific installer was discarded.

## Where to start

- [Communication guide](../../docs/labview_analysis/COMMUNICATION_REFERENCE.md): pointers to stage, transfer manipulator, microscope, camera and heater interfaces.
- [Original architecture analysis](../../docs/labview_analysis/README.md): verified findings versus inference and what still requires LabVIEW.
- [Searchable manual texts](../../docs/labview_analysis/manual_text/index.csv): all 23 preserved PDFs extracted, including the previously archived Scientifica LinLab manual. Consult the original PDFs for diagrams, symbols, units and table alignment.
- [Preservation manifest](PRESERVATION_MANIFEST.json): original and archived-member SHA-256 hashes, destination paths, exclusions and verification record.

The preserved source payload is 53,783,218 bytes, versus 107,153,164 bytes in the original folder at preservation time. This excludes this README/manifest and the separately stored analysis/text extracts. Copied files are byte-for-byte unchanged; references/configurations inside VIs were not rewritten. Absolute paths, COM numbers and hardware identities may describe an older installation.
