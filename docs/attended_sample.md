# First attended single-sample session

The offline command is `./ff.cmd single-scan --simulate --output .local/demo-new`. The physical entry point is `./ff.cmd live-scan`. This path goes through the instrument service and the attended research controller context. Hardware commissioning is pending. No microscope was connected during development.

## Shortest workflow for a new slide

On the acquisition PC use the existing microscope service with the camera available, the calibrated 20x objective and brightfield selected. Start focused on an interior feature. Read the current stage coordinates with the following command.

```powershell
.\ff.cmd position
```

Stand at the instrument and take the current readback as the initial focus. Choose a small clear area around it, initially one field or less. Verify the entire automated travel path at all heights in the focus window. X and Y are absolute stage millimetres. Z and focus step are micrometres. The values in capitals below stand for physical measurements on this mounting. The four travel numbers bound the automated raster and its starting position. A fresh mounting label is sufficient. There is no research-init, saved surface, chip-edge search or campaign requirement.

```powershell
.\ff.cmd live-scan --mount slide01 --objective 20 --area "[[X1,Y1],[X2,Y2]]" --travel XMIN XMAX YMIN YMAX --seed CURRENT_Z --window ZLOW ZHIGH --anchors 1 --step 0.5 --metric tenengrad --frequency 1 --frames 2 --policy stop --profile generic
```

For an area chosen visually, run `.\ff.cmd position --save FIRST` at one corner and `.\ff.cmd position --save SECOND` at the second. Return to the focused start and read Z again. Substitute --corners FIRST SECOND for --area. A polygon uses three or more XY vertices. The planner acquires complete camera fields. The scan starts with just the measured initial height and learns from accepted landings. The new mounting ID includes a fresh identifier. For an existing mounting use --campaign NAME --mount NAME in place of --mount slide01 --travel XMIN XMAX YMIN YMAX. Ordinary manual XY does not require these scan settings.

Automatic candidate discovery runs during capture. Generic discovery leaves material and layer assignments unconfirmed. Supply --profile PATH_TO_JSON for matched empirical calibration. Scene selection uses --scene CODE, then the detector profile's acquisition.scene, then the default brightfield scene 80. A conflicting explicit setting stops setup. The SDK may change other controls when switching presets. Check the delivered camera settings before proceeding if the driver reports an exposure or processing change. Detector calibration checks compare the decoded delivered scene and processing, gain, exposure, white balance, illumination, objective and measured aperture with the chosen profile. Inspect initial.json and deliveries.jsonl for measurements.

## Offline integration result

Three simulated fields passed through the attended controller and the regular replay reader. The test delivered scene 16 through the camera's packed image-info structure with no explicit scene key. An anchor measured 51.5 um, the adjacent field passed prediction and the third field scored about 23 against 111 required. The wider search recovered 52.5 um. The fixture generated 39 frame records including initialization. All three native field sets matched the test acquisition profile. The three resulting candidate boxes matched after replay. These are synthetic observations, not physical focus or material measurements. A separate forced rejection preserved two originals and delivered one image to each analysis path.

## Verification sequence

1. The first field establishes whether commanded heights, measured feedback, camera order and the physical focus plane agree after a real landing. Check the original TIFF, its products in site-0.json and deliveries.jsonl against the camera. Test the reference frame at the fitted height against manual best focus. A repeat, settings drift, missing readback, controller fault or incorrect landing ends the acquisition. Investigate pending-motion.json and the instrument displays before any further movement.
2. Open the service's reported sample output folder and check both saved settings and initial candidate review. Substitute the absolute output folder printed by the service.

```powershell
$sample = Read-Host 'Full path to scan sample folder'
.\ff.cmd flake-results $sample
.\ff.cmd find-flakes --replay "$sample/run.json" --profile generic --output .local/first-replay
```

3. After the first increment is commissioned, choose a small two-by-two region with fresh names. Keep the same inputs and replace --anchors 1 --frequency 1 with --anchors 3 --frequency 2. Compare the predicted field with an independently reviewed focus stack. Increase the field count only after checking focus, exposure, clearance, mask alignment and the physical controller stop. Test motion signs and physical limits with an observer present. No physical session has validated PDMS, hBN, autonomous scanning or a particular landing accuracy.
4. Save the verified Z envelope once per setup. The manual CLI and manual viewer share it, scoped to computer, port, objective slot and stage rotation. Refresh after changing clearance or mounting. Physical remount at identical angle cannot be inferred. The attended raster uses its own explicit approved focus window. Ordinary manual XY at any magnification needs no range or dialog. The clearance reminder applies to 100x Z. Hardware feedback and interlock failures still stop travel.

## Data and controls

Frequency counts fields after the initial anchors. Zero schedules predictions only after seeding. A predicted site first supplies an actual texture score. Missing texture or a drop below the requested fraction of the recent accepted median invokes bounded recovery. Retain the current image and focus state separately. Measured landings alone update the surface. Predicted height does not count as a measured focus peak. Review uncertain detections manually. The generic profile proposes regions without layer confirmation. A calibrated profile needs matching delivered settings and known aperture. No scene-16 color references are transferred to scene 80.

The fast search uses offsets -2 through +2 times step in um. The outermost recovery offset is recovery-steps times step on each side inside the focus interval. Actual samples are quantized by the existing Nikon conversion and checked after movement. --frames 1 through 8 selects the burst used at each measurement. The score uses the burst mean. Two landing frames use the existing stability and clipping test for a lossless compressed averaged product and retain both originals on rejection. For a rejected pair, storage keeps both originals, marks the pair for review and uses the first original alone in online detection and replay. Larger groups retain native TIFFs and detection averages them after reading. TIFF levels 1 and 5 use ZSTD. The JSONL records delivered SDK metadata for probes and final frames. Only landing images are stored. No physical resume or automatic motion retry follows a fault.

PAUSE and CANCEL in the service sample folder act at checkpoints. Use the physical controller for immediate stop. Hardware runs have distinct service folders. Frame freshness, metadata logs, TIFF samples and focus states are covered by offline tests with simulated controllers. Commission direction, interlocks, optical clearance, actual trigger timing, compression speed and focus performance on the physical mounting before scaling up.
