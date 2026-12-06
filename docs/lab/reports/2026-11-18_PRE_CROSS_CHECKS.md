# 18 November 2026 microscope checks before the cross

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

## Camera and storage

The repeat asked whether the prior native access violation would recur during
five minutes of stationary DS-Fi3 acquisition. It completed 300 seconds with
4,491 frames at 14.97 fps, five skipped frame numbers, and no recovered SDK
access errors or camera-setting changes. Both short reopen checks and the
fresh-frame check completed. The earlier access violation remains unexplained.

The corrected TIFF benchmark completed all 12 writes with pixel-identical
readback. Median times across three writes per condition were 9.4 ms local and
482.6 ms on the network share without a flush, and 42.4 ms local and 690.8 ms
on the share with a flush. The local benchmark target was Windows Temp.

## 50× focus motion

The single-unit test measured 78.15 → 78.20 → 78.15 µm by controller
readback, establishing 20 raw command units per reported micrometre. The first
edge stack captured 30 distinct frames over 78.05–78.25 µm and returned to
78.15 µm. Its Tenengrad maxima were at the low endpoint.

The approved wider stack asked whether the edge produced an interior focus
peak. It swept 76.15–80.15 µm in 0.25 µm steps in both directions, using the
50× EPI ELWD objective and original 512 × 512 pixel crops. It saved 102
distinct frames, matched all sampled targets by readback, and returned to
78.15 µm. Both focus metrics failed the peak acceptance checks. Tenengrad
peaked at 76.15 µm in both directions. The saved crops show a diffuse edge.
The next optical test is a sweep on a visible cross edge.

## Data folders

Under `C:\src\flakefinder` on BOLOTIN18:

- Z command log: `z_scale_20261118_124236_374600.txt`
- Narrow edge stack: `focus_stack_20261118_124538_987352_c15aab`
- Camera and storage repeat: `camera_followup_20261118_130036_334`
- Wider edge stack: `focus_stack_20261118_130634_497734_97d9b9`
