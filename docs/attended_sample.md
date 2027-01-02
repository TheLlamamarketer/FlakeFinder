# First attended single-sample session

The offline command is `./ff.cmd single-scan --simulate --output .local/demo-new`. The physical entry point is `./ff.cmd live-scan`. This path goes through the instrument service and the attended research controller context. Hardware commissioning is pending. No microscope was connected during development.

## Before the first tile

Use the microscope workstation, correct local acquisition drive, exclusive camera and controller ownership, brightfield and the same active campaign mounting and objective calibration as the reference mosaic workflow. Verify the mounting has not shifted and the path at every scan height, including the transit legs between anchors, is clear. Start with the 20? objective. Manually establish a sharp interior feature and the verified local focus interval for the sample. The initial height is checked against feedback within 0.02 ?m. No commanded jump to a guessed starting height is performed. Confirm the full native RGB image, manual exposure and fixed gain and white balance. The camera setup uses the existing brightfield camera preset and exposure verification.

The following PowerShell commands take actual campaign, mounting, seed and height values from the operator. They make no assumption about the stage origin. Run each position save at its respective corner after moving with the manual viewer. Close the manual viewer before each CLI instrument command so the worker can acquire exclusive ownership. A fresh pair of names avoids coordinates from another mounting. Only XY from these names defines the search.

```powershell
.\ff.cmd doctor
.\ff.cmd live-scan --help
.\ff.cmd position
$campaign = Read-Host 'Current campaign'
$mount = Read-Host 'Active mounting name'
$tag = Get-Date -Format yyyyMMddHHmmss
.\ff.cmd position --save "first-$tag"
# Move to the opposite corner of a small clear area on this sample.
.\ff.cmd position --save "second-$tag"
# Manually focus on an interior feature, close manual controls and read XYZ.
.\ff.cmd position
$seed = Read-Host 'Current measured Z in um'
$low = Read-Host 'Lowest cleared Z in um'
$high = Read-Host 'Highest cleared Z in um'
.\ff.cmd position --remember-z --z-bounds $low $high
.\ff.cmd live-scan --campaign $campaign --mount $mount --objective 20 --corners "first-$tag" "second-$tag" --seed $seed --window $low $high --step 0.5 --metric tenengrad --anchors 1 --frequency 1 --recovery-steps 4 --frames 2 --tiff-level 5 --model local --quality-ratio 0.6 --policy stop --profile generic
```

Choose the first corners inside one calibrated field. For a polygon the equivalent PowerShell spelling is `--area '[[X1,Y1],[X2,Y2],[X3,Y3]]'` with measured stage mm substituted. The grid covers the polygon using complete fields. A polygon can include pixels outside the contour at its perimeter. The active mounting's automated travel envelope and angle, full-frame objective slot and nonsingular transform are checked before translation. Use --calibration with a qualified objectives.json if there is no compatible saved matrix. The workflow never switches lenses or homes the controllers.

## Verification sequence

1. The first field establishes whether commanded heights, measured feedback, camera order and the physical focus plane agree after a real landing. Check the original TIFF, its products in site-0.json and deliveries.jsonl against the camera. Test the reference frame at the fitted height against manual best focus. A repeat, settings drift, missing readback, controller fault or incorrect landing ends the acquisition. Investigate pending-motion.json and the instrument displays before any further movement.
2. Open the service's reported sample output folder and check both saved settings and initial candidate review. Substitute the absolute output folder printed by the service.

```powershell
$sample = Read-Host 'Full path to scan sample folder'
.\ff.cmd flake-results $sample
.\ff.cmd find-flakes --replay "$sample/run.json" --profile generic --output .local/first-replay
```

3. After the first increment is commissioned, choose a small two-by-two region with fresh names. Keep the same inputs and replace --anchors 1 --frequency 1 with --anchors 3 --frequency 2. Compare the predicted field with an independently reviewed focus stack. Increase the field count only after checking focus, exposure, clearance, mask alignment and the physical controller stop. Test motion signs and physical limits with an observer present. No physical session has validated PDMS, hBN, autonomous scanning or a particular landing accuracy.
4. Save the verified Z envelope once per setup. The manual CLI and manual viewer share it, scoped to computer, port, objective slot and stage rotation. Refresh after changing clearance or mounting. Physical remount at identical angle cannot be inferred. The attended raster uses its own explicit approved focus window. Ordinary manual XY at 100? or below needs no range or dialog. The clearance reminder applies to 100? Z. Hardware feedback and interlock failures still stop travel.

## Data and controls

Frequency counts fields after the initial anchors. Zero schedules predictions only after seeding. A predicted site first supplies an actual texture score. Missing texture or a drop below the requested fraction of the recent accepted median invokes bounded recovery. Retain the current image and focus state separately. Measured landings alone update the surface. Predicted height does not count as a measured focus peak. Review uncertain detections manually. The generic profile proposes regions without layer confirmation. A calibrated profile needs matching delivered settings and known aperture. No scene-16 color references are transferred to scene 80.

The fast search uses offsets ?2 through +2 times step in ?m. The outermost recovery offset is recovery-steps times step on each side inside the focus interval. Actual samples are quantized by the existing Nikon conversion and checked after movement. --frames 1 through 8 selects the burst used at each measurement. The score uses the burst mean. Two landing frames use the existing stability and clipping test for a lossless compressed averaged product and retain both originals on rejection. Larger groups retain native TIFFs and detection averages them after reading. TIFF levels 1 and 5 use ZSTD. The JSONL records delivered SDK metadata for probes and final frames. Only landing images are stored. No physical resume or automatic motion retry follows a fault.

PAUSE and CANCEL in the service sample folder act at checkpoints. Use the physical controller for immediate stop. Hardware runs have distinct service folders. Frame freshness, metadata logs, TIFF samples and focus states are covered by offline tests with simulated controllers. Commission direction, interlocks, optical clearance, actual trigger timing, compression speed and focus performance on the physical mounting before scaling up.
