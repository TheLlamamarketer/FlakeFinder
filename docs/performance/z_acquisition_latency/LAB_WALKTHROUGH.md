# Run the Z-stage performance checks on BOLOTIN18

Start with **COM → camera → commission → motion**. The first two tests keep the stage stationary. The last two measure the command and readbacks during real moves at one cross. Run these from PowerShell at the repository root.

## 1. Set up the cross and record the live position

Close NIS-Elements and other camera or microscope controller clients. Open the viewer:

```powershell
$out = 'C:\src\flakefinder'
python -m Nikon_test.calibration view --xyz --output-root $out
```

Center and visually focus one isolated cross at **50×**. Use full-resolution RGB24, manual exposure, fixed gain and trigger off. Preparation records the live camera settings for the conservative tests. The paired and pipeline fast profiles require the validated 60 ms exposure, gain 200 and 22.933 ms shutter delay. Close the viewer and leave the cross and camera settings fixed. The preparation command reads the live pose.

## 2. Run the stationary checks

```powershell
python -m Nikon_test.performance com --repeats 40 --confirm-exclusive-control --output-root $out
python -m Nikon_test.performance camera --frames 120 --confirm-exclusive-control --output-root $out
```

The COM test compares ways to read the same Nikon position, including cached generated and raw typed dispatch. The camera test measures normal frame delivery and deliberately induced backlog. Leave the stage stationary during both. If the connected baseline fails, inspect ownership and controller state before continuing.

## 3. Read the live pose and run the Z-only checks

```powershell
$out = 'C:\src\flakefinder'
$recipe = python -m Nikon_test.performance prepare --confirm-exclusive-control --output-root $out | Select-Object -Last 1
if ($LASTEXITCODE -ne 0) { throw 'Preparation failed. Read the error before continuing.' }
python -m Nikon_test.performance motion $recipe --sequence commission --review --confirm-exclusive-control --output-root $out
```

Preparation reads XY and Z at the stationary 50x cross and saves a fresh recipe with a proposed Z interval of +/-0.60 micrometres. The commission command prints the actual six-move route and starting pose. Check sample and objective clearance, then type **YES** at the prompt to start. A planning error stops the command before the prompt. Stay at the microscope during motion.

After commission completes and passes the image quality check, run:

```powershell
python -m Nikon_test.performance motion $recipe --sequence motion --review --confirm-exclusive-control --output-root $out
```

Review and confirm each sequence separately. If the pose changes, center and refocus the cross, close the viewer and run preparation again. Use the live preview stop control if needed.

## 4. Find where the time goes

Each test prints its own output directory. Start with these files:

| File | What to compare |
| --- | --- |
| COM `results.json` | `times_ms` for cached, raw typed and refetched Z reads. If cached and raw are similarly slow, the Python wrapper choice is unlikely to account for most of the delay. |
| Camera `results.json` | Frame cadence and callback-to-return timing in normal and backlog blocks. |
| Motion `trace_summary.json` | Under `cycles`, compare `command_ms`, `initial_read_ms`, `poll_read_ms`, `poll_sleep_ms`, `frame_wait_ms`, and the pre/post verification costs. Use median, p95 and `shares_pct`. |
| Motion `results.json` and `measurements.json` | Review `image_quality_pass`, reference scores and the final position before interpreting a speed comparison. |

The command span measures the host call through its return. Comparing 0.10, 0.20 and 0.30 µm in both directions can reveal a fixed call or readback cost across those small steps. Measuring physical travel or exposure timing separately would require independent evidence. Background camera spans overlap the acquisition cycle, so use the foreground shares for the time budget.

After that, repeat the reviewed plan/run pair with `frame-selection` to isolate frame waiting, `paired` to compare the existing fast cycle against settled-first capture, and `pipeline` to check repeatability after the paired comparison passes. [Detailed test criteria](BENCHMARK_PLAN.md)

Use the reviewed `first-in-range` sequence to compare settled-first capture versus the two-frame first-in-range cycle on the same small-step route. [Measured 23 November results](../../../Nikon_test/reports/2026-11-23_Z_FRAME_TIMING.md)
