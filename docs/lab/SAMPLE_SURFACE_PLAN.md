# Next lab session · 50× sample-wide focus prediction

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Historical 24 November draft for the original four-corner protocol. The [Friday lab plan](FRIDAY_LAB_PLAN.md#3-sparse-sample-wide-50-surface-and-reference-drift--48-min) uses a new sparse design with independent holdouts and interleaved time references.

## Question and smallest useful run

Can a focus plane measured from a few anchors predict sharp images across the remounted specimen? The November 20 corner fit used only three accepted corner heights. Its center was 0.310 µm below prediction. Bottom-left had a score still rising at 620.200 µm, its lower sweep boundary. The old estimate of 617.394 µm is historical evidence of a missed bracket. It does not supply a seed, a motion target or clearance for the remount. [Original outer-plane check](reports/2026-11-20_SAMPLE_WIDE_PLANE.md)

Use **ten visits at eight physical crosses**. The three center visits are spaced across the whole run. They give two reference-return differences without a separate timing or four-sweep experiment.

| Order | Cross | Purpose |
| ---: | --- | --- |
| 1 | Center | First reference height |
| 2–4 | Top-left, top-right, bottom-right | Fresh anchors for the frozen three-corner plane |
| 5 | Bottom-left | Resolve the missing bracket, test the three-corner prediction, then freeze the four-corner plane |
| 6 | Center | Repeat reference and test both frozen predictions |
| 7 | Near midpoint of top edge | New held-out cross about one to three rows inside the corner footprint |
| 8 | Right-side interior | New held-out cross around 70–80% of the width and near mid-height |
| 9 | Near midpoint of bottom edge | New held-out cross about one to three rows inside the corner footprint |
| 10 | Center | Final reference and final position |

Use 50× slot 4, DS-Fi3 RGB24 at 2880 × 2048, manual exposure 60 ms, gain code 200 and trigger off. Keep illumination and camera settings fixed. The baseline is grayscale LoG σ=1, two frames per height, an 11-height coarse search over ±1.5 µm at 0.3 µm spacing, and forward/reverse ±0.8 µm fine sweeps at 0.2 µm spacing. The standard return verification is from increasing Z. At bottom-left, start from a **fresh visual focus estimate on that corner** and use the previously exercised outer profile, ±3.0 µm at 0.6 µm spacing, before the same fine verification. The established mapper may shift a single boundary coarse search within the approved interval. A second boundary, unbracketed fit or tracking rejection leaves that height unresolved. If the very first taught bottom-left frame is too blurred to identify the cross, obtain a visually centered seed before launching.

Fit the three-corner plane to fresh measured X, Y and focus Z for the same three corner labels as before. Hold bottom-left out of that fit, then fit all four corners only if bottom-left verifies. Keep both planes fixed. Compute each holdout prediction before its focus visit and use the independently taught visual Z seed for the measurement. Use no held-out height to update either plane.

At each held-out site, save two RGB crops at the independently verified height and two at each predicted height. Match the final upward approach from 0.2 µm below for the focused and predicted pairs, with the full capture wait. If any target snaps to a Z tick already measured this way, share the image pair and preserve each unsnapped prediction. Score the same centered 512 × 512 pixels at every height. Report grayscale LoG and Tenengrad ratios, raw images and actual image Z. An image can be usable even when a fitted Z is displaced, so keep height error and image loss as separate results. The RGB crop pairs, full focused verification images, and RGB intermediate crops allow offline channel comparisons for every captured Z; a channel endpoint remains a coverage limit.

## Envelope worksheet for operator review

1. Confirm BOLOTIN18, the Tango identity and units, Nikon slot, exclusive control, and the stop/abort controls. Reinstall the specimen and verify objective clearance. The historical stage bounds and pose are reference data for the previous mounting.
2. Record a fresh mounting ID, centered observation, and approximate **visually focused Z at each of the eight crosses**. Use the established viewer or snapshot/observe route and saved images to confirm identity. Record A and two immediate neighbors for pitch and orientation, and save a fresh centered template. Verify the signed pixel-to-stage mapping on this setup before relying on centering. A chip rotation changes the taught lattice vectors. It need not change the camera-to-stage translation mapping when the camera and stage axes are unchanged.
3. Record the actual starting center XY and Z at the instrument immediately before capture. If the stage's R readback is available and verified, record it as `stage_rotation_deg`. The run keeps that angle. Aligning the crosses by rotation is optional for manual navigation. The mapper can use skewed lattice vectors. Leave the specimen at the taught orientation unless the operator separately approves the rotary path and clearance. If it rotates, reteach before capture.
4. Fill the actual **`xy_bounds_mm = [[xmin,xmax],[ymin,ymax]]`** and **`z_bounds_um = [low,high]`** only after inspecting sample clearance. Review X-first, Y-second waypoints and the small centering corrections. This runner can translate at the Z left by the preceding site, including a predicted-photo height. Approve clearance for the entire stated XY rectangle throughout its stated Z interval, including the initial pose, coarse and fine endpoints, potential one-window shifts, and approaches from 0.2 µm below a predicted height. If that volume is unsafe anywhere, stop at planning and use a separately reviewed clearance strategy.
5. Run the offline preview. Check each physical cross, waypoint, initial Z range and fresh starting pose. The initial coarse window at every named site must fit in the approved bounds. Conditional moves remain bounded at execution. An out-of-bounds prediction is reported and its quality pair is omitted. **No capture before explicit approval of this actual plan.** Stop on unexpected motion, loss of position feedback, controller or camera mismatch, or loss of cross identity after centering. Failed motion commands are never retried.

## Commands and evidence

From the repository root, initialize the editable plan once in local lab storage. Set the path to a fresh session name and copy the newly taught values into it. The ordinary mapper commands in the walkthrough can be used to teach the template and verify the signed matrix.

```powershell
$plan = 'C:\src\flakefinder\surface_2026-11-24.json'
python -m flakefinder.workflows.sample_surface init $plan
python -m flakefinder.workflows.sample_surface plan $plan
```

After review and explicit instrument-side approval, use the same file:

```powershell
python -m flakefinder.workflows.sample_surface capture $plan --approve-motion
```

The printed local run directory holds `run.json`, `events.jsonl`, the full verified focus PNGs, paired RGB crops, and the archived per-height RGB crops and measured Z. Intermediate crops are copied in RAM and written after movement to keep disk encoding out of the sweep. Allow disk space for the raw data and time for export. A native process crash can lose buffered crops; the flushed score and motion records remain the first recovery source. Regenerate the summary from any existing run with `python -m flakefinder.workflows.sample_surface report RUN_DIRECTORY`. It creates a new analysis subfolder.

To compare RGB curves later, pass the run's `cross_crops.json` to
`python -m flakefinder.analysis.autofocus_benchmark --map-crops CROP_MANIFEST --output NEW_REPLAY_DIRECTORY`.

## Decision rule proposed for approval

- Require a bracketed bottom-left and all four corners verified, with a forward/reverse gap of at most **0.20 µm** for a training or validation height. Allow the production 80% return verification as its optical acceptance check and keep the raw score. A failed bracket calls for checking the new seed or reviewing another safe interval. It supplies no fitted corner height.
- Keep the **sampled Z maximum**, local fitted peak and fit sigma, direction gap, actual image Z, and center-return heights as separate fields. Fit sigma measures sensitivity of the local score fit and sampling. Direction gap and center-return span measure two forms of repeatability. Neither establishes traceable physical focus accuracy or absolute sample thickness.
- Use provisional thresholds of **absolute Z miss ≤0.40 µm** and **predicted image LoG ≥90% of the focused image LoG**. The latter is tied to the cross curves with roughly 1.1 µm full width at 90% of peak. Inspect the paired images and the secondary Tenengrad ratios. A visibly worse image needs review even if one numerical metric passes. The sample-wide result refers to these crosses and the chosen image criterion.
- Require all three center references and a span of at most **0.20 µm** to make a clean static-plane decision. A trend with elapsed time is evidence of changing reference height. A jump may arise from drift, focus noise, repositioning, or another change. Three visits are enough to detect a large reference shift, with limited ability to separate its causes. Report raw holdout errors without absorbing that shift into the fitted plane.
- **All four held-out sites pass with stable reference.** Use a four-corner plane as the starting model for this mounting and tested region. **Stable reference plus spatially consistent misses.** Add a small set of measured anchors around the misses and validate any interpolation against new held-out sites. **Missing brackets, unsafe predicted positions, shifting reference, or inconsistent image pairs.** Treat the spatial comparison as unresolved and address the specific failure first. Four holdouts can expose a bad plane, but cannot validate an interpolation model fitted to those same points.

## Time budget and why the waits exist

A normal successful visit has **11 coarse + 9 forward fine + 9 reverse fine = 29 scored heights**, with **58 sweep frames plus a verification frame**. A shifted coarse search adds up to 11 heights. The previous integrated fast grid took **307 s for nine visits**, about **34 s/site**. The older outer-plane run took **211 s for five visits**, about **42 s/site**. For ten supervised visits, reference and prediction image pairs, and longer sample-wide travel, budget **about 7–10 min of acquisition after teaching and review**, plus RGB export. This is an estimate, not a stopwatch prediction for the new mounting.

| Recorded component | Typical time | What it buys |
| --- | ---: | --- |
| Sensor exposure / frame cadence | 60 / 67 ms | Photons accumulate during exposure. The next host-delivered frame arrives only on a camera publication. Host arrival can lag sensor exposure. |
| Nikon position read | 93 ms | Confirms the current focus drive height. The returned value is not a continuous time trace of motion. |
| Relative command interval | 185 ms | Observed between the initial read and first settling read. It includes command/interface time and any movement or response within that interval. The records cannot partition it into motor travel and software latency. |
| Fast short move to the first in-range read | 372 ms | Confirms the new Z is within 0.02 µm. The pre-command Nikon read doubles as the expected-start check. |
| Two streamed frames and shared position check after that read | 329 ms | Waits for new frames and verifies XY, objective and Z after exposure delivery. The second frame publication accounts for about 66 ms. This batch timing already includes both frame waits. |
| Standard settled Z move | 485–495 ms | Uses the normal stable-readback dwell. The nominal 0.10 s dwell can cost an extra poll, so changing a dwell knob does not translate directly to wall time. |
| Conservative fresh-frame capture and readback | 657–664 ms | Waits for one frame, waits `2 × 60 ms + 22.933 ms ≈ 143 ms`, then waits for four further publications in the live-preview path. This is a freshness margin against old or in-flight frames, plus position checks. |
| Optical work and storage | about 11 ms per scored frame, 0.88 s per full verification PNG | Cross tracking and LoG cost far less than the motion and readback cycle. PNG compression and bulk export are separate costs. |

The times in the table describe overlapping or nested events. In particular, the Nikon getter and command are inside the measured move segment, and the second-frame wait is inside the paired-frame segment. A typical logged short move and frame pair account for about **0.70 s** together. The dedicated 0.2 µm timing experiment measured the full short cycle at **0.837 s median**, versus **1.243 s** for its control. The cycle also includes pre-command checks and overhead. The camera can deliver 15 images/s throughout; most of those images are gathered while the stage is moving, settling or being checked. [Fast-grid audit](../../results/calibration/2026-11-20_session/README.md#how-much-faster-acquisition-was) · [Paired timing trials](reports/2026-11-20_FAST_Z_AND_GRID_REVIEW.md)

**What is essential and what is a policy.** The controller needs time to accept movement and return trustworthy position. Useful frames must correspond to the intended Z and still identify the same cross. At least one image from the desired height must be exposed and delivered. Polling intervals, the number of position reads and discarded frames, and disk timing are implementation choices. The shorter path already removes one redundant read and most of the conservative frame wait for eligible tiny moves. Changing XY settle from 0.2 to 0.1 s saved only about 0.68 s summed over the three-visit pilot's XY intervals. Changing Z settle from 0.1 to 0.05 s did not speed up its pilot, consistent with the position-read cadence quantizing when the dwell can be confirmed.

**Why the remaining waits still mean something.** A camera frame published just before the first in-range read can come from the previous height. In the paired timing data this changed one reverse fit by 0.114 µm. A frame delivered after the read is still a host-time event, and some of its exposure can have preceded that read. Two frames and a final position check helped on the tested settings, with the 0.2 µm short-cycle fit changing by at most 0.0093 µm relative to late reference frames. That evidence covers the tested cross and motion regime. It does not establish the same behavior during a longer move or with exposure settings changed. The plan keeps the full fresh-frame wait for verification and predicted-image quality pairs.

**Where to save time with the least ambiguity.** A validated plane would let most sites bypass coarse and bidirectional fine sweeps, which removes entire Z cycles. A 0.4 µm fine grid and coarser Z hypotheses deserve a later paired acquisition comparison. Replay alone tests the samples and fit, not the different motion cadence. Pixel-average the two existing frames offline before adding a third. Reordering image export can keep disk time out of movement. Continuous Z, fewer readbacks, and shorter freshness rules change how image Z is assigned and need their own reference comparison.

## Questions held for follow-up

- **LoG σ=2.** It was more noise-tolerant in replay and shifted fitted clean peaks by about **+0.16 µm** versus σ=1 on the same frames. A default change would shift the focus-height reference and make spatial-model errors harder to interpret. Compare both on this session's archived RGB crops offline. Keep σ=1 for acquisition and the plane decision.
- **Two versus three frames.** Averaging the two captured pixels cost no additional exposure in the archived replay. It lowered the median two-group peak gap from **0.071 to 0.018 µm** on one settled cross. A third brought it to **0.015 µm** and would add about **67 ms per height** in a continuous 15 fps stream. The differences across visits can also come from approach direction, Z positioning, drift, exposure timing, or a broad peak. The center repeats test for a gross time-dependent change; they do not establish a full noise model. Separate single-frame and averaged scores on the saved repeats first.
- **Fit rejection.** A sampled maximum at an endpoint means coverage is unresolved. For a shallow interior peak, compare repeat-score scatter, the bracket, and agreement between three-, five- and seven-point fits. The older rejected sweeps included vertices just outside the accepted bracket, by **0.003–0.011 µm**. A wider fit can help if its samples actually support a concave peak and the resulting position verifies on return. Record the alternate result offline and retain both flags. Do not allow alternate fits into the live plane during this run.
- **RGB.** Keep original RGB for each sampled Z and the predicted/focused pairs. The baseline ±0.8 µm fine window is expected to miss some channel peaks. Record the endpoint and which side is still rising. If the surface experiment succeeds, run a separate approved broad RGB test on one cross or neutral edge, starting around **8 µm total** with a **0.4 µm** search and **0.1–0.2 µm** brackets around the channel peaks. This will help decide whether a channel-specific criterion benefits weak flake edges.
