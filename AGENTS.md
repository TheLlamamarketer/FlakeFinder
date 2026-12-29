# FlakeFinder — Project Context and Development Instructions

## Current application entry points

Use `python -m flakefinder doctor` for offline environment checks and `ff.ps1` for operator commands. Read [the current reconstruction state](docs/project_state.md) and [the operating procedure](docs/operation.md) before changing live workflows. The original acquisition milestone below records the basis for the current drivers. The SDK examples and vendor references are available through [the verified archive manifest](docs/inventory/archive.csv).

## Laboratory development and safety

- Work in small, reviewable steps. Inspect working Python and LabVIEW code before replacing it. Use Git commits to preserve working states before significant changes. Treat existing programs as evidence of working behavior. A diagnostic failure applies to the specific operation and session that produced it.
- Preserve existing experimental data unless the user explicitly authorizes changes. Obtain explicit approval before modifying installed Nikon software, SDK DLLs, drivers, LabVIEW programs or system configuration.
- File inspection, offline tests, simulations and analysis of saved data can proceed autonomously. On the lab PC, read hardware positions and status, acquire frames when the camera is available, and run short experiments with verified interfaces. Repeat previously approved motion within its verified safe bounds after checking controller identity, exclusive control, target limits and sample/objective clearance.
- Obtain explicit approval for the first movement with a new controller implementation, unverified directions or bounds, large or unattended travel, homing, limit or firmware changes, driver changes, unvalidated coordinated movement, and actions that could cause a collision. Keep hardware interlocks and protective limits in effect.
- Before introducing a hardware test, record the unknown, the smallest experiment, the success criterion, what failure establishes and what action follows. Advance when a capability is sufficiently demonstrated.
- Record initial settings and positions. Use configurable local acquisition storage, unique output paths and concise permanent reports in the repository. Stop on unexpected motion, lost position feedback or unsafe state. Failed motion commands are never retried automatically.
- The repository is used on both home and lab computers. Confirm the current host and hardware availability before running hardware operations. Keep edits focused and visible for review when working on the lab PC.
- Use the installed Nikon automation server for current acquisition. Do not use the generated `2d-finder/shared/hardware/NikonLV.py` interface for development, runtime binding, or performance diagnostics.

## Project overview

FlakeFinder is a Python-based project for automating optical microscopy of exfoliated two-dimensional materials (MoS₂, WSe₂, hBN, etc.).

The intended system will eventually scan substrates, detect candidate flakes, record their stage positions, and distinguish optical regions corresponding to different layer thicknesses.

Direct acquisition is established on documented profiles. Preserve the verified acquisition path and keep offline replay separate from attended hardware qualification.

## Offline acceptance

Start with one PDMS sample on glass. Prioritize focus quality and a surface estimate that can follow local changes, then WSe2 controls and hBN visibility. Keep chip-edge plane estimation and multi-chip automation secondary. Score withheld heights before revealing them. Keep rejected fields visible in scan coverage. Require a matching material, substrate and camera profile before transferring colour thresholds. See [the offline audit](docs/offline_audit.md).

## Hardware and environment

- Microscope: Nikon optical microscope with Nikon LV-series control interfaces.
- Camera: **Nikon DS-Fi3**, connected through USB.
- Camera software: **NIS-Elements BR 5.21.02**, build 1487, 64-bit.
- Camera resolution: 2880 × 2048 pixels.
- XY stage: Märzhäuser/Tango-controlled motorized stage, previously accessed over serial COM7.
- Focus: Nikon Z-drive. Hardware autofocus is not yet installed.
- Laboratory PC: Windows 10, Intel Core i5-9500, six CPU cores, 32 GB RAM, Intel UHD Graphics 630.
- Python: 64-bit Python, running successfully in VS Code.

The laboratory PC cannot be upgraded. Prefer efficient CPU-based solutions.

## Repository structure

Relevant existing files include:

- `KsCamExample/SDK/DSCam.dll` — Nikon camera SDK.
- `KsCamExample/SDK/DSCam.lib` — C/C++ linking library.
- `KsCamExample/SDK/include/` — Nikon SDK header files.
- `KsCamExample/SDK/Cam.py` — incomplete Python example.
- `KsCamExample/DlgCamera.cpp` — C++ acquisition example.
- `flakefinder/hardware/probing.py` — SDK declarations and frame validation.
- `flakefinder/hardware/DSCam.dll` — verified runtime copy of the Nikon SDK.
- `flakefinder/hardware/camera.py` — DS-Fi3 acquisition used by `ff.ps1 capture`.

Check the actual files before making assumptions about their contents.

## Confirmed results from the physical Nikon DS-Fi3

The following tests have succeeded on the real laboratory computer:

1. Nikon's `DSCam.dll` loads successfully into 64-bit Python using `ctypes`.
2. `CAM_OpenDevices()` returns success (`0`).
3. Five devices are enumerated, including simulator entries.
4. Device index 0 is identified as `DS-Fi3`, camera type `5`.
5. `CAM_Open()` returns success (`0`).
6. `CAM_CMD_GET_FRAMESIZE` returns success (`0`).
7. The returned frame-buffer size is **17,703,360 bytes**.
8. The returned frame interval value is **133**; verify its units in the SDK.
9. `CAM_Close()` returns success (`0`).

The buffer size is consistent with 2880 × 2048 RGB24 image data plus Nikon's frame-information overhead.

The `ctypes` binding for `CAM_Command` and the way the command string is passed must be checked carefully against the header. A working test used an explicit `ctypes.c_wchar_p(...)` command argument.

Subsequent hardware runs confirmed direct DS-Fi3 image transfer with `CAM_GetImage()` and lossless saving. The [crash investigation](docs/lab/reports/2026-11-18_CAMERA_CRASH.md) identified the periodic traceback sampler as the immediate fault path and records two completed ten-minute soaks. On BOLOTIN18, a one-unit Nikon Z command changed the readback by 0.05 um and returned successfully. Bounded 50x single-site stacks completed on the microscope. Explicit-endpoint mode has been verified offline.

## Important SDK considerations

The supplied `SDK/Cam.py` is incomplete. An earlier review found a potentially incorrect definition of `CAM_FeatureValue`, whose native union/structure is substantially larger than the simplified Python definition.

Do not use `CAM_GetAllFeatures()` with that existing structure unless its ABI layout has been corrected against the supplied headers.

For all native API calls:

- Verify function argument types and return types.
- Verify the structure fields, packing and alignment.
- Verify calling conventions and callback signatures.
- Keep callback objects alive while registered.
- Check return codes and timeouts.
- Allocate buffers using the exact size reported by the SDK.
- Always clean up camera handles and stop frame transfer, including on failure.
- Avoid unsafe pointer arithmetic or assumptions about metadata offsets.

Use the Nikon C/C++ SDK headers and working C++ example as the authoritative implementation reference.

## Original camera acquisition milestone

Review the existing Python acquisition scripts against:

- `DSCam.h`
- `DSCamImage.h`
- `DSCamCommand.h`
- `DSCamEvent.h`
- `DlgCamera.cpp`

Produce a robust, standalone Python script that captures **one image** from the Nikon DS-Fi3 and saves it losslessly.

It should:

1. Detect and open the physical camera.
2. Query the required frame-buffer size.
3. Start acquisition according to the documented SDK sequence.
4. Wait for a fresh frame with a timeout.
5. Retrieve it using `CAM_GetImage()`.
6. Validate frame metadata, pixel format, dimensions and buffer sizes.
7. Save the image without unintended resizing or color alteration.
8. Report useful diagnostics.
9. Release all SDK resources safely.

Keep the script simple enough to debug on the laboratory PC.

Identify artificial fixtures clearly and keep them separate from hardware results.

Use bounded single-site cross stacks to evaluate focus peaks after the prerequisites and motion approval described above. See [the focus-stack walkthrough](docs/lab/FOCUS_STACK_WALKTHROUGH.md).

## Longer-term architecture — not the current task

After camera acquisition works, the project may integrate:

- Tango XY-stage control.
- Microscope focus control and future autofocus.
- Automated raster scanning.
- Image acquisition and position logging.
- Background and illumination normalization.
- Unsupervised segmentation of distinct optical-color populations.
- Candidate flake detection.
- Later identification of monolayers, bilayers, trilayers and thicker regions.

The intended image-analysis approach prioritizes conventional computer vision, interpretable optical contrast and unsupervised color grouping over end-to-end deep-learning systems.

Thickness labels must not be assigned merely because an image contains a particular number of color clusters.

## Development preferences

- Work incrementally and focus on one verified milestone at a time.
- Prefer small, testable changes over large rewrites.
- Explain significant changes and their rationale.
- Do not invent Nikon SDK functions or signatures.
- Distinguish confirmed results from hypotheses.
- Do not modify working microscope-control code without a specific reason.
- Repeat an already approved motion procedure only within its verified bounds. Obtain explicit approval for the high-risk actions above.
- Do not assume NIS-Elements and the direct SDK can simultaneously access the camera.
- Do not install or update drivers automatically.
- Show diffs before significant structural changes.
- Keep the code understandable so that the project owner can learn from it.
