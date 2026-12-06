# 50× 3 × 3 cross map and Z capture timing

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

20 November 2026, BOLOTIN18. Nikon slot 4, DS-Fi3 RGB24 at 2880 × 2048, 60 ms manual exposure, gain code 200, trigger off. The supervised scan used 0.10 s Z and 0.20 s XY settle settings.

## Grid

The run visited all nine crosses in about 11 min 52 s. Six passed the focus checks and have lossless full-resolution PNGs. The table shows fitted heights in µm and the check that rejected each skipped site.

| Row | Column 0 | Column 1 | Column 2 |
| --- | ---: | ---: | ---: |
| 0 | 625.094 | Forward fit unstable | 625.675 |
| 1 | 625.167 | 625.271 | 625.443 |
| 2 | Reverse fit unstable | Forward fit unstable | 625.419 |

All three skipped sites retain their measured focus scores and available curves. The peak fitter flagged the local quadratic fit on the indicated sweep. The height-plane fit used five inliers with 0.029 µm RMS residual. The sixth accepted height, r000_c002, was 0.238 µm from the fitted plane. With three missing heights and that outlier, the plane is provisional.

The recorded stage positions were within the supervised envelope. The scan ended at X 43.5349 mm, Y 22.1230 mm and Z 625.40 µm. The map folder contains the exact recipe and results in `run.json`, per-frame scores and readbacks in `events.jsonl`, and the site table, height plot, mosaic and timing summary in `products`.

## Capture while Z settles

The standard preview streams continuously. After the stage confirms settled readback, the scanner waits for a frame, waits a further 143 ms based on camera exposure and shutter delay, then waits for four frame publications. It checks the objective and position before scoring. On the grid, median Z move-through-settle time was 0.495 s. The subsequent fresh frame plus readback took 0.664 s, and the repeat frame plus readback took 0.257 s.

The first test held XY at the last confirmed cross and recorded 322 lossless 512 × 512 RGB crops during 16 moves of 0.3 or 2 µm. A second test kept the same XY and recorded 530 crops over a forward and reverse 0.1 µm sweep from 624.90 to 625.90 µm. Each test finished at the same recorded XY and Z as the grid. The measurements use host delivery time. Camera exposure start and end were unavailable.

| Frame choice | Median saving per height in the first test | Largest LoG score difference from the median of three stable frames |
| --- | ---: | ---: |
| Latest frame already available when settle was confirmed | 0.419 s | 1.21% |
| First frame delivered after confirmed settle | 0.401 s | 0.93% |
| First frame after the 143 ms exposure guard counted from the first in-tolerance readback, with settle confirmation required | 0.334 s | 0.93% |

The frame before the move differed by up to 61% in LoG, so the test was sensitive to using an image at the wrong height. Against the average of two independent late reference frames, median grayscale pixel error for the first frame after settle was 1.263 levels out of 255, matching the 1.263 levels of the standard fresh frame. The median time from entry into the move routine was 0.370 s to the first in-tolerance readback, 0.486 s to settle confirmation and 0.905 s to standard frame delivery. Nikon position reads themselves took about 0.093 s each. The median interval containing the relative command, between the initial read ending and the first settling read starting, was 0.185 s. These are software-interface timings.

The fine-step test used the map's cross tracker, LoG metric and peak fitter, with two frames per height. Both directions passed with all frame choices.

| Frame choice | Forward peak (µm) | Reverse peak (µm) |
| --- | ---: | ---: |
| Standard | 625.6042 | 625.5947 |
| Latest already available at settle | 625.6114 | 625.5907 |
| First delivered after settle | 625.6075 | 625.5973 |
| Exposure guard from first in-tolerance readback | 625.6101 | 625.5709 |

The first frame delivered after confirmation saved a median of 0.400 s per height on the fine curve and changed either fitted peak by at most 0.0034 µm. Those paired differences quantify frame selection on this data. The standard forward peak from the separate fine sweep was about 0.185 µm higher than the grid peak at the same cross, so separate runs should be compared on a different scale.

Across the 388 scored heights in this grid, 0.40 s per height would save about 2 min 35 s at the tested 50× camera settings if implemented and reproduced across crosses. The evaluation used earlier and standard frames from the same stream. The 3 × 3 scan ran with the original frame selection, and its three rejected peaks cannot be attributed to the tested early frame choice. The Nikon command and readbacks remain in the critical path even when this camera wait is shortened.

## Follow-up on peak fitting and settled readback

The plane predicts 625.437 µm at r000_c002. The forward and reverse fits were 625.675 and 625.649 µm, both sampled maxima were at 625.65 µm, and the verification score reached 99.2% of the forward maximum. Its coarse fit was 625.755 µm. The offset appeared in multiple sweeps at the same visit. A revisit bracketed by a neighboring reference cross can test whether the offset persists and distinguish a site-specific optical height from time-dependent drift.

Each rejected sweep had a broad top. The highest competing scores differed by less than normal same-height repeat variation. The 5-point quadratic vertices exceeded the bracket edge by 0.005 µm for r000_c001 forward, 0.003 µm for r002_c000 reverse and 0.011 µm for r002_c001 forward. Replaying the same measured curves at 0.2 µm spacing, using both alternating offsets, produced these fitted peaks:

| Previously rejected sweep | Replay peak with first offset (µm) | Replay peak with second offset (µm) |
| --- | ---: | ---: |
| r000_c001 forward | 625.459 | 625.464 |
| r002_c000 reverse | 624.944 | 624.928 |
| r002_c001 forward | 625.235 | 625.237 |

The r002_c000 forward sweep also passed both replay offsets. The two forward-rejected sites lack reverse sweeps and all three lack a verified return image. A targeted 0.2 µm bidirectional sweep with final verification would supply that evidence.

A replay of the 16 original image bursts aligned each frame's host delivery timestamp to the first in-tolerance Z read and to confirmed settled readback. Across the eight 2 µm moves, a run of frames within 2% of the final LoG reference began a median of 119 ms before settle confirmation. Across the eight 0.3 µm moves that lead was 112 ms. Eleven of 16 frames immediately before the first in-tolerance read exceeded 2% error. The first frame after that read exceeded 2% once, at 2.11%. The first frame at least 60 ms after the read was within 1.30% in all 16 bursts. This tests optical agreement using delivery times at one cross. A separate motion test would be needed to measure the effect of removing or reducing the 0.1 s dwell.

The mapper now uses the first frame after confirmed settle for eligible sweeps in the measured live 50× camera mode. The existing settle interval, controller checks and full-wait verification still apply. The original frame selection is available with the conservative-frames option.

## Local evidence

- Grid and products are in `C:\src\flakefinder\grid_3x3_20261120_173100_844391\cross_map_scan_20261120_173109_690878_6cc2db`.
- 0.3 and 2 µm frame bursts are in `C:\src\flakefinder\z_capture_timing_20261120_174333_367591`. See `experiment.json`, `analysis.json` and `frame_comparison.png`.
- The 0.1 µm fine sweep is in `C:\src\flakefinder\z_fine_curve_timing_20261120_174521_038837`. See `experiment.json`, `analysis.json` and `fine_curve_comparison.png`.
- The timing folders also contain the acquisition and offline analysis scripts and the original lossless crop sequences.
