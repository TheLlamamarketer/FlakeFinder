# BOLOTIN18 attended qualification · 7 December 2026

Checkout 24be2eb with working-tree updates for viewer limits and host-specific storage. New evidence is local to C:\src\flakefinder. Color filters and illumination controls were left in their existing positions.

| Check | Result | Local evidence |
|---|---|---|
| Viewer snapshots | 10 full-size images | viewer_20261207_153305_981850_c03c43 |
| Tango readback | COM7, 9600 baud, TANGO-DTe 1.70, stable rotary readback 69 native | tango-status_20261207_155155_72b6ceb1 |
| Nikon optics survey | This command did not return the accessory survey. The independent 5× point reported mounted Z and enabled nosepiece interlock. | optics-status_20261207_155157_336706d2, optics-status_20261207_155309_55ea0f6a |
| Native camera and release | One frame and a subsequent 12-frame run completed. TIFFs were 2880 × 2048 RGB. Scene 80, 80 ms, gain 200, WB 326/100/97. | capture_20261207_155216_962f82ec, capture_20261207_155242_fc9cd9b4 |
| Observer pause and resume | Paused after one frame, frame count stayed fixed while paused, resumed to 20 with two recorded segments. | capture-pause-20261207-ebe5ccee |

## First focus test

The fresh 5× point shows a chip edge near a corner. It reports XY 52.6191, 16.5689 mm, Z 650.85 µm and rotary 69 native. Point source is `point-edge-20261207-5e3b4800`. Test whether a stationary bidirectional stack at this edge brackets a common focus peak using a ±2.00 µm window and 0.50 µm steps. Use the horizontal boundary in the original frame and verify fixed XY and the returned Z. A boundary, flat or contradictory curve leaves focus unqualified and the raw data available for review. The operator approved Z and XY motion. This test keeps XY and objective fixed, with travel limited by a local approved envelope.
.\ff.cmd stack "C:\src\flakefinder\point-edge-20261207-5e3b4800" "C:\src\flakefinder\edge-focus-20261207-db9eef4c" --half 2.0 --step 0.5 --frames 2 --stationary --envelope "C:\src\flakefinder\edge-envelope-20261207-f244cca1.json" --roi 1440 620 600 360 --target-type chip-edge --approve-motion

The stack acquired 36 frames in 43.46 s and returned to 650.85 µm. Both directions peaked at the upper boundary (652.85 µm) and were rejected as flat by LoG and Tenengrad. No follow-up Z move was made. The command explicitly used stationary pairs. The median between completed pairs within a sweep was 2.204 s. This run used 5× and 80 ms, outside the measured 50× fast profile. Native output is under edge-focus-20261207-db9eef4c.

The observer pause/resume was exercised through the application's runtime control interface with a live heartbeat. Observer disconnect and reconnect were not exercised.

## Operator-selected 50× cross

The fresh 50× point is at XY 46.5766, 22.1437 mm, Z 625.55 µm and rotary 69 native. The centered cross is visible in the point image. Camera exposure was changed from 80 to 60 ms and verified with gain 200, WB 326/100/97 and scene 80. Test whether a 0.20 µm fast bidirectional sweep over 624.75–626.35 µm brackets the same peak in both directions. Verify the selected fast policy, actual frame timing and returned pose. Preserve the journal and stop on any motion or profile error. No XY move in this test.

    .\ff.cmd stack "C:\src\flakefinder\point-cross-fast-20261207-eef4d1dc" "C:\src\flakefinder\cross-fast-20261207-935289da" --half 0.8 --step 0.2 --frames 2 --target-type cross --envelope "C:\src\flakefinder\cross-envelope-20261207-5a765646.json" --approve-motion

The fast run completed in 13.15 s using continuous pairs at all 18 sampled heights. Median interval within each sweep was 400.5 ms (383.2–601.2 ms). Both LoG fits passed, with peaks at 626.249 and 626.212 µm. The measured Z returned to 625.55 µm. The data folder is cross-fast-20261207-935289da and contains 36 component ROI TIFFs.

## Optics baseline at the cross

The combined accessory survey terminated with native access violation 0xC0000005. The targeted readback through the verified Nikon Z connection succeeded. It showed a mounted epi aperture at 1.2 mm (raw value 12), brightfield preset code 1, and filter cassette position 1. The epi lamp and shutter interfaces reported unmounted. Physical illumination still requires operator corroboration. Baseline readbacks are under optics-baseline_20261207_160931_690951_fe0417. The unchanged camera baseline image is under capture_20261207_160941_53d409c4.

The right-hand A.S. button moved the aperture from 1.2 to 1.6 mm. Objective and Z (625.55 µm) were unchanged in the targeted readbacks. The fixed camera profile was identical. Mean RGB in the cross ROI changed from 59.07/51.72/60.93 to 106.91/95.99/114.23 DN. Open readback and image are in optics-aperture-open_20261207_161217_489858_7b06bf and capture_20261207_161218_0352866d.

The first close attempt still read 1.6 mm and measured 106.70/95.71/113.92 DN. Evidence is in optics-aperture-restored_20261207_161307_227525_80c4b1 and capture_20261207_161308_9ba06402. Final Tango pose matched the starting cross at 46.5766, 22.1437 mm and 69.0 native rotary units. The installed 50× EPI ELWD is a brightfield objective. A reflected darkfield test requires a compatible BD objective and attended clearance before the transition.

The second left-hand A.S. press restored the aperture to 1.2 mm. The camera profile, objective and measured Z matched baseline. Restored mean RGB was 60.16/52.69/62.07 DN. Evidence is in optics-aperture-close-second_20261207_161441_427064_253433 and capture_20261207_161442_2024a762. The operator reported a blinking green indicator during the comparison. The Nikon LV-ECON manual describes an A.S. blink after manual adjustment of an interlocked preset.

## Software aperture write

Test whether the installed Nikon IDispatch aperture property changes the mounted iris as the physical A.S. button did. Start at the verified 50x brightfield cross, 1.2 mm, interlock enabled. The first software target is 1.6 mm. Success requires settled 1.6 mm and raw position 16, fixed XY, Z, objective, preset and cassette, and an image at the same camera profile. Stop after any write or readback error and inspect the physical state before further changes.

The first software write reached 1.6 mm / raw 16 with matching preset, cassette, objective, interlock and pose. Evidence is in aperture_20261207_162056_e06aff7b and capture_20261207_162102_9da909c8. The two measured settings established ten raw counts per millimetre. The reported raw endpoints 12 and 85 correspond to 1.2 and 8.5 mm. The wider qualification tests the upper endpoint, the full closing sweep, and return to 1.6 mm. Success requires settled target at each step and stable geometry and preset. Any write or state error ends the sequence before further actuator commands.

Software aperture writes reached 8.5 mm (aperture_20261207_162202_36993880), 1.2 mm (aperture_20261207_162208_376dba07), then 1.6 mm (aperture_20261207_162214_398c1457). All settled with unchanged stage pose, objective, interlock, preset and cassette.

Repeat the approved 50x cross sweep at 1.6 mm with average-only storage. Acceptance evidence is one TIFF and two recorded source IDs per height and direction, fast acquisition and return to 625.55 um. Any motion or camera-profile error ends the run.

    .\ff.cmd stack "C:\src\flakefinder\point-cross-aperture16-20261207-9482ee4b" "C:\src\flakefinder\cross-averaged-20261207-9482ee4b" --half 0.8 --step 0.2 --frames 2 --target-type cross --envelope "C:\src\flakefinder\cross-envelope-average-20261207-9482ee4b.json" --approve-motion

The averaged stack completed with 18 ROI TIFFs (13.54 MiB) and two source IDs per TIFF. Median within-sweep interval was 400.6 ms. Both curves peaked at the upper boundary, so 1.6 mm focus was not bracketed by this sweep. Final Z was 625.55 um. Output is cross-averaged-20261207-9482ee4b.

The remaining accessory inventory recorded EpiLamp, DiaLamp, EpiShutter, NDFilter and DICPrism as unmounted before the Nikon accessor process exited with native access violation. The cassette had independently returned a mounted reading and position 1 during the earlier targeted checks. A fresh aperture readback verified 1.6 mm with 50x brightfield and stable stage pose after the inventory attempt. Darkfield and cassette actuation remain separate attended tests.

The verification image after the first software write had mean green 86.13 DN in the cross ROI, versus 52.69 DN immediately before the software test. Camera profiles matched.

## 7 December follow-up

With operator-confirmed clearance, switched to the installed 100x BD objective. Nikon ApplyPresets(2) changed mode 1 to 2, cassette 1 to 2 and aperture 1.2 to 8.5 mm. Z read 622.55 um throughout sampled feedback, XY and objective were fixed. Diagnostic TIFFs and readbacks are under C:\src\flakefinder\2026-12-07\optics\darkfield-test. The 100x comparison was a switch check and was not a focus-qualified optical comparison. ApplyPresets(1) returned the cassette to slot 1 and the interlocked objective routine returned to the 50x cross.

At 1.6 mm, repeat the 50x cross focus sweep with a cleared 624.15 to 627.15 um envelope. The initial interval is 624.75 to 626.35 um. The existing recovery planner may add up to three 0.20 um steps at a clear boundary. Accept a focus height only if both sweeps bracket it. Leave XY fixed and stop on any motion or settings error.

The 50x stack automatically added three upper positions, refit both directions, and moved to 626.65 um before the objective handoff. The accepted directional fits were 626.664 and 626.596 um.

- 100x Brightfield cross: fitted peaks 624.391 and 624.367 um. Landed at 624.40 um before saving the native frame. 60 ms, gain 200, ROI channel clipping 0.000%. Evidence in C:\src\flakefinder\2026-12-07\optics\darkfield-test\focus-brightfield-100x.
- 100x Darkfield cross: fitted peaks 624.239 and 624.196 um. Landed at 624.20 um before saving the native frame. 100 ms, gain 4226, ROI channel clipping 0.149%. Evidence in C:\src\flakefinder\2026-12-07\optics\darkfield-test\focus-darkfield-100x.

The final microscope state is focused 100x darkfield on the cross, cassette slot 2, aperture 8.5 mm, Z 624.20 um. The same XY was retained. The local review index is C:\src\flakefinder\2026-12-07\index.html.

## Remaining optical controls and focused brightfield comparison

Nikon reports cassette slot 1 as BF, slot 2 as DF, and slots 3 and 4 with blank names and code 0. A direct Position write to slot 1 at 100x also changed the declared mode to BF and the iris to 1.2 mm. ApplyPresets(2) restored DF and the 8.5 mm iris. Z remained 624.20 um throughout, with unchanged XY, objective, and interlock. No commands were sent to unnamed slots or the unmounted lamp, shutter, ND, or DIC interfaces.

- 50x BF aperture 1.2 mm: focus landed at 626.70 um before capture. Mean green 53.77 DN, ROI channel clipping 0.000%, 60 ms and gain 200. Native evidence: C:\src\flakefinder\2026-12-07\optics\remaining-controls\focused-brightfield\aperture-1.2mm.
- 50x BF aperture 1.6 mm: focus landed at 626.80 um before capture. Mean green 83.89 DN, ROI channel clipping 0.564%, 60 ms and gain 200. Native evidence: C:\src\flakefinder\2026-12-07\optics\remaining-controls\focused-brightfield\aperture-1.6mm.
- reference-60ms-gain200: mean green 83.83 DN, ROI channel clipping 0.566%.
- half-exposure-30ms-gain200: mean green 41.32 DN, ROI channel clipping 0.000%.
- gain400-60ms: mean green 166.59 DN, ROI channel clipping 4.780%.
- restored-60ms-gain200: mean green 83.80 DN, ROI channel clipping 0.566%.

Final instrument state: 50x BF, cassette 1, aperture 1.6 mm, Z 626.80 um on the same cross, camera Linear at 60 ms and gain 200. Nikon interlock enabled.

## Aperture versus focus curve shape

50x BF, same XY, full sensor geometry and 512 px ROI. The 2.4 mm preflight clipped at 40 ms / gain 100; it passed clipping at 30 ms with unchanged gain. Both wider settings were compared under the same 30 ms stationary policy. Width is the average directional width at 90% of the sampled peak. This is a focus-metric width, not a calibrated optical depth of field.

- 1.2 mm, 40 ms, gain 100: peak Z 626.843 um, 90% width 0.949 um, averaged ROI clipping 0.000%.
- 1.6 mm, 40 ms, gain 100: peak Z 626.796 um, 90% width 0.910 um, averaged ROI clipping 0.000%.
- 2 mm, 40 ms, gain 100: peak Z 626.781 um, 90% width 0.973 um, averaged ROI clipping 0.000%.
- 2.4 mm, 30 ms, gain 100: peak Z 626.791 um, 90% width 0.935 um, averaged ROI clipping 0.000%.
- 2 mm, 30 ms, gain 100: peak Z 626.774 um, 90% width 0.953 um, averaged ROI clipping 0.000%.

Local curve overlay and original stacks are indexed under aperture-focus-curves. The iris was restored to 1.6 mm and camera to 40 ms / gain 100.

## Aperture geometry and timing

- 50x, aperture 1.2 mm, 40 ms, gain 100: cross 308 x 308 px; red-minus-green signal 26.0 DN; stack 15.46 s, median 0.401 s per height.
- 50x, aperture 1.6 mm, 40 ms, gain 100: cross 308 x 308 px; red-minus-green signal 42.0 DN; stack 14.65 s, median 0.401 s per height.
- 50x, aperture 2 mm, 40 ms, gain 100: cross 308 x 308 px; red-minus-green signal 80.0 DN; stack 15.86 s, median 0.401 s per height.
- 50x, aperture 2.4 mm, 30 ms, gain 100: cross 308 x 309 px; red-minus-green signal 104.0 DN; stack 41.07 s, median 2.136 s per height.
- 50x, aperture 2 mm, 30 ms, gain 100: cross 308 x 308 px; red-minus-green signal 74.0 DN; stack 41.03 s, median 2.135 s per height.
- 100x, aperture 1.2 mm, 40 ms, gain 100: cross 624 x 625 px; red-minus-green signal 29.0 DN; stack 35.41 s, median 2.336 s per height.
- 100x, aperture 2 mm, 40 ms, gain 100: cross 626 x 627 px; red-minus-green signal 85.0 DN; stack 35.71 s, median 2.336 s per height.

The measured footprint is a local check on the cross, rather than a full-field magnification or distortion calibration. After the 100x data were saved, returning to 50x landed at 627.50 um. The first scripted final-Z request was rejected before motion by its own narrower preflight bounds. The known 50x focus was restored separately within the previously verified 50x envelope.

## Signed-defocus autofocus pilot at 50x BF

Reused the archived 50x pixel matrix and existing directional/pooled edge estimators. The forward 2.0 mm / 40 ms / gain 100 sweep was the local training library. The red silhouette fixed eight arm edges; green profiles supplied the inverse estimate. Relative predicted defocus was added to the measured starting pose. The 2.0 mm / 30 ms held-out sweep was scored separately from the other apertures. The archived 30 ms replay uses existing pair-averaged TIFFs; live tests use individual delivered camera images.

Independent live reference fits were [626.7379049004691, 626.5641325839717] um. Live signed residuals per image budget were {1: [-0.05102, -0.00102], 3: [-0.00102, 0.04898], 5: [-0.00102, -0.05102]}. The five-image hybrid landed with residuals [0.049, -0.001] um. The hybrid uses one signed estimate, a three-image local LoG bracket, and one verification image. The three archived transfer fields produced no accepted corrections and were not used for motion. Final focused Z 626.65 um at 2.0 mm / 40 ms / gain 100.

The 100x field coverage check found all 63 image tiles above half of the same-frame central green level at both 1.2 and 2.0 mm. This is a specimen-background coverage check, not a flat-field calibration.

## Signed-defocus transfer at B and C

Two nearby crosses were identified in a 5x overview. The local XY transform was measured with two independently verified 20 um jogs. The 50x BF tests used 2.0 mm, 40 ms, gain 100. The original model was frozen before the two visits and rejected all four proposed transfers. Site-specific models used the site verification stacks for calibration, then fresh probe images for corrections. Each applied move had an independent stage readback and verification image.

- B: reference midpoint 626.356 um, directional gap 0.025 um, reference stack 17.66 s, local results -0.006 um, -0.006 um.
- C: reference midpoint 626.075 um, directional gap 0.019 um, reference stack 17.43 s, local results rejected, -0.075 um.

On C from below, a repeated early-stop rule landed -0.225 um. Requiring five probes yielded -0.125 um. After the tests, restored the original cross at Z 626.65 um.

Near focus, two held-out samples 0.026 um from the reference requested a -0.128 um correction. On the historical wide-Z replay, the 40 and 60 um positive offsets had almost identical LoG scores. Those saved metrics cannot validate signed estimates at either offset, and the fresh live tests stayed within the approved near-focus interval.

## Live ?10 ?m on the original cross

With explicit operator clearance, captured single frames at 616.65 and 636.65 um around the 626.65 um reference, at fixed XY and 50x BF / 2.0 mm / 40 ms / gain 100. Both frozen models independently rejected both exposures as boundary matches. They each returned the lower 626.00 um model-grid endpoint on both sides, which would translate to a +0.781 um move if rejection were ignored. The correct signs are opposite, and neither proposed correction was applied. ROI LoG scores were 0.200 and 0.188 versus 1.961 at the starting reference. The stage returned to 626.65 um. The single starting frame was accepted by both models and would have proposed -0.286 or -0.325 um, so even the near-focus case needs separate verification.

The post-test bidirectional stack independently placed current focus at 626.361 um. The endpoints were therefore -9.711 and +10.289 um from current best focus. The reference frame at the prior 626.65 um position was actually +0.289 um above the fresh peak. The pooled and directional corrections of -0.286 and -0.325 um on that starting frame were consistent with the fresh reference. The requested physical return remained 626.65 um.

## Initial chip focus surface at 50x BF

The unknown was whether the physical chip boundary predicts focus on patterned interior features. Four current 5x corner snapshots gave an outline of 153.43 mm^2. The operator verified the mounting and cleared 5x XY navigation at X 40.55-53.95 mm and Y 15.85-29.60 mm, with fixed-site 50x Z from 612 to 642 um. The pilot recorded the optical settings and starting pose. It used the measured 5x pixel-to-stage transform and objective offset, checked each boundary at both magnifications, substituted same-side reserves, and used a coarse 0.8 um bracket and fine bidirectional 0.15 um sweeps at 2.0 mm, 40 ms, and gain 100. The coarse search extends when its peak hits an endpoint. The fine sweeps can extend through the existing adaptive focus planner. Fine image files contain averaged pairs.

Six edge sites produced accepted focus stacks. The color and geometry checks rejected twelve attempted sites and exhausted the tested reserves on the fourth side. The two right-edge heights passed image focus checks but fell outside the robust plane fit by 0.294 and 0.538 um. Four edge inliers covered 97.42 mm^2. The plane slopes were -0.888 um/mm in X and -0.623 um/mm in Y. Three independently focused interior crosses were inside the inlier hull. Predicted minus measured focus was +0.350, +0.375, and +0.104 um against a prespecified 0.50 um tolerance. This qualifies interpolation for the sampled hull and recorded optics. The final readback restored X 46.5766 mm, Y 22.1437 mm, and Z 626.65 um at 50x.

Local data and decision images are indexed in C:/src/flakefinder/2026-12-07/index.html. The dated chip-initialization folder contains the exact live pilot, the reviewed outline, all site decisions, and the original surface review. The separate chip-init-reusable.py accepts a measured sparse outline or chip-init-plan output with mounting-specific bounds and calibration. Its --inspect-plan path was verified offline against the measured sparse outline. On a new mounting, measure its geometry, verify the current stage and objective registration, and record new motion clearance before an attended run.

The saved fourth-side images showed a visible boundary despite the color rejections. An outward green-intensity drop recovered one of two previously visited reserves at both magnifications. The other failed the straightness gate. The additional focus stack at Z 629.230 um extended the inlier hull from 97.42 to 108.31 mm^2, about 71% of the measured outline. The five-point final surface predicted the same three independent cross stacks at +0.363, +0.376, and +0.110 um predicted minus measured. The stage again returned to its original readback. The attended reusable pilot has an explicit per-side intensity option. It was checked offline, and the live data here validate the fourth-side measurement on this mounting. Its interior detector is specific to the patterned crosses used in this experiment.

## First-cross rotation from 0 to 180 degrees

On the same mounting, the attended route used 5× for physical rotation and XY recentering and 50× BF for fixed-site focus. The operator cleared the rotary sweep and return, XY on X 37-54 mm and Y 15-34 mm, and 50× Z from 612 to 642 µm. A fresh 5× calibration fitted the pivot at X 43.231 mm and Y 24.738 mm. The measurement used 2.0 mm aperture, 40 ms, gain 100, Linear and pair-averaged RGB. Each angle used a bidirectional 0.15 µm grid seeded near the preceding focus. The existing recovery planner expanded endpoint peaks. All nineteen stops and the return passed. Acquisition from the first stack image through final pose took about 17.5 minutes.

The native rotary readback ran from 69 to 249. Independent image estimates used the fourfold moment of each cross silhouette, with the commanded sequence resolving the 90-degree ambiguity. The focused images differed from native increments by at most 0.026°. All 576 saved averaged stack images yielded angle estimates. The 95th percentile difference from the corresponding focused reference was 0.019°. The cross remained within 21 pixels of sensor center on the forward sweep.

Best focus ranged from 626.205 µm at 0° to 630.924 µm at 120°, followed by 628.335 µm at 180°. A single first harmonic of Z yielded 0.148 µm leave-one-angle-out RMS compared with 1.539 µm for constant Z. Adding second and fourth harmonics reduced it to 0.112 µm. The fitted amplitudes depend on model choice over this half-turn. The focused LoG score showed a weaker 90-degree component with amplitude 0.0149 LoG units and leave-one-angle-out RMS 0.0109, compared with 0.0145 for a constant. The return score also changed by -0.016 LoG units, comparable to that harmonic amplitude.

At return the native readbacks matched X 46.5766 mm, Y 22.1437 mm, and R 69. The cross moved by (1.76, -20.65) pixels at that pose, equivalent to approximately 2.1 µm of XY recentering using the measured scale. Image angle shifted by -0.0075°. Best focus shifted by -0.170 µm to 626.035 µm. These are net return differences over the combined motion and elapsed time. The final commanded Z was restored to the pre-test 626.65 µm. The plot, frame angles, motion record and original stacks are indexed in C:/src/flakefinder/2026-12-07/index.html.

## Flake snapshot 0002 revisit

The saved viewer field registered live at X 33.2895 mm, Y 22.5951 mm and native R 69. The 20×, 50× and 100× brightfield stacks gave best focus at 643.837, 641.669 and 638.518 µm. Each series captured native RGB TIFFs at 1.2, 1.6, 2.0 and 2.4 mm and gain 100. Exposure decreased from 250 ms at 1.2 mm to 100 ms at 2.4 mm. The small-aperture frames remained dimmer. The 50× 3-by-3 mosaic held best focus and a common 125 ms exposure at 2.0 mm.

At 100× the same flake was visible off center and passed a visually checked registration. Darkfield best focus was 638.032 µm. The saved frame used the 8.5 mm iris, 125 ms and gain 4226. Restored 50× brightfield on the flake. The detached acquisition and export manifests are in C:/src/flakefinder/2026-12-07/flake-0002-183320. The INTENSO copy was verified file by file with SHA-256.
