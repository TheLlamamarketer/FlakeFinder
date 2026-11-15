# FlakeFinder — Project Context and Development Instructions

## Project overview

FlakeFinder is a Python-based project for automating optical microscopy of exfoliated two-dimensional materials (MoS₂, WSe₂, hBN, etc.).

The intended system will eventually scan substrates, detect candidate flakes, record their stage positions, and distinguish optical regions corresponding to different layer thicknesses.

The immediate priority is **direct camera acquisition from the Nikon DS-Fi3 using the Nikon DSCam SDK**, without NIS-Elements screenshots, keyboard automation, or human interaction between captures.

Do not implement the later scanning, autofocus, or flake-classification features until direct camera acquisition works.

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
- `Nikon_test/probing.py` — Python SDK probe tested on the microscope.
- `Nikon_test/DSCam.dll` — DLL used by the working probe.
- `Nikon_test/capture.py` — experimental acquisition script, if present.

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

**Not yet confirmed:** successful image transfer and retrieval using `CAM_GetImage()`.

Do not claim that an actual image has been captured until this has been tested on the hardware.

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

## Immediate task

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

The hardware is not connected to the home development computer. Do not simulate successful hardware acquisition or silently substitute synthetic images for real frames.

Once one frame is successfully retrieved at the microscope, we can proceed to continuous acquisition and benchmarking.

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
- Do not execute commands that move the stage or Z-drive without explicit authorization.
- Do not assume NIS-Elements and the direct SDK can simultaneously access the camera.
- Do not install or update drivers automatically.
- Show diffs before significant structural changes.
- Keep the code understandable so that the project owner can learn from it.

The current milestone is complete only when an actual image from the physical Nikon DS-Fi3 has been saved successfully through Python.
