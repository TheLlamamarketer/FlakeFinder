# Follow-up visit: Z access, camera reliability and actual focus data

**Start with [QUICK_CHECKS.md](QUICK_CHECKS.md)** for bare-stage checks and the
cross-height check after mounting the sample. See [VIEWER_LAB.md](VIEWER_LAB.md)
for viewer controls and [FOCUS_STACK_WALKTHROUGH.md](FOCUS_STACK_WALKTHROUGH.md)
for a forward/reverse Z-stack.
Use the diagnostic checklist below for targeted troubleshooting if needed.

This replaces the first-visit checklist. On 16 November, RGB24 capture, lossless
saving and about 16.4 delivered images/s were established. The unresolved questions
are Z access, intermittent SDK error -10, local storage speed, real focus curves,
and exposure freshness. See the [camera crash investigation](reports/2026-11-18_CAMERA_CRASH.md) for the ten-minute test results.

New tests print progress and save detailed JSON/JSONL evidence. A failed test does
not stop independent tests. Native-call timeouts run in isolated processes. The
automated diagnostic suite sends no stage/Z movement. Optional manual experiments
and the prerequisites for automated movement are described separately below.

## 1. Start in the network checkout on the microscope PC

Use the same working 64-bit Python and PowerShell as last visit. The new runner
is Python, so the previous PowerShell script-policy restriction does not apply.
No driver or software upgrade is requested.

Run the commands from `Z:\PO BOX\Alexander\flakefinder`. The local folder
`C:\src\flakefinder` stores experiment results in timestamped visit folders.

```powershell
python -m Nikon_test.calibration doctor
$visit = Join-Path 'C:\src\flakefinder' ("visit_" + (Get-Date -Format "yyyyMMdd_HHmmss"))
Write-Host "LOCAL results: $visit"
```

If doctor reports missing dependencies, install them in this Python:

```powershell
python -m pip install -r Nikon_test/requirements-calibration.txt
```

Record the printed local path. `$visit` is a terminal variable: set it again if
you open another terminal. Each command below requires a NEW output subfolder;
append `_02` when repeating. Keep at least 1 GB free locally. The follow-up camera
run normally saves about 53 MB plus logs; its maximum camera-image allowance is
about 319 MB in RGB24. A nine-position manual stack adds about 159 MB.

## 2. Check Z readback with NIS and LabVIEW closed

Leave NIS-Elements and the LabVIEW Z-control program closed for this readback check. The hand controls operate XY only.
For software-controlled Z movement, see the [focus-stack walkthrough](FOCUS_STACK_WALKTHROUGH.md).

```powershell
python Nikon_test/run_followup.py --only z --output "$visit/z_initial"
```

This opens no DS-Fi3 camera and issues no stage movement. Separate processes try:

1. The exact generated `NikonLv()` class in `2d-finder/shared/hardware/NikonLV.py`,
   constructed as in the old NikonFocus code. The file is loaded directly, avoiding
   the old `hardware`/relative-import failures and Tango import side effects.
2. `Dispatch("Nikon.LvMic.NikonLv.1")`, used by the previous prototype.
3. `GetActiveObject` for an already running LV object. This route can legitimately
   fail with `0x800401E3` when no active object is available to the probe.
   Use the generated and Dispatch reports to assess those independent routes.

Read the console and `z_*/z_report.json`:

| Output | Meaning / next action |
| --- | --- |
| Numeric `Position OK` | A coordinate is readable. Check stationary readback in step 5. |
| Generated succeeds, Dispatch fails | Construction/binding difference is demonstrated. Use `generated`. |
| `IsMounted=-1` | Unknown status. Diagnostic position reads still run; automated movement remains gated. |
| `Devices.Count=0` | This LV object sees no instrument entries. See the connection check in step 4. |
| Device exists, `Connected=0` | Test the declared connection call in step 4. |
| `IsSimulation=1` | Simulator; do not interpret its coordinates as physical evidence. Explicit selection refuses it. |
| `0x80040154` / class not registered | Compare saved 32/64-bit COM registration. Camera SDK installation alone does not establish LV COM access. |
| `No available instruments` | Inspect device address, availability, connection state and selection. COM construction alone is insufficient. |
| Timeout | Inspect the last `START` in events.jsonl and hang_trace.txt. The worker was terminated; other tests continue. |

Every property is attempted independently: missing `IsMounted` or `Unit` no longer
hides `Position`. Raw getter values, HRESULT, nested EXCEPINFO and tracebacks are
printed and saved. `Position`, `_Position`, `Unit`, `ValuePerUnit`, limits and
controller address are native readbacks; no micrometre conversion is assumed.

## 3. Run the follow-up suite with NIS closed

Close NIS-Elements and other camera-acquisition applications. Keep the camera,
microscope, light and specimen fixed. Center a recognizable textured feature or
cross, preferably reasonably focused. Confirm manual exposure and trigger OFF.
The suite prints actual frame metadata but does not change camera settings.

To inspect and manually focus the field first, open the live viewer:

```powershell
python -m Nikon_test.calibration view --output "$visit/viewer"
```

The viewer acquires directly from the DS-Fi3. Click the image to move the cyan
256-pixel focus region. Its sharpness graph shows the score at the current Z. Choose Tenengrad, Laplacian or Brenner. `Focus region at 1:1` shows native
pixels around the region; ordinary view fits the image to the window. Exposure,
gain code, image dimensions, delivered/display FPS, skipped counters and frame age
are visible. A higher score is useful for comparison within the same region and
settings, not a calibrated height or absolute focus guarantee.

Space pauses/resumes the displayed image while acquisition continues. S or
`Save original TIFF` saves exactly that displayed frame at original dimensions
and bit depth, including while paused. Preview resizing, ROI drawings and 16-bit
display conversion do not affect saved pixels. No images are saved automatically;
small session/error logs are retained. Reconnect closes the old camera process
before opening another; closing the window attempts SDK cleanup and bounds a
stuck camera process. The Tk viewer can apply exposure and one-push white
balance. See [viewer setup](VIEWER_LAB.md) to enable bounded jogs and the Z slider.

Close the viewer before the camera suite, manual-stack or NIS: each owns its own
camera connection. A frozen/stale image is explicitly labelled. If Tk cannot open,
the command automatically tries the OpenCV window supplied by opencv-python. You
can select it directly with `view --backend opencv`. Its keys are Space to pause,
S to save, M to change metric, Z for native pixels, C to clear the graph and Q/Esc
to close. Click to move its ROI. Its snapshot write briefly blocks the preview;
camera acquisition remains in its separate process. Reopen that window to retry
a failed camera session. Both window types check GUI creation before opening the
camera. For Tk setup, `python -m tkinter` checks the matching Python's optional
Tcl/Tk component; installing tkinter through pip is not the setup method.

```powershell
python Nikon_test/run_followup.py --compare-path . --output "$visit/followup"
```

Normally allow 6–10 minutes; timeouts can extend this. The ordinary evidence and
first storage test use local disk. The storage benchmark writes a scratch TIFF in Windows Temp. From the checkout root, `--compare-path .`
adds a storage comparison against the network share.

| Phase | Question answered | Images retained |
| --- | --- | --- |
| Three Z routes | Which binding reads Z with NIS closed? | None |
| Independent Tango `?pos` | Does COM7 answer even when Nikon Z fails? Ports and raw position are printed. | None |
| 300-second camera run | Does -10 recur? Are settings, brightness and RAM stable for longer? | One reference, up to two anomaly before/after pairs and one pre-error frame |
| Two 5-second reopen runs | Does another session work after closing or a failure? | Same six-image cap each; usually one reference each |
| Twenty fresh-frame calls | What is flush latency without image writing? | None |
| Local vs comparison writes | Was slow storage mainly the destination? Compare normal and fsync writes with exact readback checks. | None: one temporary TIFF at a time, deleted after verification |

No save-all, selective-save or RAM-export benchmark is repeated. The camera prints
progress every five seconds: frame count, delivered rate, skipped counters,
brightness, process RAM and recovered SDK errors. Numeric rows stream to CSV;
full image history is not queued. Recent SDK events and errors use bounded buffers.

For SDK -10 only, this diagnostic allows three retries, awaiting new callbacks
within the frame timeout. Each error logs recent SDK events and last metadata.
A recovered error produces `needs_review`, not a clean pass. Other SDK errors or
USB/bus-reset callbacks stop the phase. Existing automated calibration acquisition
keeps zero retries by default. If a native call hangs, the parent terminates that
worker after its deadline. Forced termination cannot finish SDK cleanup; preserve
any following ownership failures as evidence.

Read `followup/FOLLOWUP.md`, each `result.json` and relevant `events.jsonl`.
Exit code 0 means clean completion of all requested phases. Code 2 means a failure,
timeout or result needing review. PowerShell does not automatically stop on code 2;
continue independent tests below. Each lab-check run archives exact deployed
Python sources, including NikonLV.py and probing.py, in `deployed_source.zip`.

## 4. If Z still fails, test connection and explicit selection

With NIS closed:

```powershell
python Nikon_test/run_followup.py --only z --connect --output "$visit/z_connect"
```

This tests the generated interface's `Devices.Refresh()` and `Device.Connect()`,
then reads properties again. It does not move, home, reset origins or alter limits.
It leaves the Nikon connection in its resulting state. If the default controller connects and reads Z, skip explicit selection.

If real devices were enumerated but the default was unavailable, select the
**enumerated Nikon LV list index** printed by that backend. On 18 November,
entry 0 was a simulator and entry 1 was physical. Use this example only if
entry 1 still identifies the intended physical controller:

```powershell
python Nikon_test/run_followup.py --only z --device-index 1 --connect --output "$visit/z_selected"
```

This index is unrelated to the DS-Fi3 camera index. Check `Address`, `IsAvailable`
and `IsSimulation` first. Save all results. If there are still no devices or a
connection fails, record controller model, powered state, cable/interface and
Nikon control software's existing connection settings. Check whether that software
can display a changing Z coordinate. Do not install drivers, guess a device
address or change communication settings to force a pass.

## 5. Optional stationary Z readback

Choose the backend that actually worked; `generated` is the default:

```powershell
python -m Nikon_test.calibration z-watch --seconds 60 --backend generated --output "$visit/z_watch"
```

The command prints raw IsMounted, Position and _Position every half second.
Use it to check whether stationary readback stays stable. The watch has a
native-call watchdog and preserves its attempts.

For a known Tango port/baud retry independent of Z:

```powershell
python Nikon_test/run_followup.py --only xy --xy-port COM7 --xy-baud 9600 --output "$visit/xy_retry"
```

Only the repository's existing `?pos` command is sent. Do not guess unit-setting
or movement commands. Preserve invalid/timeout responses.

## 6. Optional focus sweep when Z control is available

The manual sweep below requires manual Z control. On this setup, use the
[focus-stack walkthrough](FOCUS_STACK_WALKTHROUGH.md) for software-controlled Z.

Start with one objective and center a real cross within the central 256 × 256
pixels. This fixed ROI is scored with Tenengrad, Laplacian variance and Brenner.
Three fresh frames are measured per stopped position; only the middle full image
is saved. Nine positions occupy about 159 MB in RGB24.

```powershell
python -m Nikon_test.calibration manual-stack --objective 20 --positions 9 --output "$visit/manual_20x_01"
```

If COM calls timed out, append `--no-z` to skip COM entirely. Manual height entry
and camera scoring still work. This interactive command uses the normal camera
timeout/cleanup; unlike automated lab-check workers, its native calls are not
terminated by a parent watchdog. If a camera-native hang was observed, resolve
that before starting an interactive stack.

Select the objective physically; the argument is a label. Using the hand control,
start visibly blurred on one side, pass through best focus and finish blurred
on the other. Stop and allow settling at each prompt. Enter micrometres only from
an independently calibrated display. Otherwise press Enter: the axis is explicitly
an uncalibrated position index. Raw Nikon Z is recorded separately if available.

Scores, timing and metadata print after each position. `manual_stack.json` updates
immediately. Type `q` to stop with partial evidence. `focus_metrics.png` compares
curves; a boundary peak means that metric's best sampled focus was not bracketed.
Flat/noisy/multiple peaks need investigation. A maximum alone does not establish
height accuracy. These are real-image tests; the Learning Gaussian-derivative
experiments are not integrated here.

If the first sweep brackets focus, repeat the same site with a NEW output folder,
ideally approaching from the opposite direction. Try another objective only after
checking the first images. Record exposure, objective, specimen and illumination.
Keep these small complete stacks: they allow useful metric/repeatability analysis.
They do not prove automated settling or exposure-to-position synchronization.

Only after verified Z conversion, physical mounted status and safe travel limits,
the existing bounded `stack` command can test automated positioning/freshness.
Configuration and syntax remain in [CALIBRATION.md](CALIBRATION.md). Start with one
short site sweep and a repeat, not a grid run. Do not invent blank limits or units.

## 7. Record image calibration when Nikon provides it

Outside direct-camera testing, export one original NIS TIFF for an objective/mode
actually used. Note the physical objective and displayed scale. Then inspect it:

```powershell
python -m Nikon_test.calibration inspect-image "PATH_TO_YOUR_EXPORTED_NIS_FILE.tif" --output "$visit/nis_metadata.json"
```

Replace the uppercase path with a real file. Tag 65326 is a candidate, not an
automatically trusted scale. Check camera, adapter and mode. Keep the original
NIS export. Close NIS before further DS-Fi3 SDK acquisition.

## 8. Bring home a compact session

Put operator notes, microscope config and important NIS exports in `$visit`.
JSONL errors, CSV measurements, hang traces and deployed sources are essential.

```powershell
python -m Nikon_test.calibration bundle $visit --output "$visit-reports.zip"
```

Reports include JSON/JSONL, CSV, text, plots and deployed-source ZIPs, omitting TIFF/raw.
With bounded image retention, a complete archive is practical as well:

```powershell
python -m Nikon_test.calibration bundle $visit --include-images --output "$visit-complete.zip"
```

These archives sit outside `$visit`, by appending a suffix to its name. Open the
chosen archive before leaving. Check that the complete version contains manual
stack images and failed reports. Copy only the archive you need; creating both
also consumes local space. Originals remain; nothing is uploaded automatically.

Historical cleanup is recorded in `results/calibration/BENCHMARK_IMAGE_CLEANUP.json`:
364 redundant TIFFs deleted, 6.441 GB recovered. Raw/first captures, references,
all stability samples and all logs remain. Do not prune manual stacks/failures.
The previous guide is archived at `reports/2026-11-16/LEGACY_LAB_WALKTHROUGH.md`.
