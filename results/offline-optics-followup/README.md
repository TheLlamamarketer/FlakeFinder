# FlakeFinder offline optical and detection follow-up

This study starts from the December 22 audit at `da05004` and reuses the saved November 30 and December 4, 7, 11, 15, 16 and 17 evidence. Independent calculations reproduce the nominal optical sign, while the data still admit multiple explanations for the discrepancy. A wavelength-specific model improves transfer of gold-edge profiles across orientation and focus. An empirical aperture calibration and region-level detection improve several replay benchmarks. The detection results use previously inspected fields and give no estimate of performance on a new chip.

## Physical stack and radiometry

The characteristic-matrix calculation agrees with the repository's recursive amplitude solver in 240 absorbing-stack s and p cases. The maximum absolute field difference was 5.66e-16. It also recovers the zero-thickness and quarter-wave limits. The three vendored Hsu tables, each with 1,973 wavelengths, match the repository arrays row for row. The original paper's `n - iκ` convention and the repository's `n + iκ` with forward `exp(ikz)` both give attenuation. Wavelength and layer thickness reach the solver in µm. The nominal stack is air / WSe₂ / SiO₂ / Si, with 0.70 nm per WSe₂ layer and 90 nm of nominal SiO₂. The oxide thickness at this field has no independent metrology in the archive. [Solver verification and fitted bounds](stack-verification.json) · [Hsu et al.](https://doi.org/10.1002/adom.201900239) · [Source data](https://zenodo.org/records/14563669)

The fit uses the eight audited, locally referenced, unclipped bands on the verified monolayer. The audit correction of the December 16 terrace acquisition from the logged 540 nm to 560 nm remains specific to that visit. The verified-field attempts logged as 540 and 580 nm lack resolved physical labels and are excluded. Both archived December 17 gold 440 nm attempts report no common usable exposure. All eight fitted 1L bands have one accepted exposure per band and zero matched dark levels, so they give useful signed contrast evidence with a weak absolute radiometric constraint. The broader December 4 Linear qualification does not supply a per-band dark or linearity test for these archived settings. At 560 nm the local 1L contrast is +2.63% and the sampled nominal passband and cone envelope is −77.49% to −50.94%. Local oxide substitution materially reduces the measured magnitudes and changes the 500 nm sign, while the positive 460, 480, 520 and 560 nm evidence survives. Offsets that would reconcile the nominal model at these eight bands range from about 40 to 111 DN in the audit, far above the few-DN checked sensitivity. Ordinary gain or white balance cancels in a local contrast ratio in a linear unsaturated channel with its additive offset removed. A nonnegative spectral weight cannot reverse a sign shared by all contributing wavelengths and rays. Unmeasured passband leakage, detector processing, stray light and errors in the reference stack still limit that argument. [Audited exposure choices and local references](../2026-12-21/optical-replay/scientific-audit/narrowband-fits.csv) · [Audited spectral and offset sensitivity](../2026-12-21/optical-replay/scientific-audit/spectral-sensitivity.csv)

We kept the literature WSe₂ dielectric response fixed. Each wavelength was predicted from a fit to the other alternating subset. The calculations integrate a provisional 20 nm band and an unpolarized circular illumination cone sampled in pupil area. Iris positions alone do not measure numerical aperture.

| Stack hypothesis | Omitted-wavelength RMS, percentage points |
|---|---:|
| Nominal, cone NA 0.35 | 39.99 |
| 85–95 nm oxide, 0.60–0.80 nm per layer | 26.67 |
| 70–110 nm oxide | 12.04 |
| Shared surface film and 70–110 nm oxide | 12.04 |
| Flake-only surface film and 70–110 nm oxide | 10.80 |
| Buried gap and 70–110 nm oxide | 10.83 |
| 40–350 nm oxide counterfactual | 10.73 |

Oxide-only fits choose about 107–108 nm and drive the cone toward zero. A shared film reduces to zero thickness. Flake-only and buried films approach cone or index bounds and change thickness between folds. The loose oxide search even finds branches at 309 and 333 nm. Held-wavelength error alone cannot discriminate these hypotheses. Those fits leave substantial residuals, and the wide-oxide branches give no evidence that the actual wafer is hundreds of nanometres thick. [Stack predictions, signed residuals and independent gold control](stack-transfer.csv) · [Stack comparison plot](stack-transfer.png)

The gold plateau control independently challenges the nominal instrument/stack assumptions. A 150 nm Au / 280 nm SiO₂ stack predicts +82.51% at 480 nm in the sampled band versus −6.12% recorded. Varying Au thickness from 100 to 200 nm and cone NA from 0 to 0.60 at the assumed oxide still gives +66.32% to +126.08%. At 620 nm the recorded +300.74% falls inside the sampled +300.31% to +406.02% interval. The gold stack and reference geometry lack independent metrology and its spectral exposure provenance differs from the WSe₂ visit. It provides a control against trusting absolute nominal plateaus, with insufficient evidence to infer a unique camera response or to blame WSe₂ constants.

## Conditional diffraction and geometry transfer

Each trace uses its measured far plateaus. A near-focus geometry supplies a fixed edge normal and position per visit. The near-focus contour and the cross translation observed through Z are recorded independently of the model fit. Position residuals describe departures from this geometric reference. The filtered gold model shares a single path-length offset and edge shift across bands, angles and Z. It calibrates on near-Z, X-facing 540/560 nm edges and evaluates omitted visits/wavelengths, Y-facing edges, and farther Z. Pupil variants reuse the prior optical parameters. The historical filtered-cross stacks were acquired in scene 16, so their normalized shapes offer a conditional control with uncertain camera-response distortion. Their digital amplitudes cannot calibrate Linear-mode optical throughput.

| Condition | Gaussian step RMS | Improved conditional model RMS |
|---|---:|---:|
| Filtered gold, omitted bands or visits | 28.09 | 27.18, smaller pupil |
| Filtered gold, omitted orientation | 25.42 | 11.90, smaller pupil |
| Filtered gold, omitted Z | 28.11 | 16.38, smaller pupil |
| Broadband gold, omitted aperture | 15.16 | 9.14, damped empirical fringe |
| Broadband gold, repeated exposure series | 15.26 | 9.42, damped empirical fringe |
| Broadband gold, rotary sequence | 17.44 | 13.67, damped empirical fringe |
| Broadband gold, separate 45° acquisition | 41.61 | 44.81, damped empirical fringe |
| Provisional WSe₂ boundary, repeat | 5.02 | 3.63, damped empirical fringe |
| Provisional WSe₂ boundary, omitted aperture | 1.60 | 2.38, damped empirical fringe |

Values are median profile RMS in percentage points on the same edges and split. Repeated edges and frames are correlated. On omitted filtered visits the smaller pupil reduced median absolute fringe-excursion error from 31.77 to 21.49 pp and undershoot-position error from 2 to 1 px. Overshoot-width error increased from 0.95 to 1.26 px, while undershoot-width error fell from 0.79 to 0.49 px. Median absolute asymmetry error fell from 0.29 to 0.23. The filtered profile's median absolute residual plateau step is 0.57 pp after conditioning. The pooled RMS improvement across wavelengths is modest. The smaller pupil is a better transfer variant on these profiles and does not establish a measured pupil.

The separate 45° acquisition breaks broadband transfer even though the same method gives 12.27 pp on that experiment's original-angle stack. Its saved metadata and geometric calibration do not uniquely attribute that failure to aberration, focus, camera response or contour errors. The December 7 rotary series includes image-derived angles and transfers better. The cross-derived fringe also failed to transfer to the WSe₂ edge at omitted apertures, with 7.41 pp RMS versus the 1.60 pp Gaussian baseline. At the WSe₂ boundary the measured near-focus red fringe excursions were 17.3 pp at 1.2 mm, 11.4 at 2.0 mm, 5.2 at 2.4 mm, 2.0 at 4.0 mm and 3.4 at 8.5 mm. The small reversal at the widest settings does not establish a monotonic aperture law. The traces combine visits and orientations at their archived defocus. A few pp of excursion is comparable to the conditional profile errors. [Diffraction comparison plot](fringe-transfer.png) · [Per-edge metrics and split](fringe-transfer.csv) · [Measured and predicted example traces](fringe-examples.csv) · [Fit parameters and pixel windows](fringe-fit.json)

Broadband results here are empirical image profiles. A physical broadband model still needs passband and channel weighting over wavelength, illumination and pupil calibration, and a material stack that predicts the correct plateaus. Registered photograph transfer, empirical color calibration, the conditional diffraction results, and forward intensity prediction remain four different benchmarks. [Partially coherent edge imaging](https://doi.org/10.1080/713819597)

## Empirical color and region detection

The empirical RGB aperture replay omits an entire aperture setting at once and continues to hold objectives and channels separate. On the same provisional terrace series, a log-iris curve at 20× improves RMS from 2.32 to 1.02 pp over a constant. A saturating curve at 50× improves 4.87 to 1.35 pp. The 20× plot includes measured spatial dispersion and the clipped 4 mm channels are omitted individually. Same-terrace visits support interpolation under the matching camera profile. They leave chip transfer, independent 2L identification and white-balance transfer open. The audit's temporal, spatial and oxide noise ratios accompany the new joint RGB covariances. For example, on the provisional 20× 1.2 mm field the 1L–2L red gap is 6.11 pp, with temporal CNR 2.73 and spatial CNR 1.10. Pixel variation matters even when averaged layer centers have useful separation. [Aperture predictions with held settings and uncertainty](empirical-aperture-transfer.csv) · [Color transfer plot](empirical-color-transfer.png) · [Audit separability across optics and camera settings](../2026-12-21/optical-replay/scientific-audit/layer-separability.csv)

In the Linear dither stacks, high-pass texture follows the specimen more than the sensor after moves of at least 50 px. Median sensor/specimen red correlations are −0.003/0.223 on independently selected 20× oxide, 0.014/0.505 on the 20× terraces, 0.038/0.213 on the independent 50× oxide, and 0.010/0.073 on the 50× terraces. This is compatible with residue or other sample structure, including texture on visually bare oxide. The dithers do not establish its chemical identity or decompose broad illumination gradients. The gain-map validation summarized in the repository still finds reduced overlap mismatch at both objectives. Broad sensor shading and smaller specimen-fixed structures can coexist. [Dither coordinate controls](spatial-coordinate-controls.csv) · [Prior gain-map validation](../../docs/scientific_evidence.md#flat-field-validation)

The December 17 detector changed a gain map, substrate estimator, and classifier together. The ablation uses the existing annotated training site for all recalibration and the independently verified 1L mask for evaluation. At the first 2.4 mm visit the classified interior recalls were:

| Substrate reference | Gain | Classifier | Oxide recall | 1L recall |
|---|---|---|---:|---:|
| Legacy plane | Off | Frozen | 0.00% | 95.68% |
| Global oxide shape | Off | Frozen | 89.60% | 38.12% |
| Global oxide shape | Off | Refit | 92.08% | 19.98% |
| Global oxide shape | On | Frozen | 0.00% | 3.63% |
| Global oxide shape | On | Refit | 97.88% | 32.02% |
| Local oxide | Off | Refit | 99.44% | 33.10% |
| Local oxide | On | Refit | 98.32% | 49.07% |

Changing the substrate estimator alone causes much of the trade-off at this field. Classifier mismatch under gain correction produces the worst 1L result, and recalibration recovers part of the loss. Refitting legacy-plane plus gain had no usable training blocks. The wide setting supports only the frozen classifier in this replay. The tables retain all evaluated and rejected cells with class medians, within-mask covariance, and model centers. [Detector ablation plot](detector-ablation.png) · [Ablation values](detector-ablation.csv) · [Unsupported cells](detector-rejections.csv)

Grouping red-deficit pixels into regions before classifying robust RGB medians recovers 94.91% and 94.68% of the known 1L interior on the two 2.4 mm visits with the global gain/refit configuration. Its pixel-first production segmentation returned 19 first-visit candidates with no known 1L interior overlap. On the operator-cleared 2.4 mm field the corresponding production and region runs returned 27 versus 0 proposals, or 79.50 versus 0 observed candidates per valid mm². The cleared field is the gain-calibration site with alternating frames reserved for evaluation. Its zero count gives no certified false-positive density on unseen oxide. Local referencing with gain and refit found one false proposal there. Components had to exceed 5 µm extent and meet 5 µm² support. The positive field has labels only for the known interior. [Proposal counts, coverage and scope](region-proposals.csv) · [Proposal coordinates](region-locations.json)

The saved 20× survey at 8.5 mm found the known flake as a 36.93 µm candidate and covered 95.29% of its interior, with a provisional 2L assignment. Its 2.4 mm same-objective revisit recovered the 1L assignment and associated within 1.17 µm. In a separate saved Linear sequence, a previously located target of unknown thickness transferred across 20×/2.4 mm, 50×/1.6 mm and 100×/1.6 mm. Red–green hysteresis increased registered-mask IoU from 0.019 to 0.731 at 20×→50× and from 0.400 to 0.795 at 50×→100×. Field proposal counts fell from 179/23/7 to 47/4/4. The extra regions have no truth labels. Registration used 58 and 89 inliers at 0.54 and 0.77 target px RMS respectively. The 100× scale came from this image registration. Together these two replays support separating discovery from layer assignment and make a wide-to-small-iris, higher-objective workflow worth validating on a new chip. They do not measure combined end-to-end wide-to-high success. [Same-objective revisit](wide-to-narrow-revisit.csv) · [Cross-objective revisit plot](objective-revisit.png) · [Registration and proposal values](objective-revisit.json)

## Remaining uncertainty and experiments ranked by information gain

1. **Verify stack and band identity on independently measured references.** Measure local oxide thickness at the WSe₂ site and the gold/reference cross-section. Measure filter passbands and leakage in the microscope paths. Reacquire dark-matched exposure ladders with unclipped Linear frames on WSe₂, adjacent oxide, and a characterized reflectance standard. This would test the radiometric discrepancy before introducing dielectric parameters.
2. **Measure physical separation and contamination on the same flake.** Compare thickness-mapped clean and suspect areas with AFM and independently verified 1L/2L locations. Use short stage dithers in fixed optical conditions to separate wafer-fixed texture from sensor gain. Distinguishing a flake-only surface film from a buried gap needs independent evidence of contamination, topography or interface structure.
3. **Isolate pupil, orientation and focus.** Acquire Linear wavelength-specific Z stacks on a characterized cross at repeated X/Y/45° orientations and multiple measured illumination cones. Include an original-angle return, stable stage fiducials, and camera/pupil images. A single shared fit should predict omitted angles, wavelengths, apertures and Z, including extrema location and width. A Z-independent contour and measurable translation control are needed at each visit.
4. **Freeze the detector and measure blinded chip-level performance.** Independently annotate positive flakes above 5 µm and clean or contaminated negative area on unseen chips. Pre-register the wide scan, revisit budget, matching radius and class decision. Score instance recall, false candidates per valid mm², assignment errors and revisit yield by aperture/objective with chip-level uncertainty. Keep the existing verified 1L mask as a replay regression and provisional terraces out of layer-accuracy claims.

## Reproduce or resume

Run from the repository root with the project Python environment. The full workflow expects the raw archive beside the checkout at `../lab-data`, or substitute its actual folder. Small numerical inputs in [inputs](inputs) pin the archived gold selection, WSe₂ edge geometry, aperture summaries, and published optical constants. The fringe replay writes averaged working images under `.local/offline-fringe-averages`. Saved acquisition files stay in the archive.

```powershell
python -m tools.lab.offline_optical_transfer results/offline-optics-followup
python -m tools.lab.offline_fringe_transfer ../lab-data results/offline-optics-followup
python -m tools.lab.offline_color_ablation ../lab-data results/offline-optics-followup
python -m tools.lab.offline_color_transfer ../lab-data results/offline-optics-followup
python -m pytest -q
```

In a restricted Windows workspace, the offline test suite can use a writable `LOCALAPPDATA` for its simulated instrument ownership database. Resolve the Python executable first, then set the variable only in the test shell. The WSe₂ exposure selection and historical fit masks are in the [December 22 audit](../2026-12-21/optical-replay/scientific-audit). The spectral split and parameters are in [stack verification](stack-verification.json), the diffraction rows carry their fit or holdout group, and the detector reruns from the dated training and evaluation inputs recorded in [the ablation script](../../tools/lab/offline_color_ablation.py). Begin a new session with this report, those tables and the four module commands. Preserve the split identities when comparing new results. Update the report and its plots alongside any benchmark change.
