# December 16 narrowband image quality and dark-frame audit

The longer exposures produced clean images in the useful camera channel. At the longest retained exposure, the four measurement ROIs were unclipped in every band. Oxide per-pixel signal-to-noise ratio rose by **2.0–2.3×** over the fourfold exposure range. Absolute noise in DN increased, while noise as a fraction of signal decreased. The weakest band was 500 nm, with useful signal even there. [Native image crops and noise plot](narrowband-image-quality.png) · [Per-exposure measurements](narrowband-exposures.csv)

| Physical filter | Channel | Exposure range | Oxide signal at longest exposure | Per-pixel SNR, short → long | Full-field clipping at longest exposure, selected channel |
|---|---|---:|---:|---:|---:|
| 460 nm | Blue | 0.25–1 s | 143 DN | 36 → 82 | 0.17% |
| 500 nm | Green | 1.25–5 s | 63 DN | 27 → 58 | 0.12% |
| 560 nm | Green | 0.5–2 s | 125 DN | 37 → 84 | 0.68% |
| 580 nm | Red | 1–4 s | 222 DN | 48 → 98 | 1.41% |
| 620 nm | Red | 1–4 s | 193 DN | 44 → 88 | 0.30% |

SNR is the mean oxide DN divided by temporal per-pixel noise estimated from successive frame differences. The calculation removes the mean change of each difference image in each oxide ROI, so lamp drift is assessed separately by the return capture. These data compare retained individual exposures. They do not compare one long exposure with an average of short exposures at equal total integration. The 560 nm entry uses the physical filter recorded in the lab note.

## What limited the spectral measurement

| Band | Existing quality check that flagged the strongest channel | Change in normalized A/B contrast on return at the same exposure |
|---|---|---:|
| 460 nm | The two oxide references differed by 3.23% | −0.004 / +0.028 pp |
| 500 nm | Oxide mismatch of 3.28% and a 2.33% maximum signal return deviation | −0.056 / +0.007 pp |
| 560 nm | Oxide mismatch of 3.86% | +0.031 / +0.083 pp |
| 580 nm | Oxide mismatch of 3.27% and a 5.96 DN maximum slope-fit residual | −0.101 / +0.018 pp |
| 620 nm | Maximum signal return deviation of 6.02% | +0.115 / +0.095 pp |

At 620 nm the oxide signal rose **5.88%** on return, while both normalized contrasts changed by about **0.1 percentage point**. The signal change was largely common across the measured regions. At 580 nm, region B is the most sensitive to background choice. Its fitted contrast ranges from **−0.02% to +3.30%** when either oxide patch is used on its own. The larger A/B differences remain visible with either oxide reference. Use the bands for relative contrast trends and hold quantitative optical fitting until the local oxide normalization and exposure response are qualified. [Repeat, fit and oxide-reference sensitivity](narrowband-audit.csv)

### How much could vignetting explain?

The left oxide ROI was brighter at every wavelength. The December 4 independently checked 50× broadband map assigns mean gains of **1.005** to the left oxide ROI and **1.029** to the right. Applying that map in native sensor coordinates lowers the mismatch by **2.36–2.37 percentage points** in every band.

| Physical band | Native oxide mismatch | After historical map |
|---|---:|---:|
| 460 nm | 3.23% | 0.86% |
| 500 nm | 3.28% | 0.92% |
| 560 nm | 3.86% | 1.49% |
| 580 nm | 3.27% | 0.90% |
| 620 nm | 2.90% | 0.53% |

This is a sensitivity test. The map was independently checked for broadband overlap brightness at 50× and with different white balance. The narrowband measurements still need gain maps qualified for their respective filters and camera settings. The historical map brings 580 nm region B from +1.61% toward zero, to +0.19%. A static spatial correction addresses the difference between the two oxide locations. The separate 620 nm brightness change between visits still needs its own explanation. [Native versus historical correction](narrowband-flatfield-sensitivity.png) · [Per-band values](narrowband-audit.csv)

## Were the long darks useful?

All **80 narrowband dark frames** had zero mean in every measurement ROI across RGB. Full-frame inspection detected just **1,115 nonzero channel samples** across the 80 frames, with a maximum value of 4 DN. Omitting dark subtraction reproduced every fitted A/B contrast in the strongest channels exactly. The zero output applies to the camera's saved Linear RGB profile and is compatible with clipping at digital black. It does not measure the sensor's underlying dark current.

The five dark ladders accounted for **160 seconds of nominal integration**. The measured span from the first to last retained dark frame within each band summed to **390 seconds**, excluding the initial dark-frame wait and time before the shutter was closed. For another relative-contrast run using the same profile and exposure range, a shared shutter-closed check at the longest exposure is sufficient to screen for a changed black floor. If it shows measurable offset in the ROIs, capture matched darks once per affected camera setting and reuse them across bands. Keep a separate, fuller dark characterization for experiments that require sensor noise or absolute radiometry.

Reproduce with `python -m tools.lab.dec16_narrowband RUN_FOLDER results/2026-12-16`, pointing `RUN_FOLDER` at `filter_reflectance_50x_20261216_175452_349034_e96d0d` in the archived campaign. The audit checks native ROI means against the frame journals before calculating the results.

Add `--sensitivity-gain HISTORY/2026-12-04/flakefinder/dec04-candidate/linear50-flatfield-161040-278412/review/full-gain.npy` for the historical-map replay.
