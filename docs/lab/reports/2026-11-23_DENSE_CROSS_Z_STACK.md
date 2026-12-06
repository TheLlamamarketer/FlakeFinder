# Dense 50× cross Z stack, 2026-11-23

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The run on BOLOTIN18 used the same centered cross and 50× Nikon slot 4 as the fixed-cross drift test. It measured color and sharpness over a broad defocus range while sampling more densely near the previously observed focus. The run was configured to stop on position, controller, or frame faults and retain completed images.

The stage swept upward from 600 to 700 µm at 1 µm intervals, with 0.25 µm spacing from 620 to 628 µm. All 125 targets were recorded, with one full 2880 × 2048 RGB24 uncompressed TIFF per height plus a full reference image. The camera stayed at 40 ms exposure and gain code 100. Nominal stable Z readback time was 0.10 s. All recorded readbacks matched their targets. The run took 202.18 s including approach, acquisition, and return. There were no XY commands. The returned XYZ was (42.5972 mm, 29.0585 mm, 624.00 µm).

The reference image shows the 12l marking next to the cross. The replay used a 384 × 384 cross-only crop at original-pixel XYWH (1252, 826, 384, 384) and a separate marker crop at (1655, 825, 500, 384).

| Region | Metric | Sampled peak (µm) |
| --- | --- | ---: |
| Cross | LoG sigma 1 px | 624.00 |
| Cross | LoG sigma 2 px | 624.00 |
| Cross | LoG sigma 3 px | 625.75 |
| Cross | Tenengrad | 624.00 |
| 12l marker | LoG sigma 2 px | 624.00 |
| 12l marker | Tenengrad | 624.00 |

Cross-only LoG sigma 2 fell to 1.50% of peak at 600 µm and 1.45% at 700 µm. The marker and cross agreed for the two metrics evaluated on both. The sigma 3 shift illustrates metric scale sensitivity. This is one upward sweep at one site.

Raw data is under `C:\src\flakefinder\dense_z_20261123_172549_004375`. The directory contains the full TIFFs, `stack.json` with positions and camera metadata, `overview_metrics.csv` with per-frame sharpness and cross-crop RGB means, and the acquisition protocol.

