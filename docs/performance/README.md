# Current acquisition performance

**The qualified 50× short-move path acquires two RGB frames per height at a measured median of about 0.40 s with 60 ms exposure and gain code 200.** The within-block interval, a complete focus stack and an XY raster are different measurements.

| Physical test on BOLOTIN18 | Measured result | Scope |
|---|---|---|
| 27 November, matched 50× fast and stationary pairs | Fast pairs took **401 ms median** and **464 ms p95** within blocks. Complete fast and stationary stacks took **15.51 s** and **43.16 s**, respectively. Fitted peaks agreed within **0.031 µm**. | Same route, 60 ms exposure and gain 200. The deliberate single-frame run reached 334 ms median within blocks and used a different frame policy. [Session handoff](../lab/reports/2026-11-27_SESSION_HANDOFF.md#friday-stack-timing-and-exposure-follow-up) |
| 30 November, 50× Cross A recovery | Median matched intervals were **404 ms** fast and **2.275 s** stationary. Fitted peaks differed by 0.029 µm forward and 0.036 µm reverse. | The stationary journal ended early after a file replacement error. The comparison uses shared positions. [Recovery report](../lab/reports/2026-11-30_CROSS_A_STACK_RECOVERY.md) |
| 4 December, focused 50× reference | **401 ms** median between completed pairs across 41 heights and 82 frames. The accepted upward fit was **626.71 µm**. | Linear scene, 60 ms exposure, gain 200 and 0.20 µm steps. The upward-only acquisition provides no reverse fit. See `linear50-reference-fast-stack-160819351/stack.json` in the preserved session. [Scientific evidence](../scientific_evidence.md#camera-response-focus-and-spectral-contrast) |

## Why the current path uses pairs

The fast policy keeps a camera stream open, uses recent Z feedback, checks that the move reached its target and acquires two ordered frames. It groups up to six short moves between controller and XY checks. The operator stack averages the corresponding pixels before scoring, saves one averaged crop per height and records both camera frame identifiers. Tests on the microscope support the bounded path and the separate conservative verification when a workflow requires it. Host-observed position and frame timestamps do not establish when every sensor row integrated light. [Frame selection and limits](../../flakefinder/workflows/recover_scan.py) · [Focus stack implementation](../../flakefinder/workflows/focus_experiment.py)

The implemented short-move profile uses at most **0.30 µm** per fast step, a 50× objective and a continuous full-frame RGB24 stream in manual exposure with trigger off, recorded shutter delay 22,933 µs, and either 40 ms/gain 100 or 60 ms/gain 200. The figures above apply to the measured runs. Inspect `sweep_frame_selection` and `sweep_selection_reason` in `stack.json` to see which policy actually ran. Use `ff.cmd stack --help` for the mounting-checked fast stack. An incompatible setup stops before Z motion. [Boundaries and focus](../operation.md#boundaries-and-focus)

## Raster and archive timing

The 4 December 20× fixed-height pilot recorded 12 tiles and 24 frames in each run. Its two `run.json` files report median tile times of **1.12 s** for direct TIFF capture and **1.19 s** with background PNG archival. The background run reports an additional **4.49 s** archive closeout and 24 verified PNGs. This is a single sequence per policy. The raster remained at fixed Z, and registration yielded zero locked test pairs. Use these numbers to describe that local workload. [Raster evidence](../scientific_evidence.md#independent-replay-of-the-final-acquisition-sequence)

The lab disk and host determine live capture, encoding and closeout times. Hematite holds the larger archive and runs the heavier analysis on copied data. Any CPU or filesystem benchmark on Hematite describes that host. [Workstation storage](../operation.md#storage-by-workstation)
