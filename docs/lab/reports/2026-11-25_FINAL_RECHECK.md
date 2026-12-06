# 25 November 2026 short final checks

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The 50x test re-used the frozen combined plane at four selected interior crosses. The predicted image was recorded before the settled Z-stack reference. The selected points include the earlier weakest image and the previously interrupted reference.

| Site | Predicted image / autofocus score | Predicted minus best-focus Z (um) |
| --- | ---: | ---: |
| inside_01 | 99.9% | +0.341 |
| inside_02 | 86.9% | +0.456 |
| inside_04 | 80.7% | +0.461 |
| inside_10 | 85.7% | +0.582 |

The weakest site's score from the earlier pass was 88.8%. The new measurement checks whether it remains below the 90% image threshold.

## Stationary exposure check

This extra check was started while the time request was being clarified. No motion was sent. The 50x field was held still. Camera restoration was verified at 60 ms and RGB white balance (324, 100, 79).

| Exposure (ms) | Frames | Mean of per-frame p99 RGB (DN) |
| ---: | ---: | --- |
| 60 | 5 | 131.0 / 133.0 / 129.0 |
| 5 | 5 | 14.0 / 14.0 / 14.0 |
| 10 | 5 | 27.0 / 27.0 / 26.0 |

Raw evidence is in \`C:\src\flakefinder\unattended_20261125_124436_438621\` and \`C:\src\flakefinder\exposure_20261125_141938_178027_016bbd\`.
