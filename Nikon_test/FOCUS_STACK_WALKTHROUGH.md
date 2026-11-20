# One useful experiment: focus through a real cross

For a grid of crosses, use the [3D focus mapping walkthrough](RECOVER_MAP.md). It covers teaching the grid, the A–B–A timing and repeatability pilot, the serpentine scan, and the stitched images for each objective.

This is the next lab workflow. You do **not** need to rerun `lab-check`, three COM routes, storage benchmarks or Z-watch first. The experiment uses the existing camera acquisition code and generated NikonLV interface, reads Z in micrometres, and sends bounded relative moves. It does not use the older automated stack/grid wrapper with its unresolved shared command/readback conversion.

Bounded 50x stacks completed on the microscope, including acquisition at each
height and return to the starting Z. The explicit-endpoint interface passed
offline tests. See the [pre-cross lab notes](reports/2026-11-18_PRE_CROSS_CHECKS.md)
and the [crash investigation](reports/2026-11-18_CAMERA_CRASH.md).

## 1. Prepare one site

Use your working Python environment at the microscope. Use the Nikon software startup sequence that previously enabled Z control. Center one identifiable cross, select one objective physically and bring the feature approximately into focus using the established Z control. Keep XY and objective fixed during the run. Set manual exposure and trigger off; avoid bright clipped cross edges.

Close the live viewer and NIS camera acquisition before the direct-camera experiment. Do not assume Nikon's camera and DSCam can share the camera. If closing NIS makes Z unavailable, preserve that concise prerequisite result; do not run all the old diagnostics or force camera sharing. We then need the exact working controller-only startup sequence.

The default crop is the central **512×512 original pixels**. It must contain useful cross edges, not just the uniform middle of a large arm. You can inspect the field with the existing viewer (`python -m Nikon_test.calibration view --roi-size 512 --output-root 'C:\src\flakefinder'`), then close it. For an off-center cross or a different crop, supply `--roi X Y WIDTH HEIGHT`; these are full-image pixel coordinates, not resized preview coordinates. No cross template or measured µm/pixel is required for this fixed-site experiment.

## 2. Choose the sweep and safe travel interval

Use the known working Z readout. Choose limits with actual clearance for the present sample/objective. Saved controller travel limits are not specimen clearance.

The existing NikonFocus.MoveZRelative function multiplies its argument by 20 and reads Position unchanged. The command below explicitly uses that convention. A live test on BOLOTIN18 moved the readback from 78.15 to 78.20 um with one raw unit and back with minus one, verifying scale 20 for this controller. The experiment checks readback after each movement and stops on mismatch, but that check is not a substitute for establishing the command scale before moving.

Example only: if your actual starting height is **78.15 µm** and you approve **77.5–78.8 µm** as clear, this samples **77.65–78.65 µm** in 0.1 µm steps, forward and reverse:

```powershell
python Nikon_test/run_focus_stack.py --half-range 0.5 --step 0.1 --z-min 77.5 --z-max 78.8 --command-units-per-um 20 --allow-motion --output-root 'C:\src\flakefinder'
```

Select the objective before starting and use the actual safe Z limits. The stack reads the active slot and magnification from Nikon and records both. If supplied, `--objective` checks an expected magnification and stops on a mismatch. In half-range mode, the range is centered on the Z read at startup and is limited to 20 um on either side. The program validates the complete interval, camera settings and ROI before the first move. Every run gets a unique folder under `C:\src\flakefinder` by default. Use `--output-root` to choose another local directory.

A 1 µm total range is an example for a small first excursion, not a claim that it brackets focus at every magnification. Low-magnification focus curves may need a wider range after examining the first data. Increase only within operator-approved clearance.

For an explicit sweep, specify the first height, last height and step in micrometres.
For example, after approving the entire interval for the mounted objective and
sample, this sweeps from 50 to 150 um in 10 um steps and back:

```powershell
python Nikon_test/run_focus_stack.py --start-z 50 --end-z 150 --step 10 --command-units-per-um 20 --allow-motion --output-root 'C:\src\flakefinder'
```

The step must divide the span evenly. Explicit sweeps support 2 to 41 heights per
pass, including both endpoints. The endpoints are also the default travel
bounds. If the live starting height lies outside those endpoints, supply both
`--z-min` and `--z-max` for an approved interval that includes the
starting height, the whole sweep and the return. The script returns to the live
starting height on success. Keep using the centered half-range option for
small sweeps around the current focus.

## 3. What runs

1. Read the initial height, verify the physical Nikon instrument and read the active objective and Z units, then start the real camera. The stack checks the objective again before each pass and before returning. The stack uses the generated Nikon interface and connects to the selected physical controller before checking the nosepiece.
2. At each height send a relative move, require readback within 0.02 µm continuously for 0.1 seconds, and use the existing fresh-frame helper. The 0.1-second setting was compared against 0.4 seconds at 5x. Use --settle 0.4 to reproduce the longer delay for a higher-magnification comparison. These defaults are configurable with `--tolerance` and `--settle`; tolerance must remain below half a step.
3. Measure three real frames at each position. Record Z immediately before and after each acquisition. Check that exposure/camera settings stayed fixed.
4. Save the original RGB/gray crop from **each** measurement as lossless PNG, together with metadata, timing and sharpness. No deliberate degradation blur is applied to the real image. Gaussian-derivative convolution includes its own smoothing.
5. Repeat the same heights in reverse, then return to the initial height after a successful acquisition. This is not a backlash-compensated sweep: direction dependence is part of what we want to learn.
6. Save `best_sample.png`, the original full frame with the highest single-sample Gaussian-derivative score. Fit curves using median repeat scores separately for each direction and metric. Plot both curves.

The stage **returns to the starting height**, not the fitted focus. The saved best sample is a measured frame, not a synthetic reconstruction or a new capture at the fitted peak. Automatic move-to-fitted-focus should follow a convincing real sweep, rather than being mixed into this first experiment.

No XY moves, homing, origin resets, speed changes, limit writes or objective changes occur. No automatic return is attempted after an error; an AbortZ is attempted if movement has started. A native crash cannot guarantee cleanup/abort, so use the microscope's known physical stop if motion continues. Verify the stage state before restarting.

## 4. Read the results

Open the printed run folder:

| File | What to learn |
|---|---|
| `SUMMARY.md` | Whether acquisition finished, peak positions, boundary/flat/multiple-peak flags and direction difference |
| `focus_curves.png` | Tenengrad versus second-derivative-of-Gaussian energy across measured Z, forward and reverse |
| `measurements.csv` | Requested and actual Z, each repeat's score, acquisition time, move/settle time, brightness and clipped channel fraction |
| `roi_*.png` | Real cross appearance at every height/repeat; retains data for trying other metrics/sigmas at home |
| `stack.json` | Complete settings, ROI coordinates, per-frame camera metadata, partial progress and errors |
| `best_sample.png` | Best observed full frame or crop by a single LoG measurement, according to the output option |
| `run.json` | Source hashes and run timestamp |

A clear interior peak in both sweeps is promising. A peak at the boundary means the interval did not bracket that metric's maximum. Flat curves call for inspecting ROI/exposure and then adjusting range. Multiple peaks can reflect sample structure, noise, clipping or metric behavior. Forward/reverse disagreement measures combined direction/history dependence; it is not automatically mechanical backlash or a calibrated uncertainty.

The reported fit sigma is heuristic, **not** a calibrated height-accuracy claim. Three frames at one height reveal short-term score variation. Repeating the whole experiment at the same site estimates focus repeatability. Only after that is useful should you repeat at another objective/site and compare heights. Per-objective planes and maps need multiple measured sites later.

The LoG score is mean squared convolution with `Gxx + Gyy`, using sigma 1 pixel by default (`--sigma`). Signed responses are not averaged together. Keep sigma/ROI/exposure fixed within each sweep. The saved crops allow offline sigma comparison without another microscope visit.

## 5. Storage and failures

The example produces 66 crops plus one full PNG, not 66 full TIFFs. At RGB8 the uncompressed pixel payload is approximately 52 MB of crops plus 17.7 MB for the best full frame; PNG size depends on image content. `--repeats 1` reduces storage but removes within-height repeat information. Crops up to 1024 pixels per side are supported; use a larger ROI only when needed.

Acquisition defaults to local storage. Copy useful runs into `results/focus_stacks/` afterward. Add `--full-frames` to keep one full PNG per sampled height and direction alongside the crops. Use `--crop-only` to keep the same fixed ROI in every output image, including `best_sample.png`. Timing columns distinguish move/settle and acquisition/readback from image encoding and writing. Total runtime includes writes.

For ordinary exceptions, a short failure summary and all completed measurements remain. For native termination, `stack.json` and the initial INCOMPLETE summary identify the last requested operation; absence of completion is not a pass. Do not infer that the microscope itself is defective. Bring the entire compact run folder home, including incomplete runs.

Offline validation command (does not access hardware):

```powershell
python -m unittest Nikon_test.tests.test_focus_experiment -v
```
