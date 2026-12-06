# Remaining hardware evidence gaps

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

30 November campaign preparation is tracked in [MONDAY_PREPARATION.md](MONDAY_PREPARATION.md). Fresh fixture clearance, actual Cross B and flake optical transfer, and real throughput for the matched faster raster remain supervised measurements. The lunch budget uses the exact pilot and its measured spread. Subsecond remains a performance objective.

26 November 2026. The active experiment sequence is in [FRIDAY_LAB_PLAN.md](FRIDAY_LAB_PLAN.md). The [evidence review](reports/2026-11-26_FRIDAY_EVIDENCE.md) separates report-derived results, acquired measurements and inferences.

## Demonstrated through 25 November

| Capability | Current evidence |
| --- | --- |
| Direct physical DS-Fi3 acquisition and lossless RGB | Native camera acquisition and saved image checks. Two ten-minute soaks completed after removing periodic traceback sampling. [Camera crash investigation](reports/2026-11-18_CAMERA_CRASH.md) |
| Nikon Z via installed IDispatch | Position returns µm. MoveRelative uses 20 counts/µm on BOLOTIN18. Readback and motion were exercised in bounded stacks and maps. [Two-frame bench](reports/2026-11-24_TWO_FRAME_LAB.md) |
| Two-frame capture | 478.6 ms per height with block checks. In the six-height check all score differences from settled reference pairs were below 2%. [Two-frame bench](reports/2026-11-24_TWO_FRAME_LAB.md) |
| XY/Z registration and local focus prediction | 81/81 accepted at 50×. Ten-anchor local plane returned 71/71 held-out scores ≥90%, median 99.9%. [25 November results](reports/2026-11-25_UNATTENDED_RESULTS.md) |
| Optically identified physical edges | Both X sides verified on the prior mount. Y remains unverified. [25 November results](reports/2026-11-25_UNATTENDED_RESULTS.md) |
| Preliminary objective exposure/focus | 50×, 20×, 10×, 5× single-site results. 5× brightness and broad peak remain open. [Objective visit](reports/2026-11-25_QUICK_OBJECTIVES.md), [5× follow-up](reports/2026-11-25_5X_FOLLOWUP.md) |

## Open evidence

| Question | Next evidence |
| --- | --- |
| Can wide-area predictions transfer through time and space? | Eight distributed anchors, five independent holdouts and five interleaved same-cross references. Compare causal Z and paired optical performance. |
| What portions of the new mounting are cleared for local Z, XY scan and transfer? | Physical lens/holder inspection, live LVSetup and installed readbacks, sign/geometry/uncertainty, separately approved bounds and recorded routes. |
| What is calibrated at all five objectives? | Same-cross A/AX/AY/A return, signed pixel matrix, fitted parfocal Z, parcentric XY, focus width, repeatability and delivered camera profile. Treat 100× clearance and calibration independently. |
| Is the camera profile stable after reopening? | Stationary fixed exposure/gain/WB repeat, neutral ROI/noise/clipping measures, and on-demand 5× brightness recheck. |
| Where are new mounting's physical boundaries? | Manually teach and optically confirm the four sides; two points per side if a full transform is needed. |
| How should blank SiO₂ be focused? | A same-plane optical reference and independent image check at a nearby unpatterned field. Record where texture-based metrics become uninformative. |
| Can camera coordinates drive a useful revisit? | Predicted-Z lower-power survey, deduplicated candidate coordinates and higher-power revisit with paired predicted/autofocus evidence. |
| Do other chips share an optical plane? | Optional separately validated A/B surfaces, geometric registration and A–B–A return via a cleared corridor. |
| What causes rare native SDK errors and the remaining timing floor? | Preserve faults and timing evidence. Revisit only if reproducible or necessary for the first real-sample workflow. |

On 27 November, the matched 50× continuous pair measured 401 ms median and 464 ms p95 inside blocks. The full run took 15.51 s versus 43.16 s for stationary pairs on the same route. The paired focus fits agreed within 0.031 µm. The current stack and revisit commands now have offline coverage for selecting the continuous path and actually collecting pairs. Timing on the updated revisit and headless map entry points remains a hardware check. Other objectives and camera profiles still require a matched validation before short moves use continuous acquisition. [Friday timing evidence](reports/2026-11-27_SESSION_HANDOFF.md#friday-stack-timing-and-exposure-follow-up)

The synthetic Friday dry run now hands actual saved outputs from objective teaching and stacks through sparse capture, surface analysis, survey acquisition, candidate revisit and presentation export. A separate synthetic camera run covers a 100-frame stability stream, reopen, a gain-change fault, and dark/flat references. Live instrument behavior and physical clearances remain to be checked on BOLOTIN18.
