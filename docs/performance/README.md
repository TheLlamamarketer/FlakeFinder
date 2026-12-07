# Current acquisition performance

**The qualified 50× short-move path acquires two RGB frames per height at a measured median of about 0.40 s with 60 ms exposure and gain code 200.** The within-block interval, a complete focus stack and an XY raster are different measurements.

| Physical test on BOLOTIN18 | Measured result | Scope |
|---|---|---|
| 27 November, matched 50× cross | **401 ms median** and **464 ms p95** within acquisition blocks. The complete stack took **15.51 s**. | 60 ms exposure and gain 200. [Session handoff](../lab/reports/2026-11-27_SESSION_HANDOFF.md#friday-stack-timing-and-exposure-follow-up) |
| 4 December, focused 50× reference | **401 ms** median between completed pairs across 41 heights and 82 frames. The accepted upward fit was **626.71 µm**. | Linear scene, 60 ms exposure, gain 200 and 0.20 µm steps. [Scientific evidence](../scientific_evidence.md#camera-response-focus-and-spectral-contrast) |
| 7 December, 50× cross | **400.5 ms** median per height with two frames and two accepted focus fits. A pair-averaged run measured **400.6 ms** per height. | At the larger aperture the original window ended at the focus boundary. The approved extension bracketed the peak. [Session review](../lab/reports/2026-12-07_OFFLINE_REVIEW.md) |

## Standard acquisition

The stack keeps the stream open and uses recent Z feedback and ordered frame pairs when the delivered profile qualifies. It checks XY and controller state at block boundaries. The standard paired stack scores and stores the pixel average and records both camera frame identifiers.

The measured profile uses a 50× objective, steps up to **0.30 µm**, full-frame RGB24, manual exposure, trigger off, recorded shutter delay 22,933 µs, and either 40 ms/gain 100 or 60 ms/gain 200. The same command uses the appropriate settling and camera checks elsewhere. The journal records this decision in `sweep_frame_selection` and `sweep_selection_reason`. [Operating procedure](../operation.md#boundaries-and-focus)

## Raster and archive timing

The 4 December 20× fixed-height pilot recorded 12 tiles and 24 frames in each run. Its two `run.json` files report median tile times of **1.12 s** for direct TIFF capture and **1.19 s** with background PNG archival. The background run reports an additional **4.49 s** archive closeout and 24 verified PNGs. This is a single sequence per policy. The raster remained at fixed Z, and registration yielded zero locked test pairs. Use these numbers to describe that local workload. [Raster evidence](../scientific_evidence.md#independent-replay-of-the-final-acquisition-sequence)

The lab disk and host determine live capture, encoding and closeout times. Hematite holds the larger archive and runs the heavier analysis on copied data. Any CPU or filesystem benchmark on Hematite describes that host. [Workstation storage](../operation.md#storage-by-workstation)
