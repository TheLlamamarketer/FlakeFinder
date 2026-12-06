# Automatic A/B/C teaching at 50×, 23 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

BOLOTIN18. Starting stage X 39.5909 mm, Y 23.4109 mm, Z 628.70 µm. DS-Fi3 manual exposure 40 ms, gain 100. The saved 50× pixel-to-stage transform determined the left and lower directions. The teaching test used a bounded left jog and a bounded lower jog, each starting and ending at A. Camera template matches corrected the nominal target into a measured cross coordinate.

| Cross | X (mm) | Y (mm) | Separation from A |
| --- | ---: | ---: | ---: |
| A | 39.591475 | 23.411174 | |
| B, left | 39.792268 | 23.402078 | 201.00 µm |
| C, below | 39.600222 | 23.612358 | 201.37 µm |

The stage returned to the starting XY. The cross center in the return image agreed with the initial estimate within 1.13 µm. Nikon Z stayed at 628.70 µm. All three template matches exceeded 0.93 correlation.

The acquisition log, four cross crops, protocol and proposed one-frame 2 × 2 recipe are in `C:\src\flakefinder\teach_abc_20261123_161156_061923`. The offline plan validates all four visits. The fourth cross position is inferred from A/B/C. The proposed grid bounds require review before the grid scan.

## Follow-up 2 × 2 scan

The operator confirmed Z clearance from 550 to 1300 µm at 50×. The scan used the taught recipe from 626.20 to 631.20 µm. All four crosses passed in 95.38 s. The fourth cross was 0.88 µm from its predicted XY. The largest forward/reverse focus difference was 0.053 µm.

The live mapper saved 104 continuous-path frames. All 80 measured within-block intervals were under 400 ms, with a median of 333.73 ms and maximum of 381.41 ms. These intervals exclude block-boundary checks. Full acquisition time includes those checks, XY travel, and final verification images.

Scan products and timing are in `C:\src\flakefinder\cross_map_scan_20261123_161631_964702`. The final stage position was X 39.6002 mm, Y 23.6115 mm, Z 628.40 µm at C.
