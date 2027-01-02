# Single-sample controls and replay

[Attended instrument command, saved Z settings and first-field checks](attended_sample.md).

From the checkout use `python -m flakefinder` or the Windows launcher `./ff.ps1`. The [archived replay](../results/single-sample-replay/README.md) includes one complete 20× scan and archived focus sweeps. Raw data and native output catalogues stay outside Git.

## Analyze and review

```powershell
python -m tools.replay_chip_reference ../lab-data .local/reference-run
python -m flakefinder flake-results .local/reference-run
python -m flakefinder find-flakes --replay SCAN/run.json --profile PROFILE.json --output NEW_FOLDER
python -m flakefinder find-flakes --replay FRAME.tif --profile PROFILE.json --output NEW_FOLDER
```

The first command rebuilds a sensor gain from the original December 2 acquisition, reserving every fifth field at offset three. It exports a profile and gain next to the new result. Only this regression helper loads earlier flake color tables. The ordinary reader accepts a journal, run folder or RGB frame. Specify a fresh output directory. Set `--polygon '[[1,2],[3,4]]'` for opposite corners in stage mm or pass three or more XY vertices. The inscribed candidate center determines inclusion. Fields with missing readback cannot be placed in a polygon. Repeat `--method rgb --method edges` to compare proposals. Edge scoring is exploratory. The viewer allows multi-selection, native source review, layer overlay, copy and export.

For uncalibrated discovery with a journal transform, select `generic`, `oxide` or `pdms`. With a single frame provide a JSON profile. For example, replace the example matrix with the measured native camera-to-stage transform in µm per pixel, including axis signs and rotation.

```json
{
  "material":"hBN", "substrate":"PDMS/glass",
  "pixel_to_stage_um":[[0.25,0],[0,0.25]],
  "length":5, "width":0, "diameter":0, "area":0,
  "binning":1, "opening":3, "threshold":4
}
```

Sizes are in µm and µm². The transform describes the camera at the sample. The native image center is (width−1,height−1)/2. Supply a measured, nonsingular matrix from the journal or profile. Layer references are signed percent RGB triples keyed by descriptive layer names. `thickness_nm` is substrate film thickness. `acquisition` must match objective, scene, exposure_us, gain, white_balance_rgb, illumination and processing, plus any specified extra keys. Set aperture_mm when recorded. Use a matched gain NPY relative to the profile via flat. Incompatible metadata forces generic discovery. Scene 16 empirical references do not validate Linear scene 80. PDMS and hBN currently have no measured templates.

Inspect fields.json for missing, partial and unassessed data and observations.csv for rejects and repeated views. The calibrated pass proposes known colors before connected regions. Generic RGB discovery and edge proposals remain available independently. Scores prioritize review. Contrast similarity is not a probability. Native sources are never rewritten. Hard boundaries and matching texture are evaluated in sensor pixels. The stage target comes from a primary observation. Registered coordinates serve duplicate comparison only. Use `FieldQueue.submit` from the detection inbox with stable RGB buffers. Consume drain regularly and close at scan end. A full inbox signals backpressure. Retain the source for replay. This adapter does not activate analysis inside a running raster.

## Focus

```powershell
python -m flakefinder focus-replay --root ../lab-data --output .local/focus-run
python -m flakefinder focus-replay --surface PATH_TO_SITE_RUN.json --output .local/surface-run
```

Use the November 27 site journal under the focus and surface cross experiment for the second command. Optional --curves points to a prior curves.json for replay with the same metric. The report uses pandas. Use one Surface per objective, direction, sample mounting and profile. Select constant, global, local or triangle. Add accepted readbacks with observe and request predictions at any interior XY. Uncertainty remains uncalibrated. When support is missing check the reason before relying on the seed. Start with several non-collinear interior anchors.

The imaging.adaptive autofocus callback accepts a requested Z and returns actual Z and RGB, or None when missing. Modes are predict, assess, fast, recover and diagnostic. Use a bounded window. The five-point fast pass can expand to nine readings. An assessment alone never adds a trusted anchor. Metrics include log1, log2, log4, tenengrad, FFT via fft, individual R/G/B, edge with a segment boundary, and callable metrics. Local texture screening suppresses isolated debris, but cannot distinguish every dust plane from the substrate. Supplying a reverse peak permits direction rejection. Preserve the result and sample flags, including rejected fields.

## Positioning and commissioning

The positioning CLI uses the live service and the manual viewer's stage worker. Only use on the instrument computer with exclusive controller ownership. Readback requires no mounting registration. Copy or save from the PyQt manual viewer using Go / save. Numerical input takes three comma-separated slots with blank axes held. The live viewer needs objective feedback and Z limits for Z travel. Manual XY needs no range or approval prompt at any magnification. Explicit XY limits remain optional. At 100x verify physical clearance. Z reuses the saved setup interval after position --remember-z --z-bounds LOW HIGH. Replace capital placeholders with values established at the instrument.

```text
ff position --save start
ff move --x-mm X
ff move --z-um Z --z-bounds ZMIN ZMAX
ff move --x-mm X --y-mm Y --z-um Z --z-bounds ZMIN ZMAX
ff move-relative --dx-um DX --dy-um DY --dz-um DZ --z-bounds ZMIN ZMAX
ff move --return-name start --z-bounds ZMIN ZMAX
ff move --revisit FOLDER ID CURRENT_MOUNT
```

1. On the lab PC with the camera idle, check service ownership, controller identity, port settings, readback units, objective interlock and sensor position against the physical displays. Record initial XYZ, rotation and objective. Use the same approved controller configuration as the manual viewer.
2. Establish a clear rectangular travel volume for the installed objective and current sample, including the entire axis-by-axis path. Controller limits remain active. Operator bounds cannot measure sample clearance. Obtain approval for first motion on this new path. With an observer at the physical stop, command one small known XY increment and one representable Z increment separately. Compare readbacks, signs, unchanged axes and landing errors with the controller.
3. Stop on any discrepancy, loss of feedback, interlock fault or unexpected movement. Use the physical controller stop for active travel. Stop in the viewer or Ctrl+C in the CLI requests cancellation between bounded increments. Test cancellation, saved return and mixed targets only after the individual directions are verified. Named coordinates belong to the same mounting, objective and rotation. Discard stale names after remounting.
4. Historical results remain offline by default. A direct revisit requires the recorded mounting ID, verified degree rotation and objective slot to match. It commands XY only. Recheck clearance, orientation and calibration first. The December archive lacks the required complete identity. Test recorded targets on a current mounting only after a new, attended registration check.
5. For autofocus compare an interior diagnostic sweep with a small local search in both directions. Verify flat fields, isolated dust and boundary peaks cause review. Withhold heights before updating the surface. Keep PDMS and hBN results separate until real measurements are available.
