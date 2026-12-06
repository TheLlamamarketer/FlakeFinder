# 25 November 2026 unattended microscope tests

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

All measurements are from the same mounting at Tango R 190.5 unless otherwise recorded. The 50x color profile was 60 ms, gain 200, and white balance R 324, G 100, B 79. The plane was frozen before the predicted-Z capture pass.

## 50x full 9x9 and plane-only comparison

Autofocus accepted 81/81. The first pass accepted 80 in 33 min 43 s. The optical recheck took 0 min 28 s.
The fixed-Z pass recorded 81 pairs in 5 min 29 s.

The ten perimeter sites trained the plane. Among 71 matched holdouts, 71 scored at least 90% of autofocus. The median and minimum score ratios were 99.9% and 95.8%. Median absolute Z miss was 0.063 µm. The largest was 0.309 µm.
The perimeter slopes were X -0.789, Y +1.688 µm/mm. Perimeter fit RMS was 0.052 µm.

[Standard 3D autofocus map](2026-11-25_FULL_9X9_MAP.png)

## Chip-edge and outer-cross tests

Run status complete.
The first edge scan stopped on a software-only pixel-type error. Its confirmed pose and image were preserved and the edge scan restarted with the scoring fix.

| Edge observation | Status | Focus Z (µm) |
| --- | --- | ---: |
| x_low | accepted | 637.572 |
| x_high | accepted | 628.569 |
| y_low | edge_not_identified | missing |
| y_high | edge_not_identified | missing |
| x_low_1 | accepted | 637.775 |
| y_low | edge_not_identified | missing |
| y_high | edge_not_identified | missing |

Outer cross candidates optically located: 0/4. Accepted outer-cross fits: 0/4.
Center-line Y boundary follow-up status complete.
At 4 newly measured crosses outside the 9x9, the plane-only pair was recorded first. 4 reached 90% of the later autofocus score. Median score ratio was 98.5%.

The supplementary color scout captured 105 fields at X 43.200 mm across Y 21.060 to 35.500 mm. It confirmed 0 Y boundaries. The two X boundaries were optically verified. A four-physical-side plane remains unverified.

## Wider 50x quadrant-cross planes

Located 4 quadrant landmarks and measured 4 accepted heights. There were 9 independent interior candidates and 8 completed autofocus references. The quadrant crosses lie inside the chip. The inferred cross plane describes these optically identified positions.
The continuous reference pass stopped on RuntimeError: Previous verified Z readback is stale. The subsequent run verified the stationary pose and used only individual settled readings at unvisited crosses. The interrupted cell remains in the raw journal.
Plane outer pairs: 5/8 reached 90%, median ratio 96.1% and median absolute Z error 0.460 µm.
Plane combined pairs: 7/8 reached 90%, median ratio 97.4% and median absolute Z error 0.230 µm.

## Lower objectives

The automatic approval review blocked unattended turret movement because an explicit cleared turret-switch pose and objective-specific Z intervals were unavailable. The 20x, 10x, and 5x stacks and grids remain pending.

All original acquisition evidence is under \`C:\src\flakefinder\unattended_20261125_124436_438621\` on BOLOTIN18.
