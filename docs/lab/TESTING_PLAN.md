# Proposed small testing plan

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

This historical plan has been superseded for the next lab session by the
[50× sample-wide focus-surface validation](SAMPLE_SURFACE_PLAN.md).

**Subsequent implementation:** at the user's request to proceed to useful Z-stacks,
[FOCUS_STACK_WALKTHROUGH.md](FOCUS_STACK_WALKTHROUGH.md) now documents
an independently runnable compact forward/reverse experiment. The proposal below
is retained as the audit-time plan; the new workflow has offline tests but no
physical-microscope validation yet. It bypasses the older single-scale NikonZ
adapter rather than changing existing microscope-control code.

17 November 2026. **Proposal only: no new runner or hardware implementation has been added.** The test IDs below are experiment names, not executable commands. Do not try to invoke them as CLI subcommands. The requested next step is review of these priorities before implementation.

Use existing working NikonFocus movement/readback behavior as the baseline. Do not start by trying every COM route, reinstalling drivers, changing limits or running an entire calibration grid. Preserve the already successful camera/XY observations in [TESTING_REVIEW.md](TESTING_REVIEW.md).

## Priority and independence

| Priority | Experiment | Approximate duration | New question |
|---|---|---:|---|
| 1 | Z1 — small bidirectional Z behavior | 1–2 min | Can the known working route reproducibly move and return, with consistent XYZ readback? |
| 1 | C1 — independent camera stream and reopen | 20 s first, then 60 s if clean | Does streaming survive beyond the previous failure window with minimal observer overhead? |
| 2 | S1 — software-state comparison | Two short read-only sessions | Is Z availability associated with a specific Nikon software state? Only needed if access remains intermittent |
| 2 | F1 — one real cross, small focus sweep | A few minutes | Can measured heights be associated with settled, usable images and a repeatable focus peak? |

Each experiment starts its own run directory and verifies its own prerequisites. Z1 does not require a camera; C1 does not require Z or XY; S1 does not require camera acquisition. F1 genuinely requires usable Z and camera behavior, but must check these directly rather than depend on a prior test's output files. Stop after the needed evidence has been obtained.

These are the core experiments. Storage comparison, serial equality, multiple successful COM construction routes, save-all performance and RAM-burst export do not need routine repetition. A longer reliability qualification is a deliberate extension of C1 once short experiments are stable, not the default start of every visit.

## Z1 — existing route, bidirectional step and return

**Question:** Does the already working function sequence reproducibly produce the requested displacement in Z readback, return to baseline and leave XY readbacks unchanged?

**Prerequisites:** Use the exact Python interpreter, imports and Nikon software state that worked. The user confirmed passing `1` and then `-1`; identify the exact function called before reproducing it. NikonFocus.MoveZRelative multiplies these arguments by 20 internally; a direct COM call does not use that wrapper. Do not substitute guessed raw arguments. The operator must approve a local ±1 µm excursion with clearance in both directions and have the known physical stop available. Do not infer clearance from historical global limits.

**Minimal procedure:** Record initial XYZ, objective, active Nikon applications, readback unit and command function. At rest take three readings. Execute the known +1 µm command; timestamp command start/return and poll position at a modest rate until stable or a short deadline. Record XY before and after. Execute the known −1 µm return only if readback is trustworthy and clearance remains valid. Repeat the pair three times. Record elapsed timing with a high-resolution monotonic timer. Do not call the newer NikonZ conversion wrapper for this baseline.

**Expected observation:** A sequence like the reported 78.15 → 79.15 → 78.15 µm, with unchanged XY to observed readback resolution. Report signed displacement error `read_after − read_before − commanded_delta`, return error, range across repeats and time to stable readback. Do not call any of these independent physical-position accuracy.

**Success criterion:** All six displacements have the correct sign and agree with ±1 µm within a declared readback criterion; all three returns meet that criterion; XY drift stays within its measured stationary range. Establish the readback quantization and idle jitter first, then declare the tolerance before moving. A provisional criterion of one observed increment plus the stationary range is a readback-consistency criterion, not a manufacturer accuracy specification. If resolution/tolerance is unknown, report measured errors without claiming an accuracy pass.

**Failure interpretation:** Import/COM failure is a prerequisite failure for that state; command rejection is an API-operation failure; no change or wrong scale is a command/readback mismatch; readback oscillation/timeout is failure to establish completion. None alone proves a mechanically defective stage. Record exactly which step failed rather than repeating broad diagnostics.

**Safety:** No homing, origin reset, velocity/limit change, large absolute move or XY command. Stop on unexpected motion/readback and use the known operator stop if necessary. Do not issue a blind automatic return after an ambiguous error. Snapshot start/end coordinates and explicitly record “return not verified” if interrupted.

**Evidence:** One summary, one small CSV of command/readback timestamps and coordinates, one first distinct error if needed. No images. Add an independent optical/displacement reference in a later metrology experiment if absolute physical accuracy matters.

## C1 — minimal streaming, controlled crash comparison and reopen

**Question:** Can the existing physical DS-Fi3 acquisition path stream reliably and reopen, independently of stage control and heavy diagnostics?

**Prerequisites:** No motion code. Close the visible camera consumer and record the actual state; process-name lists alone do not prove camera ownership. Use manual exposure, fixed illumination and a static specimen. Record exposure/gain/format, DLL/source hashes and Python/package versions. Preserve a short native-crash trace facility, but separate it from periodic 30 s stack dumps.

**Minimal procedure:** A future small approved change should reuse the acquisition implementation, with counters/timing in memory, no periodic traceback timer, no per-frame disk writes and no autofocus metric initially. Run 20 s, close cleanly, reopen for 5 s. If clean, run 60 s under the same settings to cross the observed ~30 s failure window. Report acquired count, identity gaps, latency percentiles, maximum frame wait, SDK errors and termination status. Use bounded memory; retain at most one optional representative original image in scratch.

**Expected observation:** At settings comparable to the new 40 ms exposure runs, roughly 15 fps is a reference observation, not a mandatory exact rate. The critical result is delivery of fresh identities through the requested interval and successful shutdown/reopen.

**Success criterion:** Requested interval completed, no fatal crash/timeout, bounded RSS, no silently swallowed SDK errors, then successful fresh acquisition after reopen. Record gaps separately; latest-frame acquisition does not promise every physical exposure. A 60 s pass is evidence for that duration only. Follow with one 3–5 minute confirmation if intended experiments require uninterrupted operation for that long.

**Failure interpretation:** Preserve child exit code and last progress even when no worker result exists. Distinguish SDK return -10 from a native access violation. If the minimal path passes but the old instrumented path fails, add back one factor at a time: ROI metric, logging destination, then periodic trace instrumentation in a read-only comparison. Association is evidence for narrowing the cause, not proof of a defective component. Compare exposure conditions separately; the 87.1 ms viewer and 40 ms soak were not matched experiments.

**Safety:** No motion or camera setting changes during acquisition. After failure, try one documented close/reopen in a fresh process and record its result. Do not use endless retries, automatic power cycling or process killing that could affect microscope control. If ownership is uncertain, stop before any joint motion/camera experiment.

**Evidence:** One summary plus compact timing/error records; optional image only. A parent should write a clear termination summary after a native crash. This is a small reliability experiment, not another multi-phase suite.

## S1 — resolve software-state dependence only when necessary

**Question:** Does the same known read path fail or succeed when a specific Nikon application/connection state changes?

**Prerequisites:** Camera acquisition closed; no movement. The user confirmed opening NIS or changing its microscope connection between the failed and successful watches. Record which action was taken and the resulting state; the reply did not distinguish these alternatives. This makes startup-state testing a targeted follow-up, but does not yet establish that NIS must remain running. Do not assume `nisf.exe` in one process list establishes the cause of recovery.

**Minimal procedure:** In the working state, use the same known route to read mounted status and Z three times. Record device identity/simulator flag and software state once. After one explicit operator-controlled state change, repeat the same reads. If the first state fails, stop after at most two additional attempts and summarize the distinct exception. Restore the original state by operator action and repeat once if appropriate. Do not add GetActiveObject as a mandatory requirement.

**Expected observation:** Either reproducible access in both states or a reproducible state-associated failure. An unchanged stationary coordinate alone cannot establish live tracking. Z1 supplies the movement-based evidence separately.

**Success criterion:** A documented minimal working startup/read sequence can be repeated, with the state transition and outcomes captured. If outcomes differ without reproducibility, classify the cause as unresolved rather than claiming dependence.

**Failure interpretation:** “No available instruments” is a session-level availability failure. `GetActiveObject` failure, if inspected optionally, means that route is unavailable. An actual native crash remains a separate execution failure. Stop collecting identical full tracebacks.

**Safety:** No controller initialization/reset, driver changes or automated application switching. Do not infer permission for simultaneous NIS camera access and DSCam streaming from a successful Z read. The experiment changes application state only under operator supervision.

**Evidence:** Short before/after table, exact interpreter/function used, first distinct error and repeat count. No images.

## F1 — one cross, settled image association and focus curve

**Question:** Can one fixed cross produce a reproducible focus maximum at measured Z, with images collected after movement settles?

**Prerequisites:** Stable short acquisition and known bidirectional Z behavior; a reviewed distinction between movement-command units and position-readback units. The existing automated NikonZ wrapper must not be used unchanged given its single-factor assumption. Choose one objective and one operator-approved, narrow Z interval around visible focus. Confirm the cross ROI and fixed exposure are not materially clipped for the intended metric. No XY movement is needed.

**Minimal procedure:** At each of 5–9 safe heights, move using the verified route, record requested/readback values and command timing, then allow/read a stable position. Record several consecutive ROI images and sharpness values at each position so transient changes can be distinguished from stationary variation. Use one common host monotonic timeline; do not subtract SDK timestamps from host timestamps until their relationship is established. Sweep forward and back once. Keep the original-pixel ROI from each measured height, with full-frame ROI coordinates and metadata; save one final full image losslessly if desired. Select one simple baseline metric and the user's second-Gaussian-derivative metric for offline comparison with fixed sigma/ROI/exposure.

**Expected observation:** A bracketed focus peak; forward/reverse sweeps give nearby peak heights. Consecutive measurements after a conservative delay reach a plateau. A stable drive coordinate alone does not prove optical settling, and distinct frame counters alone do not prove exposure began after the move.

**Success criterion:** Actual heights remain within the approved interval; each selected image has a logged association with a completed move and conservative settling interval; an interior peak is bracketed on both sides; repeated-height variation and direction-dependent peak difference are reported. Declare acceptable focus-height repeatability for the intended task before claiming calibration accuracy. If the requested precision has not been set, report the measured repeatability rather than inventing a pass threshold.

**Failure interpretation:** Boundary peak means insufficient bracketing; flat/noisy curve may reflect ROI, clipping, noise or metric choice; direction dependence may indicate backlash/settling or drift; wrong height association is a synchronization problem. Separate these from API exceptions. A sharpness maximum is not yet a calibrated surface plane.

**Safety:** No objective switching or stage translation during this experiment, no unbounded search, no return move after an uncertain command. Stop if the camera fails rather than continuing to change Z without observations.

**Evidence:** One compact ROI stack and CSV with objective, timestamps, command/readback units, ROI coordinates, exposure and metric parameters; one plot and summary. RGB8 256×256 ROI data uses about 0.20 MB per image before compression, compared with 17.7 MB per full frame. Preserve full frames only where later full-field analysis requires them. Lossless PNG can preserve RGB8 pixels; separate JSON must retain metadata.

## Output conventions proposed for all four experiments

```text
results/hardware_checks/<timestamp-with-fraction>_<test-id>_<short-unique-id>/
    SUMMARY.md
    run.json
    measurements.csv       # only if measurements were taken
    errors.jsonl           # only distinct errors and counts
    attachments/           # deliberately selected evidence only

<configured-local-scratch>/<same-run-id>/
    images/                # optional full frames / temporary data
```

Code and small reports belong in the repository. A scratch argument or environment setting selects local storage; OS temp is a fallback, not a hardcoded C: username path. Print the resolved report and scratch destinations before starting. If the repository is a network share, buffer the small measurement rows or periodically flush them in batches rather than opening a network log for every getter.

Generate unique IDs and atomically create a new directory. Reject collisions without overwriting. Do not require users to rename `_02` manually. Partial runs remain identifiable as incomplete. Do not silently delete scratch data or overwrite old measurements; select useful evidence for export, verify the export, and perform any cleanup only as an explicit separate action. No `.gitignore` change is proposed: the user's choice to include results remains intact.

Every summary should begin with: question; observed result; evidence category; what remains unknown; next action. Include start/end hardware state, source/interpreter versions, duration, relevant tolerance and physical versus reported units. One failure detail belongs in the error file, not hundreds of duplicate tracebacks on the console. Store a small source snapshot/hash of the actual working modules, including NikonFocus/TangoStage when used. Keep long debug dumps optional.

## Proposed changes after review

First correct the readback/command unit contract and its mock test; make optional route failures non-fatal; provide a small independently runnable experiment per question; move image imports out of Z-only checks; use high-resolution timing; stop repeated identical getter failures; and replace unconditional periodic stack dumps with correctly labeled optional diagnostics and durable parent crash summaries. Preserve existing source/results until these changes are reviewed. This document implements none of them.
