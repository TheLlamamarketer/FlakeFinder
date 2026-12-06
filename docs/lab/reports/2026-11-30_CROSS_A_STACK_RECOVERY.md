# Cross A 50× stack recovery · 30 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The stationary comparison on BOLOTIN18 stopped when Windows returned WinError 5 while replacing the focus journal (stack.json.tmp → stack.json). The error identifies the failed filesystem operation. The underlying cause is unresolved. No automatic return move was attempted after the failure.

The stationary output contains 46 PNG regions of interest, 46 journal frame entries and 46 CSV rows. All journaled image paths exist. There are 13 complete forward pairs (650.05–652.45 µm) and 10 complete reverse pairs (652.45–650.65 µm). The three missing reverse pairs were planned at 650.45, 650.25 and 650.05 µm. The fast run completed all 26 pairs.

Replaying the saved paired LoG scores through the production focus fitter on the 23 shared direction/Z positions gave four accepted fits. The timing comparison uses the 22 intervals between consecutive matched pair completions.

| Mode | Forward peak (µm) | Reverse peak (µm) | Median pair interval (s) |
| --- | ---: | ---: | ---: |
| Fast | 651.848 | 651.753 | 0.404 |
| Stationary, partial | 651.877 | 651.790 | 2.275 |

At this site the fast sweep took about one-sixth of the stationary time per matched interval, with a peak 0.029 µm lower forward and 0.036 µm lower in reverse. This is usable evidence for the focus comparison and matched-interval timing. End-to-end stationary timing and the three missing pairs would require a complete run.

Source files are under C:/src/flakefinder/monday-20261130-112113/cross-A on BOLOTIN18 in stack-speed50-fast, stack-speed50-stationary and stack-speed50-comparison.json. Recovery was offline using the original acquisition records.
