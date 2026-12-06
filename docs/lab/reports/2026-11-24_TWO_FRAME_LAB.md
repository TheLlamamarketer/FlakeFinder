# BOLOTIN18 two-frame benchmark, 2026-11-24

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The original preparation recorded a live 50× RGB24 configuration at 40 ms and gain 200. The paired path requires either 40 ms/gain 100 or 60 ms/gain 200. Applying 60 ms at the existing gain brought the live settings into the validated range. Preparation now checks this profile immediately and reports the observed exposure and gain on a mismatch.

The reviewed six-move route ran at X 29.6819 mm, Y 28.5332 mm and Z 635.85 µm. It used ±0.10, ±0.20 and ±0.30 µm excursions and returned to 635.85 µm. It ran one timed pair and one settled reference pair at each target. Every score difference was within 2%. The maximum was 1.753%. The timed block averaged 478.6 ms per height including its boundary checks, above the 300 ms budget. Without block boundary checks, the median height was 398.3 ms and p95 was 406.9 ms.

| Measurement | Result |
| --- | ---: |
| Stationary Nikon Z getter, median | 91.3 ms |
| Stationary member name lookup, median | 0.00585 ms |
| Nikon relative command during the timed block, median | 186.8 ms |
| Nikon getters during the timed block, median | 94.1 ms |
| Camera frame wait during the timed block, median | 103.0 ms |
| Stationary full-frame camera delivery | 14.90 fps, 0 skipped or disordered frames |

The first frame reached the mapper in 317.1 ms at the median (315.7 to 332.0 ms). Command to in-range confirmation took 282.5 ms and the first-to-second interval took 66.4 ms at the median.

White balance was held at the camera's starting settings. The SDK metadata gave R 272, G 100 and B 174 both before and after the exposure change. Yesterday's original grid recorded R 323, G 100 and B 78. Treat the color data as separate sessions. The one-push command uses the current field to compute the white balance. Use it on a neutral reference once at the start of a color series if rebalancing is needed.

Local run: `C:\src\flakefinder\pair_session_20261124_132542_699`. It contains the stationary camera and COM logs, verified recipe, approved route, timed scores and the settled reference scores.

