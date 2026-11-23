# Before mapping the cross grid

For the instrumented Z-stage timing tests, see the [Z-stage performance walkthrough](../docs/performance/z_acquisition_latency/LAB_WALKTHROUGH.md).

Run these commands from the repository root on BOLOTIN18 in the project Python environment. The first experiment needs only the camera and a stationary field. The remaining experiments use the mounted grid at 50×. Outputs go to unique local folders under `C:\src\flakefinder`. Keep the printed folder paths alongside the trial settings.

## 1. Measure the camera throughput curve

Two ten-minute runs at 2880 × 2048 RGB24 and 40 ms manual exposure each delivered 8,991 frames in 600 seconds, or 14.985 fps. That establishes sustained delivery under one configuration. The fastest usable exposure and the maximum delivered rate across exposures are open questions. [Original measurements](reports/2026-11-18_CAMERA_CRASH.md)

With the stage stationary, set manual exposure and trigger off in the project viewer, then close the viewer to release the camera. Run:

```powershell
python -m Nikon_test.camera_rate
```

This measures ten seconds each at 40, 20, 10, 5, 2, 80 and 40 ms. It waits for exposure readback, times unique frames delivered to Python with full decoding, stores arrival times and frame numbers in `rate.json`, and requests the original exposure on exit. Only timing and metadata go to disk. Inspect delivered fps, skipped frame numbers and the 95th-percentile frame interval. The second 40 ms result checks reproducibility.

If shorter exposures raise fps, the earlier 15 fps figure understated available throughput. If the rate plateaus across several exposures with few gaps, use that plateau as the measured throughput of this full-frame acquisition path. Gaps indicate that frame delivery also needs investigation. A plateau alone cannot identify a sensor, USB or host-side bottleneck. To confirm an interesting pair over a minute, for example, run `python -m Nikon_test.camera_rate --ms 40 10 --seconds 60`. Choose the exposure for focus work by inspecting actual cross contrast and saturation as well as rate.

## 2. Establish the optical and motion baseline

Use the [mapping walkthrough](RECOVER_MAP.md) to create the 50× recipe, teach the signed pixel-to-stage matrix and grid neighbors, and set sample-specific XY and Z bounds. Set the recipe to a 2 × 2 patch and center and focus A before each comparison run. Keep illumination, exposure, gain, sample, approach, grid and Z steps fixed. Confirm exclusive control, axis units and clearance over the approved path before giving motion approval.

```powershell
$recipe = 'C:\src\flakefinder\map50.json'
python Nikon_test/recover_map.py plan $recipe
python Nikon_test/recover_map.py pilot $recipe --z-settle 0.4 --xy-settle 0.2 --approve-motion
```

This visits A, adjacent B and A again. Check that the three saved images show the correct crosses, that the increasing and decreasing curves have interior peaks, and that the A-return height differs by at most one fine step. Record the return XY separation and direction gap as baseline values. If a cross is misidentified or focus lands on an endpoint, correct the template or approved sweep interval before interpreting speed. The viewer opens automatically. Click Pause or Resume, or Stop run to finish with partial results. Space toggles pause and Esc stops. The current motion completes before the next checkpoint. Use the physical controller stop for immediate motion interruption. Use the same preview setting throughout a comparison.

## 3. Find a useful Z settling time on an actual cross

The earlier 5× experiment reduced stable-readback time from 0.4 to 0.1 seconds and shortened a stack by 20.6%. Its focus curves were flat. This trial asks whether that saving transfers to a measurable 50× focus peak. [Earlier settling measurements](reports/2026-11-18_Z_SETTLE_COMPARISON.md)

```powershell
python Nikon_test/recover_map.py pilot $recipe --z-settle 0.1 --xy-settle 0.2 --approve-motion
```

Compare A and B separately against baseline. Look at forward height shift, direction gap, verification ratio, return error and median/p95 Z move-through-settle time. If all visits pass, forward heights agree within one fine step and the direction gaps stay within baseline repeat variation, try 0.05 s with the same XY setting. If 0.1 s fails, try 0.2 s. Repeat the fastest passing condition and baseline to distinguish timing effects from drift. Keep the shortest repeatable setting with a measurable time saving. A 0.02 µm readback tolerance and a 0.05 µm drive increment describe different quantities.

## 4. Find a useful XY settling time

Hold Z at the setting selected above. The example assumes 0.1 s. First use the 0.2 s XY comparison from step 3, then shorten only XY:

```powershell
python Nikon_test/recover_map.py pilot $recipe --z-settle 0.1 --xy-settle 0.1 --approve-motion
```

Look at the first centering offset after each grid move, the number of corrections, returned A coordinates, match correlation and XY move-through-settle time. A short wait is useful if the same cross is recovered, the return displacement stays within baseline repeat variation, focus remains repeatable and total site time falls. Try 0.05 s if 0.1 s passes, then repeat the fastest passing setting and the original control. For a direct Y comparison, use a copy of the recipe with one column and two rows and repeat the baseline and selected setting. The ordinary multi-column pilot primarily tests column travel.

In `events.jsonl`, each `xy_command` records axis and signed distance in mm. Its next `xy_settled` records elapsed seconds. Divide absolute distance by elapsed time to obtain effective mm/s including settling. Compare similar distances and both directions. Z command targets and settled readbacks give the same calculation in µm/s from successive positions. The stable-readback wait, serial/COM latency, camera freshness guard and optical settling all contribute to performance. These trials characterize operation inside the approved area. Mechanical end stops and maximum motor velocities are outside this measurement.

## 5. Decide whether to expand

Set the selected `settle_s` and `xy_settle_s` in the recipe. Open `products/summary.json` for median/p95 stage, frame, processing, PNG and site times. Inspect `products/sites.csv` for per-cross errors. Estimate larger-run duration from accepted site time × planned sites. Run the 2 × 2 scan, inspect the mosaic, plane and skipped sites, then include another cross to check a prospective plane prediction. Each objective needs its own focus bracket and a repeatability check.

```powershell
python Nikon_test/recover_map.py scan $recipe --preview --approve-motion
```

For analysis back home, keep each run's recipe and `run.json`, `events.jsonl`, `products` folder, and the focused pilot PNGs. Include the camera's `rate.json`. An instrument fault records the last attempted command. Check the physical position before starting a new run.
