# One sample | controller and overlap replay

[Overview with review crops](review.jpg) · [Registered unions](candidates.csv) · [Center fallback](center_baseline.csv) · [Field quality](fields.csv) · [Focus by metric](metric.csv) · [Ordered measurements](ordered.csv)

## Detection

The new single-sample replay consumed 620/620 December 2 fields with two original frames each and finished in 233.7 s including checkpoint writes and preview updates. At 34 sites the background estimator lacked support. All source pairs decoded. Recorded heights remain historical. No scan-site focus stacks were available in that journal.

A separate four-worker extraction on the same originals evaluated both matchers on the same 15 supported observations in 70.8 s. The integrated controller retained the identical set of crop IDs. These timings include different output work and worker counts.

| Test | Result |
|---|---|
| Center matching | Seven regions |
| Registered mask matching | Six regions, matching the prior frozen region count |
| Isolated 1L-like field | One region from four views, visual identification only |
| Main terrace | Three 1L-like and two 2L-like regions. Operator reports PL for both thicknesses at this site |
| Small adjacent terrace | Missed before merging. Its thickness remains uncertain |

In [observations.csv](observations.csv) group 5 contains two pieces from field 228 and a bridging view from 229. Pairwise matches require separate fields, a common textured registration component, matching class and at least 25% of the smaller mask. The bridge connects the fragments transitively. The center fallback excludes a second region from the same field in a group. The resulting difference concerns one split 2L-like region. Four red-texture links had normalized correlation from 0.905 to 0.942. Native crops and masks remain local. The displayed crop stretch is for review. The terrace reference colors make this a regression comparison.

## Recovery benchmark

The [trials](midpoint.csv) use two eligible directional groups per available objective, feature family and direction, in path order, with at least seven measured heights. 44 stack files contributed. Caches store measured metric values. Each controller receives only its requested positions within one quarter of a recorded increment, never an interpolated image. Median recorded spacing sets the step. The initial window contains up to five readings. Recovery adds up to four readings in the actual order implemented. References are metric-specific dense peaks. Metrics operate on different usable subsets. No independent physical error or approach hysteresis can be inferred. Movement is requested-path accounting, excluding the final fitted landing, with no camera or controller overhead.

* Recorded midpoint across 266 metric and direction trials gave 55 fast accepts plus 73 recoveries. 111 of the 128 accepts had an accepted dense reference. The median absolute discrepancy was 0.0039 µm, P95 0.655 µm. Tenengrad accepted one peak 9.65 µm away from the dense reference. The fixed horizontal edge segment resolved only three accepted peaks in 48 midpoint trials. An edge method needs an actual edge ROI.
* [Requested offsets](offset.csv) around accepted dense references cover 0, ±0.05, ±0.1, ±0.25, ±0.5, ±1 and ±2 µm where in range. Offsets explicitly use the dense target and test controlled disturbances. Of 1,516 trials, 418 succeeded initially and 252 during recovery. Three accepted estimates differed by over 1 µm. 721 trials requested unrecorded heights and 98 encountered a window boundary. Counts of requests, usable images, moves and distance are separate. A missing measurement blocks acceptance.
* For [sequential replay](ordered.csv) the November 27 journal supplied measured positions and scores for 14 sites. Start with the first nominal Z. Predict before revealing each local curve. Only two outcomes were accepted, including one recovery. Three requests had no matching sample and eight visits only supplied unusable samples in the evaluated window. A local prediction can leave the available scan window before enough new anchors exist. The historic controller recorded different sites and starting positions from what this controller would have requested. The ordered replay cannot recover missing measurements.
* The [aperture table](aperture.csv) keeps unknowns separate. The 1.2 mm tag comes from the acquisition path. [Features](feature.csv) use journal family names. [Objective](objective.csv), [sampling](step_um.csv), [direction](direction.csv), [metric](metric.csv), [flags](flags.csv) and [sampling support](support.csv) summarize correlated trials. Full-direction order and the actual sequence of requested movements differ during recovery.

## Run offline

Use new directories for each experiment. See [positioning and sample replay](../../docs/single_sample.md).

```powershell
python -m flakefinder single-scan --simulate --output .local/demo
python -m flakefinder single-scan --replay JOURNAL --profile PROFILE.json --output .local/recorded
python -m flakefinder flake-results .local/demo
python -m flakefinder find-flakes --replay JOURNAL --profile PROFILE.json --merge center --output .local/center
python -m flakefinder focus-replay --root ../lab-data --output .local/stacks
python -m flakefinder.analysis.recovery --root ../lab-data --curves .local/stacks/curves.json --out .local/benchmark --sites JOURNAL_OF_CROSSES
```

The [synthetic run](sim.csv) uses 20 fields on a curved surface. Site zero recovered after nine attempts. Site one has no image, site two is flat, and both are left unassessed. The controller saved and analyzed 18 landings. Simulation labels and optical contrast carry no experimental confirmation.

The raster planner supports opposite corners or polygons. The simulation option --area takes JSON XY millimetres. Use --frequency 0 for prediction after the seed fields, --model constant, global, local or triangle, and --policy skip, record or stop for uncertain fields. A PAUSE file pauses at checkpoints. Remove it to proceed. A CANCEL file requests termination with pending analyses drained. Remove CANCEL and repeat the same command with the same configuration to resume. The browser displays the latest recorded pose, estimates, candidates and field readings. Historical coordinates cannot by themselves identify a currently mounted sample.

For attended integration, the owning acquisition workflow can construct the instrument adapter with existing open hardware, pose verifier, checked translation, mounting, approved focus window and fresh-frame callback. Feed the resulting source to scan with attended enabled. The offline commands expose no hardware entry. Verify objective and rotation feedback, clearance, abort handling, lossless frame identity, stage landing and fresh settled capture at one supervised field before enabling a physical raster. No attended live scan was run. PDMS support still needs measured data.
