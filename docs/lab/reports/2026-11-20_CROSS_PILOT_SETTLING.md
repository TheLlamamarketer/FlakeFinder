# First supervised cross pilot and Z settling comparison

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

On 20 November 2026, BOLOTIN18 ran two supervised 50x A-B-A pilots against
the taught 2 x 2 patch. Grid pitches were 200.2 um across columns and 200.9
um down rows. The operator approved X 43.69 to 43.97 mm, Y 21.68 to 21.95 mm
and Z 620 to 630 um. The baseline started at centered A, Z 624.00 um. The
repeat started at the baseline's returned A, Z 625.05 um. Both used live
preview, 60 ms manual exposure, gain code 200, and XY settle 0.2 s.

| Result | Z settle 0.4 s | Z settle 0.1 s |
| --- | ---: | ---: |
| Accepted visits | 3/3 | 3/3 |
| Total run time | 290.27 s | 249.02 s |
| Median Z move through settle | 0.816 s | 0.491 s |
| p95 Z move through settle | 0.843 s | 0.510 s |
| Median site time | 96.59 s | 81.96 s |
| A return fitted height difference | 0.0228 um | 0.0271 um |
| A return XY separation | 0.705 um | 0.412 um |

The faster run saved 41.25 s (14.2%). Its forward fitted heights differed
from baseline by 0.0020 um at A, 0.0046 um at B, and 0.0063 um at returning
A. All six image verifications passed. The forward/reverse gap on returning
A was still 0.127 um at the shorter setting, above the 0.1 um fine step.
Both runs ended at A at 625.05 um. The local recipe now uses Z settle 0.1 s.
The results support this setting for the tested sample and objective.
Lower Z values and shorter XY settling remain untested in this pilot.

BOLOTIN18 outputs under C:/src/flakefinder:

- Baseline: cross_map_pilot_20261120_165755_922059_5410a4
- Shorter Z settle: cross_map_pilot_20261120_170337_186106_3d6997
- Initial observation and experiment record: map50_pilot_plan_20261120.json
- Selected settings: map50.json

## Shorter-settle follow-up

Two more supervised 50x A-B-A pilots used the same approved envelope,
template, preview, 60 ms manual exposure and gain code 200. Each test
changed one setting from the prior successful 0.1 s Z / 0.2 s XY pilot.
Both passed cross and final image verification at all three visits.

| Measurement | Reference 0.1 Z / 0.2 XY | 0.05 Z / 0.2 XY | 0.1 Z / 0.1 XY |
| --- | ---: | ---: | ---: |
| Total run, s | 249.02 | 257.12 | 242.70 |
| Median Z move and settle, s | 0.491 | 0.505 | 0.476 |
| Median XY move and settle, s | 0.238 | 0.230 | 0.145 |
| Sum of timed XY moves, s | 2.169 | 2.562 | 1.488 |
| A-return XY separation, um | 0.412 | 0.554 | 0.418 |
| A-return fitted Z difference, um | 0.027 | 0.049 | 0.013 |

The 0.05 s Z setting gave no speedup. The earlier stationary position
getter took 88 ms median, so both delays can require the same number of
readbacks. The 0.1 s XY setting saved 0.092 s per move at the median and
0.681 s over all recorded XY moves, despite one additional move. Other
timings varied, especially Z and fresh-frame readback, so the full
6.3 s difference in total time cannot be attributed to XY. The first
A fitted height rose by 0.131 um between the reference and final pilots,
so the sequential trial cannot separate that drift from timing effects.
The configured recipe remains at 0.1 s Z and 0.2 s XY. At this cadence,
shortening XY gives less than a second per three-visit pilot.

The final pilot ended at A, Z 625.20 um. All trials used the measured
A-B-A path inside the existing approved envelope.

Additional outputs under C:/src/flakefinder on BOLOTIN18:

- 0.05 s Z: cross_map_pilot_20261120_171135_601073_12a4ed
- 0.1 s XY: cross_map_pilot_20261120_171621_744536_163d23
