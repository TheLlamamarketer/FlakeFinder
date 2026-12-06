# Offline microscope visit: instructions and evidence to bring home

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../../operation.md) and [scientific evidence](../../../scientific_evidence.md).

This file is designed for use without Codex or internet access. Read it before
the visit and keep the repository, dependencies and this guide on the lab PC.
The detailed implementation reference is CALIBRATION.md (historical path `Nikon_test/reports/2026-11-16/CALIBRATION.md`).

**Status:** software prototype, tested offline with artificial fixtures. Physical
DS-Fi3 retrieval, controller conversions, timing and focus precision still need
lab verification. Start with camera-only experiments. Automated motion is a later
step after units, limits, image acquisition and a small stack have been verified.

**Read this as a sequence of checkpoints, not a script to execute blindly from
top to bottom.** Some steps require editing configuration, choosing a physical
range, or inspecting images. If a checkpoint fails, preserve the evidence and
postpone dependent steps. Camera diagnostics alone are a useful first visit.

| Before continuing to… | Required checkpoint |
| --- | --- |
| Camera commands | Dependencies installed, physical camera connected, NIS closed. |
| Camera suite | A real saved frame has been opened and visually checked. |
| Cross detection | Correct objective selected and its template or pixel cross size configured. |
| Z stack | Manual exposure/trigger OFF confirmed in SDK metadata; Z units, absolute position and safe limits verified and configured. |
| Automated focus | Useful bracketing stack, reliable detections, coarse/fine settings configured, starting position returned near approximate focus. |
| XY grid | Single-site focus repeatable, XY units/limits/matrix and a small taught route verified. |

The examples use objective **20x**. Select it manually and keep it selected for
those examples, or consistently change the objective argument, template and
profile. The program does not verify or change the physical objective.

## 1. Prepare before leaving home

- Copy the complete repository, including `flakefinder`, SDK headers/examples,
  `DSCam.dll`, configuration and any templates. Preserve the working lab drivers.
- Install dependencies while internet is available in the actual lab Python
  environment, or arrange an offline package installation for that environment.
  Copying a virtual environment from a different computer is unreliable.
- Bring enough storage: default camera tests save roughly 2.0 GB in full-frame
  RGB24, more for RGB48, plus about 35 MB for the first capture with raw buffer.
  Leave at least 4 GB free for these tests alone. The program checks a disk
  reserve; custom very long runs may require more than its estimate. Keep several
  GB free for stacks. A full RGB24 frame is about 17.7 MB; 15 fps is 265 MB/s.
- Choose a session folder per visit. Put all experiments, notes, configs, NIS
  exports and console logs inside it. Copy failures home as well as successes.

All commands below run from the repository root, the folder containing
`flakefinder` and `KsCamExample`. Use VS Code's PowerShell terminal.

```powershell
python --version
python -m pip install -r docs/lab/requirements-calibration.txt
python -m flakefinder.diagnostics doctor
python -m unittest discover -s flakefinder/tests -t . -v
```

Use 64-bit Python 3.10+. Doctor prints package versions and SDK structure sizes,
without opening hardware. `pywin32` is needed for Z; `pyserial` for XY; `psutil`
records RAM and CPU diagnostics. Offline tests must finish with `OK`.
Doctor prints information; a zero exit status does not certify that every listed
dependency is installed or the hardware is usable. Check its output. PowerShell
also does not automatically stop a pasted sequence after a Python error: check
the message and `$LASTEXITCODE` (0 means the command returned normally).

## 2. Start a visit and record context

Create a new folder, using a different suffix on each visit:

```powershell
$session = "results/calibration/visit_01"
New-Item -ItemType Directory -Path $session
Start-Transcript -Path "$session/console.txt"
python -m flakefinder.diagnostics doctor
```

Create `notes.md` in that folder. Write down:

```text
Date/time and operator:
Objective and camera adapter:
Sample/chip and physical cross identity (if known):
Approximate location on chip:
NIS version and camera mode/full frame/ROI:
Exposure, gain, illumination, white balance:
Storage device/path used (local disk or external drive):
What changed between experiments:
Image/color/orientation observations:
Raw Z readings before/after a known manual displacement:
XY readings and direction observations:
Unexpected behavior and exact command:
```

You can use NIS to choose the objective, position the sample and establish
approximate focus. Set manual exposure, fixed gain/white balance/processing and
trigger OFF for focus/stability measurements. Export NIS TIFFs with original
metadata for each objective if possible. Close NIS before direct SDK commands.
Do not assume it and the SDK can own the camera simultaneously.

## 3. First image: the essential milestone, NO motion

```powershell
python flakefinder/hardware/probing.py
python flakefinder/hardware/probing.py --open
python -m flakefinder.diagnostics capture --output "$session/first_frame" --raw
```

Open `first_frame/frame.tif`. Check the actual scene, recognizable colors,
top/bottom orientation, intact rows, and dimensions. Full DS-Fi3 resolution is
2880 x 2048; an active ROI may be smaller. `frame.json` records identity, exposure,
format and timing metadata; `frame.bin` preserves the entire original SDK buffer.

Do not proceed on the strength of a success message alone. Save a second image
of a deliberately changed static scene if identity/freshness is in doubt.
Do not move a motor solely to perform this check.

Inspect `frame.json`: automated stack/focus commands require `exposure_mode` = 2
(manual) and `trigger_mode` = 0. They also check that exposure, gain and relevant
image settings remain fixed. Setting these in NIS does not prove they persist
after NIS closes and the SDK opens. This app currently has no camera-setting
command. If they do not persist, preserve metadata and postpone automated stacks
until a verified SDK configuration method is added.

If this fails: preserve console output, JSON and raw files. Check NIS is closed,
camera connected and not in trigger mode. For long exposure try `--timeout 30`.
If the main decoder refuses a format, the original probe can preserve it:

```powershell
python flakefinder/hardware/probing.py --capture "$session/probe_frame" --timeout 30
```

No command silently substitutes a simulator or generated image. If image transfer
cannot be established, keep the evidence and stop the hardware progression here.

## 4. Extensive camera-only suite: NO XY or Z motion

Leave a sharp, stationary scene with useful detail in the center. Run:

```powershell
python -m flakefinder.diagnostics lab-tests --output "$session/camera_tests"
```

No profile, stage units or controller access is needed. Defaults are 300-frame
stream/stability phases, 60 frames saving every exposure, and an eight-frame RAM
burst. Each phase uses an independent camera open/close session. Ordinary phase
errors are recorded and the next phase is attempted; Ctrl+C stops the suite.
A first-camera/open/preflight failure stops the suite and records the failure.
Read `suite.json` or `SESSION_SUMMARY.md` after it finishes. The current command
can return exit code 0 with `status: completed_with_failures`, because it finished
collecting the suite's evidence. Check every phase status and settings warning;
the end of the suite alone is not a pass. Reopening the camera for each phase can
also reset settings; compare the per-phase metadata.

| Phase | Experiment and evidence |
| --- | --- |
| `stream` | Receive/decode 300 frames, no image writes. Baseline delivered FPS, frame gaps, CPU and process RAM. |
| `save_all` | Save 60 newly acquired frames synchronously. Compare with baseline to identify write overhead. |
| `save_selected` | Receive 300 frames but save every fifteenth. Tests the intended selective-saving approach. |
| `stability` | Receive 300 frames, measure the central 256 x 256 ROI, save about five sampled images. Brightness, saturation, Tenengrad, mean absolute pixel change and memory. |
| `fresh_latency` | Ten calls using the conservative exposure guard and frame flush used after motion. No motion occurs here; this measures latency only. |
| `ram_burst` | Retain eight decoded real frames in RAM, then export them AFTER acquisition timing and verify one TIFF's pixels. Measures a short burst, not sustained unlimited buffering. |
| `disk_cached` | Write five copies of ONE real acquired image. Separates TIFF/storage work from acquisition. These are explicitly repeated copies, not independent camera frames. |
| `disk_fsync` | Repeat the disk test with an OS flush after each file. Helps expose Windows write-cache effects. |

The suite writes `environment.json`, arguments, a real reference TIFF/metadata,
`suite.json`, `SESSION_SUMMARY.md`, per-phase JSON, `frames.csv`, and
`telemetry.png`. Individual rows are flushed to CSV so earlier evidence survives
a later error. Timings include diagnostic overhead. Native driver/COM hangs
cannot be forcibly interrupted by a Python event timeout.

For longer stability/RAM observation, after the short suite works:

```powershell
python -m flakefinder.diagnostics lab-tests --frames 1500 --save-frames 60 --ram-frames 16 --ram-budget-mb 512 --output "$session/camera_long"
```

At 15 fps, 1500 frames span roughly 100 seconds per ordinary streaming phase;
at a slower rate they take longer. The RAM budget applies to retained decoded
pixels, not total process memory. Bursts are additionally limited to 25% of
available RAM. Reduce `--ram-frames` for RGB48 or budget errors; `0` disables it.
`--fsync` flushes live TIFF writes too, for a separate durable-write comparison:

```powershell
python -m flakefinder.diagnostics lab-tests --frames 150 --save-frames 30 --ram-frames 0 --fsync --output "$session/camera_flush"
```

Alternative convenience script (creates its own NEW session folder and console
transcript; do not run it inside an existing transcript):

```powershell
.\flakefinder\run_camera_lab.ps1 -SessionRoot results/calibration/camera_visit_02
```

If PowerShell blocks scripts, use the explicit Python commands; no execution
policy changes are required.

### How to interpret the camera results

- Delivered FPS measures Python frame delivery, not guaranteed sensor exposure
  rate. Compare matching modes/exposure settings. Long exposure itself limits FPS.
- Skipped frame numbers mean the newest-frame consumer passed over camera frames.
  More skips with writes/processing points to consumer overhead; not every gap is
  a USB failure. Explicit SDK transfer errors are recorded separately as failures.
- `rss_bytes` is process resident memory. After initial allocation, a plateau is
  reassuring. Increasing memory during the intentional RAM burst is expected;
  persistent growth in ordinary streaming merits investigation. Sampled RSS is
  not an exact peak allocation measurement and excludes some driver/OS memory.
- CPU seconds / wall second is approximate CPU-core consumption: near 1 means
  roughly one core fully occupied, not 1% total CPU. Other processes affect speed.
- Central ROI mean should remain fairly stable for a static scene. Changes can
  reflect illumination drift/flicker or settings changes. Sharpness variations can
  indicate vibration or focus drift. Pixel differences also include sensor noise;
  they do not uniquely diagnose motion. Sampled images help interpretation.
- `constant_settings_issue` flags auto exposure or changing relevant settings.
  Diagnostics continue to collect evidence, but such data are not a controlled
  constant-exposure focus calibration. Examine exposure/gain columns.
- A fast cached-write result may only measure Windows buffering. `fsync` requests
  flushing through the OS, but cannot certify every storage device's power-loss
  durability. Neither a short RAM burst nor cached writes proves sustained FPS.
- `fresh_latency` cannot prove frames are uncontaminated by movement because this
  test never moves. Check real stack images separately for that effect.

## 5. Where frames live and when they are saved

Normal acquisition uses three SDK driver buffers, one reusable application SDK
buffer, and temporary raw/decoded copies. It does not retain an unlimited stream.
The newest frame is consumed; slow consumers can skip earlier frames.

`capture` writes its returned frame. Ordinary benchmarks save only according to
their option. `stack` saves every measured frame. `focus` normally retains a
reference, best cross crops, curves/reports and final verification image;
`--save-stack` also retains intermediate full-frame TIFFs. Cross analysis retains
best ROIs and measurement records, not an entire full-frame stack in RAM.

`lab-tests/ram_burst` is a deliberate exception: a bounded number of decoded
images are held and drained to TIFF after timing. Windows may separately hold
written data in its file cache; that is not an application image queue.

## 6. Profiles and Nikon metadata: NO motion

Create once, then edit in VS Code:

```powershell
python -m flakefinder.diagnostics init-config flakefinder/configs/my_microscope.json
$cfg = "flakefinder/configs/my_microscope.json"
```

Each objective has its own template/scale and search settings. Unknown quantities
start as `null`. Do not fill them with guesses from nominal magnification.
If your config already exists, skip `init-config` and set `$cfg` to that file;
creation refuses to overwrite it. `$session` and `$cfg` are terminal variables:
set them again if you open a new terminal. Each experiment's `--output` must be
a NEW folder; use `_02`, `_03`, etc. for retries. Do not delete failed evidence.
Inspect NIS-exported images from this actual microscope:

```powershell
python -m flakefinder.diagnostics inspect-image "$session/nis_20x.tif" --output "$session/nis_metadata_20x.json"
```

Tag 65326 is a possible um/pixel calibration. Confirm camera/adapter/mode and
objective. Existing repository WSe2 images identify DS-Ri2, not this DS-Fi3, and
one stored scale is known stale. No candidate is applied automatically.
The `nis_20x.tif` path above is a file YOU must first export and place there;
skip this optional command if it does not exist. `um_per_pixel` may stay null
for detection and Z-height estimation: image XY remains in pixels.

## 7. Cross detection: NO motion

Crop a clean, complete cross with background margin from a sharp native image.
No resizing; exclude letters/numbers. Save for example as
`flakefinder/configs/templates/cross_20x.tif`. In objective `20`, set:

```json
"template": "templates/cross_20x.tif"
```

Alternatively enter measured `cross_length_px` for an analytical matching kernel.
This does not require knowing physical cross size. Then:

```powershell
python -m flakefinder.diagnostics detect "$session/first_frame/frame.tif" --config $cfg --objective 20 --output "$session/detect_20x"
```

Inspect the overlay. Centers should land on crosses, with no duplicates or false
letter/dirt matches. Higher correlation threshold is stricter; it can lose damaged
markers. Keep both the original image and template so detection can be retuned at
home. Template scale/rotation need real-image tuning. Grid IDs are local, not OCR.
Image-plane grid rotation and out-of-plane focus tilt are different quantities.

## 8. Controller properties: read only

```powershell
python -m flakefinder.diagnostics motion-status --config $cfg --objective 20
python -m flakefinder.diagnostics motion-status --config $cfg --objective 20 --xy
```

These read raw properties/positions without movement. Save the output in the
transcript and note readings before/after known manual displacements. The old Z
wrapper multiplied commands by 20 and did not invert that conversion on readback.
Verify `z_units_per_um`; 20 is a clue, not a default. Tango's old wrapper describes
mm; verify configuration before using `xy_units_per_um = 0.001`.

For Z, establish safe `z_min_um`, `z_max_um`, tolerance and settling. For XY,
establish safe `xy_limits_um`. Check both axis directions. Do not reset/homing/
zero stage coordinates merely for these tests. If units remain unclear, collect
camera/readback evidence and postpone automated movement.

Before `stack`, edit these fields under the config's top-level `motion` object:

| Field | Requirement |
| --- | --- |
| `z_units_per_um` | Verified shared conversion for native commands and position readback. |
| `z_min_um`, `z_max_um` | Verified safe absolute bounds, in that converted coordinate system. |
| `z_tolerance_um` | At least half a native controller unit; strictly less than half the scan step. |
| `settle_s`, `timeout_s` | Settling time shorter than motion timeout; verify adequate physical settling. |
| `backlash_um` | Leave at zero until measured; any configured approach must also stay within bounds. |

These are configuration prerequisites, not values automatically obtained from
`motion-status`. The COM status command itself may fail if the Nikon LV COM
server/controller connection is unavailable; do not assume installing pywin32
establishes that connection. Keep that error and continue only independent tests.
The combined `--xy` command reads Z first, so a Z connection error can prevent
it reaching the XY readout.

## 9. First saved Z-stack: MOVES Z

Manually position near the focus of a recognizable cross. Choose a small safe
absolute range that brackets focus, after confirming Z conversion and limits.
The start must be below the stop. At least five heights are needed for useful
focus analysis. If the requested step does not divide the range, the program
uses evenly spaced positions including both endpoints, with an adjusted step;
actual/requested positions are recorded. Use a divisible range for clarity.

```powershell
$zStart = [double](Read-Host "Verified absolute start in um")
$zStop = [double](Read-Host "Verified absolute stop in um")
$zStep = [double](Read-Host "Chosen step in um")
python -m flakefinder.diagnostics stack --config $cfg --objective 20 --z-start $zStart --z-stop $zStop --z-step $zStep --repeats 3 --allow-motion --output "$session/stack_20x_01"
```

At each height: move, wait for stable readback, allow exposure/rolling-shutter
time, discard additional fresh frames, then collect repeats. Saves original
TIFFs and `stack.json`. Frame metadata includes requested/actual Z,
`move_and_settle_s`, `frame_wait_decode_s`, `elapsed_sweep_s`; manifest metadata
also includes `tiff_write_s`. This separates movement overhead, acquisition wait
and saving. JSON/progress work adds overhead too.

Inspect first/middle/last images: blurry -> sharp -> blurry is the desired
progression. Look for delayed previous-height images or motion blur. Stack ends
at the last height, without automatic return. On failure it keeps partial evidence
and attempts Z abort; incomplete stacks are not silently analysed as complete.

## 10. Analyse and compare focus metrics: NO motion

```powershell
python -m flakefinder.diagnostics analyze "$session/stack_20x_01/stack.json" --config $cfg --objective 20 --output "$session/analysis_tenengrad"
```

Open detections and focus plots, `heights.csv`, `focus_samples.csv`, original best
ROI crops and `analysis.json`. Each cross should have a distinct internal focus
maximum. Boundary peaks need a better range; flat or multiple peaks are unreliable.
Tracking loss, saturation and unstable fits are flagged. Errors remain available.

Make separate copies of the config, change only objective `20`'s `metric` to
`laplacian` or `brenner`, and rerun analysis into new folders. No hardware is needed
to compare metrics. Keep each exact config used; record it with your session.

The reported sigma is a heuristic estimate with a sampling floor, not verified
absolute accuracy. Repeated actual Z readbacks are grouped by requested position,
so tiny readback jitter does not pretend to provide finer sampling.

## 11. Coarse/fine autofocus: MOVES Z

Only after a useful saved stack, configure the objective's coarse/fine half ranges
and steps. Both need at least five distinct positions; fine step is smaller and
must exceed controller-resolution/tolerance constraints. Start where the cross is
already identifiable and near the center.
The preceding stack leaves Z at its END, not automatically near best focus.
Return near the observed best focus using your verified manual controls before
starting `focus`; it searches about the CURRENT height.

Set all four fields in objective `20`: `coarse_half_range_um`, `coarse_step_um`,
`fine_half_range_um`, `fine_step_um`. Each half range must be at least twice its
step. Both steps must exceed twice `z_tolerance_um`, and positions must resolve
to distinct native controller units. The potential coarse-plus-fine extent and
any backlash approach must remain inside the configured Z limits. Null values
intentionally cause an error rather than selecting an arbitrary physical range.

```powershell
python -m flakefinder.diagnostics focus --config $cfg --objective 20 --repeats 3 --save-stack --allow-motion --output "$session/focus_20x_01"
```

It measures visible crosses, refines the central one, returns to its estimated
height, checks repeated sharpness and saves a new real `site/focused.tif` if
accepted. A verification ratio below 0.8 rejects the return and saves
`verification_failed.tif`. This threshold still needs real-image validation.
Check `site/site.json`, coarse/fine curves and the final image yourself.

Repeat with `_02`, `_03`, etc., staying on the SAME physical cross. Compare:

```powershell
python -m flakefinder.diagnostics repeatability "$session/focus_20x_01/site/site.json" "$session/focus_20x_02/site/site.json" --output "$session/repeatability_20x.json"
```

Prefer at least five repeat runs. Mean, standard deviation and range help quantify
return repeatability. Save stacks initially; later omit `--save-stack` to compare
workflow duration without writing intermediate full images.
Only accepted `site.json` results are supported by `repeatability`; inspect and
retain rejected/skipped runs separately. The example compares two runs; add the
other accepted files to the command when you have more.

The production calibration scores here are Tenengrad, Laplacian variance and
Brenner. The Gaussian-derivative edge-width experiments in `Learning/` are
separate experiments and are not yet integrated into these calibration commands.

## 12. XY/grid experiments: MOVES XY AND Z, later milestone

See CALIBRATION.md (historical path `Nikon_test/reports/2026-11-16/CALIBRATION.md`) for `plan` and `run`. Use taught row/column
vectors and a measured pixel-to-stage centering matrix, not assumed 200 um pitch.
Start with a small supervised grid. A wrong matrix can move the wrong way.
Provide approximate Z seeds at each site; a badly defocused cross can be reported
as missing. The program does not yet recover arbitrary lost grids.

Four noncollinear accepted heights are the minimum for a fitted plane. Keep
all residuals: a plane is something to test, not force on the data. Centered
measurements at several sites help separate sample tilt from field curvature.
Repeat each objective separately using its own template, scales, Z ranges and
manual objective selection. At 100x one cross gives one height, not a plane.

Ctrl+C requests cleanup; it cannot guarantee interruption of a hung native call.
No verified Tango abort command is present in this repository. On an XY timeout,
no further commands are issued; use the controller stop if motion continues.
Never rely solely on coordinate bounds for collision clearance.

## 13. Finish and bring the evidence home

Copy the exact microscope config, templates and any plan into the session folder.
Include notes, NIS TIFFs/calibration exports, all JSON/CSV/plots, failed runs, a raw
camera frame, representative fixed-position images and at least one full debug
stack. Do not retain only the best-looking pictures: failures explain limitations.

```powershell
python -m flakefinder.diagnostics session-summary $session
Stop-Transcript
python -m flakefinder.diagnostics bundle $session --output results/calibration/visit_01_reports.zip
```

The reports archive includes JSON, CSV, Markdown, text/logs and PNG plots, plus
an inventory with SHA-256 checksums. **It omits TIFF/raw images by default.**
For analysis of image quality and focus, copy the original session directory too,
or create the complete archive:

```powershell
python -m flakefinder.diagnostics bundle $session --include-images --output results/calibration/visit_01_complete.zip
```

Archives are uncompressed ZIP64 containers to avoid slow TIFF recompression.
They do not delete originals and must be outside the session directory. Make
sure there is enough space for the additional archive. Check that the archive
opens and contains images before leaving; a reports-only bundle cannot replace
a real Z-stack. The software does not upload or send anything automatically.

At home, provide the summary/reports first and retain the original images for
follow-up analysis. Useful questions will then be answerable from recorded data:
which FPS is sustainable, how much writing costs, whether RAM plateaus, how stable
illumination/focus is, what movement/settling adds, which metric is repeatable,
and how strongly measured heights support a plane.
