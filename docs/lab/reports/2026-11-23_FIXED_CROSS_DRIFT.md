# 50× fixed-cross focus drift, 2026-11-23

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Tested whether the best-focus Z or stationary sharpness changes over a few minutes, and whether sweep direction shifts the fitted peak. A repeatable shift larger than the fit uncertainty would inform a longer drift test or the scan direction. The run was configured to stop on position feedback faults and preserve the samples collected up to that point.

On BOLOTIN18, at the final cross from the counter-rotated 2 × 2, the test made three upward/downward sweep pairs from 623.40 to 624.60 µm in 0.20 µm steps. Two consecutive frames per height were scored on a tracked cross ROI using LoG at sigma 2 px. The DS-Fi3 used 40 ms exposure and gain code 100. Four stationary windows at 624.00 µm bracketed the pairs. The run finished in 161 seconds and reported the same starting and final XY (42.5972, 29.0585 mm) and Z (624.00 µm). There were no XY commands.

| Pair | Upward fit (µm) | Downward fit (µm) | Up minus down (µm) |
| --- | ---: | ---: | ---: |
| 1 | 624.043 | 624.022 | +0.021 |
| 2 | 624.051 | 624.020 | +0.031 |
| 3 | 624.003 | 623.994 | +0.009 |

All six fits passed the fit checks. Their reported uncertainties were 0.058–0.126 µm. The pair-average fitted peak shifted by −0.034 µm between the first and third pair, with all six fitted peaks spanning 0.057 µm. These shifts are smaller than the individual fit uncertainties. In pair 3 the raw sampled maxima were 624.20 µm going up and 623.80 µm going down, illustrating the sensitivity of a single sampled maximum. The test resolved no systematic focus drift or sweep-direction offset over this interval.

All 64 stationary readings reported 624.00 µm. Window mean LoG scores ranged from 0.5874 to 0.5929. Within-window variation (standard deviation as a percentage of the mean) was 0.16%, 0.69%, 0.26%, and 2.09% in order. This fixed-cross test measured short-term focus repeatability. A repeated grid would measure cross relocation and longer runs would probe thermal drift.

Local evidence: `C:\src\flakefinder\drift_test_20261123_172018_440797`. It contains `drift.json`, 84 lossless sweep ROI images, one full-frame reference, and the executed protocol.

