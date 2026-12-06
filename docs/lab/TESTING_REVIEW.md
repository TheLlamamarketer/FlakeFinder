# Review of microscope testing and the 17 November results

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Subsequent work: a new compact focus experiment is described in
[FOCUS_STACK_WALKTHROUGH.md](FOCUS_STACK_WALKTHROUGH.md). The audit
below records findings before that implementation; no new hardware outcome is
implied by the later code changes.

17 November 2026. This is an offline audit, not a hardware test. No hardware code, walkthrough, saved result or image was modified. See [TESTING_PLAN.md](TESTING_PLAN.md) for the proposed replacement experiments and [TESTING_GAPS.md](TESTING_GAPS.md) for the remaining evidence gaps.

## Main finding

**The evidence does not support “Python cannot control Nikon Z.”** The new diagnostic runs themselves successfully read Z through both generated `NikonLv()` and `Dispatch`. The user additionally reports a successful +1 µm move, 78.15 → 79.15 µm, and a −1 µm return to 78.15 µm through the existing NikonFocus route, with unchanged XY readbacks. That establishes reported bidirectional command/readback behavior at that location. It does not establish independently measured physical accuracy, settling time or general travel safety.

The suite made an optional connection-route failure look like a system failure. Its prominent errors and aggregate exit code obscured working routes. This was a testing-design and reporting mistake. There are nevertheless two genuine native-process crashes in the new evidence; they must not be dismissed along with the misleading COM result.

## Evidence and provenance

The new folders inspected are:

- [visit_20261117_142603](../../results/calibration/visit_20261117_142603): Z comparisons, viewer, full follow-up suite and a successful stationary Z watch; 71,551,376 bytes.
- [visit_20261117_151601](../../results/calibration/visit_20261117_151601): unsuccessful Z watch, repeated property exceptions and a fatal trace; 248,532 bytes.
- [visit_20261117_151739](../../results/calibration/visit_20261117_151739): successful stationary Z watch; 69,630 bytes.

The successful ±1 µm experiment is described in the user's supplied review request. The user subsequently confirmed passing `1` and then `-1`. The reply did not specify the exact function called: these values passed to NikonFocus.MoveZRelative would be multiplied by 20 internally, whereas the same arguments passed directly to the COM method would bypass that wrapper. No timestamped command/result transcript was found in these folders. This remains operator-reported evidence, not invented CSV data; do not infer the raw COM arguments from this reply alone.

The three `deployed_source.zip` files in the first visit were compared with current source, ignoring CRLF/LF differences. The only substantive difference is `calibration/lab_commission.py`: the deployed storage benchmark guards division by zero when a write duration is zero; the current repository copy does not. The saved archive matters: attributing the current unguarded expression to the successful lab storage run would be wrong. These archives include NikonLV.py but do not snapshot NikonFocus.py, TangoStage.py or the command sequence used in the operator's separate movement experiment.

Earlier results are summarized in [the 16 November report](reports/2026-11-16/RESULTS.md). They are historical evidence, not a substitute for the new measurements. Dates/times in JSONL use UTC; the visit names use local time, so apparent one-hour offsets should not be interpreted as a sequencing error.

## What the new results actually say

### Z reads succeeded; the optional active-object lookup did not

All three comparisons (`z_initial`, `followup`, `z_connect`) show:

| Route | Actual result | Valid conclusion |
|---|---|---|
| Generated `NikonLv()` | Successful numeric Z read | The existing generated interface can obtain a readable drive in that session |
| `Dispatch(PROGID)` | Successful numeric Z read | This construction route also works in that session |
| `GetActiveObject(PROGID)` | `0x800401E3`, “Operation unavailable” | Lookup of an already registered active object failed; it did not test movement or negate the two successful routes |

Evidence: [initial phase summary](../../results/calibration/visit_20261117_142603/z_initial/followup.json), [initial generated readout](../../results/calibration/visit_20261117_142603/z_initial/z_generated/z_report.json), [follow-up summary](../../results/calibration/visit_20261117_142603/followup/followup.json), [connect comparison](../../results/calibration/visit_20261117_142603/z_connect/followup.json).

Initial readout was **1549.1**, later comparisons **66.65**. These are observations at different times, not a measured commanded displacement. All six successful reports have `IsMounted=1`, `Unit="um"`, `ValuePerUnit=20`, SDK version `2.3.2.63`. The selected default device reports `IsSimulation=0`; the list also contains a simulator, which is not the selected default.

Before explicit connection, `Device.Connected=0` coexists with readable Z. With `--connect`, `Device.Connect()` succeeds and `Connected` changes to 1 while position stays 66.65; `LastResponse` after connecting is `aVEN2:V3.20`. Thus `Connected=0` alone is not an appropriate veto of all coordinate evidence. Static readback might still be cached; these reports do not prove its freshness. The user-reported move/readback experiment is stronger evidence of functional control than these status flags.

The current guide already says GetActiveObject can legitimately fail, but [lab_commission.py](../../flakefinder/diagnostics/lab_commission.py), `lab_check`, returns failure unless **every** route is complete. A documented optional route becomes an effective mandatory success condition. The summary should have said “Z readable using generated and Dispatch; active-object attachment unavailable.”

### Z-watch: two successes, one genuinely failed session

| Visit | Observations | Interpretation |
|---|---|---|
| `142603/z_watch` | 72 successful samples, all position 66.65; mounted 1; range 0 | Stationary read access demonstrated. No movement response or freshness established |
| `151601/z_watch` | 45 attempts each at IsMounted, Position and _Position; all 135 property attempts fail with Nikon “No available instruments”; no completed result file; fatal access violation trace | This session could not resolve/read an instrument and its process crashed. This is not the optional active-object failure and must be investigated separately |
| `151739/z_watch` | 72 successful samples, all position 78.15; mounted 1; range 0 | Read access works again in another session; does not establish why it recovered |

Evidence: [first watch result](../../results/calibration/visit_20261117_142603/z_watch/z_watch.json), failed watch events (`results/calibration/visit_20261117_151601/z_watch/events.jsonl`, [archive manifest](../inventory/archive.csv)), [failed watch trace](../../results/calibration/visit_20261117_151601/z_watch/hang_trace.txt), [later watch result](../../results/calibration/visit_20261117_151739/z_watch/z_watch.json).

The later successful watch's process list includes `nisf.exe`; the failed watch's list does not. Other Nikon services appear in both. The user subsequently answered **yes** when asked whether they opened NIS-Elements or changed its microscope connection between these watches. A relevant intervening software-state change is therefore operator-confirmed, not merely inferred from process names. The combined question/reply does not distinguish application launch from connection changes. This strengthens the association between Nikon software state and restored Z availability, but does not establish which action caused recovery, whether NIS must remain running, or whether it can share the camera with DSCam. A short controlled startup-state comparison should resolve initialization versus ongoing dependence.

Repeated identical errors did not add 135 independent pieces of information. After a few attempts the watch should have stopped and summarized the failed prerequisite. The failed watch also lacks a parent-authored result explaining child termination: the CLI returns a child exit code but does not produce a durable crash summary for this path.

### “Timeout” traces are not automatically hangs

In the reviewed version, [lab_commission.py](../../flakefinder/diagnostics/lab_commission.py), `worker`, installed `faulthandler.dump_traceback_later(30, repeat=True)` unconditionally. That version dumped a traceback every 30 seconds regardless of progress. The successful first Z watch contains two such “Timeout” messages, pointing at the watch's ordinary sleep. Its final result is complete. The [18 November investigation](reports/2026-11-18_CAMERA_CRASH.md) identified Python traceback routines in the Windows crash records and removed periodic sampling. Fatal logging and the parent timeout are still enabled.

A periodic trace is a debugging sample, not a proof of a stalled operation. Calling the file `hang_trace.txt` and describing last-START/timeout inspection without this distinction makes the evidence misleading. The parent subprocess deadline is a different mechanism and does enforce a duration bound.

Both the failed camera soak and failed Z watch contain **“Windows fatal exception: access violation”** close to the first periodic trace. This shared timing makes the trace machinery/environment a candidate for a controlled comparison, but causation is unproven. The camera trace places the current Python frame at `camera.py:206` (buffer copy/decode expression); the failed Z-watch trace places it at `z_diagnostics.py:202` (sleep). Neither location identifies the native component that corrupted memory or faulted. Do not label this a proven camera driver defect, buffer bug, Nikon COM defect or faulthandler defect without further evidence.

### Camera: useful short-run evidence and an unresolved crash

| Experiment | Observed result | What it establishes |
|---|---|---|
| Viewer session 1 | Complete; 810 frames, zero reported skipped counters/recovered errors | Live acquisition worked during this session |
| Viewer session 2 | Complete; 783 frames, zero reported skips/recovered errors | Another live session worked; UI summary records one completed original-image snapshot |
| Viewer progress | About 9.98 acquired fps, exposure 87.1 ms, gain code 200 | Measured throughput for these settings, not a maximum camera rate or rendered-frame rate |
| 300 s camera soak | Worker exits `3221225477` (`0xC0000005`); fatal access violation; no worker result | Long-run reliability was not demonstrated |
| Durable soak CSV | 376 complete rows through 25.032 s, about 15.02 fps; no logged counter gaps/recovered errors | This prefix worked. There may be unflushed observations after the last row; 376 is not necessarily the exact number acquired before the crash |
| Reopen 1 | 76 frames / 5.000 s = 15.20 fps; complete | A later fresh process could acquire after the crash |
| Reopen 2 | 76 frames / 5.031 s = 15.11 fps; complete | A second short session also worked |
| Twenty fresh-frame calls | Median 312 ms, p95 328 ms; no recovered access errors | Helper latency with no image writes and no motion, not optical freshness or achievable Z samples/sec |

Evidence: [viewer summary](../../results/calibration/visit_20261117_142603/viewer/viewer.json), [viewer session 1](../../results/calibration/visit_20261117_142603/viewer/camera_01/result.json), [viewer session 2](../../results/calibration/visit_20261117_142603/viewer/camera_02/result.json), [soak CSV](../../results/calibration/visit_20261117_142603/followup/camera_soak/frames.csv), [soak trace](../../results/calibration/visit_20261117_142603/followup/camera_soak/hang_trace.txt), [reopen 1](../../results/calibration/visit_20261117_142603/followup/camera_reopen_1/result.json), [reopen 2](../../results/calibration/visit_20261117_142603/followup/camera_reopen_2/result.json), [fresh latency](../../results/calibration/visit_20261117_142603/followup/fresh_without_saving/result.json).

The soak/reopens used manual exposure **40 ms**, gain **200**, RGB24 at 2880 × 2048. These differ from the earlier 5 ms/gain 794 runs; FPS differences cannot be attributed to code alone. Stable serial metadata remains zero while physical-device serial is 120040, supporting the removal of the old strict serial-equality rejection.

For the saved soak prefix, central-ROI brightness averaged 143.057 (range 142.135–143.844), brightness population CV 0.337%, and Tenengrad population CV 0.445%. RSS ranged **138.39–140.02 MB**, with no evidence of a continuously growing image queue in this short prefix. About **3.01% of RGB channel samples** in that ROI were at maximum value; this is not the fraction of fully saturated RGB pixels. That clipping can matter to color/focus analysis even though it did not trigger a failure. Reopen brightness CV was 0.037% and 0.020%, Tenengrad CV 0.569% and 0.736%. These characterize stationary ROI variation, not focus-height precision.

No new logged SDK -10 appears in these completed sequences or the durable soak prefix. That does not resolve the earlier -10 problem: the soak ended by a different, fatal failure, and its final buffered logs may be missing. Successful reopen shows practical partial recovery, not proof of orderly native cleanup after the crash.

### XY and storage

[XY status](../../results/calibration/visit_20261117_142603/followup/xy_status/result.json) successfully reads `[54.598, 27.6277]` from COM7, whose description is Tango USB-Port. This establishes read access, not tested XY motion, unit accuracy, settling or simultaneous XYZ sampling.

[Storage result](../../results/calibration/visit_20261117_142603/followup/storage_compare/result.json) records all 12 pixel-identical readbacks and no retained scratch TIFFs:

| Destination | Cached write times | fsync write times | Valid conclusion |
|---|---|---|---|
| Local temporary directory | 0, 16, 15 ms | 31, 47, 31 ms | Much faster than the share in this short test; zero duration exposes timer resolution, not infinite bandwidth |
| Network repository | 484, 500, 484 ms | 625, 672, 687 ms | Roughly 36.6 MB/s cached and 26.3 MB/s fsync using the median duration and 17,694,720 payload bytes |

Local caching and three repeated writes per mode are insufficient to certify sustained full-frame recording. The current repository's `nbytes/dt` expression would fail on the recorded zero duration; the deployed version's guard avoided that error. Use a high-resolution elapsed timer in a future change, and report below-resolution measurements explicitly.

## Existing-test audit

| Test | Intended purpose | Actual observation | Valid conclusion | Problem | Recommendation |
|---|---|---|---|---|---|
| Original physical-camera serial gate | Exclude wrong/simulated camera | Physical frames carried serial 0 | Serial equality was not a valid rejection criterion for these frames | Test assumption caused false rejection; already relaxed | Keep physical device/type/shape checks; retain serial as evidence |
| Generated Nikon diagnostic | Reuse known interface and inspect Z | Successful on Nov 17 | That read path works in those sessions | Tested construction/readout, not NikonFocus behavioral sequence | Make successful baseline prominent; no need to repeatedly rediscover it |
| Dispatch diagnostic | Compare COM binding route | Also successful | Alternative route works | Redundant on routine visits after a baseline exists | Diagnostic fallback only |
| Active-object diagnostic | Attach to an existing COM object | 0x800401E3 in all three comparisons | Attachment unavailable in those sessions | Optional API-route failure makes entire suite fail | Report optional route unavailable, not Z failed |
| Explicit Connect comparison | See whether connection call changes availability | Connect succeeds; same readable Z | Explicit connect can work; not shown necessary | Unnecessary branch after successful reads; changes connection state | Use only if baseline read/move needs it; record before/after |
| Z watch | Verify live position tracking | Two static successes, one unavailable/crashed session | Static reads, plus a session-specific failure | Does not require or annotate a known displacement; 135 repeat exceptions | Replace with one short behavioral experiment and concise abort |
| Independent XY status | Establish serial read separately from Z | COM7 read succeeds | XY read path exists | No command/readback cross-check or time alignment | Retain read as baseline within behavioral test |
| Periodic native traceback | Diagnose hung calls | Timeout text during normal sleep and fatal traces elsewhere | Stack sample, or actual fatal error when explicitly recorded | Progress-insensitive dumping and misleading filename | Distinguish progress deadline, debug samples and native crash |
| 300 s soak | Establish camera reliability / revisit -10 | Prefix works, worker crashes | Reliability unresolved; crash is actionable | No concise native-crash interpretation; too many variables for root cause | Short independent controlled stream, then a deliberate longer confirmation |
| Two reopens | Check operation after close/failure | Both pass | Fresh processes could acquire after soak failure | No full post-failure state ledger | Keep targeted recovery question; no need to repeat entire suite |
| Fresh-frame benchmark | Measure flushing latency | 312 ms median | Timing of helper | Cannot establish correspondence to settled Z | Test paired Z/image evidence later |
| Local/network storage | Identify destination bottleneck | Strong destination difference; all equality checks pass | Network path is slower here | Coarse clock; local version lacks zero guard | Treat conclusion as established; no routine repeat unless pipeline changes |
| Old stream/save-all/save-selected/RAM tests | Compare acquisition and storage paths | Earlier report establishes slowdown and short buffering | Bottleneck demonstrated | Hundreds of retained redundant full images; repetitions no longer useful | Retire from routine visit; small reports suffice |
| Manual stack | Obtain real focus curves despite COM trouble | No manual-stack dataset in new visits | Not demonstrated, rather than failed | 9 full TIFFs ~159 MB; entered heights and COM not synchronized with each exposure | One small deliberately retained ROI stack after baseline works |
| Automated stack/grid | Measure focus heights/plane | No supporting new physical run | Not validated | Unit conversion contract remains suspect; scope ahead of verified behavior | Hold automation pending read/write unit separation and short validation |
| Mock unit tests | Check software logic | Fake drives/cameras exercise expected paths | Tests can check code behavior | Mock unit model mirrors implementation rather than observed Nikon semantics | Keep unit tests separate from hardware acceptance; revise unit contract before claiming coverage |

## Why the previous strategy was ineffective

### It did not establish a behavioral baseline first

The original wrapper preferred a separate COM path and mount-state gating. The follow-up did improve matters: [z_diagnostics.py](../../flakefinder/hardware/z_diagnostics.py), `open_owner`, explicitly uses the same generated `NikonLv()` constructor as NikonFocus. It would be inaccurate to say it never tried the existing interface. But it stopped at broad getters/route comparisons and did not give the operator a concise, authorized test of the actual existing NikonFocus functions.

Avoiding imports that create hardware objects at home was reasonable. Turning that into a reason to replace the working lab sequence with extensive introspection was not. The `motion.py` docstring says never to import NikonFocus because it creates a COM object on import; that is a context-specific execution concern, not evidence that its runtime behavior is unsuitable. The old TangoStage module defines serial helper functions; its mere import does not itself open COM7. The guide's broad “Tango import side effects” explanation overstates what this file currently does.

The suite was designed to issue no movement. It therefore could not establish movement capability, regardless of how many properties it read. The missing piece was a separately authorized, small test of observed command → position change → return, with the actual working function names and software state recorded.

### The Z unit contract is a concrete implementation problem

NikonFocus.py (`2d-finder/shared/hardware/NikonFocus.py`, [retired prototype manifest](../inventory/retired-prototype.csv)), `MoveZRelative`/`MoveZAbsolute`, multiplies micrometre command values by 20. `ZPosition` returns `Position()` unchanged. The new readouts show `Unit=um`, `ValuePerUnit=20`, and the reported move experiment is consistent with command and readback values using different scales.

[motion.py](../../flakefinder/hardware/motion.py), `NikonZ.position_um`, divides Position by `z_units_per_um`; `check_target` multiplies commands by that same factor. With factor 20, a readback of 78.15 is interpreted as 3.9075 µm. Factor 1 would avoid that division but would no longer preserve the existing movement-command scaling. **A single factor cannot express the observed asymmetric convention.** Exact absolute-command semantics still deserve explicit confirmation; do not “fix” this by guessing a configuration value.

[test_motion_acquisition.py](../../tests/instrument/test_motion_acquisition.py), `test_z_property_units_and_quantization`, sets fake `drive.Position = raw` after a raw command. It verifies the wrapper's assumption against a fake built from the same assumption. This is why a passing mock test did not protect against a hardware-unit mismatch. No automated motion should be promoted on the strength of that test.

The old implementation is not automatically correct in every function either: `ZAbort` calls `Abort()`, while the generated interface/current wrapper exposes `AbortZ`; `ZSpeed` uses `Zdrive` spelling. Neither abort nor speed was demonstrated by the successful ±1 µm test. Preserve working movement behavior and validate other methods individually.

### Infrastructure criticisms: what is supported and what is not

- **Hardcoded C: output:** not supported as stated for the follow-up runner. [run_followup.py](../../flakefinder/workflows/run_followup.py) defaults to environment-derived `LOCALAPPDATA` (fallback OS temp) and accepts `--output`. The problem is fragmented storage conventions, not a literal username-specific C: path. Small durable reports should default into the repository; large scratch images need a separate configurable location.
- **Network image writes:** confirmed. Saved arguments select `Z:\...\results\...`; reference/snapshot images were saved there. The new guide recommended local output, but the saved execution used repository output. The API offers one output directory rather than separately routing reports and images. The intentional storage comparison is not an accidental network write.
- **Reruns:** exclusive image creation and `new_run_directory(... exist_ok=False)` correctly prevent overwriting. Fixed child names require manually choosing a new visit/subfolder; defaults timestamp only to seconds. This is an ergonomics defect, not evidence that safe reruns are impossible.
- **Verbosity:** `Evidence.attempt` emits START and OK/FAILED for each getter, flushes console output and opens/appends/closes the JSONL file every time. The two successful watches each generate 435 event records; the failed watch generates 272, including 135 full exception records. Network log writes and traceback construction add observer overhead. The nominal 0.5 s watch loop achieved only 72 samples over roughly a minute because sleep is added after calls/logging.
- **Dependencies:** CLI import loads NumPy and images.py, which imports OpenCV/tifffile, before `doctor` runs. Z-only workers also import camera/focus/diagnostics/psutil at module import. A minimal COM read should not need the image-processing dependency chain. This is unnecessary coupling; the new logs do not show missing-dependency failures.
- **Length and coupling:** the user-facing `--only camera` still includes soak, reopens, fresh latency and storage; individual worker flags are internal machinery. A routine visit should not need the entire group to answer one question. A longer reliability run remains justified once short controlled runs work.
- **State recording:** process names, source archives and frame metadata are useful, but do not establish who owns an instrument, whether NIS initialized it, or whether a reported position tracks physical movement. No common before/after ledger joins coordinates, commands, exposure state and images.
- **Data preservation:** the newer largest visit is about 71.6 MB, rather than the original ~6.7 GB. Bounded images and scratch cleanup were real improvements. Four full frames still account for most new bytes. Existing report/source archives are valuable evidence and were preserved here.

## Testing philosophy to retain

An API test asks whether a call succeeds; a capability test asks whether the requested externally observable operation occurs. Construction/attachment is not movement. Stable readback is not physical accuracy. A mock passing is not hardware integration passing. A crash is a software/native execution failure until its source is identified; it is not experimental uncertainty. A wide/noisy focus peak is an estimation limitation, not a COM failure.

Future summaries should distinguish **demonstrated**, **not demonstrated**, **failed prerequisite**, **operation failed**, and **optional diagnostic unavailable**. Preserve one detailed error per distinct failure and count repeats. Put the conclusion and next discriminating experiment ahead of stack traces. Keep useful existing acquisition code and source snapshots; replace the sequence and acceptance criteria before adding more infrastructure.
