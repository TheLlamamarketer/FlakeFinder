# Friday lab handoff, 27 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Reviewed BOLOTIN18 checkout at commit 2d9c154. FRIDAY_LAB_PLAN.md is the active sequence. Read the instrument separately for this mounting. The last viewer readback before the first observation was 50×, X 43.1642 mm, Y 25.6992 mm, Z 626.05 µm and Tango R 69.4312 native. The operator identified the feature as the top-left cross near 12L. The viewer closed before the stationary capture.

The required optical pair is 20× survey and 50× revisit. Block 1 verifies the controller and records observed clearance and camera settings. Block 2 requires a fresh signed translation matrix and independent return A1 for each objective, plus two bidirectional stacks. Friday uses LoG sigma 2, retains individual RGB crops, and evaluates RGB metrics and backend variants offline. The sparse surface holds out five crosses and uses interleaved center references to measure drift. Future predictions rely on the most recent verified reference. The prior 9×9 and clearance records are historical context because the current rotary pose and mounting differ.

Recent changes cover the Friday CLI, mounting-scoped envelopes, native Tango rotary readback, stationary RGB/color tests, optics review, sparse-plane and revisit routes, chip-edge review, and offline figures. Inventory included the 77 changed paths since f657d93. Fifty unittest cases passed for motion, viewer and focus. The three new pytest-based modules could not import because pytest is absent from lab Python.

The oversight checks artifacts and acceptance gates after each phase. Optical failures retain their evidence. A controller fault or unavailable clearance gates additional movement. The installed Nikon automation server is the live binding.



## Block 1 live result

BOLOTIN18 reported slot 4, 50×, X 43.1655 mm, Y 25.6992 mm, Z 626.05 µm and Tango R 69.4312 native (unit code 2). The Nikon interlock was enabled and the turret error flag was zero. The controller reported 20 command counts per µm. Its raw travel limit properties are in controller.json. The LVSetup XML stored with the session comes from the repository archive. No live XML export or physical retraction-direction observation was obtained.

The planned 60 ms and gain 200 manual RGB24 profile was verified at WB R 322, G 100, B 79 with trigger off. Across 12 stationary samples, the largest channel clipping fraction was 0.0012%. The full frame shows a centered cross. The operator approved local X 43.12–43.21 mm, Y 25.65–25.75 mm, Z 623–629 µm for the 50× mounting. The approval, initial and final observations, and status are under C:\src\flakefinder\friday-20261127-144324.

## Block 2 first 50× stack

A0 completed in 84.5 s within the approved local envelope. The bidirectional Z sweep sampled 624.85–627.25 µm at 0.20 µm spacing with two frames per height per direction, for 52 frames. The stage returned to 626.05 µm. LoG peaks were 626.388 and 626.272 µm. Both were accepted and their 0.116 µm gap met the 0.20 µm gate. The bracketed widths at 90% of peak were 1.08 and 1.15 µm. Maximum clipping in the saved focus ROI was 0.28%. Median measured move plus settle was 1.33 s per sampled target on this Friday stack path. The 50× geometry and focus return still need AX, AY and A1.

The A0 observation, full-frame snapshots, ROI frames and focus fits are in objective-points/50 under the session root. The operator gave advance approval for requested XYZ distances. The stack used the recorded mounting-specific local limits.

### Block 2 complete

The four-objective run tested 50×, 20×, 10× and 5× on the same 12L cross. Each objective had A0, AX, AY and A1 observations and two bidirectional stacks with two RGB samples per direction and height. The 5× sequence was repeated with a 665–705 µm bracket, giving ten stacks and 648 verified RGB crops overall. The original 5× stacks, the repeat, and the replay are all preserved.

The operator confirmed the clear turret sweep and requested capture at fixed XY before recentering. The verified adjacent 50×→20×→10×→5× switches held readback XY/R fixed. Nikon shifted Z by +1.00, −1.00 and +10.00 µm respectively. The saved cross shifts in sensor right/down coordinates were (+30, −40), (−144.5, +34.5) and (−2, +29) px. A neighboring 10× cross was disambiguated using the previously measured switch offset. The 5× profile was focused at fixed XY after the immediate switch pair.

50×, 20× and 10× passed the Friday qualification. Their fitted focus values were 626.38, 629.50 and 616.54 µm. Relative to 50×, calibrated Tango field-center offsets were (−7.68, −10.48) µm at 20×, (+66.11, +4.40) µm at 10×, and (+67.70, +32.03) µm at 5×. The 5× geometry return passed. The standard grayscale LoG σ=2 Z qualification failed because the sharpness plateau extended through 705 µm. Grayscale LoG σ=1 replay gave eight accepted fits at 667.59–669.61 µm, and Tenengrad placed seven accepted fits at 668.16–670.57 µm. The alternative focus results were derived offline from the same images.

The session has STEP_2_REVIEW.md, optics-primary/objectives.json for qualified optics, optics-primary/fixed-xy-switches.png and the RGB replay. Final recorded pose was 5×, X 43.2332 mm, Y 25.7308 mm, Z 685.00 µm, R 69.4312 native.

### Friday stack timing and exposure follow-up

Step 2 used the conservative collector. The original 50× A0 recorded a median 3.14 s per new height, including fresh-frame guards, stationary checks and PNG encoding. The two images at the same height arrived 63 ms apart. That run averaged the two individual focus scores.

The updated Friday collector applies the verified short-move path at 50× with its validated camera profiles and uses two RGB frames averaged before scoring by default. It retains both crops, pipelines scoring and lossless writes, and checks XY and controller status at block boundaries. A matched 18-height bidirectional run at 60 ms/gain 200 measured 401 ms median and 464 ms p95 within blocks with two frames. A deliberate one-frame run measured 334 ms median and 337 ms p95. Full stacks took 15.51 and 14.29 s, versus 43.16 s for the matched stationary pair. Both paired focus fits were within 0.031 µm of their stationary counterparts. An earlier multi-stack process faulted in NikonLv.dll after its single-frame run saved a complete result. The live readback confirmed the return, and the final runs completed in separate processes. The instrument finished at 50×, Z 626.40 µm. Sixty-six offline tests passed.

The cleared reverse turret run sampled 13 exposures from 1 to 120 ms at each measured focus with gain 200 and WB R322/G100/B79. Verification pairs matched the same physical substrate area around 120 DN at 39.6 ms for 5×, 39.3 ms for 10×, 12.5 ms for 20× and 58.6 ms for 50×. The cross RGB still varied. Fits to the midrange were approximately linear with mild compression, and the fitted power exponents were 0.882–0.897. Reports and raw evidence are under stack-timing-pipelined and exposure-match in the same local session.

## Blocks 3–6 complete

The operator cleared the 7×7 region X 41.80–43.35 mm, Y 25.55–27.10 mm, Z 620–635 µm and the center 50× ↔ 20× turret route. The measured pitch was 199.84 µm. The first sparse run saved 13/18 accepted visits. The reserve repeat used measured Z seeds and accepted 18/18, with all three models passing 5/5 holdouts. The static plane worst causal holdout error was 0.163 µm. Center reference span was 0.084 µm.

Two overlapping 20× fields yielded 15 cross candidates. Both 50× revisits passed with first-frame scores at 94.9% and 96.8% of locally refocused LoG. The camera check used two 120-frame streams, matched its profile across reopen, and measured 0.387% maximum neutral-ROI RGB variation with zero clipping. The blank SiO₂ frame used a verified same-plane reference 84.5 µm away.

The full report and linked evidence are in BLOCKS_3_TO_6.md in the Friday session root. Final recorded pose was 50×, X 42.5309 mm, Y 26.3850 mm, Z 625.60 µm, R 69.4375 native.

## Physical edge focus and 5× whole-chip survey

Twelve independent edge poses were taught, with one extra duplicate TIFF kept. The manual edge-Z plane had 0.183 µm worst error at the thirteen previously measured interior crosses. Twelve short bidirectional 50× stacks and six wider rechecks produced six fits meeting the original strict gates. Their plane had 0.538 µm worst interior error. All optical rejections are preserved.

The approved 5× survey passed two spaced predicted-focus pilots and acquired 48 overlapping fields with two original RGB TIFFs per field. The four fitted sides describe a chip about 12.2 × 12.5 mm. The right-edge picks had 32 µm RMS spread, and fitted corners differ from the manual 50× outline by 25–51 µm. See chip-edge-focus/REPORT.md in the session root. Final verified pose was 5×, X 48.5775 mm, Y 29.9385 mm, Z 656.30 µm, Tango R 69.4375 native.

## Z direction check and mosaic registration

At 50×, sixteen matched paired-frame sweeps gave fitted up-minus-down gaps of 0.147, 0.110, 0.106 and 0.114 µm at added waits of 0, 100, 400 and 800 ms. Same-direction repeats agreed within 0.035 µm. Isolated short-step and stationary bursts had identical initial and late Nikon Z readbacks. The data support an optical approach-history effect and consistent-direction measurements. The final pose was 50×, X 43.1655 mm, Y 25.6992 mm, Z 626.05 µm. See z-direction-check/REPORT.md.

The corrected 5× mosaic uses image registration. Median overlap disagreement on 74 held-out regions fell from 42.56 to 0.22 sensor pixels. See chip-edge-focus/survey-5x/registered for the corrected overview and central before/after view.

## Independent 50× corner and outer-row checks

Eight qualified upward-only, paired-frame stacks tested four corner crosses and four side midpoints selected from the registered 5× map. The manual physical-edge plane had 0.409 µm maximum error at the independent outer crosses and first-image LoG retained at least 97.9%. The plane fitted to four outer-row and column crosses predicted all thirteen earlier interior crosses within 0.168 µm. The manual chip-edge plane also passed all thirteen with 0.183 µm maximum error. The center reference changed by +0.024 µm. One opposed XY arrival changed the optical landing by 2.09 µm and fitted Z by −0.028 µm. See cross-footprint-check/REPORT.md in the local Friday session root.

## Cross-square 3D map

Twelve new gap-targeted 50× stacks qualified using upward-only 0.20 µm steps, 100 ms added wait and paired RGB crops. The earlier 21-point plane predicted the twelve with 0.133 µm median and 0.236 µm maximum absolute error. The combined 33-point focal surface spans 20.67 µm and has 0.127 µm RMS residual from a plane. The 90th percentile nearest measurement distance improved from 2.11 to 1.14 mm in the same footprint. The 3D map, CSV and validation are under cross-surface-fill in the Friday session. Final pose was 50×, X 43.1658 mm, Y 25.6975 mm, Z 625.90 µm.

## Same-protocol 50× corner repeat

The four corners and two interior controls were revisited in one run with upward-only 0.20 µm steps, 100 ms added wait and two RGB frames per height. All eight visits qualified, including both reference stacks. Raw corner focus changes from the original map were 0.107–0.177 µm in absolute value. After correcting the repeat with a −0.099 µm offset between mean reference heights, corner 2 had the largest residual against the original plane at +0.408 µm. Corner 4 fell from +0.383 to +0.248 µm. Two matched downward checks measured +0.169 and +0.211 µm up-minus-down shifts. The start-to-finish reference change was −0.115 µm. The broad slope reproduced and the largest local residual changed location.

The approximately 40 × 40 full cross raster was estimated at 45 minutes before additional overhead on the verified paired-capture route. It was deferred. See cross-map-repeat/REPORT.md and OPEN_FIRST.md in the local session and the F: transfer folder. The final recorded 50× pose was X 43.1658 mm, Y 25.6982 mm, Z 625.80 µm, and Tango R 69.4375 native (unit code 2).

