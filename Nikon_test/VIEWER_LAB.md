# Viewer and Z-stack lab session

From the repository root, start the viewer with camera startup measurement and read-only stage coordinates.

```powershell
python -m Nikon_test.calibration view --xyz --stability-seconds 15
```

Use the established Nikon startup sequence, then close other camera consumers before opening the viewer. Keep a textured subject centered at fixed focus and illumination, with manual exposure and fixed gain. Leave it still until the startup measurement finishes. The viewer prints the run directory. It defaults to a unique folder under `%LOCALAPPDATA%\FlakeFinder` or the system temp directory. `--output-root` selects another root. Choose a local disk for acquisition and copy selected results into the repository afterward.

| Question | Small experiment | Read the outcome |
|---|---|---|
| How quickly is the preview usable? | Observe 15 seconds after the first frame with the field and settings fixed. | The viewer and `camera_01/startup_stability.json` show the time from camera open to first frame and the earliest one-second bin in a sustained plateau. `startup_stability.csv` has brightness, Tenengrad, frame counts, settings and clipping. |
| How long does a full image take to save locally? | Press **S** once after startup measurement. | The viewer reports write time and destination. The log includes elapsed time and bytes. This measures one uncompressed TIFF write through the OS cache. The older local/share comparison already measured the large speed difference. |
| Can preview and stage feedback run together? | Watch XYZ during preview. If an operator-approved jog is available, try one axis at a time. | Confirm the intended readback change and inspect the image. The log records the prior readback, target and settled result. A missing axis identifies that session's readback issue. |
| Does the cross give a repeatable focus height? | Close the viewer and run one forward/reverse Z-stack on the same cross. | Check that both curves have an interior peak. Inspect the peak difference, repeat scatter and saved crop images. Adjust the approved interval or ROI based on what the curves show. |

The startup estimate compares one-second bins against the median of the final three bins. The tolerances are 1% for brightness, 5% for Tenengrad and 20% for frame count, with matching exposure/gain/mode/format. At least three consecutive bins must agree through the end of the measurement. “No plateau” means the selected window and scene did not meet that criterion. The clock starts at SDK acquisition startup. To study lamp or camera power-on warm-up, record the time since power-on separately. Illumination drift, focus movement, auto exposure and an untextured scene can affect the interpretation. Use a 30–60 second repeat with the same scene and settings if you need to distinguish later drift from startup settling.

## Viewer jogs

The first physical movement with this viewer implementation requires explicit approval under the lab rules. At the instrument, confirm the connected controllers, exclusive control and clearance for the actual objective and sample. Use the verified Tango units and Nikon command scale. Choose bounds inside the approved clearance region for the session. While startup measurement is running or the preview is paused or stale, the viewer holds jog requests.

Supply `--allow-jog` and `--xy-bounds XMIN XMAX YMIN YMAX` in verified Tango mm to enable XY. `--xy-port` and `--xy-baud` default to the previously observed COM7 and 9600. The default `--xy-step-mm 0.01` moves 10 µm along one axis. Supply `--z-bounds ZMIN ZMAX` in µm plus `--z-command-units-per-um SCALE` to enable Z. The default `--z-step-um 0.25` moves 0.25 µm. NikonFocus's wrapper multiplies by 20. Use 20 when the wrapper convention has been verified on the lab PC. The viewer uses the approved bounds independently for the enabled axes.

For example, **only if** the starting height and sample/objective clearance fit the example limits and the NikonFocus scale is verified, a Z-only jog session would use:

```powershell
python -m Nikon_test.calibration view --xyz --allow-jog --z-bounds 77.5 78.8 --z-command-units-per-um 20
```

Click one axis button, then wait for the resulting position. The viewer sends single-axis relative jogs using the repository's Tango and Nikon interfaces and waits for readback. It locks further jogs in that session on a rejected or failed move, or loss of feedback on a configured axis. Check the stage position at the instrument before reopening after a fault. For continuing or uncertain physical motion, use the verified controller stop. The viewer's close button closes the application.

The controls and readback are available in both Tk and OpenCV. Readback attached to snapshots is the most recent separate position sample when you press **S**. The sample age is recorded. Use the stack workflow for images with before-and-after Z readings.

## Z-stacks

Close the viewer before using the [focus stack command](FOCUS_STACK_WALKTHROUGH.md). Set the range and step to collect distinct heights inside the approved interval. It saves all original-pixel ROI samples, CSV measurements, curves and one best full PNG locally. Add `--full-frames` to keep one lossless full PNG per sampled height in each direction for later image processing. Compression and write time contribute to total run time. For the first stack with hand-controlled Z, use `manual-stack` from the existing calibration CLI and give it a new local `--output` directory.
