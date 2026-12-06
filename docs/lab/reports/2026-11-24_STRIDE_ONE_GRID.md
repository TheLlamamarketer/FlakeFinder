# Stride-one 50× cross grid, 2026-11-24

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The run used the two-frame policy validated in the same session. The full-sensor DS-Fi3 stayed at 60 ms and gain 200. The recorded white-balance codes were R 272, G 100 and B 174. The coarse search used one frame and the bidirectional fine sweeps and verification used two. Focus scoring used LoG at sigma 2 px.

The approved bounds were X 21.5–38.0 mm, Y 20.3–36.8 mm and Z 600–700 µm. At Tango R 74.0, the live setup confirmed the starting cross and two neighbors separated by about 0.20 mm. These measurements defined the stride-one 9 × 9 targets. Acquisition began at 13:29:04 and ended at 13:55:08 local time. The first segment accepted 66 crosses and a reverified continuation accepted 4 more. **70 of 81 planned crosses passed.** The run visited consecutive sites without stride sampling. The remaining 11 were unvisited at the time cutoff. There were no optical rejections or controller faults. Median time per accepted site in the first segment was 21.5 s.

Using the mean of the two directional peak fits, the sampled focus range was 634.757–636.597 µm. The largest direction gap was 0.107 µm. The local plane slopes were −1.003 µm/mm in X and −0.116 µm/mm in Y, for a tilt of 0.0578°. The RMS residual was 0.094 µm and the maximum absolute residual was 0.210 µm. With entire grid rows held out, the plane gave 0.105 µm prediction RMS and a quadratic gave 0.110 µm. The local data did not justify the quadratic model.

[Standard focus map using forward heights](2026-11-24_STRIDE_ONE_GRID_STANDARD.png)

[Direction-averaged surface and measured coverage](2026-11-24_STRIDE_ONE_GRID_3D.png)

The same-session sample-wide check still requires re-registering the four outer landmarks at the current rotary pose. The local grid is a roughly 1.6 mm patch. Its fit does not establish planarity across the 7.8 mm sample area.

Data on BOLOTIN18: `C:\src\flakefinder\full_9x9_20261124_132841_364024`. Both run journals, verification images, measured scores, teaching TIFFs, and the merged `grid_site_summary.csv` are retained. The stationary and six-height benchmark are documented in [the paired timing report](2026-11-24_TWO_FRAME_LAB.md).

