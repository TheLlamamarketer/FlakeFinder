# Nikon Z frame-to-frame timing, 23 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

BOLOTIN18, DS-Fi3 2880 × 2048 RGB24, manual exposure 40 ms, gain 100, trigger off. The short timing trials used a fixed 50× cross at X 39.5909 mm, Y 23.4109 mm and Z 628.70 µm. All completed fixed-cross routes returned to Z 628.70 µm.

## Measurements

| Test | Measured result |
| --- | --- |
| Stationary Nikon COM position reads | 87.5–87.8 ms median for the supported getter variants. Raw typed dispatch returned a COM object and was recorded as unavailable. |
| Settled-first, 24 moves of 0.10, 0.20 and 0.30 µm in both directions | Nikon command call 182.3 ms median. Pre-command Z read through first in-range readback 355.1–376.1 ms. Full verified two-frame cycle 1220.7 ms median. |
| Interleaved first-in-range comparison | Full two-frame cycle 822.6 ms median, versus 1218.3 ms for contemporaneous settled-first blocks. Largest same-height pair score difference 0.67%. Both profiles used the same checked route and retained settled references. |
| Continuous single frame, two repeated trials | All 20 within-block frame intervals under 400 ms, 328.8–339.0 ms. Largest same-height single-frame LoG differences 2.51% and 2.07% in the two trials. |
| Continuous single frame with inline tracking, LoG and lossless crop write | All 10 within-block frame intervals under 400 ms, 333.0–334.6 ms. Scoring and writing took 35.9 ms median. The largest same-height single-frame LoG difference was 1.62%. The settled-reference interval in that run was 934.2 ms median. |

The single-frame experiment reused the previous verified readback before the next move, with a 140 ms maximum age, and obtained a new in-range readback after each move. It retained controller, interlock and independent XY checks at both ends of each six-move block. Frame intervals include the previous frame's inline processing and write where applicable. They exclude time between blocks, full-frame archival saves and final reporting. Trial coverage was one cross and a short movement range. Individual same-height sharpness differences exceeded the 2% comparison criterion in two trials.

## What the second frame costs

The 822.6 ms figure times an entire height in the two-frame benchmark. From the **start of MoveRelative to the first in-range Z read**, those same cycles took **268.9 ms median** (12 nonzero moves). The continuous single-frame trials logged **270–273 ms median** for their corresponding Z-only interval and **333–334 ms median** between frames within a block. The shortest recorded single-frame Z-only interval across those trials was **267.3 ms**. The Z-only endpoint stops before acquisition.

The original trace gives the following mean wall times inside the 12 fast two-frame height cycles. Means here allow the stage components to be added.

| Component | Mean (ms) |
| --- | ---: |
| Pre-move controller and XY checks | 122.1 |
| Initial Z read in the move wrapper | 88.6 |
| Relative command through first in-range readback | 270.5 |
| Wait for the first frame | 51.0 |
| Wait for the second frame at the same Z | 65.4 |
| Shared post-pair controller and XYZ check | 208.2 |
| Track and score both images | 14.5 |
| Full height cycle including journal and other overhead | 821.4 |

The second frame wait was **65.7 ms median** in this trace. The larger gap between modes comes from the pre/post checks and redundant pre-move Z read. The continuous path reuses the last confirmed Z and checks controller/XY at block boundaries. The two-frame benchmark performs these checks at each height. The separate late reference pair in the benchmark has its own span outside this height cycle.

The subsequent 50× maps show the same distinction in operation. Restricting the journals to successive, nonzero short moves within a forward or reverse fine sweep gives **333.6 ms median** between published single frames within continuous blocks (48 intervals, 2×2 map) and **869.0 ms median** between verified frame pairs (344 intervals, sparse map). The sparse run's same-height second-frame wait was **66.4 ms median** across its 650 pairs with shared readback. The pair-completion clock includes the shared verification. These runs also differ in ROI scoring configuration, map and checking policy. An A/B measurement of frame count alone needs the same sites, motion route, settings and checks in both modes.

## Z-only comparison

The three single-frame logs record **466–468 ms** median for settled reference motion and **270–273 ms** median for continuous motion through the first in-range readback. That is a **195–196 ms reduction per small move (42%)**. The fastest observed verified continuous sample was **267.3 ms**. These are host timings with different readback/dwell policies. The time saving does not measure a change in the motor’s physical travel speed.

The verified continuous path spends about **182 ms in MoveRelative** and **87 ms in one Nikon Position read**. Across ±0.10, ±0.20 and ±0.30 µm the per-direction median command calls ranged from 181.5 to 183.3 ms. Shorter moves within this range and alternate COM wrappers did not produce a materially shorter path. The command call alone met 200 ms in all 24 samples. At the measured getter cost, verified sub-200 ms would require a move call below roughly **113 ms**, or position confirmation below roughly **18 ms** at the measured move-call cost. A different documented command or feedback path would need its own timing and motion validation. The declarations expose an absolute command and a speed property, and the archive has no paired timing or verified movement semantics showing a gain from either.

## Saved evidence

The files are under the lab_results folder of the 23 November Uni archive. The [copyable command sheet](../LAB_WALKTHROUGH.md) opens the saved trace at home and gives the current terminal setup.

| Comparison | Run folder |
| --- | --- |
| COM getter timing | com_20261123_153542_198166_a7fd4e and com_20261123_153652_246751_2c30e6 |
| Reference command timings, 24 moves | motion_20261123_155106_039609_901bb4 |
| Interleaved two-frame profiles | motion_20261123_155254_726978_05487d |
| Continuous single-frame repeats | single_frame_timing_20261123_155423_105389 and single_frame_timing_20261123_155538_030041 |
| Continuous single-frame with storage | single_frame_with_storage_20261123_155624_274945 |
| Continuous 2×2 map | cross_map_scan_20261123_161631_964702 |
| Sparse two-frame map | sparse_9x9_combined_20261123_164204_278165 |
