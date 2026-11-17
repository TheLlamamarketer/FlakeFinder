# Phase 1 — Architecture and lifecycle

Read [01_inventory.md](01_inventory.md) for path aliases and the evidence standard. This is a source-supported architecture hypothesis, not a recovered block diagram. A string inside a VI can be a saved control, type description, comment, unreachable code or active dependency; those possibilities cannot be resolved by text extraction.

## Overview

```mermaid
flowchart TD
    User[Operator / ShuttlePRO / keyboard / mouse]
    Stage[MarzStage XYR v05.vi — likely transfer main]
    Joy[01_ Joystick Main v3.vi]
    Nikon[Nikon Main v5.vi / separate root v5-3.vi]
    Shared[NikonG / SignalsG / JoystickG / QuickPosAB-G]
    Visa[NI-VISA serial interface]
    Tango[TANGO USB virtual port — XY / apparent R]
    LV[NikonLV COM interfaces]
    Econ[USB Nikon microscope controller — Z / optics]
    Mac[NIS macro files]
    Nis[NIS-Elements — camera capture / averaging / AE]
    Temp[Temperature Control MainVI v5.vi]
    Daq[NI-DAQmx thermocouple acquisition]
    Psu[VISA USB serial — TTi PSU / heater]
    Lin[Separate LinLab software]
    Patch[PatchStar transfer manipulator — inferred association]
    User --> Joy
    User --> Stage
    Stage -. embedded VI paths .-> Joy
    Stage -. embedded VI path to nested v5 .-> Nikon
    Stage -. references .-> Shared
    Nikon -. references .-> Shared
    Joy -. references .-> Shared
    Stage -. VISA references .-> Visa
    Visa -. screenshot and manual .-> Tango
    Nikon -. interface strings .-> LV
    LV -. controller identification .-> Econ
    Joy -. macro filename strings .-> Mac
    Nikon -. macro and executable strings .-> Mac
    Mac --> Nis
    User --> Temp
    Temp -. DAQmx references .-> Daq
    Temp -. VISA and PSU reader references .-> Psu
    User --> Lin
    Lin -. manual / distribution association .-> Patch
```

Dashed edges indicate inferred linkage supported by references, not verified runtime calls. There is no established LabVIEW-to-LinLab link. Neither this diagram nor the macros establish hardware triggering or camera/motion synchronization.

## Main programs and data sharing

`Transfer system.txt` says operators run separate transfer-system and temperature-control programs, and turn on a yellow “Microscope VI” indicator in the transfer window. No file literally named `Transfer system.vi` exists in the supplied tree.

The strongest candidate is `M/MarzStage XYR v05.vi`, which contains paths to `01_ Joystick Main v3.vi` and `Nikon\Nikon Main v5.vi` at C(377396,26919/26946). It also contains the comment “Runs Nikon VI minimized if not running” at C(627884,5109). This fits the operator instructions, but opening its front panel/call hierarchy is needed to confirm the identity.

The root `G/Nikon Main v5-3.vi` is a separate file. The stage's embedded filename does **not** demonstrate that this newer-named copy will be launched. Its supporting names include `Nikon Initial Setup SA.vi`, `NikonG.vi`, `SignalsG.vi`, `JoystickG_shuttlepro.vi` and `QuickPosAB-G.vi` (plain binary references around offsets 128137–128507).

These repeated `G`-named components suggest shared global state. Extracted labels include `Nikon Loop`, `Nikon Err`, `NikonStop` and `JoystickStop`; a successful call graph, state ownership, loop synchronization and thread safety are still unknown. Two different quick-position VI files make dependency resolution significant.

## Controller branches

### Nikon microscope versus camera

The microscope branch has concrete interface-name evidence: `NIKONLVLib.INikonLv` in root main v5-3 at C(183080,28358), and `NIKONLVLib.IZDrive` in `N/NewPCtest.vi` at C(3664,550). `N/Nikon Initial Setup SA.vi` contains `ZDrive`, `Position`, `Speed`, `SoftwareLowerLimit` at stream 76052, decoded offsets 2059,1200,1180,1214 respectively. These names support use of Nikon's COM object model.

They do not reveal whether the running program attaches to an existing server, constructs a new object, explicitly connects, selects an instrument, refreshes a device list, or borrows a reference from another VI. Consequently, the folder has **not yet explained the earlier Python COM failure**. It also provides no reason to replace the user's working `NikonFocus.py` route. The later comparison should check those precise construction/connection steps.

The camera branch instead has readable NIS macros and embedded `nis_ar.exe`. `capture.mac` selects the `Color` document and requests `AutoCapture()`. Output destination, file type and actual image pipeline are not specified by those two lines. The supplied screenshot lists DS-Ri2, while the current system uses DS-Fi3. Direct Python DSCam acquisition remains a separate implementation; no direct DSCam call path has been established from this LabVIEW inventory.

### Märzhäuser stage

`Initialize sub.vi` contains `VISA Configure Serial Port` references; stage v05 includes VISA resource labels, `ASRL4::INSTR`, reply-list, go-to and calibration subVI names. The manual and screenshot support a USB virtual serial connection to TANGO. The configuration explicitly distinguishes X, Y and R, but does not establish the physical actuator connected to each controller axis. In particular, a controller axis called Z must not automatically be equated with Nikon microscope focus.

Stage v05 references matrix multiply/inverse/dot-product libraries. This is evidence of numerical machinery available in that VI, not proof of a specific sample registration or rotation-compensation formula. Its transform, units, center of rotation and sign conventions belong to Phase 2/3 inspection.

### Transfer manipulator

The folder contains a PatchStar manual and separate LinLab software/shortcut. The shortcut points to Scientifica's `LinLabII.exe`; the archive includes installers, not exposed VI control source. PatchStar is therefore a plausible additional transfer manipulator, but the supplied evidence does not yet say how many such manipulators exist, which axes are motorized in this installation, or whether LabVIEW commands them at all.

Keep three concepts separate during later inspection: TANGO's apparent rotation axis, Nikon focus Z, and any manipulator axes. The Shuttle picture's `Z1/Z2` labels alone are insufficient to map physical axes; root Nikon v5-3 also contains quick-refocusing comments referring to saved positions.

### Temperature / heater

`H/Temperature Control MainVI v5.vi` references NI-DAQmx thermocouple creation/read/start/stop/clear VIs, `PID_mod.vi`, `TTi PSU Read V and I v3.vi`, and VISA serial configuration. This supports a temperature-read → regulator → power-supply structure, but does not establish the actual wiring or parameters.

The file contains comments/messages about setting voltage to zero, a 1.6 A current limit, shutting heating off after three hours, and checking whether temperature responds within two minutes (streams 212464 and 249172). These are **protection intent**, not verified protection behavior. The active thermocouple configuration, failure branches and guaranteed shutdown on exception remain unknown. Generic help text embedded in DAQ components is not evidence that all listed DAQ modes are configured.

## Initialization, errors and shutdown

| Stage of operation | Evidence actually available | Unresolved detail |
|---|---|---|
| Operator startup | `Transfer system.txt`, lines 1–6: controllers/light source on, transfer and temperature VIs run, microscope indicator enabled | Exact main VI names/versions, launch order at code level, automatic motion on initialization |
| Stage initialization | `Initialize sub.vi`, VISA serial references, comments about connected motors; main v05 configuration filenames | Whether this particular helper is called by v05, serial settings actually wired, identification handshake, initialization writes |
| Nikon initialization | Main references setup SA; setup carries Nikon/Z-drive reference labels, speed and software lower-limit names | COM creation versus attachment, reference lifetime, connection retry and device selection |
| Normal operation | Shared VI references, stage reply-list helpers, time-delay helpers, camera macros | Polling frequencies, blocking behavior, queueing and frame/motion timing |
| Error handling | Error clusters/help strings, `Clear Errors.vi`, Nikon error/stop names; historical `TestStage.txt` errors | Which errors are cleared, logged or propagated; whether clearing masks an unsafe state |
| Nikon shutdown | Operator instructions: open microscope VI and press its `EXIT` first | Does every exit release COM references and stop any outstanding operation? Old `Close_NikonLV.vi` is present, but its use by current main is not established. |
| Transfer shutdown | Operator then presses transfer-system `EXIT` | Does it stop movement, wait for stop confirmation and release VISA on all paths? |
| Heater shutdown | Operator switches heating OFF, exits temperature VI, checks supply reads 00.00 V | Whether software shutdown guarantees this without the manual check |
| Other equipment | Operator checks vacuum switches, loadlock and light-source usage | No automatic software interface or interlock established |

The operator sequence above records the supplied document. It is **not a new run instruction** and was not executed. The stated shutdown order is useful evidence of lifecycle coupling, but not proof of resource cleanup.

## What can be inspected without LabVIEW

1. Every supplied path, size and hash; all text/macros/driver descriptors.
2. Vendor PDF contents and the two supplied screenshots.
3. ZIP member lists and the LinLab shortcut's embedded target.
4. Printable references, labels and comments in VI/control files, including selected zlib-compressed sections, with reproducible byte offsets.

What cannot presently be established: actual block diagrams, dataflow wiring, active case branches, exact COM property/invoke-node settings, connector signatures, run-time overrides, type-library resolution, execution order, complete dependency resolution, or effective motion/error protection. No graphical LabVIEW environment was accessed during this analysis.

## Manual inspection needed before relying on this architecture

This is an inspection list, not an instruction to run hardware programs. Open copies for inspection without pressing Run. Export readable diagrams and the VI hierarchy where possible, including connector panes and constants; do not save upgraded originals over the supplied source.

| Priority | VI / resource | Evidence to obtain |
|---|---|---|
| 1 | `M/MarzStage XYR v05.vi` | Front panel identity; call hierarchy and launched paths; VISA Open/config/read/write/close wiring; startup actions; axis names/units; exact loaded `QuickPosAB-G.vi` path |
| 1 | Root `Nikon Main v5-3.vi` versus nested `Nikon Main v5.vi` | Which file is actually used; full dependency paths; ActiveX class/type-library selection; object creation and connection; exit path |
| 1 | `N/Nikon Initial Setup SA.vi`, `NewPCtest.vi`, `OLD VIs/Init_NikonLV.vi`, `Close_NikonLV.vi` | Reference source, device selection, property versus invoke nodes, speed/lower-limit writes, cleanup; whether old helpers remain reachable |
| 1 | Running lab-PC configuration, recorded without starting this application | Actual camera, controller and port identities; installed Nikon/LabVIEW/NI-VISA/DAQmx versions and bitness; resolve historical COM3/COM4/ASRL differences |
| 2 | `Initialize sub.vi`, `COM scanner.vi`, `Standard reply list.vi`, `Standard reply list pos.vi`, `GoTo XY sub.vi`, `Calibrate sub.vi` | Serial protocol/constants, response framing, timeout/error cases; identification versus motion-producing initialization |
| 2 | Nikon state-update VIs; `SignalsG`, `NikonG`, joystick global and both quick-position globals | Shared-state schema, lifecycle flags, units, saved-focus semantics and duplicate resolution |
| 2 | `01_ Joystick Main v3.vi`, system-execution/document-opening nodes | Actual macro launching and NIS application/edition; working directory; whether AE or averaging is changed automatically |
| 2 | Temperature main v5, PID and PSU reader v3 | Exact DAQ device/channel/type; serial settings; sensor failure behavior; voltage-off paths; which protection messages correspond to active code |
| 3 | LinLab installation/configuration and physical manipulator labels | Whether PatchStar is the transfer mechanism; number of units; any supplied automation API/protocol or actual LabVIEW connection |

Phase 1 has identified the available evidence and its limits. Controller capability claims, proposed movement tests, the detailed Python comparison and implementation priorities remain deferred to the approved subsequent phases.
