# Viewer and Z-stack lab session

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Use the terminal setup in the copyable lab commands, then start the Qt viewer with startup measurement. [Terminal setup](LAB_WALKTHROUGH.md)

```powershell
python -m flakefinder.diagnostics view --backend qt --xyz --stability-seconds 15 --output-root $out
```

Use the established Nikon startup sequence, then close other camera consumers before opening the viewer. Keep a textured subject centered at fixed focus and illumination, with manual exposure and fixed gain. Leave it still until the startup measurement finishes. The viewer prints the run directory. `--output-root` selects another root. Choose a local disk for acquisition and copy selected results into the repository afterward.

| Question | Small experiment | Read the outcome |
|---|---|---|
| How quickly is the preview usable? | Observe 15 seconds after the first frame with the field and settings fixed. | The viewer and `camera_01/startup_stability.json` show the time from camera open to first frame and the earliest one-second bin in a sustained plateau. `startup_stability.csv` has brightness, Tenengrad, frame counts, settings and clipping. |
| How long does a full image take to save locally? | Press **S** once after startup measurement. | The viewer reports write time, destination and bytes for a lossless full-resolution PNG. The original camera and stage metadata are embedded in its Description. |
| Can preview and stage feedback run together? | Watch XYZ during preview. If an operator-approved jog is available, try one axis at a time. | Confirm the intended readback change and inspect the image. The log records the prior readback, target and settled result. A missing axis identifies that session's readback issue. |
| Does the cross give a repeatable focus height? | Close the viewer and run one forward/reverse Z-stack on the same cross. | Check that both curves have an interior peak. Inspect the peak difference, repeat scatter and saved crop images. Adjust the approved interval or ROI based on what the curves show. |

The startup estimate compares one-second bins against the median of the final three bins. The tolerances are 1% for brightness, 5% for Tenengrad and 20% for frame count, with matching exposure/gain/mode/format. At least three consecutive bins must agree through the end of the measurement. “No plateau” means the selected window and scene did not meet that criterion. The clock starts at SDK acquisition startup. To study lamp or camera power-on warm-up, record the time since power-on separately. Illumination drift, focus movement, auto exposure and an untextured scene can affect the interpretation. Use a 30–60 second repeat with the same scene and settings if you need to distinguish later drift from startup settling.

## Restore Nikon controls

If the Stage panel reports that the Nikon instrument list is unavailable, release
the microscope controller from LabVIEW or NIS-Elements, then click **Reconnect
stage**. Check that the Z height and active objective reappear. **Set Z bounds**
controls the jog and slider range.

## Preview and stage rotation

Set **Preview rotation** to make a chip edge horizontal or vertical on screen. **Reset** returns to the native view. Clicks still select the corresponding sensor pixels for focus, and **Save original PNG** preserves the native orientation. This control sends no motion command.

In the Stage panel, click **Rotate stage…**, enter one absolute target in the units shown, and press **OK** to start the move. Check sample and objective clearance along the path before entering the target. The viewer checks the current XYZ and rotary readbacks, enforces the displayed limits, and monitors the move.

On BOLOTIN18, Tango COM7 reports its rotary axis as native unit code 2. The viewer accepts a native **R** target directly. The default viewer range is 0 to 360 native units. The earlier 90° LabVIEW turn measured endpoints of 71.5979 and 161.6000. The viewer shows degrees when the controller reports degree unit code 3. If you have established clearance for a different range, provide **--rotation-bounds RMIN RMAX** when launching the viewer. The bounds use the units displayed by the viewer.

Close the viewer and other COM7 clients before using the read-only rotary diagnostic. [Terminal commands](LAB_WALKTHROUGH.md)

After a physical angle change, re-teach the A/B/C lattice and update the template before mapping. A recipe's degree-valued rotation field requires verified angular readback.

## Exposure, white balance and frame rates

Enable **Apply objective exposure on switch**. With the new objective settled, enter
a manual exposure and click **Apply exposure**. When two fresh frames agree with
the request, the viewer remembers that value for the objective until the viewer
closes. Presets can also be supplied on launch. Replace these examples with values
measured for the sample and lighting in use.

```powershell
python -m flakefinder.diagnostics view --backend qt --xyz --objective-exposure 20 16 --objective-exposure 50 60
```

In the absence of a preset, the viewer tries the measured exposure ratio.
The Friday reference exposures were 39.6 ms at
5×, 39.3 ms at 10×, 12.5 ms at 20× and 58.6 ms at 50×. Matching uses the current
manual exposure near those reference values at gain 200, full RGB24 and
white balance R322/G100/B79. The setting matches substrate brightness while
preserving fixed white balance for color measurements.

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
suggests bounds 2 µm below and above live Z. Accept or edit the two values
for the current sample and objective. Z controls become active when live Z
is within the approved interval and the preview is ready.

To supply those bounds at launch, use `--z-bounds ZMIN ZMAX` in µm.
The viewer uses the verified Nikon conversion of 20 command units per µm.
The default `--z-step-um 0.25` moves 0.25 µm.

Before the first physical movement with this viewer implementation, explicitly
approve the controller, exclusive control and clearance for the actual objective
and sample. The viewer holds jog requests while startup measurement is running
or the preview is paused or stale.

For XY, supply `--allow-jog` and `--xy-bounds XMIN XMAX YMIN YMAX` in verified
Tango mm. Port and baud default to COM7 and 9600. The default
`--xy-step-mm 0.01` moves 10 µm along one axis.

Use the live readback and enter bounds for the current mounting in the Stage panel. [Start the viewer](LAB_WALKTHROUGH.md#live-viewer-and-rotation-readback)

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

Close the viewer before using the [focus stack command](FOCUS_STACK_WALKTHROUGH.md). Use explicit start, end and step values, or a centered half-range, inside the approved interval. It saves original-pixel ROI samples as uncompressed TIFFs, alongside CSV measurements and focus curves. Add `--full-frames` to retain one lossless full TIFF per sampled height in each direction. The best-sample PNG preview is generated after acquisition. For the first stack with hand-controlled Z, use `manual-stack` from the existing calibration CLI and give it a new local `--output` directory.
