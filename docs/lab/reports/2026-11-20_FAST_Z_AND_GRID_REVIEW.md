# Physical Z timing and 3 × 3 grid review

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

20 November 2026, BOLOTIN18, Nikon DS-Fi3 RGB24 at 2880 × 2048, 60 ms manual exposure, gain 200, slot 4 at 50×. All timing trials started on grid site r002_c002 at X 43.5349 mm, Y 22.1230 mm and Z 625.40 µm. The stage returned to that position.

## Shorter physical Z cycles

Forward and reverse controls used 0.1 s dwell. The shorter cycles used the first Z read within 0.02 µm of target, then two frames from the continuous stream and a position recheck. At 0.2 and 0.3 µm, the existing pre-command Z read also verified the starting position, saving a duplicate read. Times include the pre-move checks, motion, frame delivery and post-capture position verification. Reference captures were outside the timed interval.

| Z step | 0.1 s control | Short cycle | Largest short-cycle fit change vs later reference |
| --- | ---: | ---: | ---: |
| 0.1 µm | 1.239 s | 0.926 s | 0.033 µm |
| 0.2 µm | 1.243 s | 0.837 s | 0.0093 µm |
| 0.3 µm | 1.304 s | 0.871 s | 0.0029 µm |

Both directions passed the production fit at every spacing. The camera delivered images during movement. At 0.3 µm the frame already buffered before the first in-range read sometimes differed by 7.57% in LoG from later frames. At 0.2 µm using that buffered frame shifted one reverse fit by 0.114 µm. The new path uses the first delivered frame after the in-range read. Exposure start and end were unavailable, so host arrival measurements cannot place the entire exposure after arrival.

The integrated scanner accepted r002_c002 with 0.2 µm fine steps in 30.30 s. The original visit took 86.01 s and included inter-site travel, 0.1 µm fine steps and the older frame wait. The new visit started centered and saved a verified full-size PNG. Its directional gap was 0.0037 µm. A single-frame trial took 27.25 s with a 0.416 µm directional gap. The fast recipe keeps two frames. The Nikon command and readbacks needed about 0.37 s per short move even during streaming.

The faster 50× recipe is `C:\src\flakefinder\map50_3x3_fast.json`. It keeps the original geometry and bounds. At 30.3 s per site, nine comparable visits would take about 4 min 33 s before XY travel and extra centering. Integrated performance was verified on one cross. The original nine-site run took 11 min 52 s.

## Original grid and provisional heights

The review exports all 770 scored frames, including the rejected sites. The original manifest and event log are preserved. The new site table gives original sample maxima, fit flags and both alternating 0.2 µm replays. All six verified forward peaks passed both replays within 0.023 µm of their original values.

| Site | Original maximum on rejected sweep | Provisional Z | Evidence |
| --- | ---: | ---: | --- |
| r000_c001 | 625.350 µm | 625.461 µm | Forward replay |
| r002_c000 | 625.000 µm | 624.948 µm | Forward and reverse replays, 0.024 µm apart |
| r002_c001 | 625.300 µm | 625.236 µm | Forward replay |

Two sites lack a reverse sweep, and all three lack the original verification PNG. The provisional heights are available for comparison and deciding any follow-up. The original accepted plane is preserved.

## Evidence

- Grid and new `products/focus_review` files are in `C:\src\flakefinder\grid_3x3_20261120_173100_844391\cross_map_scan_20261120_173109_690878_6cc2db`.
- Timing image crops and numerical analyses are in `C:\src\flakefinder\z_short_dwell_20261120_180436_833929`, `C:\src\flakefinder\z_short_02um_20261120_180726_916103` and `C:\src\flakefinder\z_short_03um_20261120_180928_652858`.
- Integrated tests are in `C:\src\flakefinder\fast_map_integration_20261120_181226_983882` and `C:\src\flakefinder\fast_map_one_frame_20261120_181359_813267`.
- The shared ZIP includes the original scores, grid review, faster recipe and numerical timing evidence. Shared grid review archive (historical path `results/calibration/2026-11-20_50x_grid_review.zip`)
