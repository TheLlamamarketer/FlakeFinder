# Phase 1 — Inventory

## Scope and evidence standard

This is a static analysis of the supplied `Glovebox v5-3/` folder, including the transfer stage and temperature system. Its contents appear to describe an older glovebox installation; they must not be treated as a current lab-PC configuration.

Evidence labels used here:

- **Text/image verified:** actual readable configuration, macro, operator instructions, driver descriptor or supplied screenshot.
- **Binary-string verified:** the specified text occurs inside a VI or shortcut. This establishes the presence of a reference, label or comment, but not execution, wiring, parameter values, error handling or reachability.
- **Manual documented:** the bundled vendor manual describes the equipment/interface. This does not prove the installed hardware or software uses it.
- **Inferred/unknown:** an architectural interpretation or a question requiring LabVIEW inspection or lab verification.

The user reports that existing Python has successfully read XYZ and moved Nikon Z by ±1 µm, and has separately acquired DS-Fi3 images. Those are accepted as reported hardware results; this analysis does not replace or invalidate that implementation. No new hardware test was performed here.

## Contents at a glance

There are **138 standalone files, 1,884,964,524 bytes** (1.885 GB decimal):

| Type | Count | Inspection performed |
|---|---:|---|
| LabVIEW `.vi` | 41 | File inventory, hashes, plain and decompressed string extraction; no diagrams |
| LabVIEW `.ctl` | 1 | Same limitations as VIs |
| PDFs | 22 | Text extraction, title/interface inventory; detailed capabilities deferred |
| NIS `.mac` | 16 | Read the commands directly |
| `.txt` | 13 | Read configs/instructions and inspect historical logs |
| `.xml` | 1 | Read Nikon `ECON.xml` |
| `.bat` | 2 | Read only; never execute |
| `.ini` | 2 | Read driver-test configurations |
| PNG screenshots | 2 | Visually inspected |
| Windows `.lnk` | 1 | Extracted embedded target path; not launched |
| ZIPs | 2 | Enumerated all members; no installer execution |
| EXE / DLL / SYS / INF / CAT / ICO | 12 / 7 / 4 / 6 / 5 / 1 | Inventory and hashes; read relevant INF descriptors; no binary execution |

No standalone `.lvproj`, `.lvlib`, `.lvclass`, `.llb`, `.tlb` or `.ocx` is present. References to NI libraries inside VIs are dependencies, not files supplied here. This folder is not a demonstrably self-contained LabVIEW project export. ZIP listings contain installer/software distribution files, not additional `.vi` sources.

The 1,777,811,360-byte `NIS_NII_5.21.02_b1487_64bit.exe` accounts for about 94% of the folder. It is an executable package whose filename suggests the relevant Nikon software version, not readable application source. It was neither unpacked nor installed. No files were deleted or excluded from Git by this analysis.

## Software families

Paths below use these aliases, solely to keep the tables readable:

- `G` = `Glovebox v5-3/`
- `T` = `G/Transfer system 5-3/Transfer System/`
- `M` = `T/Marzhauzer stage/` (spelling as supplied)
- `N` = `T/Nikon/`
- `H` = `T/02 Temperature Control TTi PSU/`
- `D` = `G/Transfer system 5-3/System manuals/`

| Family / files | What is established | What remains unknown |
|---|---|---|
| `M/MarzStage XYR v02.vi` through `v05.vi` | Four stage-program versions. `v05` contains `01_ Joystick Main v3.vi`, `Nikon\Nikon Main v5.vi`, and configuration filenames at C(377396,26919), C(377396,26946), C(377396,27541/28421/28846). | Which version is the lab's current entry point; exact execution graph and axis map. |
| `M/Initialize sub.vi`, `COM scanner.vi`, `Calibrate sub.vi`, `GoTo XY sub.vi`, reply-list VIs, old XY/speed readers, `Control 1.ctl` | Named supporting components. `Initialize sub.vi` contains VISA serial-configuration references. | Their callers, command sequences, units, timeouts and recovery branches. |
| `G/Nikon Main v5-3.vi` and `N/Nikon Main.vi`, `v3`, `v4`, `v5` | Five Nikon main versions. Root `v5-3` includes `NIKONLVLib.INikonLv` at C(183080,28358), plus system-execution/document-opening references. | Whether root `v5-3` supersedes the nested `v5`. Stage `v05` specifically names nested `v5`, not root `v5-3`. |
| `N/Nikon Initial Setup SA.vi`, two state-update VIs, `NewPCtest.vi`, four `OLD VIs` | Setup VI contains `ZDrive`, `Position`, `Speed`, `SoftwareLowerLimit`; `NewPCtest.vi` contains `NIKONLVLib.IZDrive`. | Exact COM object creation/attachment, selected instrument, property-call conventions and teardown. |
| `T/01_ Joystick Main v1.vi`, `v2.vi`, `v3.vi` | `v3` references LabVIEW input-device initialization/acquisition/close VIs and the camera macros. | Runtime bindings, debounce, loop rates and button priority. |
| `T/NikonG.vi`, `SignalsG.vi`, `JoystickG_shuttlepro.vi`, both copies of `QuickPosAB-G.vi` | Shared names referenced by Nikon/stage/joystick programs. `SignalsG` references include Nikon loop/error/stop names. | The apparent shared-state/global-VI design must be checked in LabVIEW. The two `QuickPosAB-G.vi` files have different hashes. |
| Four temperature main versions; three `TTi PSU Read V and I` versions; `PID_mod.vi` | `Temperature Control MainVI v5.vi` references DAQmx thermocouple acquisition, VISA serial configuration, PID and PSU reader v3. | Temperature hardware model/channel, thermocouple type and wiring; effective protection settings. |
| `.mac` files | Directly readable NIS acquisition, averaging, exposure and nosepiece commands. | Which NIS edition runs them, camera selected, output destination/format, and whether the macros are invoked successfully. |
| LinLab ZIP and shortcut | Separate Scientifica software distribution and executable target. | Whether LabVIEW directly controls the manipulator or operators use LinLab independently. No direct integration established. |

## Readable camera and objective commands

These are literal commands in the supplied files; they were not executed.

| File (relative to `T`) | Contents | Interpretation limit |
|---|---|---|
| `capture.mac`, `capture(1).mac` | `ActivateDocument("Color");` then `AutoCapture();` | NIS workflow; no explicit save path, TIFF format or SDK transfer code here. |
| `AEswich.mac` | `CameraCmd_AutoExposure();` | Cannot infer persistent toggle behavior solely from filename. |
| `average_2.mac`, `_4`, `_16`, `_32` | `CameraSet_Average(1, N);` | Explicit requested averaging values; not proof of camera-native versus application-side averaging. |
| `average_no.mac` | `CameraSet_Average(1, 0);` | Literal zero setting; runtime semantics not tested. |
| `NIS Elements commands.txt` | Nosepiece positions `0–4`; `CameraSet_ToggleAE(1, 0);`; `CameraCmd_AutoExposure();` | Notes contain an additional AE command not used by `AEswich.mac`. |
| `Nikon/SET_NIS_nosepiece5x.mac`, `10x`, `20x`, `50x`, `100x` | `Stg_SetNosepiecePosition(0)` through `(4)` respectively | Direct filename-to-index mapping in these macros. Not a verified physical turret order today. |
| `Nikon/lens.mac` | `Stg_SetNosepieceObjectiveName(1,"2");` | Name-setting command; not a measured scale calibration. |
| `Nikon/runCapture.bat` | `auto_capture.mac` | Referenced filename is absent; existing `capture.mac` is a different filename. |
| `Nikon/runscript.bat` | Calls `C:\Program Files\Nikon\LV-Series\Samples\Scripts\ShowStatus.vbs`, then `ping localhost -t` | External VBS is absent. The ping is not evidence of a TCP/IP hardware protocol. |

`01_ Joystick Main v3.vi`, compressed stream at file offset 1816, contains the seven filenames for averaging, AE and capture. Root `Nikon Main v5-3.vi` contains `nis_ar.exe` and the five objective macro names at stream 129648. Together these support a NIS-mediated camera path, not an established direct DSCam implementation in this LabVIEW folder.

## Configuration and saved state

| Source | Verified contents | Interpretation |
|---|---|---|
| `M/TravelRangeLimits.txt`, lines 1–2 | `43.270 25.603 76.000 50.800 385.00 61.556 0`; labels `CentreX CentreY FullX FullY FullR R0 Z0` | Historical center/range/reference data. Units, enforcement and validity today are unverified. Do not use as safe automation limits. |
| `M/TravelRangeLimits_backup.txt`, line 1 | `30.350 17.558 52.900 50.500 390.500 60.900` | Different values and six fields versus seven in the current file. Schema/version difference needs inspection. |
| `M/AxisDirectionCfg.txt`, line 1 | `1 0` | Two flags; exact axis association and sign convention unknown. |
| `M/PositionListCurrent.txt` | Five indexed XY pairs; first two `(28.140,25.924)`, `(42.282,29.036)`, remaining zero | Saved historical positions, not current safe destinations. |
| `M/test.txt`, `M/test2.txt`, `Transfer system 5-3/test.txt` | Indexed numeric XY-like tables | No timestamps, units or test descriptions supplied. |
| `M/TestStage.txt` | Triples, status-like strings including `JJJ-.-`, `MMJ-.-`, `MJJ-.-`, `a01`, `a02`; repeated `error - zero b` | Historical diagnostic data. The same error string occurs in `Initialize sub.vi` at C(90844,1633). Its cause is not established. |
| `N/ConfigObj.txt` | Five `8500` values; `Berlin`; `last position 100->50` | Likely per-objective state/settings, but not verified focus offsets, safe heights or µm/pixel. |
| `G/ECON.xml`, `NOSEPIECE` | Slots 1–5 carry codes 157,158,167,168,178; `<SAFETY LOCK="ON"/>` | Nikon setup values. Do not equate its one-based slots with macro zero-based indices without checking. |
| `G/ECON.xml`, `CONTROL/FOCUSDRIVE` | `ALF MODE="ON"`; focus compensation 728,718,719,718,715 for positions 1–5; 0 for 6–7; upper 19000, lower -1000 | Explicit saved focus configuration. Does not establish current applied limits, units, measured stage geometry or installed autofocus hardware. |
| `G/ECON.xml`, `INTERLOCK` | Observation/illumination/aperture/filter configuration; many optional entries disabled | Configuration presence does not prove operational collision protection. |
| Driver `MSConfig.ini` files | Internal/external loopback, DTR/DSR, RTS/CTS, baud test list 1200/9600/57600/115200 | Driver diagnostic settings, not proof of the stage application's selected serial parameters. |

## Devices and external dependencies

| Device / dependency | Evidence | Status |
|---|---|---|
| Nikon LV microscope / Z drive / optical components | LV-ECON manual; `ECON.xml`; Nikon VIs with `NIKONLVLib.INikonLv` and `IZDrive`; screenshot `Nikon USB Microscope` | Strong evidence for a Nikon microscope-control path using COM interfaces and a USB-connected controller. Exact connection sequence remains unread. |
| Nikon camera via NIS | Macros and `nis_ar.exe`; screenshot `Nikon DS-Ri2 Camera Driver` | Historical camera driver differs from current user-reported DS-Fi3. No basis to assume camera settings or formats transfer unchanged. |
| Märzhäuser TANGO / SCANplus stage / apparent rotation axis | XYR VI names, `FullR/R0` fields, TANGO and SCANplus manuals, USB controller/port screenshot | XY and rotation intent is clear; physical third-axis mechanism and mapping remain unverified. Nikon focus is a separate software branch. |
| Scientifica PatchStar transfer manipulator | `PatchStar User Manual 6.0.pdf`; LinLab ZIP; shortcut target `C:\Program Files (x86)\Scientifica\LinLab2\LinLabII.exe` at B(623) | Plausible transfer manipulator. Supplied VI strings do not establish a direct LabVIEW control connection or API. |
| TTi EL302P-USB heater power supply | EL302P manual, PSU VIs, USB virtual-port INF; screenshot `ELP-USB Series PSU (COM4)` | Serial-over-USB path strongly supported. EX355P documentation is included in the shared vendor distribution, not evidence of a second installed PSU. |
| Temperature input | Main temperature v5 references DAQmx thermocouple channels and `nilvaiu.dll` / `DAQReadNChan1Samp1DF64` | Requires NI-DAQmx; actual acquisition device and channel unconfirmed. |
| ShuttlePRO v2 / keyboard / mouse | Input-device VIs, driver installer, `ShuttleMapping.png` | Mapping image shows capture, AE, averaging, BF/DF, transfer on/off, objective changes, Z1/Z2. Z1/Z2 labels do not establish two independent physical focus drives. |
| ERGODRIVE | Supplied operating manuals | Accessory documented; installation/use not established solely by its manual. |
| Intensilight C-HGFI / C-HGFIE | Combined-model manual and operator instructions | Exact installed variant unknown. Manual's RS-232/external shutter path is explicitly for C-HGFIE; do not assume it exists on C-HGFI. |
| Vacuum box / loadlock | `Transfer system.txt` shutdown checklist | Physical equipment mentioned; no software control interface established. |
| LabVIEW runtime/development libraries | VI references to VISA, inputDevices.llb, timing/error/system/browser libraries, NI_Matrix.lvlib, NI_AALBase.lvlib and `lvanlys.dll` | Dependencies referenced, not bundled as a complete application environment. Version/bitness must be checked in LabVIEW. |

The screenshot shows Tango on COM3 and PSU on COM4. However, stage `v05` contains `ASRL4::INSTR`, and temperature `v5` contains both `ASRL3::INSTR` and `COM4`. These are inconsistent historical clues, not a resolved port map. VISA defaults, saved controls and runtime configuration may differ.

The supplied TANGO Desktop manual documents RS-232 or USB host connection (physical PDF page 5). Its page 6 describes RS-232 defaults of 57600 baud, 8 data bits and 2 stop bits, and automatic USB baud adjustment. The `baud rate (9600)` string in LabVIEW's serial-configure component is not proof that the application uses 9600: wiring may override a default label.

## Archives, duplicate files and absent dependencies

The LinLab ZIP contains five entries: Scientifica icon, a LinLab 1 manual, `Setup.exe`, a LinLab 1 setup executable and a .NET 4 redistributable. It is distribution material, not an exposed manipulator API/source library. SwitchBoard ZIP contains its directory, two manuals and an installer. See [archives.json](evidence/archives.json) for exact names/sizes.

SHA-256 confirms identical copies of the TANGO Desktop English manual and ERGODRIVE manual, and of the three `(1)` camera macros with their unsuffixed counterparts. The two `QuickPosAB-G.vi` files are **not** identical. Root Nikon `v5-3` and nested Nikon `v5` are also different. No duplicate was removed.

Dependencies requiring attention when opening the VIs include:

- Nikon LV COM type library/registered server and its original bitness/version; the registration/package contents were not executed or resolved here.
- The correct NIS executable/edition: embedded `nis_ar.exe` differs from the current BR context; compatibility is not established by the installer filename.
- VISA and NI-DAQmx, LabVIEW standard libraries, analysis libraries, and the actual DAQ device configuration.
- External `ShowStatus.vbs` and missing `auto_capture.mac` if those batch files are still used.
- Working directory and VI search-path resolution, especially because the root `Nikon Main v5-3.vi` is separated from supporting VIs under `Transfer system 5-3/Transfer System/`.
- Which of the several versioned main VIs and two different quick-position globals the live application actually loads.

All original files remain preserved. The complete linked VI/control and PDF inventories follow; all other files, including every driver binary, are individually listed in [files.csv](evidence/files.csv).


## Complete VI and control inventory

Every entry below requires LabVIEW for graphical inspection; names are not behavior guarantees. Paths are relative to `Glovebox v5-3/`.

| File | Bytes |
|---|---:|
| [Nikon Main v5-3.vi](../../hardware_reference/glovebox/Nikon%20Main%20v5-3.vi) | 255,519 |
| [Transfer system 5-3/Transfer System/01_ Joystick Main v1.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/01_%20Joystick%20Main%20v1.vi) | 38,228 |
| [Transfer system 5-3/Transfer System/01_ Joystick Main v2.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/01_%20Joystick%20Main%20v2.vi) | 53,228 |
| [Transfer system 5-3/Transfer System/01_ Joystick Main v3.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/01_%20Joystick%20Main%20v3.vi) | 56,556 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/PID_mod.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/PID_mod.vi) | 26,939 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/Temperature Control MainVI v2.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/Temperature%20Control%20MainVI%20v2.vi) | 244,261 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/Temperature Control MainVI v3.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/Temperature%20Control%20MainVI%20v3.vi) | 283,329 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/Temperature Control MainVI v5.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/Temperature%20Control%20MainVI%20v5.vi) | 282,401 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/Temperature Control MainVI.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/Temperature%20Control%20MainVI.vi) | 244,034 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/TTi PSU Read V and I v2.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/TTi%20PSU%20Read%20V%20and%20I%20v2.vi) | 64,459 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/TTi PSU Read V and I v3.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/TTi%20PSU%20Read%20V%20and%20I%20v3.vi) | 78,619 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/TTi PSU Read V and I.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/TTi%20PSU%20Read%20V%20and%20I.vi) | 67,316 |
| [Transfer system 5-3/Transfer System/JoystickG_shuttlepro.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/JoystickG_shuttlepro.vi) | 6,112 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Calibrate sub.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Calibrate%20sub.vi) | 30,797 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/COM scanner.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/COM%20scanner.vi) | 10,231 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Control 1.ctl](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Control%201.ctl) | 6,778 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/GoTo XY sub.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/GoTo%20XY%20sub.vi) | 20,303 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Initialize sub.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Initialize%20sub.vi) | 132,306 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/MarzStage XYR v02.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/MarzStage%20XYR%20v02.vi) | 341,457 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/MarzStage XYR v03.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/MarzStage%20XYR%20v03.vi) | 668,285 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/MarzStage XYR v04.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/MarzStage%20XYR%20v04.vi) | 871,153 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/MarzStage XYR v05.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/MarzStage%20XYR%20v05.vi) | 917,737 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Old Vis/Read Speed sub.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Old%20Vis/Read%20Speed%20sub.vi) | 47,746 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Old Vis/Read XY sub.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Old%20Vis/Read%20XY%20sub.vi) | 104,891 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Standard reply list pos.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Standard%20reply%20list%20pos.vi) | 4,775 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Standard reply list.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Standard%20reply%20list.vi) | 27,907 |
| [Transfer system 5-3/Transfer System/Nikon/NewPCtest.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/NewPCtest.vi) | 7,449 |
| [Transfer system 5-3/Transfer System/Nikon/Nikon Initial Setup SA.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/Nikon%20Initial%20Setup%20SA.vi) | 79,134 |
| [Transfer system 5-3/Transfer System/Nikon/Nikon Main v3.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/Nikon%20Main%20v3.vi) | 227,817 |
| [Transfer system 5-3/Transfer System/Nikon/Nikon Main v4.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/Nikon%20Main%20v4.vi) | 237,669 |
| [Transfer system 5-3/Transfer System/Nikon/Nikon Main v5.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/Nikon%20Main%20v5.vi) | 251,393 |
| [Transfer system 5-3/Transfer System/Nikon/Nikon Main.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/Nikon%20Main.vi) | 205,794 |
| [Transfer system 5-3/Transfer System/Nikon/Nikon State Update SA v2.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/Nikon%20State%20Update%20SA%20v2.vi) | 45,784 |
| [Transfer system 5-3/Transfer System/Nikon/Nikon State Update SA.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/Nikon%20State%20Update%20SA.vi) | 60,381 |
| [Transfer system 5-3/Transfer System/Nikon/OLD VIs/Close_NikonLV.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/OLD%20VIs/Close_NikonLV.vi) | 6,137 |
| [Transfer system 5-3/Transfer System/Nikon/OLD VIs/Init_NikonLV.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/OLD%20VIs/Init_NikonLV.vi) | 29,160 |
| [Transfer system 5-3/Transfer System/Nikon/OLD VIs/Nikon Initial Setup.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/OLD%20VIs/Nikon%20Initial%20Setup.vi) | 37,027 |
| [Transfer system 5-3/Transfer System/Nikon/OLD VIs/Nosepice.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/OLD%20VIs/Nosepice.vi) | 8,264 |
| [Transfer system 5-3/Transfer System/Nikon/QuickPosAB-G.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Nikon/QuickPosAB-G.vi) | 4,472 |
| [Transfer system 5-3/Transfer System/NikonG.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/NikonG.vi) | 4,722 |
| [Transfer system 5-3/Transfer System/QuickPosAB-G.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/QuickPosAB-G.vi) | 4,984 |
| [Transfer system 5-3/Transfer System/SignalsG.vi](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/SignalsG.vi) | 5,860 |

## Complete standalone PDF inventory

Page counts use physical PDF pages, including covers. Three further PDF member entries are inside the ZIP listings: one LinLab manual and two SwitchBoard manuals. Archive contents were listed but those PDF members were not text-extracted.

| File | Pages |
|---|---:|
| [Transfer system 5-3/System manuals/ERGODRIVE operating manual.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/System%20manuals/ERGODRIVE%20operating%20manual.pdf) | 25 |
| [Transfer system 5-3/System manuals/Hotplate power supply manual, EL302P-USB.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/System%20manuals/Hotplate%20power%20supply%20manual%2C%20EL302P-USB.pdf) | 40 |
| [Transfer system 5-3/System manuals/Light source manual, Intensilight-C-HGFI.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/System%20manuals/Light%20source%20manual%2C%20Intensilight-C-HGFI.pdf) | 33 |
| [Transfer system 5-3/System manuals/Microscope controller manual, LV-ECON-E.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/System%20manuals/Microscope%20controller%20manual%2C%20LV-ECON-E.pdf) | 59 |
| [Transfer system 5-3/System manuals/PatchStar User Manual 6.0.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/System%20manuals/PatchStar%20User%20Manual%206.0.pdf) | 34 |
| [Transfer system 5-3/System manuals/XY stage controller manual, TANGO Desktop.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/System%20manuals/XY%20stage%20controller%20manual%2C%20TANGO%20Desktop.pdf) | 17 |
| [Transfer system 5-3/System manuals/XY stage datasheet, SCANplus 75x50.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/System%20manuals/XY%20stage%20datasheet%2C%20SCANplus%2075x50.pdf) | 1 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/PSU Drivers and Software/EL302P-USB _ EX355P-USB Power Supplies - Iss 3/EL302P-USB Instruction Manual Iss 3.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/PSU%20Drivers%20and%20Software/EL302P-USB%20_%20EX355P-USB%20Power%20Supplies%20-%20Iss%203/EL302P-USB%20Instruction%20Manual%20Iss%203.pdf) | 42 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/PSU Drivers and Software/EL302P-USB _ EX355P-USB Power Supplies - Iss 3/EX355P-USB Instruction Manual Iss 3.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/PSU%20Drivers%20and%20Software/EL302P-USB%20_%20EX355P-USB%20Power%20Supplies%20-%20Iss%203/EX355P-USB%20Instruction%20Manual%20Iss%203.pdf) | 46 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/PSU Drivers and Software/EL302P-USB _ EX355P-USB Power Supplies - Iss 3/PSU Sequencer/read_me.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/PSU%20Drivers%20and%20Software/EL302P-USB%20_%20EX355P-USB%20Power%20Supplies%20-%20Iss%203/PSU%20Sequencer/read_me.pdf) | 3 |
| [Transfer system 5-3/Transfer System/02 Temperature Control TTi PSU/PSU Drivers and Software/EL302P-USB _ EX355P-USB Power Supplies - Iss 3/USB Driver/USB readme.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/02%20Temperature%20Control%20TTi%20PSU/PSU%20Drivers%20and%20Software/EL302P-USB%20_%20EX355P-USB%20Power%20Supplies%20-%20Iss%203/USB%20Driver/USB%20readme.pdf) | 1 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Accessories/ERGODRIVE/ERGODRIVE_Operating_Manual_DE-EN_130227.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/Accessories/ERGODRIVE/ERGODRIVE_Operating_Manual_DE-EN_130227.pdf) | 25 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Accessories/LED 100/LED_100_Data_Sheet_EN_140409.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/Accessories/LED%20100/LED_100_Data_Sheet_EN_140409.pdf) | 2 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Accessories/LED 100/LED_100_Datenblatt_DE_140409.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/Accessories/LED%20100/LED_100_Datenblatt_DE_140409.pdf) | 2 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Accessories/LED 100/LED_100_Operating_Manual_EN_101001.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/Accessories/LED%20100/LED_100_Operating_Manual_EN_101001.pdf) | 9 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Instruction Sets/Emulated Instruction sets/Ludl _ ASI/TANGO_Instruction_Set_ASI_LEP_EN_090907.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/Instruction%20Sets/Emulated%20Instruction%20sets/Ludl%20_%20ASI/TANGO_Instruction_Set_ASI_LEP_EN_090907.pdf) | 13 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Instruction Sets/Emulated Instruction sets/Venus 1 _ 2/TANGO_Instruction_Set_Venus_EN_131022.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/Instruction%20Sets/Emulated%20Instruction%20sets/Venus%201%20_%202/TANGO_Instruction_Set_Venus_EN_131022.pdf) | 60 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/Instruction Sets/TANGO native/TANGO_Instruction_Set_141020.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/Instruction%20Sets/TANGO%20native/TANGO_Instruction_Set_141020.pdf) | 156 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/TANGO Desktop/Documentation/TANGO_Desktop_Betriebsanleitung_DE_130409.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/TANGO%20Desktop/Documentation/TANGO_Desktop_Betriebsanleitung_DE_130409.pdf) | 17 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Drivers _ Documentation/TANGO Desktop/Documentation/TANGO_Desktop_Operating_Manual_EN_130409.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Drivers%20_%20Documentation/TANGO%20Desktop/Documentation/TANGO_Desktop_Operating_Manual_EN_130409.pdf) | 17 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Software/SwitchBoard/Documentation/SwitchBoard_Bedienungsanleitung_DE_130626.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Software/SwitchBoard/Documentation/SwitchBoard_Bedienungsanleitung_DE_130626.pdf) | 41 |
| [Transfer system 5-3/Transfer System/Marzhauzer stage/Marzhauser CD/Software/SwitchBoard/Documentation/SwitchBoard_Operating_Manual_EN_130626.pdf](../../hardware_reference/glovebox/Transfer%20system%205-3/Transfer%20System/Marzhauzer%20stage/Marzhauser%20CD/Software/SwitchBoard/Documentation/SwitchBoard_Operating_Manual_EN_130626.pdf) | 40 |
