# Stride-two 9 by 9 grid, 23 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

BOLOTIN18, Nikon 50x, manual 40 ms, gain 100. The scan visited 25 selected crosses with two frames per Z height and LoG sigma 2 pixels. The mapper used the learned A/B/C lattice at its existing stage angle.
The earlier measured 2 by 2 was within 0.25 degrees of alignment in camera coordinates. The grid is about 2.29 degrees off the Tango motor axes.

The first pass accepted 22/25 in 886.5 s of active acquisition. Tango returned a non-position string after a Y jog at the start of row 2. Stationary XYZ and an image confirmed that the target was reached. The scan resumed at that target and retained the first five sites.
The combined result contains 25/25 verified images after the optical retries. Every retry used its original Z seed, two frames and the same metric.

| Site | First-pass result | Retry result | Recovered Z |
| --- | --- | --- | ---: |
| r004_c008 | forward_unstable_peak_fit | accepted | 625.939 µm |
| r006_c004 | forward_unstable_peak_fit | accepted | 626.524 µm |
| r006_c002 | coarse_unstable_peak_fit | accepted | 626.988 µm |

Fine fits on the first pass accepted 44/46 with frame pairs, 42 with only the first frame and 39 with only the second frame. This is a replay of the same captures. The median observed second-frame wait was 66.4 ms. The largest measured A/B/C XY prediction error on the first pass was 10.8 µm.

First-pass evidence and the single-frame replay are in C:\src\flakefinder\sparse_9x9_combined_20261123_164204_278165. The separate retry log and images are in C:\src\flakefinder\sparse_9x9_retry_20261123_164210_056311. The final consolidated grid, all score rows and the retry comparison are in C:\src\flakefinder\sparse_9x9_final_20261123_164443_139816.
