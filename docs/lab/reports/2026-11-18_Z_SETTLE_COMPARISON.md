# Z settling comparison, 18 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

BOLOTIN18, 5x EPI objective, DS-Fi3 RGB24, 40 ms manual exposure, gain code
200, trigger off. The operator approved the 63 to 67 um interval. The drive
started at and returned to 67.00 um on each of four forward/reverse stacks.
Each run sampled five heights spaced 1 um apart, with two saved 512 x 512
crops per visit. The only adjusted parameter was the stable-readback minimum,
in the order 0.4, 0.1, 0.1, 0.4 seconds. The standard camera freshness guard
and 0.02 um Z tolerance remained active.

| Measurement | 0.4 s | 0.1 s |
| --- | ---: | ---: |
| Mean move and settle per visit | 0.800 s | 0.461 s |
| Mean move and acquire first image per visit | 1.314 s | 0.978 s |
| Mean full two-pass stack with two images per visit | 18.188 s | 14.434 s |

The shorter delay saved 0.339 s in move and settle and 0.335 s through
the first image per visit. The complete stack took 20.6% less time.

Across ten matched height/direction pairs, averaging the two runs per
condition, the maximum absolute fast/control differences in the first
saved frames were 0.255% for LoG energy, 0.213% for Tenengrad, and 0.048%
for mean brightness. The two 0.4 s runs differed by up to 0.280%, 0.301%,
and 0.103% respectively. The mean absolute grayscale pixel difference was
1.71 levels out of 255 between the adjacent fast and control runs and 1.74
between the two control runs. All image settings checked by the analysis
matched across runs. This comparison found no consistent sharpness penalty
at the tested delay. Both conditions gave flat focus curves, so focus-peak
accuracy could not be evaluated. Repeat on a sharply focused target at
higher magnification before generalizing the setting.

The first 50x preflight detected the mounted 5x objective and stopped.
After approval for 5x, the first stack subprocess reported "No available
instruments" before any acquisition or movement. The successful trial kept
the confirmed Nikon connection and standard RelativeZ stack collector in
one process. The default settle setting was not changed.

Data on BOLOTIN18:
`C:\src\flakefinder\settle_comparison_20261118_172723_085025`.
The directory contains the experiment parameters, four runs, original
crops, and the paired analysis in `comparison.json`.
