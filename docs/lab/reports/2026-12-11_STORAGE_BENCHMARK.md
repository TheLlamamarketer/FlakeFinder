# Lossless storage benchmark on saved microscopy TIFFs

**ZSTD 5 with horizontal prediction is the best replacement candidate when PNG-like size matters.** Across this sample it was 1.7% smaller than PNG level 3 at the median and 0.1–4.9% smaller on individual inputs. Its median paired end-to-end speedup was 6.7×. ZSTD 1 with horizontal prediction was the faster choice for a 4.4% median size cost. Both used less process CPU time per frame than PNG on this host.

![File size and end-to-end processing time for each codec](2026-12-11_STORAGE_TRADEOFF.png)

## Measurements

Seven native 2880 × 2048 RGB24 TIFFs span 5× and 50×, recorded iris settings from 1.2 to 8.5 mm, and exposures from 13 to 97.4 ms. They include homogeneous substrate, a chip boundary, gold crosses and WSe₂-rich fields. The 5× iris setting is unavailable in the selected records. Three passes gave **357 verified conversions**. The baseline uses the existing `write_png` at level 3. ZSTD and Deflate use tifffile with its normal threading. LZW uses Pillow/libtiff on this installation. The existing camera metadata is the JSON `ImageDescription`; every key and value, including the native SDK header, survived. Every output had identical pixel values, shape and dtype. TIFF layout and codec tags are written for the new container.

| Codec | Size vs. PNG 3 | Encode speedup | Decode speedup | Verified wall ms | Process CPU ms | RSS peak / growth MiB | Encode / verified frames/s | Pareto |
|---|---:|---:|---:|---:|---:|---:|---:|:---:|
| PNG 3 | 100.00% | 1.00× | 1.00× | 633.4 | 641 | 160 / 40 | 1.8 / 1.6 | |
| ZSTD 1 | 132.79% | 43.49× | 6.15× | 35.7 | 203 | 155 / 35 | 78.8 / 28.0 | Yes |
| ZSTD 1 + H | 104.39% | 39.37× | 1.42× | 66.8 | 188 | 157 / 46 | 70.0 / 15.0 | Yes |
| ZSTD 3 | 129.18% | 35.57× | 5.73× | 38.4 | 219 | 154 / 36 | 64.1 / 26.0 | Yes |
| ZSTD 3 + H | 104.77% | 33.94× | 1.44× | 68.1 | 234 | 157 / 45 | 61.1 / 14.7 | |
| ZSTD 5 | 116.08% | 15.11× | 6.11× | 61.6 | 328 | 153 / 44 | 26.2 / 16.2 | Yes |
| ZSTD 5 + H | 98.33% | 13.37× | 1.43× | 93.4 | 438 | 155 / 45 | 24.0 / 10.7 | Yes |
| ZSTD 9 | 117.15% | 5.96× | 6.14× | 116.6 | 750 | 160 / 48 | 10.5 / 8.6 | |
| ZSTD 9 + H | 99.25% | 5.25× | 1.41× | 160.3 | 922 | 166 / 39 | 9.2 / 6.2 | |
| Deflate 1 | 197.43% | 47.43× | 5.11× | 35.8 | 172 | 158 / 44 | 85.2 / 27.9 | |
| Deflate 1 + H | 180.11% | 42.11× | 1.41× | 67.2 | 219 | 159 / 50 | 75.9 / 14.9 | |
| Deflate 3 | 124.30% | 21.61× | 6.23× | 49.5 | 250 | 150 / 35 | 39.2 / 20.2 | Yes |
| Deflate 3 + H | 104.85% | 21.41× | 1.46× | 78.7 | 312 | 166 / 44 | 38.4 / 12.7 | |
| Deflate 6 | 119.35% | 11.50× | 6.13× | 76.2 | 438 | 166 / 38 | 20.7 / 13.1 | |
| Deflate 6 + H | 98.15% | 6.40× | 1.43× | 142.5 | 734 | 157 / 41 | 11.5 / 7.0 | Yes |
| LZW | 145.97% | 4.12× | 1.20× | 197.6 | 203 | 170 / 57 | 7.2 / 5.1 | |
| LZW + H | 98.38% | 4.69× | 1.28× | 175.1 | 172 | 168 / 40 | 8.5 / 5.7 | |

H means horizontal prediction. Size and speedups are medians paired against PNG 3 on the same input and pass. Complete wall time includes reading the source and its metadata, encoding and writing the result, reopening and decoding it, and checking pixels and metadata. Files are closed normally using the local filesystem cache. The test did not force durable writes. CPU is the median process CPU time across all codec threads, so it can exceed wall time. RSS shows the largest sampled process RSS and median per-trial increase from the starting RSS. Sampling and allocator reuse can miss brief peaks. Timings are from Hematite, Ryzen 7 7800X3D, Windows 11, Python 3.14.2, tifffile 2026.10.15, OpenCV 4.13.0 and Pillow 12.0.0 with libtiff 4.7.1.

## Background throughput

The saved December 4 20× raster wrote **24 full frames in 13.952 seconds** across 12 tiles, or **1.72 frames/s** sustained. The median intra-tile frame interval was **62.5 ms**, equivalent to **16 frames/s** during the two-frame burst. On Hematite, one conversion job at a time sustained **10.7 verified frames/s** with ZSTD 5 + H and **15.0** with ZSTD 1 + H, about **16%** and **11%** of their predicted wall-time capacity at the recorded route cadence. PNG 3 sustained **1.58 verified frames/s**, about **109%** of one worker's capacity at that cadence. The two preferred ZSTD configurations exceeded the burst rate for encode/write alone. Reading and verification put both below the burst rate, so a queue must absorb intra-tile bursts. These are projections using saved acquisition timestamps and home-computer timings. Concurrent disk use and camera workload on BOLOTIN18 were outside the benchmark.

## Replay

The [source manifest](2026-12-11_STORAGE_SOURCES.csv) records the exact native TIFFs. The [individual trials](2026-12-11_STORAGE_TRIALS.csv) and [codec summary](2026-12-11_STORAGE_CODECS.csv) are included for direct review. Source TIFFs remain in the lab archive. With that archive mounted at `../lab-data`, run from the repository root:

```powershell
python -m flakefinder research-storage-benchmark --source-root ../lab-data --sources docs/lab/reports/2026-12-11_STORAGE_SOURCES.csv --cadence-run ../lab-data/2026-12-04/flakefinder/dec04-candidate/final-raster-20x/tiff/run.json --output .local/dec11-review --repeats 3
```

The benchmark runs offline and writes its encoded specimens only to temporary storage. A separate offline check of the scan writer averaged a saved 1.2 mm WSe₂ pair to 4.90 MB at ZSTD 5 and 5.26 MB at ZSTD 1. The clipped 4 mm pair remained as two TIFFs. Both settings reproduced their intended output pixels and camera metadata exactly. The live scan path was exercised with fixtures.

## Direct TIFF writer under recorded raster timing

The replay uses `save_scan_tile`, the TIFF writer used during acquisition. It uses the same one-worker, one-pending-tile policy as the raster, including waiting for the previous write before capturing the next field. Each field uses the saved 20× route's timing after subtracting its original TIFF storage time. The two frame deliveries retain their recorded offset. The source TIFFs are decoded before timing. Each simulated capture copies the selected representative RGB frame, with the same source repeated within a pair so every codec sees identical pixels. This measures storage and scheduling. It does not measure averaging's impact on noise or compressed size for two independent camera samples.

Pair-versus-pair runs isolate compression. Mean-versus-mean runs include the existing stationary-pair and saturation checks and measure the same product at each compression setting. A producer-only control measures the scheduler, memory copies and journal without TIFF work. The replay measures real CPU and sampled memory on the workstation. Stage and camera intervals come from the saved trace. Nikon SDK and live driver contention on BOLOTIN18 remain unmeasured. As in acquisition, the writer closes each TIFF through the OS cache.

| Product | Storage | Fields/s | Writer p95 (ms) | Final drain (ms) | Average CPU cores | Peak RSS (MiB) | MB per route |
|---|---|---:|---:|---:|---:|---:|---:|
| Producer only | None | 0.872 | 0 | 3 | 0.011 | 224 | 0 |
| Original pair | Uncompressed TIFF | 0.869 | 13 | 16 | 0.019 | 224 | 424.7 |
| Original pair | ZSTD 1 + H | 0.868 | 44 | 42 | 0.232 | 234 | 141.5 |
| Original pair | ZSTD 5 + H | 0.863 | 114 | 115 | 0.685 | 244 | 133.7 |
| Pair mean with fallback | Uncompressed TIFF | 0.860 | 174 | 170 | 0.202 | 244 | 247.8 |
| Pair mean with fallback | ZSTD 1 + H | 0.858 | 192 | 196 | 0.315 | 253 | 82.1 |
| Pair mean with fallback | ZSTD 5 + H | 0.854 | 260 | 267 | 0.579 | 263 | 77.5 |

Each value is the median of two 12-field passes. All 12 passes with a writer had zero blocks at the pre-capture barrier. The previous write was still in progress at the start of 11 of the 12 fields per pass, and the queue never exceeded one pending tile. For the matched pair comparison, switching from uncompressed TIFF to ZSTD 5 raised the writer p95 by 101 ms and peak RSS by about 20 MiB. Field cadence fell by about 0.7% and output size fell by 68.5%. The producer-copy p95 was 4.66 ms uncompressed versus 4.73 ms with ZSTD 5. Journal-write p95 was 2.24 versus 2.45 ms. Those host-side checks show little foreground delay at the tested cadence. The mean policy averaged 10 fields and retained two frames for each of the other two.

![Raster replay cadence, writer time, CPU and memory](2026-12-11_STORAGE_RASTER_REPLAY.png)

The [per-pass results](2026-12-11_STORAGE_RASTER_REPLAY.csv) and [per-field timings](2026-12-11_STORAGE_RASTER_REPLAY_FIELDS.csv) include backlog, processor time, RSS growth and producer timings.

Reuse the command above with `--raster-replay --repeats 2` to generate the per-run and per-field timing tables and figure.
