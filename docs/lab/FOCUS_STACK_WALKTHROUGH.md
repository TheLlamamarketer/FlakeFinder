# One useful experiment: focus through a real cross

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

For a grid of crosses, use the [3D focus mapping walkthrough](RECOVER_MAP.md). It covers teaching the grid, the A–B–A timing and repeatability pilot, the serpentine scan, and the stitched images for each objective.

This is the next lab workflow. You do **not** need to rerun `lab-check`, three COM routes, storage benchmarks or Z-watch first. The experiment uses the existing camera acquisition code and installed Nikon IDispatch interface, reads Z in micrometres, and sends bounded relative moves. It does not use the older automated stack/grid wrapper with its unresolved shared command/readback conversion.

Bounded 50x stacks completed on the microscope, including acquisition at each
height and return to the starting Z. The explicit-endpoint interface passed
offline tests. See the [pre-cross lab notes](reports/2026-11-18_PRE_CROSS_CHECKS.md)
and the [crash investigation](reports/2026-11-18_CAMERA_CRASH.md).

## 1. Prepare one site

Use your working Python environment at the microscope. Use the Nikon software startup sequence that previously enabled Z control. Center one identifiable cross, select one objective physically and bring the feature approximately into focus using the established Z control. Keep XY and objective fixed during the run. Set manual exposure and trigger off; avoid bright clipped cross edges.

Close the live viewer and NIS camera acquisition before the direct-camera experiment. Do not assume Nikon's camera and DSCam can share the camera. If closing NIS makes Z unavailable, preserve that concise prerequisite result; do not run all the old diagnostics or force camera sharing. We then need the exact working controller-only startup sequence.

The default crop is the central **512×512 original pixels**. It must contain useful cross edges, not just the uniform middle of a large arm. You can inspect the field with the existing viewer (`python -m flakefinder.diagnostics view --backend qt --roi-size 512 --output-root $out`), then close it. For an off-center cross or a different crop, supply `--roi X Y WIDTH HEIGHT`; these are full-image pixel coordinates, not resized preview coordinates. No cross template or measured µm/pixel is required for this fixed-site experiment.

## 2. Choose the sweep and safe travel interval

Use the known working Z readout. Choose limits with actual clearance for the present sample/objective. Saved controller travel limits are not specimen clearance.

The existing NikonFocus.MoveZRelative function multiplies its argument by 20 and reads Position unchanged. The command below explicitly uses that convention. A live test on BOLOTIN18 moved the readback from 78.15 to 78.20 um with one raw unit and back with minus one, verifying scale 20 for this controller. The experiment checks readback after each movement and stops on mismatch, but that check is not a substitute for establishing the command scale before moving.

Use the [copyable fixed-site command](LAB_WALKTHROUGH.md#capture-a-fixed-site-focus-stack) with the actual approved Z interval. It checks the 50× objective and samples ±0.50 µm in 0.10 µm steps around the live starting height. Choose a larger bracket only when the peak data and physical clearance support it.

For a sweep defined by two measured endpoints, run the following after the [terminal setup](LAB_WALKTHROUGH.md#set-up-the-terminal-once). The starting readback, both endpoints and the return must fit inside the approved bounds.

```powershell
$start = Read-Host 'First Z height (um, decimal point)'
$end = Read-Host 'Last Z height (um, decimal point)'
$step = Read-Host 'Z spacing (um, decimal point)'
$zMin = Read-Host 'Approved absolute lower Z (um, decimal point)'
$zMax = Read-Host 'Approved absolute upper Z (um, decimal point)'
if ((Read-Host 'After checking clearance and exclusive control, type YES to capture') -eq 'YES') {
    python -m flakefinder.workflows.run_focus_stack --start-z $start --end-z $end --step $step --z-min $zMin --z-max $zMax --allow-motion --output-root $out
}
```

The step must divide the span evenly. Explicit sweeps support 2 to 41 heights per
pass, including both endpoints. The endpoints are also the default travel
bounds. If the live starting height lies outside those endpoints, supply both
`--z-min` and `--z-max` for an approved interval that includes the
starting height, the whole sweep and the return. The script returns to the live
starting height on success. Keep using the centered half-range option for
small sweeps around the current focus.

## 3. What runs

1. Read the initial height, verify the physical Nikon instrument and read the active objective and Z units, then start the real camera. The stack checks the objective again before each pass and before returning. The stack uses the installed Nikon IDispatch interface and connects to the selected physical controller before checking the nosepiece.
2. At 50× with the qualified manual full-frame RGB24 settings (40 ms/gain 100 or 60 ms/gain 200, trigger off, shutter delay 22.933 ms), consecutive nonzero moves up to 0.30 µm use continuous acquisition. Open the Tango connection for XY and rotation readback on COM7 or select it with `--xy-port`. A live Z readback confirms each height and pose checks bracket blocks of up to six short moves. Other profiles, large moves and repeated heights use a stationary capture. Use `--stationary` for a matched reference or `--settle 0.4` to request a longer stable-readback interval. Readback tolerance must remain below half a step.
3. Acquire two distinct frames at each height and check that the camera settings stay fixed. The console and `stack.json` record the selected method and reason. The `fast_block` field identifies actual continuous samples. [Measured timing comparison](reports/2026-11-27_SESSION_HANDOFF.md#friday-stack-timing-and-exposure-follow-up)
4. Save the original RGB/gray crop from **each** measurement as uncompressed TIFF, together with metadata, timing and sharpness. No deliberate degradation blur is applied to the real image. Gaussian-derivative convolution includes its own smoothing.
5. Repeat the same heights in reverse, then return to the initial height after a successful acquisition. This is not a backlash-compensated sweep: direction dependence is part of what we want to learn.
6. Average the two crops pixel by pixel and fit the resulting focus score from each height separately for each direction and metric. `--repeats 1` scores a single crop. Save and plot both curves. `best_sample.png` contains the original full frame with the highest individual Gaussian-derivative score.

The stage **returns to the starting height**, not the fitted focus. The saved best sample is a measured frame, not a synthetic reconstruction or a new capture at the fitted peak. Automatic move-to-fitted-focus should follow a convincing real sweep, rather than being mixed into this first experiment.

No XY moves, homing, origin resets, speed changes, limit writes or objective changes occur. No automatic return is attempted after an error; an AbortZ is attempted if movement has started. A native crash cannot guarantee cleanup/abort, so use the microscope's known physical stop if motion continues. Verify the stage state before restarting.

## 4. Read the results

Open the printed run folder:

| File | What to learn |
|---|---|
| `SUMMARY.md` | Whether acquisition finished, peak positions, boundary/flat/multiple-peak flags and direction difference |
| `focus_curves.png` | Tenengrad versus second-derivative-of-Gaussian energy across measured Z, forward and reverse |
| `measurements.csv` | Requested and actual Z, each repeat's score, acquisition time, move/settle time, brightness and clipped channel fraction |
| `roi_*.tif` | Real cross appearance at every height/repeat; retains data for trying other metrics/sigmas at home |
| `stack.json` | Complete settings, ROI coordinates, per-frame camera metadata, partial progress and errors |
| `best_sample.png` | Best observed full frame or crop by a single LoG measurement, according to the output option |
| `run.json` | Source hashes and run timestamp |

A clear interior peak in both sweeps is promising. A peak at the boundary means the interval did not bracket that metric's maximum. Flat curves call for inspecting ROI/exposure and then adjusting range. Multiple peaks can reflect sample structure, noise, clipping or metric behavior. Forward/reverse disagreement measures combined direction/history dependence; it is not automatically mechanical backlash or a calibrated uncertainty.

The reported fit sigma is heuristic, **not** a calibrated height-accuracy claim. Three frames at one height reveal short-term score variation. Repeating the whole experiment at the same site estimates focus repeatability. Only after that is useful should you repeat at another objective/site and compare heights. Per-objective planes and maps need multiple measured sites later.

The LoG score is mean squared convolution with `Gxx + Gyy`, using sigma 1 pixel by default (`--sigma`). Signed responses are not averaged together. Keep sigma/ROI/exposure fixed within each sweep. The saved crops allow offline sigma comparison without another microscope visit.

## 5. Storage and failures

The example produces 66 TIFF crops and one full-frame PNG preview. At RGB8 the uncompressed pixel payload is approximately 52 MB of crops plus 17.7 MB for the best full frame; PNG size depends on image content. `--repeats 1` reduces storage but removes within-height repeat information. Crops up to 1024 pixels per side are supported; use a larger ROI only when needed.

Acquisition defaults to local storage. Copy useful runs into `results/focus_stacks/` afterward. Add `--full-frames` to keep one full TIFF per sampled height and direction alongside the TIFF crops. The stack generates its PNG preview after acquisition. Use `--crop-only` to keep the same fixed ROI in every output image, including `best_sample.png`. Timing columns distinguish move/settle and acquisition/readback from image encoding and writing. Total runtime includes writes.

For ordinary exceptions, a short failure summary and all completed measurements remain. For native termination, `stack.json` and the initial INCOMPLETE summary identify the last requested operation; absence of completion is not a pass. Do not infer that the microscope itself is defective. Bring the entire compact run folder home, including incomplete runs.

Offline validation command (does not access hardware):

```powershell
python -m unittest tests.instrument.test_focus_experiment -v
```
