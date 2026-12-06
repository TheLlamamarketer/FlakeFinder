# Nikon camera diagnostic and capture

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

For the final cross-calibration session use the [Friday lab plan](FRIDAY_LAB_PLAN.md). The [lab walkthrough](LAB_WALKTHROUGH.md) documents earlier instrument commissioning and the original commands.

For a direct live image, close NIS and run `python -m flakefinder.diagnostics view --output-root 'C:\src\flakefinder'`.
It shows exposure/gain, frame rates, frame age, a clickable focus region and a
sharpness graph. The PyQt6 viewer also provides exposure, white balance and an opt-in Z slider.
See [viewer setup](VIEWER_LAB.md). Space pauses the preview, and S saves one full-resolution original
PNG. Nothing is saved as an image automatically. Close the viewer before other
camera tests. Pass `--output-root 'C:\src\flakefinder'` to use the lab data folder.

The modular cross-grid focus application is documented in
[CALIBRATION.md](CALIBRATION.md). Start with
`python -m flakefinder.diagnostics doctor`, then the camera-only `capture`
command. It includes TIFF acquisition, saved-stack analysis, cross detection,
coarse/fine focus, per-objective profiles, plane/uncertainty reports and an
offline test suite under `flakefinder/tests`. RGB24 image retrieval and pixel-exact
TIFF saving succeeded on 16 November 2026. On 18 November, bounded 50x stacks
completed on the microscope. Use the [focus-stack walkthrough](FOCUS_STACK_WALKTHROUGH.md)
for explicit start, end and step values. The grid calibration is a separate workflow.

The original standalone diagnostic below remains available.

`probing.py` is a small Windows test for the Nikon DSCam SDK. It uses the
64-bit `DSCam.dll` in this folder and requires 64-bit Python plus the Nikon
camera driver on the microscope PC. The SDK declarations and original C++
example are in `../KsCamExample/`. It does not move the microscope or stage,
and it does not change camera settings.

From the repository root:

```powershell
python flakefinder/hardware/probing.py
python flakefinder/hardware/probing.py --open --index 0
python -m pip install Pillow
python flakefinder/hardware/probing.py --capture results/nikon/frame1 --timeout 15
```

The first command lists cameras, including simulator devices. The second opens
and closes the selected camera. The third starts live frame transfer and saves
one frame. Capture automatically selects the unique physical DS-Fi3 (type 5);
an explicit index must also refer to a physical DS-Fi3. It writes:

- `frame1.bin`: the entire original SDK buffer. Pixel bytes occupy
  `image_bytes` bytes, followed by Nikon's information line, whose first 256
  bytes contain packed frame metadata.
- `frame1.json`: dimensions, pixel format, exposure, gain, frame number and
  transfer information.
- `frame1.png`: a lossless image when the returned format is RGB24,
  Mono16 or Y16 with tightly packed pixels.

Pillow is required before capture. RGB48, YUV444 and Raw16 currently
remain in the original binary form because their display conversion needs
validation against actual camera frames; these formats cause an explicit error
after preserving the binary and JSON files. No resizing, normalization or
8-bit conversion is performed. RGB24 is decoded as BGR bytes, following the
C++ sample's direct copy into a Windows bitmap; verify colors and orientation
against a recognizable scene on the first hardware test.

This saves exactly one retrieved frame, then stops transfer. The SDK may stream
several frames before stopping; it does not promise exactly one sensor exposure.
The timeout bounds the event wait, not native SDK calls. No exposure, white
balance, gain or trigger settings are changed. A missing image event may mean the
camera is in trigger mode, another program owns it, or the camera/driver is
not transferring frames. The script reports SDK return codes and transfer
errors to help distinguish these cases.

The camera and driver must be tested on the microscope PC. Start with device
listing, then open/close, then capture. Keep the console output and the
`.json` file if capture fails or the PNG does not match Nikon's software.

Device enumeration, opening and frame-size querying have already succeeded on
the physical DS-Fi3. RGB24 image retrieval/export also succeeded on hardware.
The header does not state units for `uiFrameInterval`, so its value is recorded
without assigning units. Close NIS-Elements before the direct acquisition test.

Offline tests (test doubles only; never used by the capture command):

```powershell
python -m unittest tests.test_nikon_probe -v
```
