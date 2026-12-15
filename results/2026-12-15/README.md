# December 15 microscope session

## Verdict

The session delivered a complete 20x four-aperture comparison on the annotated WSe2 flake, a second short small/wide comparison, a usable 1.2 mm defocus series, two camera white-balance sweeps and two exposure ladders. The strongest result is a reproducible **increase in red monolayer-to-oxide contrast at wide aperture**. The largest measured 1L-to-2L red and green gaps were near **2.4 mm**, so maximum aperture is a candidate for discovery and intermediate aperture is a candidate for follow-up. Both results come from one field and three small registered regions. Independent detection performance remains to be measured.

The copied data cover recorded activity from roughly 17:48 to 19:13 local time. No independent-chip measurement, matched shutter-closed dark, standalone homogeneous bare-oxide reference, new 50x reference, or cross-chip comparison was identified in the copy. The shutter state of the earlier short exposure ladder is undocumented in the frames. Its ROI signal was 35/42/72 DN at 40 ms and 106/126/218 DN at 120 ms, so it cannot serve as a dark subtraction. No narrowband acquisition was planned for this session.

## What ran and what it showed

| Experiment | Outcome |
|---|---|
| Full-frame writer qualification at 2 mm, 30 ms | 12 retained frames in 10.89 s, or **1.10 fps**, with 8.18 s of queue wait. The suggested conservative cap was **0.87 fps** for this full-frame configuration. |
| 1024 x 1024 stationary storage test, then endpoint bursts | Nine recorded bursts retained **307 frames**, including two two-frame preflights. The five 30-second annotated endpoint bursts retained **54–55 frames each**, or 1.75–1.79 fps at a 2 fps cap. Queue wait was below 0.013 s in each. Camera ID gaps are expected with the cap and are distinct from rejected or failed writes. |
| Short 20x 1.2 / 8.5 / 1.2 mm sequence | Completed at 40 / 4 / 40 ms. The two high-SNR endpoints reproduced the direction of the later red contrast result. |
| Additional 1.2 mm high-SNR visit | Completed at 145 ms with 55 frames. The later 145 ms burst reproduced red 1L contrast within 0.08 percentage points and green contrast within 0.08 points in the registered ROIs. |
| Four-aperture 20x sequence with center-crop focus | Completed at 1.2 / 2.4 / 4 / 8.5 / 1.2 mm, including all five samples per stop and 30-second bursts at the endpoints. All three protected ROIs were unclipped in the samples and the endpoint bursts. |
| 1.2 mm defocus | Completed 22 science frames across 11 heights from about –0.99 to +1.01 µm at 145 ms. The independent focus bracket agreed to 0.016 µm between directions. |
| 8.5 mm defocus | The independent bracket passed at **1054.424 µm** with a 0.120 µm directional difference. The science sweep stopped before frame one. The rounded focus, 1 µm half-range and 0.2 µm upward approach required **1053.20 µm**. The cleared interval began at **1053.30 µm**. The Z check prevented that approach. |
| WB and exposure | Both WB sweeps restored **246/100/195**. The extended sweeps located the blue clipping boundary at the measured 1.2 mm setup. They did not validate a combined WB profile or an independent specimen. |

## Aperture, focus and noise

The table uses the completed center-crop-focus sweep. Contrast is (100(I_mathrm{layer}/I_mathrm{oxide}-1)) from fixed 0L, 1L and 2L native boxes, averaged over five samples. The return is a separate stop. Aperture exposure changed by design. These are camera-space comparisons under the delivered settings.

| Iris (mm) | Exposure (ms) | 1L red vs oxide (%) | 1L green vs oxide (%) | 2L minus 1L red (pp) | 2L minus 1L green (pp) |
|---:|---:|---:|---:|---:|---:|
| 1.2 | 145 | −5.45 | +3.09 | +5.98 | +3.78 |
| 2.4 | 63 | −9.28 | +3.13 | +8.87 | +4.75 |
| 4.0 | 27 | −11.83 | +1.33 | +8.22 | +4.73 |
| 8.5 | 12 | −12.45 | +0.82 | +6.68 | +4.03 |
| 1.2 return | 145 | −5.78 | +3.23 | +6.24 | +3.90 |

- In the 30-second burst means, red 1L contrast went from **−5.54% to −12.86%** at 145/12 ms and from **−6.07% to −13.05%** at 40/4 ms. That agreement across two exposure pairs makes the wide-aperture red result stronger than the five-frame comparison alone. Wide-aperture green 1L contrast was only **+0.80% to +0.85%**. The aperture trend depends on channel.
- First and return 1.2 mm measurements differed by **0.33 pp in 1L red** and **0.14 pp in green** despite a roughly **7–8% increase in bare-oxide RGB DN**. Paired normalization reduced the effect of this common signal change. A single cause for the change is unresolved.
- The 8.5 mm focus was **1.42 µm below** the first 1.2 mm focus in the completed sweep. The first and return 1.2 mm focus differed by **0.068 µm**. A separate 145 ms full-frame-focus visit at 1.2 mm landed about **0.99 µm away** from the later crop-focus visit at essentially the same XY. The time and focus ROI both changed. Repeatable direction agreement within a bracket can coexist with different selected peaks between visits.
- Eight-frame averages reduced oxide green pair-difference noise to **0.324 DN** at 1.2 mm and **0.434 DN** at 8.5 mm. The ideal predictions from the single-frame baseline were **0.337 and 0.430 DN**. The estimates use three nonoverlapping block pairs per endpoint and an 18 x 18 oxide patch. Subtracting the spatial mean in the pair-difference SD suppresses common-mode drift, which is listed separately in the burst table.
- In the 1.2 mm science stack, 1L red remained about **−5.6% to −5.9%** at the two endpoints and the near-focus sample. Green 2L remained **+6.53% to +6.96%** over those three samples. This is interior contrast. Boundary localization, fringe width and usable defocus tolerance require boundary-level evidence and the missing wide-aperture stack.

[Four-aperture comparison](aperture.png) · [Red versus green, high-SNR means](red-green-high-snr.png) · [Averaging and throughput](burst-noise-throughput.png) · [Focus curves and 1.2 mm defocus](focus-and-defocus.png)

## White balance and exposure

At 145 ms and 1.2 mm, increasing red from 246 to 480 nearly doubled substrate red DN (**+92.9%**) while green and blue changed by **−0.17% and −0.03%**. Red pair-difference noise also rose from **1.13 to 1.73 DN**. Red 1L contrast stayed around **−6%**. The larger brightness change is therefore evidence about channel gain, while the improvement in usable separation must be tested separately. The early blue-only sweep changed the opposite channels by less than roughly 1% in these boxes. The combined-profile comparison remains open.

Blue 400 and 450 stayed unclipped in these small ROIs. At blue 500 the worst ROI was **33.7% clipped**, climbing to **38.0%** at blue 575. The baseline-WB exposure ladder was unclipped through **300 ms**. Blue clipping appeared at **340 ms** and reached **39.3%** in the worst ROI at 380 ms. These thresholds apply to this field, lamp, aperture and gain. The 145 ms profile has headroom, and 240–300 ms is a supported range for a subsequent same-setup exposure comparison.

[WB and exposure plots](wb-and-exposure.png) · [Native WB summaries](white_balance.csv)

## Where time went

- Focus and science stacks account for **23.45 minutes of measured acquisition time**, including **22.78 minutes in reference brackets**. The single successful four-aperture sequence spent **8.70 minutes** in five reference brackets and roughly **one minute** in its endpoint bursts. Focus and setup offered more leverage than shortening the useful 30-second ROI bursts.
- **3.86 minutes of reference-stack time** went into two stops that returned no science condition. The full-frame bracket flagged multiple forward focus peaks after 135.78 s. The wide-iris bracket used 95.89 s before the science approach hit the Z gate. The first optics-mismatch stop has no stack runtime. Plan a fixed textured crop from the start and check that the focus-centered defocus targets plus their approach fit the locally cleared interval.
- The short three-stop sweep and standalone 145 ms repeat used about **8.30 minutes of reference time** before the full sweep. They served as useful qualification and replication today. Repeating them on the annotated chip tomorrow has lower value than getting an independent flake.
- The second WB sweep found clipping limits, and the long exposure ladder located the headroom. Once blue and then green were strongly clipped, the highest steps mostly confirmed the ceiling. For a profile comparison, stop the ladder shortly after the first protected-ROI clipping and use the time for matched baseline/candidate bursts and darks.
- Gaps between journals include operator setup and other unrecorded activity. The records do not support assigning those minutes to waste. The lab's earlier automatic daily report also listed missing canonical site IDs for work completed under date-qualified IDs. The center-crop sweep supersedes the failed full-frame sweep as the completed measurement.

[Recorded stack runtimes](stack-time.png) · [Stack inventory](stacks.csv)

## December 16 priorities

1. **Independent verified monolayer at 20x.** Start here. Take a small/wide/small sequence with fixed WB and lamp, the textured crop for focus and 30-second 1024 x 1024 endpoint bursts at a 2 fps cap. Record nearby oxide and native verified ROI boxes. If time permits, add **2.4 mm** to test whether the intermediate-iris result transfers. Keep each direct comparison within its new mounting.
2. **Matched darks and bare oxide.** Capture shutter-closed controls at the exact delivered endpoint exposure, gain, WB, mode and crop. Capture a nearby illuminated homogeneous bare-oxide field at the wide discovery settings. Use the existing dark-plan output to recover settings. Treat these data as new controls if the original setup cannot be reproduced.
3. **Wide-aperture 20x defocus.** Revisit the annotated feature on its new placement. Recenter, check the fresh bracket and include the upward approach in the physical clearance review. If the time or safely cleared interval supports only a short stack, preserve that measured range. Select and verify boundary annotations before claiming fringe or localization performance.
4. **Remaining time.** Take a 50x high-SNR reference on the independent flake before repeating the annotated 50x series. A combined WB candidate is a separate comparison at equal exposure and optical settings. Today supports keeping the restored baseline for aperture measurements. The cross chip and mosaics are separate blocks that require fresh mount-scoped preparation.

## Reproduction

From the repository root, run `python -m tools.lab.dec15_review ../lab-data/winter-2026 results/2026-12-15`. The replay reads original TIFFs and acquisition journals without changing them. The 0L/1L/2L coordinates come from the session's registered annotation transfer, which reported 19 inliers and 1.46 px reprojection RMS. The three boxes sample one annotated flake and were reused across the same measured field. Interpret the results as local comparisons.

[Machine-readable measurements](measurements.json) · [Aperture metrics](aperture.csv) · [Burst metrics](bursts.csv) · [Defocus ROI metrics](defocus.csv)
