# Offline flat-field calibration and dither test

Run this from the repository. The Python commands in this document read saved files or write an offline plan. They do not open the camera, connect to COM, or move the stage.

## What to compare

- Replay the existing shared fourth-degree mosaic fit, a two-term radial control, a shared non-radial fit from native-coordinate overlap samples, and a separate RGB fit for diagnosis. Estimate the field on one group and score all methods on the same held-out overlap pixels. Use a second scan or a separate region with the source and focus settings recorded.
- If a genuinely uniform reference fills the sensor, capture it in the center as a direct third source of evidence. A single image of an ordinary chip contains both sample structure and illumination, which are inseparable from that image alone. Translating the chip lets the same structures visit different sensor positions. A drifting lamp, uneven reference, additive offset, and field-dependent scattered light can still confound the estimate.
- Fit the full 5x5 and the centered 3x3 from the same first 5x5 run. Compare both on a separate full grid, with edge and corner overlap residuals as well as overall residuals. Use an actual 3x3 only after its transfer quality and acquisition time have been checked. The current simulated case uses smooth asymmetric shading and demonstrates that 3x3 can suffice in that particular case.
- A shared gain multiplies all three channels at a pixel. Floating-point output preserves that pixel's RGB ratios through the correction and retains values above 255. This also means it leaves differential color shading untouched. The channel-wise fit helps detect that residual. Use a stable reference and independently validated channel calibration before using a color-changing correction for quantitative work.
- Compare the same physical flake and nearby substrate when the feature lands near the center, the sides, and ideally the corners. For each channel measure (flake minus background) divided by background. Use the registration results to find the matched regions. Compare raw and corrected contrast across the placements. A ratio-preserving correction can still change this local contrast when the flake and background lie in regions with different gains.

## Future hardware acquisition

1. At each objective record the active slot and native RGB frame geometry, calibrated pixel-to-stage matrix, actual XYZ/R, fixed illumination, exposure, gain, white balance and camera processing. Use a flat sample with distinct non-periodic features or a fine calibration target. Keep the focus height fixed where the target stays sharp across the dither. Measure drift from the initial and final center bursts.
2. Start with a centered 5x5 grid and 20% of native image width and height per step. On 2880 x 2048 this is 576 x 409.6 native pixels. The stage offsets come from the full 2 x 2 calibration matrix. The offline grid planner creates those targets and repeats the center at the end. Use actual readback in the completed manifest.
3. Save at least three distinct lossless TIFFs per site, and five for the center, an edge and a corner so the temporal noise of three- and five-frame means can be compared on the same signals. Use the current verified fast movement and background TIFF writing on eligible objectives and paths. In the 10x/20x fast mode, discard the first early publication, then capture the burst. Retain the per-frame scores, TIFFs, and timestamps. Replace visibly smeared frames while at the same verified pose. Use texture to detect smear; a blank field alone lacks the detail needed for this check.
4. Repeat the full dither over a second chip area without changing the optical configuration. Repeat at a second well-exposed manual shutter setting with gain and white balance fixed. Capture matched dark references at each exposure when feasible. For the response measurement, save a stationary view at each shutter setting with the same XY/Z and lighting so the measured RGB ratio can be compared with the shutter ratio. Record the center and per-region saturation. Higher exposure can improve noise when it adds usable signal. Clipping loses information, and a nonlinear response can change the fitted gain.
5. Where a spatially uniform reference is available, capture a separate burst and compare its gain on the same independent dither. Report the stage-only placement residual and the held-out texture-registration residual in native pixels or micrometres. A mismatch can include calibration and registration error. Compare signed residuals per axis before attributing it to the stage.
6. Repeat for 5x, 10x, 20x and 50x. Use the installed 100x only when its pixel geometry and a separate cleared route have been established. A dedicated 5x5 native-resolution hardware dither and an independent 3x3 run remain pending for all objectives. The saved 5x dither is a 3x3 plus a repeat. The saved 10x and 20x data are adjacent mosaic fields, with a different spacing from the planned dither.

## Nikon Linear scene A/B

Nikon's NIS-Elements BR DS-Fi3 camera panel lists Linear under Scene Mode. The installed SDK headers identify the public scene preset as ePresets (feature 26), with ecpiOther_Linear = 80. The saved 20x exposure sweep and 10x/20x mosaics reported scene 16, Industrial Wafer/IC.

When the camera is available, select Linear in the Nikon camera panel, close NIS-Elements to release the camera, and start the stationary direct-SDK sweep. The explicit scene check reads the delivered frame. It stops before any exposure change if the preset did not carry over. Capture Wafer/IC and Linear at the same fixed pose with identical gain, white balance, illumination, ROI and unclipped exposure levels, then compare the channel response after matched dark subtraction.

~~~powershell
python -m Nikon_test.color_test exposure --objective 20 --expect-scene linear --ms 5 10 20 --frames 5 --confirm-exclusive-control --output-root $out
~~~

The example exposures match the earlier sweep. Choose values inside the usable intensity range. Confirm the direct SDK delivers scene 80 before deciding whether to expose its preset writer in the acquisition UI. The hardware response and persistence across camera opens remain to be tested.

## Offline commands

The JSON contains one objective, the calibrated matrix, and sites with measured stage readback and original paths. A complete manifest can point to an existing data folder with image_root. grid_rc is optional and enables the center-subset comparison.

~~~json
{
  "objective": 20,
  "image_root": "C:/src/flakefinder/a-saved-run",
  "pixel_to_stage_um": [[-0.23765, 0.01165], [0.00932, 0.24464]],
  "sites": [
    {"id": "center-before", "grid_rc": [2, 2], "stage_mm": [44.0, 29.9], "images": ["center-1.tif", "center-2.tif", "center-3.tif"]}
  ]
}
~~~

The example shows one record. Add the remaining real sites before evaluating. Paths below refer to your own data.

~~~powershell
python -m Nikon_test.flatfield_review plan-grid $optics 20 "$out/targets.json" --center-mm 44 29.9 --size 5
python -m Nikon_test.flatfield_review from-uniform-reference "$out/uniform-gain.npy" $flat1 $flat2 $flat3
python -m Nikon_test.flatfield_review evaluate $fitManifest "$out/review" --validation $validationManifest --uniform-gain "$out/uniform-gain.npy"
python -m Nikon_test.flatfield_review exposure-response $stationaryLow $stationaryHigh "$out/response.json" --ms 12 20
python -m Nikon_test.flatfield_review apply $original "$out/review/full-gain.npy" "$out/corrected-rgb.npy"
python -m Nikon_test.flatfield_review contrast $original "$out/review/full-gain.npy" "$out/flake-contrast.json" --signal 1200 800 60 60 --background 1280 800 60 60
~~~

Omit the uniform option if there is no reference. The exposure command accepts separate optional dark arrays. Replay with --frames-per-fit-site 1, 3 and 5 against the same full independent validation when every site has five usable frames. The fit reports pixel registration, rejected frame candidates, temporal pair differences, center repeats, luminance mismatch, per-channel mismatch, and color-ratio mismatch. Setting aside sites within one dataset and testing a second region from that dataset are weaker forms of evidence than a separately acquired grid. The current output gains are candidate maps for replay and must be matched to the objective and recorded camera profile before reuse. Source TIFFs remain intact.

For a mosaic, estimate or load the gain in sensor coordinates, apply it to each original field before warping, then stitch the corrected pixels. Use one fixed gain per matching acquisition profile. Preserve original TIFFs and export the corrected analysis arrays separately from display PNGs.

