# December 16 microscope results

The data copy contains all 3,721 manifest-listed files at their recorded sizes, plus the later spectral work. The day delivered a full intermediate-aperture series, a separate verified monolayer measurement on the same WSe₂ chip, matched darks and oxide controls, four usable defocus stacks, and a 50× spectral series. The 50× surface checks failed and no mosaic was acquired. The early queue summary predates the completed 3.2 mm, 6 mm and 2.4 mm return stops. [Copy verification](session-copy-verification.json) · [Session overview](session-overview.png)

## Separate monolayer and aperture selection

The classifier used the frozen December 15 training profiles. The independent field contains 1,296 annotated monolayer pixels and 2,500 labeled oxide pixels. These are local pixel results from one field.

| Five-frame replay | 1L recall | 1L assigned 2L | Oxide recall |
|---|---:|---:|---:|
| 2.4 mm | 95.7% | 0.2% | 0% |
| 8.5 mm | 43.5% | 30.8% | 87.6% |
| Combined | 62.6% | 7.7% | 0% |

At 2.4 mm, all 2,500 oxide pixels passed the input-pixel check and were subsequently rejected by the classifier. The local background fit placed their median normalized RGB at approximately +8.3/+7.8/+7.3%, compared with the training oxide center of +4.5/+3.5/+3.7%. The median score for the 0L model exceeded the acceptance cutoff. This identifies a substrate normalization or calibration transfer problem. The wide view had stronger physical red contrast on the separate monolayer, about −10.7% versus −7.4% at 2.4 mm, yet the frozen wide classifier frequently called it 2L. Adding apertures did not repair the transfer. [Verified monolayer and predictions](separate-monolayer-2.4-8.5mm.png) · [Confusion counts](separate-monolayer.csv) · [Background diagnostics](session-monolayer-background.json)

The 30-second independent bursts retained 55 and 54 frames at 2.4 and 8.5 mm. After matching the dark-frame metadata and subtracting the dark mean, averaging eight frames lowered red temporal noise from about 1.21 to 0.45 DN at 2.4 mm, and from 1.07 to 0.38 DN at 8.5 mm. The independent field supports using wide iris to find red contrast and retaining a separate check for layer assignment. The native bare-oxide burst replay found green 5th-to-95th percentile field ranges of 9.8% and 10.3% of the median. The small local oxide crops measured about 2.4%. This spatial variation is comparable with some thin-layer signals and provides a direct check for future local normalization. [Temporal averaging and dark-match status](session-monolayer-noise.csv) · [Burst and oxide controls](session-bursts.csv)

## Intermediate apertures, focus and white balance

All seven intermediate-aperture stops kept five full-sensor measurements. Registration to December 15 supported the 1L, 2L and 5L interiors. At 1.6 mm the red 1L contrast was −3.75%; at 2.0, 3.2 and 6.0 mm it was −7.94%, −9.60% and −11.75%. The red 1L–2L gap was 7.74 percentage points on the first 2.4 mm visit, 7.83 at 2.8 mm and 6.49 at 6.0 mm. The 2.4 mm return changed the red 1L contrast by just 0.23 points, although its selected focus moved by 1.45 µm. Aperture, exposure and focal plane all changed in the series. Select a configuration using separation, background transfer and boundary performance together. [Seven-stop native replay](session-aperture.csv) · [Registration evidence](session-field-registration.json)

Four full-frame defocus stacks provided 108 frames. The extended 2.4 and 8.5 mm stacks each covered roughly −1.6 to +1.6 µm around their respective fitted peaks, with 34 frames per stack. Their fitted peaks differed by 1.45 µm. The lowest normalized focus scores were 0.87 and 0.78 over those ranges. The wide setup was more sensitive on that recorded metric. A classification or boundary-localization tolerance still needs the corresponding labeled edge measurements. [Native defocus replay](session-defocus.csv)

The matched 145 ms white-balance check raised the center red median from 68 to 131 DN at WB 480. Green stayed at 84 DN and blue moved from 144 to 145 DN. The center ROI stayed unclipped and the red, green and blue medians returned to 68/84/144 when baseline WB was restored. The record establishes red scaling and baseline return on this setup. It provides limited evidence about layer-classification changes. The single 5 s camera test recorded a delivered exposure of 5,000,000 µs, but all but one channel sample in the frame reached 255. That test confirms settings delivery and image capture. A useful long-exposure averaging comparison needs lower illumination.

## Surface and time spent

The repeat study accepted 4/8 center searches, 8/8 far searches and 0/8 monolayer searches at 50×. The accepted corrected-plane residuals averaged −1.82 µm at center and −2.02 µm at far. None met ±0.50 µm. A retrospective common offset near −1.95 µm improved 11/12 leave-one-cycle-out predictions, but the worst residual remained 1.38 µm and the monolayer site had no accepted 50× repeat. The active plane cannot be qualified from this. A terrace 50× → 20× → 50× transfer did finish; the two 50× fitted heights differed by 0.30 µm. The monolayer transfer stopped in its first 50× bracket. [Per-cycle plane evidence](session-plane-repeats.csv)

The repeated short 50× focus attempts, two rejected 2.4 mm defocus preflights and the aborted repeat queue were the clearest sources of time spent without usable new optical conditions. The queue also encountered a camera cleanup access violation and a Nikon automation error saying the instrument list was unavailable. The stationary measurements recovered later. The logs establish separate optical and connection failures, without enough evidence to assign all elapsed time to either cause.

## Narrowband spectrum

The follow-up audit measures per-pixel SNR versus exposure, the effect of using either oxide reference, and the time and numerical impact of the dark ladder. [Narrowband image quality and dark-frame audit](NARROWBAND.md)

The physical passbands were 460, 500, **560**, 580 and 620 nm. The lab note corrects the run folder labeled 540 nm to 560 nm. The native replay preserves that original label alongside the corrected wavelength. It recovered all paired light/dark groups for 620 nm and the final broadband reference even though their summary records stopped early.

| Filter (nm) | Strongest camera channel | A contrast | B contrast |
|---:|:---:|---:|---:|
| 460 | B | +8.95% | +12.15% |
| 500 | G | −1.73% | +17.30% |
| 560 | G | +4.62% | +14.34% |
| 580 | R | −10.23% | +1.61% |
| 620 | R | −13.99% | −7.21% |

Every filtered channel remains flagged for review by the existing quality criteria. The strongest channels were unclipped in the measurement ROIs. Oxide references differed by about 3–4% at several bands, and the 620 nm red return deviated by 6.0%. The broadband red return changed by only 0.13 and 0.16 percentage points for A and B. The trends distinguish the two regions in this camera setup. A and B remain provisional labels, and these spectra do not qualify a Fresnel fit or establish absolute reflectance. [Spectrum and quality flags](session-spectral-contrast.png) · [Native slope replay](session-spectra.csv)

## Next measurements

1. Establish independently accepted interior focus checks across the planned mosaic footprint, including a textured reference near the monolayer. Reuse the completed stationary data while the plane is unresolved.
2. Measure false-positive performance on homogeneous oxide and validate local background normalization on a second field. Keep the existing separate monolayer outside training and threshold selection. Once the surface passes, a small matched mosaic is the most valuable demonstration.
3. Use the existing 50× terrace views to define independently supported interiors. If spectral time is available, repeat the priority bands with local oxide references and an immediate same-band return. The completed intermediate sweep and existing defocus stacks already support further offline work.

Replay from the repository root with `python -m tools.lab.dec16_session ../lab-data/FlakeFinder-2026-12-16-before-172056 ../lab-data/winter-2026 results/2026-12-16`. The native files stay in the data archive.
