# Viewer and Z-stack lab session

From the repository root, start the viewer with camera startup measurement and read-only stage coordinates.

```powershell
python -m Nikon_test.calibration view --xyz --stability-seconds 15 --output-root 'C:\src\flakefinder'
```

Use the established Nikon startup sequence, then close other camera consumers before opening the viewer. Keep a textured subject centered at fixed focus and illumination, with manual exposure and fixed gain. Leave it still until the startup measurement finishes. The viewer prints the run directory. It defaults to a unique folder under `C:\src\flakefinder`. `--output-root` selects another root. Choose a local disk for acquisition and copy selected results into the repository afterward.

| Question | Small experiment | Read the outcome |
|---|---|---|
| How quickly is the preview usable? | Observe 15 seconds after the first frame with the field and settings fixed. | The viewer and `camera_01/startup_stability.json` show the time from camera open to first frame and the earliest one-second bin in a sustained plateau. `startup_stability.csv` has brightness, Tenengrad, frame counts, settings and clipping. |
| How long does a full image take to save locally? | Press **S** once after startup measurement. | The viewer reports write time and destination. The log includes elapsed time and bytes. This measures one uncompressed TIFF write through the OS cache. The older local/share comparison already measured the large speed difference. |
| Can preview and stage feedback run together? | Watch XYZ during preview. If an operator-approved jog is available, try one axis at a time. | Confirm the intended readback change and inspect the image. The log records the prior readback, target and settled result. A missing axis identifies that session's readback issue. |
| Does the cross give a repeatable focus height? | Close the viewer and run one forward/reverse Z-stack on the same cross. | Check that both curves have an interior peak. Inspect the peak difference, repeat scatter and saved crop images. Adjust the approved interval or ROI based on what the curves show. |

The startup estimate compares one-second bins against the median of the final three bins. The tolerances are 1% for brightness, 5% for Tenengrad and 20% for frame count, with matching exposure/gain/mode/format. At least three consecutive bins must agree through the end of the measurement. “No plateau” means the selected window and scene did not meet that criterion. The clock starts at SDK acquisition startup. To study lamp or camera power-on warm-up, record the time since power-on separately. Illumination drift, focus movement, auto exposure and an untextured scene can affect the interpretation. Use a 30–60 second repeat with the same scene and settings if you need to distinguish later drift from startup settling.

## Physical stage rotation

The Qt viewer includes **Rotate stage…** in the Stage panel. On first use,
enter the approved absolute limits for the installed sample and holder in
degrees. You can also supply them at launch with `--rotation-bounds RMIN RMAX`.
After bounds are set and readback is available, the control accepts an
absolute target and asks for clearance confirmation.

From the repository root,
`python -m Nikon_test.calibration rotate-stage --xy-port PORT`
reads the Tango XY and R values. To request movement, add
`--target-deg ANGLE --rotation-bounds RMIN RMAX --confirm-clearance`
after checking the full rotary path. Close other controller clients first.
The viewer owns the serial session while open.

On BOLOTIN18 on 23 November 2026, a stationary COM7 check returned
`?dim = 2 2 2` twice. The Tango manual defines code 2 as millimetres.
The viewer requires degree mode on axis 3 before offering an angular move.
The reported third-axis value was 71.5979 in its configured units.
The installed rotary conversion was unverified and no move was sent.

After an operator-reported 90-degree LabVIEW turn, the native COM7 reading
changed from 71.5979 to 161.6000 while `?dim` still returned `2 2 2`.
This gives a +90.0021 native-unit difference for the reported turn on this
mounting. The physical direction and repeatability of the conversion still
need measurement before using it in the viewer. The stationary readback and
camera image are in the local rotation_after_90_20261123_165736_390968 run.



The LabVIEW XYR archive and legacy Python `Rotation` function identify R as
Tango axis 3. The Python implementation checks the native controller's
`?dim`, `?pos` and `?statusaxis` replies before issuing the axis-only
`moa z ANGLE` command. It requires XY in mm and the third axis in degree
mode. Nikon focus is a separate drive. Native units, firmware, limits and
interlocks are left as configured. Unexpected readback or a rotation timeout
requests the documented axis abort and ends the attempt.

The first physical check should determine whether the installed interface
reports angle in degrees and whether a short, explicitly approved move has
the expected sign. Start with readback, then choose one bounded move with
objective and sample clearance. Success means reaching the target in
readback, stationary XY, and visible rotation in the expected direction.
A failed check applies to this interface and condition. Inspect the status
and actual positions before another move. Extend to a 180° reversal only
after confirming the larger path separately.

After changing angle, re-teach A/B/C and take a current cross template. Use
`stage_rotation_deg` in a map recipe to have the mapper check that angle
before opening the camera or starting the scan.

## Exposure, white balance and frame rates

Under **Camera settings**, select **Auto** or **Manual** and click **Apply exposure**. The entry uses
milliseconds. Enter 40 for 40 ms in Manual mode and check the exposure reported
in the status line. With a neutral area in view, **White balance once** runs the
DS-Fi3 one-push command. Set these before measuring and hold them fixed during
the comparison.

Camera delivery and display FPS report the last two seconds. On BOLOTIN18,
40 ms manual exposure yielded about 15 camera fps, and the former Tk preview
averaged 14.1 fps in a short comparison. Auto exposure at 147 to 194 ms yielded
about 5 to 6 camera fps. OpenCV shows the exposure mode in its status line.

## Viewer jogs

The PyQt6 viewer shows live Z, a slider, and Z jog buttons in the **Stage** panel. **Set Z bounds**
suggests a range 2 um below and above live Z and the verified lab command
scale of 20 units per um. Accept or edit the three values for the current
sample and objective. The bounds apply for that session. The controls
become active when live Z is inside the interval and the preview is ready.

To supply the same settings at launch, use `--z-bounds` and
`--z-command-units-per-um`. Z does not need `--allow-jog`. XY continues to
require `--allow-jog` and its own approved bounds.

The first physical movement with this viewer implementation requires explicit approval under the lab rules. At the instrument, confirm the connected controllers, exclusive control and clearance for the actual objective and sample. Use the verified Tango units and Nikon command scale. Choose bounds inside the approved clearance region for the session. While startup measurement is running or the preview is paused or stale, the viewer holds jog requests.

Supply `--allow-jog` and `--xy-bounds XMIN XMAX YMIN YMAX` in verified Tango mm to enable XY. `--xy-port` and `--xy-baud` default to the previously observed COM7 and 9600. The default `--xy-step-mm 0.01` moves 10 µm along one axis. Supply `--z-bounds ZMIN ZMAX` in µm plus `--z-command-units-per-um SCALE` to enable Z. The default `--z-step-um 0.25` moves 0.25 µm. NikonFocus's wrapper multiplies by 20. Use 20 when the wrapper convention has been verified on the lab PC. The viewer uses the approved bounds independently for the enabled axes.

For example, **only if** the starting height and sample/objective clearance fit the example limits and the NikonFocus scale is verified, a Z-only jog session would use:

```powershell
python -m Nikon_test.calibration view --xyz --z-bounds 77.5 78.8 --z-command-units-per-um 20 --output-root 'C:\src\flakefinder'
```

Click one axis button, then wait for the resulting position. In PyQt6, drag the
Z target handle and release it to request one move. The slider selects in 0.05 um increments
at scale 20. The Z controls are disabled if live Z is outside the configured
bounds. The status line gives the reason. The viewer sends single-axis relative jogs using the repository's Tango and Nikon interfaces and waits for readback. It locks further jogs in that session on a rejected or failed move, or loss of feedback on a configured axis. Check the stage position at the instrument before reopening after a fault. For continuing or uncertain physical motion, use the verified controller stop. The viewer's close button closes the application.

The XYZ readback and jog buttons are available in both PyQt6 and OpenCV. Readback attached to snapshots is the most recent separate position sample when you press **S**. The sample age is recorded. Use the stack workflow for images with before-and-after Z readings.

## Objective selection in PyQt6

The default Qt viewer shows the configured objective slots. Choosing a
different objective starts the change immediately. Check clearance for the
sample and objective path before selecting. Keep NIS and LabVIEW closed
during viewer control.

The viewer requests one configured neighboring slot at a time and waits
for stable slot and Z readback after each step. Between 5× and 50× on the
five-slot configuration, it uses 10× and 20×. The 100× slot can be the
starting or selected objective. Nikon's interlock remains enabled and may
move Z. The viewer issues no separate focus-drive move.

The recorded direct 5× to 10× switch moved Z from 677.10 to 667.10 µm.
The new routes require physical validation. See the
[objective switch report](reports/2026-11-18_OBJECTIVE_SWITCH.md).

## Z-stacks

Close the viewer before using the [focus stack command](FOCUS_STACK_WALKTHROUGH.md). Use explicit start, end and step values, or a centered half-range, inside the approved interval. It saves all original-pixel ROI samples, CSV measurements, curves and one best full PNG locally. Add `--full-frames` to keep one lossless full PNG per sampled height in each direction for later image processing. Compression and write time contribute to total run time. For the first stack with hand-controlled Z, use `manual-stack` from the existing calibration CLI and give it a new local `--output` directory.
