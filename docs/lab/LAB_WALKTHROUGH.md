# Copyable lab commands

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Use PowerShell at the FlakeFinder checkout root with the project Python environment active. The setup keeps your current folder. Run each block in order within the workflow you need. The output root comes from the current Windows account. Each acquisition prints its new run folder.

## Set up the terminal once

```powershell
if (-not (Test-Path -LiteralPath 'flakefinder/diagnostics/__main__.py' -PathType Leaf)) {
    throw 'Start in the FlakeFinder checkout root and paste this block again.'
}
$out = Join-Path $env:LOCALAPPDATA 'FlakeFinder\Runs'
New-Item -ItemType Directory -Path $out -Force | Out-Null
python -m flakefinder.diagnostics doctor
```

## Live viewer and rotation readback

Start the viewer on BOLOTIN18 after releasing the camera and Tango port from other software.

```powershell
python -m flakefinder.diagnostics view --backend qt --xyz --output-root $out
```

In the Stage panel, use the **Objective** dropdown to switch lenses. For Z jogs and the slider, enter the cleared range under **Set Z bounds** or launch with `--z-bounds ZMIN ZMAX`.

**Rotate stage…** takes one absolute target. On BOLOTIN18 the target is the native Tango **R** coordinate. The dialog shows the current value and the permitted range. Check clearance along the path and press **OK** to start the rotation.

Close the viewer and other COM7 clients before running this read-only command.

```powershell
python -m flakefinder.diagnostics rotate-stage --xy-port COM7
```

The command prints the native third-axis value and the unit code. It includes a degree field when the controller reports code 3. [Viewer settings and snapshots](VIEWER_LAB.md)

## Measure the production two-frame path

Run the PowerShell blocks for the stationary Nikon and camera tests, reviewed Z route, first- and second-frame timing, and optional XY check. The commands locate the generated recipe and run folders. [Two-frame acquisition test runbook](TWO_FRAME_TEST_RUNBOOK.md)

## Test color, other objectives and focus planes

Run the stationary white-balance and exposure tests, 5×–20× focus sweeps, or the independent 50× plane checks. [Color, focus planes and objective tests](COLOR_AND_PLANE_LAB.md)

## Replay the saved timing trace at home

Replay the 23 November Uni trace or read a new session copied from the lab PC. [Offline commands](TWO_FRAME_TEST_RUNBOOK.md#offline-commands)

## Capture a fixed-site focus stack

On the lab PC, center a cross at 50×, read the starting Z in the viewer and close it. This command samples ±0.50 µm from that starting Z in 0.10 µm steps, with a return to the start after a successful sweep. Enter the clearance limits for the mounted sample and confirm the route.

```powershell
$zMin = Read-Host 'Approved absolute lower Z (um, decimal point)'
$zMax = Read-Host 'Approved absolute upper Z (um, decimal point)'
if ((Read-Host 'After checking clearance and exclusive control, type YES to capture') -eq 'YES') {
    python -m flakefinder.workflows.run_focus_stack --objective 50 --half-range 0.5 --step 0.1 --z-min $zMin --z-max $zMax --allow-motion --output-root $out
}
```

[Stack outputs and explicit endpoints](FOCUS_STACK_WALKTHROUGH.md)

## Plan a grid from a taught recipe

Use the JSON for the current sample and mounting. [Teach and validate a fresh recipe](RECOVER_MAP.md)

```powershell
$map = (Resolve-Path -LiteralPath (Read-Host 'Path to the taught map recipe JSON') -ErrorAction Stop).Path
python -m flakefinder.workflows.recover_map plan "$map"
```

On the lab PC, review the recipe and teach A before the A–B–A pilot. This uses the first two positions in the plan and then returns to A.

```powershell
if ((Read-Host 'After reviewing the A-B-A path, clearance and exclusive control, type YES for the pilot') -eq 'YES') {
    python -m flakefinder.workflows.recover_map pilot "$map" --output-root $out --approve-motion
}
```
