
> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../../operation.md) and [scientific evidence](../../../scientific_evidence.md).
**Microscope visit analysis — 16 November 2026**

Subsequent authorized cleanup removed 364 redundant completed-benchmark TIFFs
(6.441 GB). The first raw/TIFF pair, three suite references, all twelve stability
samples, numeric logs, original pixel-hash inventory and analysis are preserved.
The figures and totals below describe the full dataset **before cleanup**.
`results/calibration/BENCHMARK_IMAGE_CLEANUP.json` records paths, sizes and file
SHA-256 hashes of deletions. The historical analysis script now refuses to
overwrite the original findings from this reduced dataset. New commissioning
commands and current source differ from those reviewed here; use the revised
`docs/lab/LAB_WALKTHROUGH.md` for the next visit.

The returned data demonstrate successful direct Nikon DS-Fi3 acquisition and
lossless TIFF export. About 16.4 full-resolution images per second reached Python
without image saving. Synchronous saving to the tested destination reduced this
to 1.5–1.9 images per second. Z control did not establish an instrument connection,
and no measured Z-stack or cross-height calibration is present.

This review covers `results/calibration/visit_01` and `visit_02`. It reads all
380 TIFFs, the original raw frame, 17 frame logs containing 4,856 delivered-frame
records, JSON reports, transcripts, and the relevant acquisition code/SDK headers.
Warm-up frames, frames discarded by the freshness routine, and separate reference
captures are additional to those 4,856 records. Original evidence was preserved.

Before cleanup, the derived statistics and figures were generated with:

```powershell
python docs/lab/reports/2026-11-16/analyze_visit.py
```

The derived statistics (historical path `results/calibration/review_2026-11-16/derived_statistics.json`),
file inventory (historical path `results/calibration/review_2026-11-16/image_inventory.csv`),
measurement plots (historical path `results/calibration/review_2026-11-16/measurements.png`),
and representative images (historical path `results/calibration/review_2026-11-16/image_overview.png`)
provide the detailed evidence. MB and GB below are decimal; 6.745 GB is 6.282 GiB.

**1. Acquisition and saved-image integrity**

Every TIFF is readable, single-page, uncompressed RGB, 2880 × 2048 pixels, with
8 bits per channel. This is 24 bits per color pixel, not 24 bits per channel.
Pixel data occupy 17,694,720 bytes. The SDK buffer is 17,703,360 bytes, including
8,640 bytes beyond the pixels. The TIFF files are approximately 17,696,048 bytes
including TIFF and JSON metadata.

The first TIFF matches the saved raw SDK pixel buffer exactly after reversing
BGR channels to RGB. Its 256-byte image-information block also matches the JSON.
All 30 intentional disk-test copies match their respective reference images.
There are 350 distinct saved pixel arrays; all duplication is accounted for by
those 30 intentional copies. No unexpected identical saved captures were found.
This establishes correct preservation of the tested RGB24 data. It does not
calibrate physical color, illumination, orientation against the specimen, other
pixel formats, or camera radiometry.

All 4,856 CSV records report manual exposure mode 2, exposure 5,000 microseconds
(5 ms), and gain code 794. Successful phase summaries report no constant-settings
issue. Gain 794 is a native code; these files do not justify translating it to
794× or a particular dB value. Reference metadata reports trigger OFF.

There is an important reproducibility issue. After normalizing line endings,
the current `flakefinder/hardware/probing.py` matches the fingerprint of the FAILED
`visit_01` version. The successful `visit_02` reports fingerprint a different
version:

| File/version | SHA-256 of the laboratory file |
| --- | --- |
| `probing.py`, visit 01 / current text with CRLF | `7f46739eb822804699f47248ed9455dd8375347eb941809337dcdfb8d43bf06b` |
| `probing.py`, successful visit 02 | `f777730078d9d8bcf74739250f2f90d08ad2b7525407c0fd93c5bfce82721e48` |

All recorded calibration-module fingerprints match the current module text when
converted to CRLF, and the default DLL fingerprint matches. In a follow-up, the
operator confirmed removing `info.serial != device.serial` from the rejection
condition; acquisition then worked. This identifies the blocking validation check.
The current repository still contains that comparison, so its behavior needs to
be reconciled with the successful laboratory version before another deployment.
The exact edited file was not supplied, but the functional change is now known.

Successful image metadata has camera type 3 (the correct Fi3 image-header code)
and serial 0. The failed frame and enumerated serial were not preserved, so the
reason for the serial mismatch and the meaning of zero remain unverified. Device
enumeration uses a separate Fi3 code, 5. Removing serial equality does not require
removing physical-camera selection, image camera-type checks, or validation of
dimensions, format and buffer sizes. The independent pixel-integrity checks above
support successful acquisition after the reported change.

**2. What each performance test established**

The three suites have different lengths. `camera_tests` is the default run;
`camera_long` requests 1,500 ordinary frames per major phase; `camera_flush` uses
150 and requests an OS flush after image writes. None of them moves a controller.

| Test | Default | Longer run | OS-flush run | Meaning |
| --- | ---: | ---: | ---: | --- |
| Stream, no image writes | 16.36 fps; 300 frames | 16.38 fps; 1,500 frames | 16.35 fps; 150 frames | Target of about 15 delivered images/s demonstrated for this mode |
| Save every received image | 1.76 fps; 60 frames | 1.85 fps; 60 frames | 1.52 fps; 30 frames | Synchronous writing is the dominant bottleneck |
| Save every fifteenth received image | 10.89 fps; 300 frames | 11.07 fps; 1,500 frames | 9.98 fps; 150 frames | Occasional blocking writes still interrupt acquisition |
| Stability metrics plus sampled saves | 14.61 fps; 300 frames | FAILED after 302/1,500 frames | 12.39 fps; 150 frames | Small-region scoring is affordable; long-run reliability unproven |
| Freshness guard plus save | 1.35 fps; 10 frames | 1.35 fps; 10 frames | 1.17 fps; 10 frames | Includes deliberate flushing AND a full TIFF write |
| RAM burst, acquisition only | 15.99 fps; 8 frames | 16.21 fps; 16 frames | Not requested | Short buffering works; export occurs after this timing |

The default and flush suites completed all phases. The longer suite completed
seven of eight phases. Its JSON status is `completed_with_failures`; a zero
process exit status or an existing summary is not evidence that every test passed.

The longest uninterrupted no-image-save test lasted **91.60 seconds**. Its median
host delivery interval was **61.05 ms**, 95th percentile **64.81 ms**, and maximum
**117.63 ms**. The result is good evidence for approximately 16 fps over that
interval, not proof of hours of reliable operation. The 1,500-frame selective-save
test lasted 135.47 seconds.

The SDK frame counter advanced by about **30 counts per host second**, while
Python delivered about 16.4 images/s. In the longer stream, 1,244 counter values
were skipped between 1,500 received frames, about 45.4% of the counter increments.
The code explicitly requests the newest available image, allowing intermediate
frames to be skipped. This is not a lossless recording of every camera frame.
It does not by itself demonstrate USB corruption, nor does it establish that
30 independent full images/s are recoverable. SDK timestamp increments are
empirically about 1,000 per host second. The queried interval value is 66, but
its units and relation to these counters remain unverified; do not derive the
delivered rate from that field.

For stopped-stage autofocus, skipping intermediate frames can be acceptable
once freshness is validated. For continuous-Z acquisition, pairing a late frame
with the current Z readback could give a wrong height. These tests do not validate
continuous scanning or exposure-to-position synchronization.

**3. Storage speed and the 6 GB folder**

The transcripts put the working directory at `Z:\PO BOX\Alexander\flakefinder`.
The outputs were relative to that directory. An import traceback resolves the
same repository to `\\grouphome.physik.fu-berlin.de\ag-bolotin\...`, strong evidence
that this was a network-share destination. Thus the measured speeds describe
the complete TIFF/write/filesystem path used in the lab, not an isolated test of
the PC's internal disk. There is no local-disk comparison in the supplied data.

| Disk-only test, five copies each | Default | Longer suite | Flush suite |
| --- | ---: | ---: | ---: |
| Ordinary write, median time/image | 0.481 s | 0.484 s | 0.476 s |
| Ordinary write, pixel throughput | 37.15 MB/s | 36.49 MB/s | 37.00 MB/s |
| Write plus `fsync`, median time/image | 0.599 s | 0.593 s | 0.583 s |
| Write plus `fsync`, pixel throughput | 29.43 MB/s | 29.76 MB/s | 30.56 MB/s |

These are TIFF serialization plus I/O timings for repeated copies of one real
frame. Ordinary writes may finish in a cache. `fsync` requests an OS flush, but
does not independently certify network-server or hardware power-loss durability.
The results show a consistent write penalty, not a general disk speed rating.

At 15 full RGB24 images/s, saving everything requires **265.4 MB/s** of pixel
throughput. The measured destination is far below that. RAM or a background
writer can absorb a short burst, but cannot sustain that mismatch indefinitely.
Saving only selected final images makes much more sense for the proposed workflow.
Deleting files after a benchmark saves space; it does not remove the time spent
writing them during acquisition.

The source folders total **6,745,430,161 bytes**. Of that, 6,724,499,200 bytes
(99.69%) are TIFFs. One raw buffer adds 17.70 MB. All original JSON, CSV, Markdown,
console text and PNG plots together occupy only **3.23 MB**.

| Retained image category | Images | Storage |
| --- | ---: | ---: |
| Save every frame | 150 | 2.654 GB |
| Save every fifteenth frame | 130 | 2.300 GB |
| Freshness tests | 30 | 0.531 GB |
| Repeated disk copies | 30 | 0.531 GB |
| RAM bursts exported afterward | 24 | 0.425 GB |
| Stability samples | 12 | 0.212 GB |
| First capture and suite references | 4 | 0.071 GB |

By suite: default 2.018 GB, longer 3.523 GB, flush 1.169 GB, plus the first
capture/raw pair. The longer selective-save phase alone retained 100 TIFFs,
approximately 1.77 GB. This is expected from the test settings, not evidence of
an accidental unlimited image queue.

The benchmark needed real writes to measure their cost, and saving the first raw
frame made the integrity check possible. Retaining every write-test output for
transport was unnecessary. A better future retention policy is to verify writes,
retain representative first/middle/last images and anomalous frames, and offer
explicit cleanup of successful benchmark outputs after the timed phase. Repeated
disk copies are especially disposable once verified. Keep complete initial
Z-stacks when they become available, because their image content is needed to
compare focus algorithms. No original files were deleted during this review.

**4. RAM and CPU behavior**

Streaming retained roughly 137–139 MB of process resident memory, not 6 GB. In
the longer stream, RSS rose from 136.81 to 138.68 MB across 1,500 frames. The test
keeps a Python dictionary of telemetry per frame (`timings.append(row)`), which
can explain gradual small growth. These data do not prove a perfectly flat memory
plateau, but show no full-image-per-frame accumulation during ordinary streaming.
The camera uses three SDK buffers, one application receive buffer, and transient
raw/decoded copies. OS filesystem caching is separate from process image storage.

The eight-image burst retained 141.56 MB of decoded pixels, peaking at 264.45 MB
RSS; acquisition took 0.50 s and export took another 4.68 s. The sixteen-image
burst retained 283.12 MB, peaked at 407.54 MB RSS, took 0.99 s to acquire, and
another 8.61 s to export. This demonstrates a bounded burst, not sustained
16 fps saving. The RAM drain is deliberately excluded from the reported FPS.

Streaming consumed about 0.77 CPU-seconds per wall second: roughly 77% of one
logical core's capacity, or 13% averaged over six cores. This does not mean the
whole PC was at 77% utilization. The reports show about 25 GB of available RAM
during these tests. CPU and RAM are encouraging for small-ROI processing, but
full-field detection, mosaics and multiscale analysis were not benchmarked.

**5. Image stability and its limits**

The stability test measures only a central 256 × 256 region. The cyan box in the
image overview marks it. It is about 1.11% of the full image. The representative
images show a soft textured field with a darker elongated feature; an identifiable
regular cross grid is not visible. This is adequate for an acquisition test but
not evidence that the cross detector or edge-width estimator works on the target.

| Stability phase | Logged duration | Mean gray level | Brightness SD / mean | Tenengrad mean | Tenengrad SD / mean |
| --- | ---: | ---: | ---: | ---: | ---: |
| Default, complete | 20.53 s | 100.747 | 0.180% | 617.92 | 1.122% |
| Longer, partial | 19.43 s | 94.869 | 0.576% | 605.03 | 1.029% |
| Flush, complete | 12.09 s | 103.289 | 0.142% | 622.13 | 1.038% |

The default and flush results support good short-term stability of the region's
average brightness. The longer phase's first 301 frames averaged 94.840 with
SD 0.241 (0.254%); its final frame jumped to **103.380**, approximately **9.0%**
above that preceding mean. The following acquisition failed. The last frame had
a 0.553 s delivery interval after the preceding sampled TIFF write, so that delay
alone does not identify the fault. Exposure and gain stayed at 5 ms and 794.
The final bright frame itself was not retained as a TIFF; its numeric measurements
survive. In a follow-up, the operator recalled no intentional changes during this
test and stated that the light stayed on, while allowing that something small
could have occurred. There is no affirmative evidence of another application
taking ownership or an intentional illumination adjustment. The brightness
change and camera error remain unexplained; their proximity does not prove a
shared cause.

The short-term sharpness-score scatter is about 1%. That is useful when assessing
whether a future focus curve rises clearly above its measurement variation, but
does not imply 1% focus-height accuracy. Converting score noise to a height error
requires a real score-versus-Z curve, calibrated motion, and repeat sweeps.

The mean absolute grayscale difference between successive frames is typically
4.1–4.2 on a 0–255 scale. Stable spatial averages coexist with per-pixel noise or
change; this statistic alone cannot separate sensor noise, vibration or specimen
motion. No maximum-valued RGB channel samples were recorded in the central ROI.
That is not a full-image saturation check or a measurement of black clipping.
The metrics took roughly 3.5–3.9 ms/frame at the median, encouraging for ROI work.

Mean intensity differs by several percent between the three separate suites.
The saved records and operator's recollection do not establish whether this came
from drift, handling, illumination, reopening behavior or settings not represented
by the CSV. The successful-phase
settings guard applies within a phase, not a guarantee of identical conditions
across the entire visit. A failed phase also loses its final settings-guard summary.

**6. Errors, recovery and what was not measured**

`visit_01` failed before its diagnostic phases with “Frame identity does not match
the physical DS-Fi3.” Its suite is incomplete and has no saved image. It is a
validation rejection, not a throughput result or proof of defective camera data.
The operator's subsequent explanation identifies the serial-equality check as
the condition removed to obtain the successful run; see the source-version note
above.

`visit_02/camera_long/stability` failed after 302 of 1,500 requested frames with
`CAM_GetImage: SDK error -10`. The supplied `DSCam.h` defines -10 as
`LX_ERR_ACCESSDENIED`. This error comes from camera retrieval, not from a TIFF
file-open operation; it is not evidence that the output folder permissions or
free space caused the stop. No decisive USB/driver/ownership diagnostic was saved.
The remaining phases succeeded after the suite reopened the camera, which is
encouraging evidence for subsequent-session recovery. The code does not retry
this error within `next_frame`, so unattended long runs are not yet established.
Nikon's C++ example continues after failed `CAM_GetImage` calls, but a robust
Python policy still needs bounded retries, error/event logging, and a firm timeout;
silently retrying indefinitely would hide persistent faults.

The motion transcript records “Nikon Z drive is not confirmed mounted.” Later,
the separate `test_nikon.py` attempts produce import errors and then a COM error
from `Nikon.LvMic.ZDrive.1`: **“No available instruments.”** The latter suggests
the COM component was reachable but did not expose a usable instrument. It does
not distinguish controller configuration, connection state, ownership, physical
hardware availability or initialization requirements. A camera USB connection
does not itself establish a Nikon microscope-control connection.

`motion-status --xy` enters the Z context first, so its Z failure prevents a useful
XY result. There is no basis here to declare the Tango stage either working or
broken. The PowerShell helper was separately blocked by script execution policy;
the manually invoked Python tests did run. That policy error is unrelated to
camera performance. Several transcript commands have no captured external output;
their presence alone does not establish success. No completed NIS metadata export,
controller-status file, stack manifest, focus-site result or height-plane report
is present in the returned visit folders.

Consequently this visit does **not** measure micrometres per pixel, calibrated Z
units, Z/XY travel or settling, focus repeatability, height uncertainty, grid pitch,
cross identification, sample tilt/flatness, or behavior across 5×–100× objectives.
The objective and specimen identity were not recorded in the camera reports.
The Gaussian-second-derivative experiments in `Learning` were not exercised by
these tests; the stability sharpness score is Tenengrad.

**7. Fresh-frame timing and the next useful milestone**

The freshness routine alone took a median **240–244 ms**, with 95th percentiles
253–292 ms. Its guard is 2 × 5,000 + 22,933 = **32,933 microseconds**; it then
retrieves three distinct frames and returns the last. This is consistent with
the recorded approximately quarter-second delay. TIFF saving adds about 0.48 s,
or about 0.59 s with `fsync`, explaining the low full-phase FPS.

Without image writes, this routine would allow only about four returned samples
per second under these conditions, before movement and settling. That is an
estimate from its measured call latency, not a tested automated-stack rate.
The 16.4 fps stream result must not be used as a prediction of distinct Z-height
measurements per second. The test does not move the microscope and cannot prove
that the returned exposure began after a future move settled.

The next visit should first reconcile the repository's serial check with the
reported working laboratory change and reproduce one capture, then compare
local-storage writes against the measured network
path. Use a longer no-image-save stream with bounded failure logging and notes
about any other software or illumination changes. Preserve representative originals
and an anomaly-triggered image, not every routine benchmark TIFF. Recovering
read-only Z instrument status, units and limits is the next motion milestone;
do not guess a conversion factor or interpret a COM registration as a working drive.

Once a real focused cross field and verified Z control are available, acquire
one carefully bounded stack through a single site, retaining that complete stack
and requested/actual Z readbacks. It can then answer the questions this visit
cannot: whether a focus peak is identifiable, which metric is most repeatable,
whether images correspond to settled positions, and what the achievable height
uncertainty is. Broader grid/plane calibration should follow that measured result.
