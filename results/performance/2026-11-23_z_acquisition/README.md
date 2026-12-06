# Historical Nikon Z and DS-Fi3 measurements · 23 November 2026

The files below preserve the original timing evidence. The [current performance summary](../../../docs/performance/README.md) documents the newer paired-frame results. The old source review and interpretation remain in Git at `8c0f55d` under `docs/performance/z_acquisition_latency/`.

## Archived BOLOTIN18 measurements replayed on Hematite

- [Results and distributions](recorded/results.json) includes stepped timing, cadence, candidate-focus fits and full mapper summaries. [Run provenance](recorded/run.json) records the command, archive path, host, revision and source digests.
- [Bursts](recorded/bursts.csv) contains per-move readback and delivery boundaries. [Candidates](recorded/candidates.csv) contains per-frame identity, delivery and optical differences for each readiness strategy.
- [Cycles](recorded/short_cycles.csv) gives each controlled cycle's wall time, component boundaries, direction, step and readback error. [Pairs](recorded/short_pairs.csv) records the same-height early, later and replayed frame combinations.

## Hematite software measurements

- [Configuration](software/results.json), [run provenance](software/run.json) and [distributions](software/trace_summary.json) describe the offline timings. The raw trace is preserved as `results/performance/2026-11-23_z_acquisition/software/trace.jsonl` under the baseline archive. The ABI benchmark uses recorded pixels with a synthetic camera header, and the getter control uses a Python object. [Archive manifest](../../../docs/inventory/archive.csv)

Original image and metadata files are in the 20 November archive.
