# Nikon Z and DS-Fi3 latency measurements

[Source review and benchmark results](../../../docs/performance/z_acquisition_latency/BENCHMARK_RESULTS.md)

## Archived BOLOTIN18 measurements replayed on Hematite

- [Results and distributions](recorded/results.json) includes stepped timing, cadence, candidate-focus fits and full mapper summaries. [Run provenance](recorded/run.json) records the command, archive path, host, revision and source digests.
- [Bursts](recorded/bursts.csv) contains per-move readback and delivery boundaries. [Candidates](recorded/candidates.csv) contains per-frame identity, delivery and optical differences for each readiness strategy.
- [Cycles](recorded/short_cycles.csv) gives each controlled cycle's wall time, component boundaries, direction, step and readback error. [Pairs](recorded/short_pairs.csv) records the same-height early, later and replayed frame combinations.

## Hematite software measurements

- [Configuration](software/results.json), [run provenance](software/run.json), [distributions](software/trace_summary.json) and [raw trace](software/trace.jsonl) capture the offline timings. The ABI benchmark uses recorded pixels with a synthetic camera header, and the getter control uses a Python object.

Original image and metadata files are in the 20 November archive. Live component results will be written on BOLOTIN18 after normal ownership is confirmed. Physical motion requires the reviewed plan code.
