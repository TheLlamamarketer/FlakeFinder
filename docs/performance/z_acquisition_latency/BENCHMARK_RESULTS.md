# Benchmark results through the offline phase

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Historical measurements. Use the [current two-frame commands](../../lab/LAB_WALKTHROUGH.md#measure-the-production-two-frame-path) for active testing.

On 23 November 2026, Hematite replayed the original BOLOTIN18 measurements from November 20 and benchmarked host software against a 50× archive image. The Nikon latency distributions here come from the archived hardware. The new COM and camera component trace and supervised movement remain pending.

## Verified acquisition on BOLOTIN18

The original short-cycle protocol times from pre-move verification through the two captured frames and final verification. The table includes the complete sequences as run, including start/turnaround cases. The last column restricts the fast rows to moves of exactly the nominal step, excluding zero-distance points and off-size approaches.

| Step | Method | n | Median ms | p95 ms | Max ms | MAD ms | Exact step minimum / median ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.10 µm | Control | 22 | 1,239 | 1,250 | 1,273 | 4 | 1,228 / 1,239 |
| 0.10 µm | Fast | 22 | 926 | 973 | 979 | 43 | 873 / 947 |
| 0.20 µm | Control | 14 | 1,243 | 1,339 | 1,377 | 10 | 1,236 / 1,247 |
| 0.20 µm | Fast | 14 | **837** | **866** | **906** | 5 | **825 / 838** |
| 0.30 µm | Control | 14 | 1,304 | 1,365 | 1,371 | 25 | 1,236 / 1,306 |
| 0.30 µm | Fast | 14 | 871 | 936 | 947 | 27 | 837 / 897 |

The 629 ms minimum in the complete 0.20 µm fast sequence is a zero-distance turnaround. The 825 ms nonzero cycle is the fastest verified move of the tested nominal step sequences. There were 12 exact nonzero fast 0.20 µm moves, with p95 872 ms. The six up and six down trials had similar medians, 838 and 837 ms. The longest up trial took 906 ms and the longest down trial 844 ms. Six observations per direction leave tail estimates sensitive to one event. The 0.10 µm faster implementation retained a separate pre-move Z check, so its greater median time cannot be assigned to smaller motion.

The 16 archived 0.30/2.00 µm bursts give these separate host boundary timings.

| Operation | Median ms | p95 ms | Max ms | MAD ms |
| --- | ---: | ---: | ---: | ---: |
| Initial Nikon `Position` getter | 92.7 | 96.5 | 100.0 | 1.0 |
| Between initial getter end and first post-command poll start | 185.0 | 188.2 | 192.3 | 0.4 |
| Move wrapper entry through first in-range read | 370.3 | 382.0 | 404.8 | 2.4 |
| First in-range read through dwell confirmation | 115.3 | 134.9 | 177.9 | 1.0 |
| Move wrapper entry through dwell confirmation | 486.1 | 532.1 | 552.3 | 3.2 |
| Move wrapper entry through conservative frame delivery | 905.0 | 961.2 | 963.3 | 5.5 |

The 185 ms boundary contains `MoveRelative` and surrounding Python. A second study of 22 fine-curve points found a median 93.3 ms starting read, 185.0 ms command-containing interval and 372.5 ms to first in-range. Those repeating times, and the microsecond-scale wrapper mock, make a fixed delay below Python a strong candidate. Driver, USB, controller and COM server contributions remain unresolved. The archived command interval cannot identify when mechanical motion began or ended.

### Camera cadence and candidate quality

Across 3,443 adjacent deliveries within candidate bursts, cadence was **14.99 fps**. Host intervals had median **66.69 ms**, p95 **69.42 ms**, max **105.95 ms** and MAD **0.58 ms**. No gaps or non-increasing frame numbers were found within those recorded bursts. SDK end ticks had median increment 63, p95 78 and max 79. These distributions establish similar average frequencies. The epoch, physical event and per-frame synchronization remain unknown.

| Frame choice on the 16 larger bursts | Median earlier than conservative delivered frame | Largest LoG error vs later median |
| --- | ---: | ---: |
| Buffered at first in-range observation | 536 ms | 26.99% |
| First delivered after first in-range observation | 529 ms | 1.97% |
| First delivered ≥60 ms after first in-range observation | 466 ms | 1.33% |
| Buffered at confirmed settle | 419 ms | 1.33% |
| First delivered after confirmed settle | 401 ms | **0.90%** |
| 143 ms guard from in-range, with settle confirmed | 334 ms | 1.06% |

The buffered candidates are counted as available at their eligibility boundary. The first in-range candidates are replayed from bursts that still performed the normal dwell. Their savings refer to delivery, without the post-frame readback. LoG was recomputed from RGB converted to rounded grayscale rather than direct grayscale PNG decode, accounting for the small numerical difference from the original report’s 0.93% maximum. First-after-settle and the standard frame both had median grayscale MAE **1.26 DN** to the average of later stable images. The frame before the move differed by up to **59.6%** in the same replay, showing that this cross can distinguish a stale image.

All short-sweep early and late fits passed on the recorded cross. At 0.10/0.20/0.30 µm, the largest early-vs-late fit shifts for the **fast** profile were **0.033 / 0.0093 / 0.0029 µm**, and the worst pair-mean LoG differences were **1.00 / 1.91 / 0.73%**. The 0.20 µm buffered-plus-one-early substitution shifted the reverse fit by **0.114 µm**. At 0.30 µm the buffered frame alone deviated by **7.57%**. A replayed 60 ms guard after the first in-range observation kept the 0.20 µm peak shifts within **0.0025 µm**, with about one frame interval of extra host delivery delay. This is a candidate for situations where additional separation from motion helps. Its replay provides no exposure-time proof or calibrated Z accuracy.

### Integrated runs

- With 0.20 µm fine sampling, the two-frame one-cross mapper visit took **30.30 s**, produced a verified full-resolution image at 99.7% of forward peak LoG and had a **0.0037 µm** directional gap. The single-frame visit took **27.25 s** and had a **0.416 µm** gap. Separate visits can contain drift and optical variability. The single-frame speedup is insufficient evidence for using it by default.
- The original and fast 3 × 3 runs took **712.06 s** and **307.05 s**, with **6/9** and **9/9** accepted visits. Sampling, order and frame policy changed together. The fast run's largest forward/reverse gap was 0.062 µm. These are end-to-end results on that local patch. [Original wide-stack and grid report](../../lab/reports/2026-11-20_WIDE_STACK_AND_GRID_SPEED.md)

## Software-only benchmark on Hematite

24 repeats on a measured 2880 × 2048 cross image, with a 336 × 336 tracked ROI. The raw copy and ABI decode used real pixels repacked with a mock SDK header. This separates host CPU work from acquisition and is specific to the home machine.

| Operation | Median ms | p95 ms | Max ms |
| --- | ---: | ---: | ---: |
| Read and decode full lossless PNG | 58.76 | 60.72 | 62.39 |
| Copy mock raw buffer | 1.66 | 2.08 | 2.71 |
| Decode mock SDK bytes to RGB including validation/metadata | 18.18 | 19.38 | 20.06 |
| Track ROI in memory | 3.22 | 3.86 | 4.03 |
| LoG σ=1 on tracked ROI | 0.83 | 1.05 | 1.08 |
| Metadata settings check | 0.011 | 0.019 | 0.024 |

The mock Python getter cost under 2 µs per traced call including trace overhead over 10,000 calls. A single full PNG took 588 ms to prepare/encode and 2.2 ms to write on this host. The fast archive's verification PNG operation had a median 879 ms on the lab PC, and per-frame tracking and scoring took 10.7 ms. Storage can matter at site scale while ranking below Z feedback and frame selection at the individual height scale.

### Reproduction and limits

```powershell
$archive = 'C:\Users\Alexander\Documents\Uni\Bachelor\FlakeFinder_2026-11-20'
python -m flakefinder.diagnostics.performance replay $archive --output-root .\local-timing
```

The [machine-readable results](../../../results/performance/2026-11-23_z_acquisition/) retain per-trial cycles, original frame identities, settings context, estimates, distributions and the software event timings. The replay reads the original PNGs and logs without modifying them. The planned phase-B/C results will resolve per-call and frame-retrieval costs on BOLOTIN18. Today's offline work verified the host gating, approved-route checks, native camera mock trace and non-overlapping ledger. Four map renderer tests already fail on `7ad66a1` and remain outside this investigation.
