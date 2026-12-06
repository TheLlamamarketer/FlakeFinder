# End-to-end latency model

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The 50× mapper streams the camera throughout a Z acquisition. The main thread checks the controller, issues the move, polls position, selects frames from the stream, verifies position and scores each crop. The camera thread concurrently retrieves and publishes frames. Moving camera retrieval to a background thread is already part of the working design.

```mermaid
sequenceDiagram
    participant Main as Mapper thread
    participant LV as Nikon LV COM / controller
    participant Cam as DSCam SDK / camera worker
    Cam-->>Cam: Expose, transfer, callback, retrieve, decode, publish
    Main->>LV: Verify ownership, objective, XY and initial Z
    Main->>LV: Send relative Z command
    par Read Z
        Main->>LV: Poll until in range, or until dwell is confirmed
    and Stream continues
        Cam-->>Cam: Publish frames, including some acquired during movement
    end
    Main->>Cam: Wait for publication after the selected readiness boundary
    Cam-->>Main: First frame then repeat, each identified
    Main->>LV: Verify actual Z and controller state
    Main->>Main: Track ROI, score, journal
    Note over Main: Final verification PNG is a separate per-site operation
```

## What the fast and conservative paths wait for

1. Before motion, the mapper verifies the nosepiece slot, drive mounted state, device connection, lock, interlock and nosepiece error, then reads Tango XY and checks bounds. The conservative path also reads Z here. The fast path validates the expected Z in `RelativeZ.move` using its initial read. Both calculate a checked relative command in 0.05 µm increments.
2. The move checks one or more synchronous readbacks. When stable dwell is requested, the elapsed interval must be covered by subsequent in-tolerance samples. A 20 ms sleep only occurs between unsuccessful or still-settling polls. The typical extra 115 ms from first in-tolerance read to confirmation includes the next getter. A first in-tolerance sample is a host observation of the requested position.
3. The preview conservative path waits for **one** publication, waits `2 × 60 ms + 22.933 ms = 142.933 ms`, then waits for **four further** publications. The fourth is returned. At 15 fps the final wait typically consumes 0.20–0.27 s, depending on phase. The first wait can add up to roughly a frame interval under normal delivery. The single-consumer `NikonCamera.fresh_frame` uses the last available metadata or starts with one frame, then the same guard, resets the callback generation, discards two returned frames and accepts the third. The preview and single-consumer counts differ.
4. The eligible live path accepts the next publication after the 0.10 s settled readback, or after first in-range readback for steps up to 0.30 µm under the fast recipe. It keeps two frames, validates settings and dimensions, and rechecks XY, Z and microscope state. Short-dwell steps share the recheck across the pair. The mapping path still uses the conservative guard for centering, final verification and sweeps that fall outside the measured eligibility conditions.
5. ROI tracking and LoG scoring are per frame. The original mapper journal flushes on each event. PNG encoding and writing are usually at final verification, once per accepted site. The software benchmark splits those operations.

The guard and discard count combine different ideas. The guard allows time for sensor integration and row skew. The additional frame publications move beyond likely buffers and an in-flight read. Their numerical margins are conservative heuristics and the supplied SDK does not specify a worst-case age for a completed frame. Optical replay gives evidence for reducing those waits under the tested conditions. Objective/interlock checks, first position confirmation, frame identities and post-capture readback serve distinct purposes. Reducing their individual cost requires an equivalent observation or tested alternative.

## Where the measured time went

The paired 0.2 µm trial records total verified acquisition, time inside `RelativeZ.move` and second host delivery. This partitions into disjoint intervals, with the remainder containing pre/post checks and wrapper work. For the control, the second delivery interval also contains the check between image captures. Percentages divide the summed partition by summed wall time, and include direction turnarounds as recorded.

| Disjoint interval | Control | Fast |
| --- | ---: | ---: |
| Move wrapper, including its initial Z read | 38.2% | 42.8% |
| Move wrapper return through second frame delivery | 23.6% | 10.9% |
| Other checks and remaining foreground overhead | 38.2% | 46.3% |

The three largest actionable costs are **verification and status traffic**, **the Nikon move wrapper and its readbacks**, and **fresh-frame waiting**. Nikon traffic is present in both of the first two categories. Their individual component durations will be separated by the new trace. In the fast 3 × 3 run, the pair plus shared check took 329 ms median, including the two frame selections with separate medians of 37 and 66 ms. Those nested waits must not be added to the 329 ms.

### Meaning of the 0.5 s target

Exact nonzero 0.2 µm fast trial cycles took **at least 825 ms** in the sample. Physical motor speed remains unmeasured. Even granting an immediately selectable first valid frame and removing all other overhead, the representative same-topology budget is about `370 + 67 + 93 = 530 ms` for the existing move wrapper, the next independent full-size frame, and one final synchronous Z read. That arithmetic uses typical measured values to show where a redesign must save time. Individual moves and intervals vary, and fast alternative readback/trigger paths remain unmeasured. An exposure guard alone cannot close the gap.

### Trace interpretation

`trace.jsonl` records `perf_counter_ns` intervals and markers for controller setup, precheck, position calls, command, first in-range, polls, sleeps, frame waits, guard, native retrieval, copies, decode, publications, verification, score and storage. Most events use the calling thread. Callback timestamps are taken at Python callback entry, after any native scheduling and GIL delay. Preview publication, callbacks and retrieved frames retain source identities. The SDK timeline is kept in its native ticks.

The recorder gives SDK callbacks only a small in-memory event. It uses no periodic traceback sampler. Earlier native soak failures implicated the sampler, and two ten-minute camera soaks succeeded after its removal. A native process crash can lose the in-memory trace. The separately flushed scan journal retains the last written production events. [November 18 crash investigation](../../lab/reports/2026-11-18_CAMERA_CRASH.md)

`trace_summary.json` partitions a `cycle.height` with disjoint measured foreground spans, and lists raw span distributions separately. Background and nested spans are explanatory. Because they overlap the foreground, their sum is unsuitable as time saved. A complete production height includes scoring and journals. The historical controlled-cycle protocol times through verified acquisition and excludes offline scoring and later reference captures.
