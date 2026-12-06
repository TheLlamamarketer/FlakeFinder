# Flake Chip A · 2 December 2026

## Scope and sample

The session remounted an exfoliated WSe₂ flake on 90 nm SiO₂/Si, checked focus and camera settings, acquired stationary filter and flat-field series, and scanned the chip at four magnifications. The flake matches earlier labelled WSe₂ reference images by its outline and internal terraces. The operator identified interiors A and C as monolayer and B as bilayer. These labels support comparison on this specimen. F1 is the operator-labelled monolayer ROI in the original spectral analysis. The second original spectral ROI, F2, has no independent layer label.

The physical Nikon DS-Fi3 delivered 2880 × 2048 RGB24 with manual exposure and trigger off. RGB is processed camera output. Unless otherwise stated, reported intervals are descriptive. No formal independent-sample confidence intervals were measured. The report incorporates later offline analysis of the December 2 images and explicitly identifies earlier camera context. No new hardware run was performed for this handoff.

## Remount, objective calibration and actual-flake focus

**Objective.** Transfer the flake location and stage–camera mapping to the remounted chip and establish useful Z heights before raster acquisition.

**Procedure.** Feature matching transferred the prior map after a stage rotation of 52.6464°. The raster plans used objective-specific pixel-to-stage matrices and parcentric offsets, supplied in analysis.json. The 5× and 50× poses were anchored visually. Stationary probes used five planes per site and two original frames per plane. There were four sites at 5× and one each at 10×, 20× and 50×. The center flake was at approximately X 42.8109 mm, Y 25.6821 mm. The probe manifests preserve per-plane measured Z and scores. The recorded objective NAs were 0.15, 0.30, 0.40, 0.60 and 0.90 at 5×, 10×, 20×, 50× and 100×, respectively.

**Results.** Remount registration found 264 inliers and a median residual of 1.024 reference sensor pixels. The selected shared remount plane had slopes −0.0131 µm/mm in X and −1.0697 µm/mm in Y, with Z intercept 626.15 µm at X 42.8109 mm, Y 25.6821 mm. Objective shifts and capture heights were handled by the individual plans. All recorded mosaic stage Z readbacks agreed with their tile commands. At 10× the score increased from 4.83 to 8.99 over 628–632 µm. At 20× it decreased from 3.46 to 1.17 over the same bracket. At 50× it decreased from 0.780 to 0.549 over 625.55–626.75 µm. All four 5× sampled maxima and all three higher-magnification maxima were on bracket endpoints. The 50× selected visual height was 626.15 µm. The 10× and 20× selected local heights were 630 µm.

**Outcome.** XY transfer and provisional imaging heights succeeded. The data did not establish peak autofocus heights, validate the plane optically at independent positions, or resolve chromatic focus. The plane was a four-point remount fit, with no new 12-site edge validation. Good Z tracking establishes positioning relative to the selected commands.

**Existing-data follow-up.** Score separate flake boundaries and interiors across RGB and masks using the original focus PNGs. Evaluate repeat noise and confirm whether alternate metrics show any interior peaks. Treat endpoint maxima as unresolved. Compare residual position errors by scan direction and stage location.

## White balance, exposure and camera response

**Objective.** Test whether camera processing changes substrate-normalized contrast and determine whether the fixed-Z filter observations can be treated as physical reflectance.

**Procedure.** The 50× unfiltered F1 comparison held XY, Z 626.15 µm, exposure 60 ms, gain code 200 and scene 16. There were three original frames at WB 100/100/100 and two at 322/100/98. Filtered measurements used WB 100/100/100 with scene 16. Selected filters have a 300 ms gain-200 frame plus a 950 ms gain-200 burst. These are matched settings useful for an additive-offset test. The 480 nm series also includes 950 and 2000 ms at gain 800.

**Results.** At F1 the bare-oxide red mean rose from 8.45 to 72.77 DN with the WB change. Red contrast changed from −50.8% to −10.1%, while absolute red temporal contrast-to-noise rose from 2.52 to 3.91. In the later matched B bilayer ROI, broadband red contrast changed from +19.6% to −2.2% as substrate red rose from 8.13 to 72.19 DN. This behavior cannot be reproduced by multiplying each recorded channel by a constant. The 950/300 ms exposure ratio is 3.167. Measured bare-substrate DN ratios were approximately 3.04 for 540 nm green, 3.09 for 560 nm green and 3.33 for 600 nm red. At 600 nm, monolayer red contrast changed from −24.4% at 300 ms to −15.6% at 950 ms. Subtracting the short exposure before computing the ratio gave −11.9% monolayer and −0.8% bilayer. This subtraction tests a constant additive offset and does not establish linearity.

The unfiltered objective preflight measurements at the selected scan exposures gave full-frame RGB means of 78.5/74.8/69.3 DN at 5×, 67.9/62.1/54.7 at 10×, 104.8/98.6/83.4 at 20× and 72.7/72.8/70.4 at 50×. The 20× preflight frame clipped 2.67% of its red pixels. Red clipping was below 0.01% in the other preflight frames. These are field-specific brightness checks, with no inference about the spatial distribution of clipping in the full scan.

**Outcome.** WB sensitivity and exposure dependence were demonstrated for this processed RGB pipeline. A permanent quantitative profile remains unqualified. The WB conditions were sequential and do not separate the individual R and B knobs. Matched dark frames, a complete exposure series and a Neutral or Linear scene comparison are absent. Earlier 27 November measurements on this camera provide context only. The reported midrange fitted exponents were 0.882–0.897, and a tested scene-16 profile survived one reopen. That fit should not be applied to December 2 filtered data without validation.

**Existing-data follow-up.** Fit a cross-validated RGB transform between the two broadband conditions and report the residual spatial and layer dependence. Use near-zero values and short exposures to bound quantization effects, with no assumption that these substitute for dark frames. Compare the three repeated filtered frames and both 480 nm exposure settings for exposure-dependent ratios.

## 20× flat field and objective-specific transfer

**Objective.** Remove brightness shading while preserving layer contrast and test whether a smaller dither can recover the same correction.

**Procedure.** Separate 5×5 physical dithers at 20× used about 20% field steps and repeated the center. There were 26 visits and 86 original frames per area. One area contained the blue flake and the other quiet substrate. The camera used 16 ms, gain 200, WB 322/100/98 and scene 16. The areas were held at separate constant Z values, 630.0 and 628.6 µm. Each fit was challenged on the other area using 325 overlap pairs. Shared gain applies one multiplier to all channels at a pixel. The TIFF viewer export caps channels together before rounding for display.

| Test | Raw median brightness mismatch | Corrected | Raw corner mismatch | Corrected corners |
|---|---:|---:|---:|---:|
| Blue-flake fit to quiet substrate | 3.02% | 0.98% | 6.20% | 1.01% |
| Quiet-substrate fit to blue flake | 3.13% | 0.98% | 6.09% | 1.01% |

In the first direction, median RGB mismatches changed from 3.10/3.03/3.18% to 1.27/1.13/1.33%. Median R/G and B/G mismatches stayed near 1.24% and 1.33%. Forward and reverse gain maps differed by 0.21% RMS in their ratio. The center 3×3 subset achieved 0.98% median independent brightness mismatch, essentially matching the 5×5 result on this pair of areas. In a separate same-patch analysis, applying the quiet-substrate fit to the blue flake reduced peak-to-peak brightness spread across visits from 9.75% to 1.01%. The mean local flake contrast shifted by less than 0.08 percentage point per channel.

**Outcome.** The physical 20× flat field succeeded under the tested settings. It leaves about 1% brightness and 1.2–1.4% chromatic mismatch. A fitted separate-RGB model produced little independent improvement. The test did not qualify transfer to another objective, filter or scene mode. The 50× mosaic retained substantial shading and has no independently validated correction. Each objective uses a different optical path calibration and requires its own field validation.

**Existing-data follow-up.** Compare spatial residual maps, dark regions, residual chromatic shading, and clipping from each candidate model. Use paired overlaps and independent image strips to evaluate seam visibility. Check the 50× overlap-derived gain on held-out fields before applying it to quantitative measurements.

## Filter series and physical interpretation

**Objective.** Determine how labelled thickness regions respond in reflected-light images across nominal filter bands and test whether an optical model accounts for the data.

**Procedure.** At 50×, the same nominal XY and Z 626.15 µm were held through nominal 440–620 nm bands in 20 nm steps. The principal conditions kept WB 100/100/100 and scene 16. Most used 950 ms. The displayed 480 nm point used 2000 ms. Gain was 200 or 800 depending on the band. Each main setting has three original frames. Some have an additional 300 ms snapshot at gain 200. A separate 440 nm run at 100× used Z 623.15 µm. Matched A, B and C positions were registered and measured relative to nearby bare oxide. Channels with less than 10 substrate DN were omitted from quantitative contrast.

| Band and channel | Monolayer A/C mean | Bilayer B |
|---|---:|---:|
| 440 nm, blue | +3.0% | −3.3% |
| 480 nm, blue | +4.7% | +17.9% |
| 500 nm, green | −1.6% | +13.8% |
| 540 nm, green | +10.1% | +5.9% |
| 560 nm, green | +5.0% | +14.0% |
| 600 nm, red | −15.6% | −2.0% |

At 540 and 560 nm the layer ordering flipped at both tested exposures under the same green channel, gain and WB. After exposure subtraction the respective mono/bilayer contrasts were +10.6/+6.1% and +4.6/+13.0%. The 440 nm bilayer was about 6.3 percentage points darker than the monolayer at 50× and 6.6 points darker at 100×. At 600 nm, F1 red contrast in the earlier two-ROI analysis was approximately −17.6% with absolute spatial CNR 4.34. This is a separate statistic from the A/C table.

**Outcome.** Band-dependent ordering of camera signals was repeatable in the tested fields. Filter transmission curves, widths and incident spectral power were unmeasured. There was no calibrated reflectance reference or independent transmission. The measurement is band-integrated processed-camera contrast. It cannot establish absolute reflectance, absorption, or a sensor response curve.

**Optical model.** The forward Fresnel model uses WSe₂ optical constants from Hsu et al. (doi:10.1002/adom.201900239), the Malitson silica dispersion (doi:10.1364/JOSA.55.001205), Green silicon data (doi:10.1016/j.solmat.2008.06.009) and a 90 nm oxide. Normal incidence and an illustrative filled NA 0.60 pupil are separate predictions. At nominal 540 nm the normal-incidence prediction is −56%/−71% relative reflected intensity for mono/bilayer while both camera contrasts are positive. At 600 nm it predicts −49%/−59%, with the opposite layer ordering to the recorded signals. The 600 nm simulated lossless monolayer still lowers stack reflectance by about 21% relative to bare oxide. Calculated absorption is a literature-based model output. The discrepancy does not isolate a cause.

**Existing-data follow-up.** Compare the per-band layer contrasts and uncertainties using a single valid channel within each band. Test how realistic passbands, angles, oxide tolerance and optical constants affect the forward model. Search instrument inventories or filter markings for transmission data before fitting a physical spectrum. The proposed two-WB, matched-dark filter test was prepared later and has no December 2 hardware results.

## Mosaic acquisition, smear and seams

**Objective.** Map the chip and flake region at useful throughput, check whether early-frame smear was controlled, and determine whether stitched views are suitable for quantitative work.

| Objective | Fields | Exposure | Median continuous cadence | First start to last finish | Native mosaic |
|---|---:|---:|---:|---:|---:|
| 5× | 40 | 40 ms | 2.53 s | 103 s | 10,699 × 12,683 px |
| 10× | 150 | 30 ms | 0.92 s | 165 s | 21,287 × 24,715 px |
| 20× | 620 | 16 ms | 1.05 s | 856 s | 42,659 × 50,244 px |
| 50× | 99 | 60 ms | 1.61 s | 179 s | 20,482 × 14,663 px |

All used gain 200, WB 322/100/98, scene 16 and two retained original PNG frames per field. The 10× and 20× scans discarded an early frame before the retained pair and could replace an unstable pair member. There were 10 suspect initial 20× pairs among 619 logged pairs. All were corrected by a replacement. The recovered unlogged pair also passed an offline recheck. Across retained pairs, the second frame was at least 20% sharper in 0/150 at 10× and 0/620 at 20×. The comparison from December 1 was 21/160 and 198/551, respectively. A shared blur in both members can escape the pair screen. The 20× scan recovered from a Windows journal replacement permission error. Its summed attempt wall time was about 695 s.

Completed offline image pyramids use lossless tiled compression after affine interpolation. The native 20× export is approximately 5.72 GB. The 50× product covers a local flake region. The 20× export used the validated shared gain. On held-out overlaps, 20× registration reduced the median error from 9.97 to 3.83 µm. At 50× the stage-only median was 2.86 µm versus 6.68 µm after adjustment on 12 held-out links. The final 50× export used stage positions. About 29 native mosaic pixels of median stage mismatch is enough to break terrace contours at hard tile boundaries.

**Outcome.** Acquisition and export succeeded, with approximately one-second continuous cadence at 10× and 20×. The early-frame asymmetry largely disappeared. Residual geometric seams, partial focus qualification and 50× shading limit quantitative use of the mosaics.

**Existing-data follow-up.** Evaluate native overlap alignment and flake continuity, stratified by row, contrast and focus. Revisit the 50× registration objective and robust rejection of inconsistent links. Use source fields for region photometry and count qualitatively blurred pairs independently of the within-pair comparison.

## Local flake RGB analysis

**Objective.** Test whether local terrace signals exceed temporal noise and can be found with a simple mask.

**Procedure.** The 20× center analysis used two visits of five frames each and the shared flat field. Individual 50× and 100× snapshots used 60 ms, gain 200, WB 307/100/94 and scene 16. Registration transferred the same physical boxes at A, B and C. Twelve manually chosen bare-oxide patches fit local substrate RGB, and five independent substrate patches checked it. A plane was used at 20× and 50× and a local quadratic at 100×. Contrast is 100 × (flake DN / fitted substrate DN − 1). The positive and negative panels encode this separately for R, G and B.

The following numbers list R/G/B contrast in percent for the selected patches.

| Objective | A, 1L | B, 2L | C, 1L |
|---|---|---|---|
| 20× | −7.9 / +4.2 / +3.9 | −0.7 / +8.9 / +1.9 | −6.7 / +4.8 / +4.7 |
| 50× | −9.8 / +5.2 / +3.3 | −2.8 / +9.7 / +0.6 | −8.1 / +6.1 / +4.2 |
| 100× | −13.5 / +4.1 / +4.8 | −6.2 / +7.3 / +1.6 | −13.1 / +3.1 / +4.6 |

At 20× the single-pixel temporal noise was about 2 percentage points and the earlier same-interior measurements agreed within 1.1 points between visits. Mean contrasts on the held-out substrate patches stayed within 1.3 points of zero across the revised three-objective analysis. Red separated the labelled layers by about 6–7 percentage points in each view. Bilayer green contrast was consistently higher. The narrower 20× edge veto reduced the excluded area from 27% to 12% of the same crop. Colored edge fringes are already visible in a single native 50× frame. Their optical and camera contributions remain unresolved.

**Outcome.** A preliminary same-flake contrast signature and candidate mask were demonstrated. Mask detections do not establish layer thickness. Dataset-dependent processing, objective changes and the limited number of independently identified layers prevent a universal classifier or a calibrated color interpretation.

**Existing-data follow-up.** Use registered flake interiors and repeated frames to compare per-channel separability and uncertainty. Quantify halo widths and channel alignment on saved focus stacks. Evaluate masks on held-out known flakes before assigning thickness.

## Files and interpretation conventions

- RESULTS.csv is long-form. Rows with a metric and unit hold numerical summaries; rows with channel and region hold RGB photometry. ROI SD is spatial across native pixels where specified. Frame SD and single-pixel temporal SD are separate fields in percentage points.
- ACQUISITIONS.csv indexes archived originals by acquisition_id. Relative paths start at the December 2 archive directory. Snapshot pose is a separate stage readback at capture request. Blank values are unavailable or inapplicable. PNG conversion preserved pixel data and embedded metadata. No file order is used to infer Z.
- analysis.json gives calibration coefficients, run summaries and the model comparison. Model quantities are explicitly labelled. Pair counts and frame scatter do not imply independent samples.
- figures.pdf includes native image crops for visual context, a focus failure, spectral contrasts, RGB maps and flat-field validation. Display scaling in the PDF affects presentation only.
- numerical_data.zip contains detailed audits, run manifests and fit coefficients. image_examples.zip contains the original RGB crops plus one explicitly labelled corrected derivative, with native crop coordinates and provenance in its manifest.

