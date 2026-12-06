# Preserved controller and microscope interfaces

18 November 2026. Start at hardware_reference/glovebox (`hardware_reference/glovebox/README.md`, [archive manifest](../inventory/archive.csv)). All remaining original LabVIEW VIs, control definitions, commands, configurations and manuals were preserved unchanged. Binary VIs still require LabVIEW to establish their actual wiring and behavior; no new native code or API was invented.

## Transfer manipulator: recovered Scientifica protocol

The previously archived **Linlab Manual.pdf** is now accessible in `Transfer system 5-3/Transfer System/LinLab 2 v. 1.0.18.0 CD/LinLab 1/` under the preserved folder. This is the older LinLab 1 manual bundled with the LinLab 2 distribution. Its applicability to the installed PatchStar/controller firmware requires verification.

Physical PDF pages **36–38**, section **7.0 Programming linear motion and heater cards**, contain actual controller command documentation:

| Documented item | What it provides |
|---|---|
| Framing | Commands and responses terminate with carriage return; multi-card addressing prefixes the card number |
| `POS`, `P`, `PX`, `PY`, `PZ` | Position-related commands; some can also set values, so arguments matter |
| `ABS`, `REL` | Absolute and relative three-axis movement; the manual describes tab/comma/space-separated arguments |
| `VJ` | Virtual joystick / velocity movement |
| `LIMITS` | Limit-switch status |
| `TOP`, `ACC`, `FIRST` | Top speed, acceleration and starting speed |
| `S` | Axis movement status |
| `DATE` | Firmware version/build information |
| `UUX`, `UUY`, `UUZ` | User-unit scaling and direction changes; affect both motion and reported positions |
| `ANGLE`, `APROACH` | Approach-angle and enable controls, spelled as in the supplied manual |
| `IN`, `OUT`, `OFFSET`, `SET`, `SETSTEP` | Memorized approach/retract operations; do not interpret these as generic homing without reading the definitions |
| `CURRENT`, `RESET`, `PROG`, `ZERO` | Current, defaults/reset, programming and coordinate-reset operations; these change state |

These are reference names, **not commands to run blindly**. The PDF table's extracted text has imperfect alignment. Use the original PDF for exact argument meanings, units and side effects. In particular, user-unit scaling prevents assuming a numeric displacement is physically calibrated. No stop command was inferred from an unrelated controller's protocol.

The manual's PDF page 6 describes serial-port configuration; page 4 mentions USB driver installation. The separate PatchStar manual remains in `System manuals/`. Together these are useful for identifying the transfer hardware and writing a future adapter, but they do not prove that the current LabVIEW VIs control it directly.

## TANGO stage and apparent rotation axis

The complete **TANGO_Instruction_Set_141020.pdf** (156 pages) is preserved under `Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Instruction Sets/TANGO native/`. This is the primary native serial-command reference. Keep the native instruction set distinct from the included ASI/LEP and Venus emulation manuals; the installed controller's command mode must be established before choosing syntax.

The manual includes position/movement, velocity/acceleration, calibration/range measurement, status, trigger and snapshot sections. Hardware-model/firmware support and LabVIEW usage are not established merely by their presence in a family manual. Searchable text preserves the whole document rather than a small hand-selected command list.

The TANGO Desktop manual, SCANplus datasheet, ERGODRIVE manual, driver files and SwitchBoard documentation/installers remain available. The LabVIEW files `MarzStage XYR v02..v05.vi`, `Initialize sub.vi`, `COM scanner.vi`, `GoTo XY sub.vi`, `Calibrate sub.vi`, reply helpers and old XY/speed readers are all retained. `TravelRangeLimits.txt`, its different backup, `AxisDirectionCfg.txt`, position tables and `TestStage.txt` preserve historical parameter/protocol clues.

Existing Python TangoStage.py (`2d-finder/shared/hardware/TangoStage.py`, [retired prototype manifest](../inventory/retired-prototype.csv)) uses `?pos`, `moa`, `mor` and other commands; it was not changed. Its `moa z` rotation command must not be confused with the separate Nikon focus drive. Historical COM ports/config values are not current hardware verification.

## Nikon microscope and Z focus

Retained: root `Nikon Main v5-3.vi`, all nested Nikon main/setup/state-update/old VIs, `NewPCtest.vi`, shared/global VIs, both different QuickPosAB-G VIs, `ECON.xml`, `ConfigObj.txt`, LV-ECON manual, and light-source manual. This retains the original evidence for objective changes, focus settings, saved positions and intended interlocks.

Extracted strings identify `NIKONLVLib.INikonLv`, `IZDrive`, `Position`, `Speed`, and `SoftwareLowerLimit`; exact offsets remain in [the analysis evidence](README.md). Strings do not establish COM construction/connection order or active safety branches. Existing generated NikonLV.py (`2d-finder/shared/hardware/NikonLV.py`, [retired prototype manifest](../inventory/retired-prototype.csv)) is already outside the removed folder and remains the readable Python interface declaration; NikonFocus.py (`2d-finder/shared/hardware/NikonFocus.py`, [retired prototype manifest](../inventory/retired-prototype.csv)) remains unchanged.

Historical XML values are not specimen-specific safe limits or measured pixel scales. The C-HGFI/C-HGFIE combined manual's external-control capabilities must be associated with the correct model, not assumed for both.

## Camera via NIS, operator input and heating

All 16 `.mac` files remain. They include `AutoCapture`, document selection, `CameraSet_Average`, auto-exposure and objective-position commands. Both batch files are retained, including their unresolved references to external ShowStatus.vbs and missing auto_capture.mac. NIS macro execution is a different route from direct DSCam acquisition. The working direct SDK files already live under `KsCamExample/` and `flakefinder/`, outside the removed folder.

Joystick main versions, shared Shuttle VI, the Shuttle button-mapping screenshot and driver installer are retained. The historical Device Manager screenshot is also retained; it shows a different camera/port configuration from the current microscope.

All temperature main/readback/PID VIs, TTi EL302P/EX355P manuals, USB driver package and PSU sequencer distribution are retained. They cover a separate serial-over-USB power-supply branch and NI-DAQmx temperature-input branch. The bundled PSU manuals contain remote-operation material; actual installed model and active temperature protections still need verification. Vacuum/loadlock mentions in the operating checklist are preserved but do not establish a software-control protocol.

## Searching and preservation evidence

All **23 PDFs** now have searchable text under [manual_text](manual_text/index.csv), including the recovered LinLab command manual. The CSV maps each text file to its preserved source PDF; form-feed characters mark physical PDF pages. Text extraction is convenience data, not a replacement for diagrams or exact symbols in PDFs.

Recreate it with an existing PDF utility:

```powershell
python docs/labview_analysis/extract_manuals.py --pdftotext 'C:\Program Files\Git\mingw64\bin\pdftotext.exe'
```

The preservation manifest (`hardware_reference/glovebox/PRESERVATION_MANIFEST.json`, [archive manifest](../inventory/archive.csv)) covers every original file and every ZIP file member, with SHA-256 and destination or explicit exclusion. All unique vendor-specific archive contents were retained. The only unique archived content discarded is the generic Microsoft .NET runtime redistributable. Vendor installers are kept as opaque reference dependencies, not claimed to be inspected source code.
