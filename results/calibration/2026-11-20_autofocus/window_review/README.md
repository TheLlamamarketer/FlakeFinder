# Search-window coverage and RGB focus review

[Matched RGB curves](matched_rgb.png) · [Matched RGB estimates](matched_rgb.csv) · [Same-frame nested-window audit](nested_fine_windows.csv) · [Full benchmark](../REPORT.md)

## How to interpret the outcome

An interior peak has samples on each side. A lower- or upper-endpoint maximum supplies a direction to investigate. It leaves the peak position unresolved, so the audit records the endpoint and withholds the fit. The last three scores are also checked for a strictly rising trend toward the endpoint. A shallow interior peak, two competing peaks, and a rejected fit are separate outcomes. The **8% peak-to-trough span gate** is a benchmark rule. A curve below it can still contain real focus information.

## Same-frame window comparison

The same 18 fast-grid fine sweeps were replayed in nested total windows of 0.8, 1.2 and 1.6 µm, all at the native 0.2 µm spacing and original center. This isolates window width from motion order, spacing and centering. The figures are accepted three-point fits out of 18.

| Metric | 0.8 µm | 1.2 µm | 1.6 µm |
| --- | ---: | ---: | ---: |
| LoG σ=1 | 9 | 18 | 18 |
| LoG σ=2 | 0 | 18 | 18 |
| Tenengrad | 0 | 14 | 18 |
| Brenner X | 0 | 1 | 18 |
| Brenner Y | 0 | 14 | 18 |
| Gradient energy | 0 | 0 | 18 |
| Laplacian variance | 0 | 0 | 0 |
| Modified Laplacian | 0 | 0 | 0 |
| Normalized variance | 0 | 0 | 0 |

Most of the narrow-window rejections for the first six methods were shallow **interior** peaks. For fits valid in both windows, the additional samples confirmed sufficient score span and the local fitted peak was unchanged. The physical ±0.4 and ±0.6 µm direct-window trials were separate acquisitions with different seeds. For LoG σ=1 they returned 1/6 and 4/7 usable directional fits. The remaining curves included one and two endpoint maxima, respectively. A directional fit is one sweep, and the original capture required additional checks before accepting a whole site.

With whole saved crops, both Laplacian measures were too shallow on most local windows. The wide replay first accepted both directions at **615–635 µm** for variance of Laplacian and **600–670 µm** for the modified Laplacian. These are tested windows on one cross at 2.5 µm spacing. The same fine images with a fixed edge mask gave both methods 18/18 usable fits at a total range of **1.6 µm**. Normalized variance peaked at the upper sampled endpoint in every fine window. The wide sweep bracketed it, but its fit was about 3.3 µm above grayscale LoG σ=1 on the same recorded frames.

## RGB and grayscale

The wide-stack stage position and fast-grid site `r002_c002` agree within roughly 0.1 µm in the saved nominal stage readings. The wide frames were cropped to the exact 512 × 512 sensor rectangle used for the fast fine stack. These remain separate visits with different sampling.

- **LoG σ=1 blue** peaked at the lower endpoint in **18/18** fast fine sweeps, and the last three scores rose toward that boundary in every case. On the wide matched crop at `r002_c002`, blue gives fitted peaks of **624.16 and 623.86 µm**, below the fast fine window floor of **624.80 µm**. This is positive evidence of inadequate range at that site, with no position estimate from the censored fine curves.
- **LoG σ=2 red** peaked at the lower endpoint in **14/18** fast fine sweeps. Red was bracketed in all nine 3.0 µm fast coarse sweeps. Blue showed the opposite coverage pattern. It was bracketed in all 18 fine sweeps but had a lower-endpoint maximum in all nine fast coarse sweeps. On the matched wide crop, blue's fitted peak was near **622.5 µm**, versus approximately **625.4–625.5 µm** in the fine window. The separate visits and coarse spacing prevent identification of a single detailed curve. They do show that a well-behaved local peak can differ from the strongest peak found over the larger interval.
- **Tenengrad red and blue** each hit the lower endpoint in **17/18** fast fine sweeps. The matched wide crop brackets both. Red fits to about **624.7 µm**, blue to **622.9–623.2 µm**, and green to about **627.0 µm**. Modified Laplacian on that wide crop still gives shallow or inconsistent green and blue results.
- **Offset direction repeats, magnitude varies.** The LoG σ=1 red-minus-green fine offsets are **−0.435 to −0.298 µm** across the fast grid and **−0.522 to −0.309 µm** across the eight verified outer fine sweeps. Their medians are −0.376 and −0.425 µm. The fast-grid LoG σ=2 blue-minus-green local offsets are **−0.569 to −0.319 µm**, median −0.478 µm. LoG σ=1 grayscale tracks green fairly closely on these fine curves, with green **+0.059 µm** above grayscale at the median. The corresponding gap for σ=2 is **+0.342 µm**.

For another RGB comparison at 50×, a total window around **8 µm** centered on a known grayscale peak is a reasonable starting design from these data. Sample it at **0.4 µm** to locate the channel peaks, then compare bracketed neighborhoods at **0.1–0.2 µm**. Keep identical pixels, illumination and ROI across methods and save the actual Z and per-frame exposure. If an endpoint trend persists, report the coverage limit and extend only within the approved bounds. A neutral edge helps isolate optical effects. A real flake edge determines whether a channel improves the actual image the project needs.

## Reproduce the two audits

```powershell
python -m flakefinder.analysis.autofocus_window_review --archive "C:/Users/Alexander/Documents/Uni/Bachelor/FlakeFinder_2026-11-20" --benchmark "results/calibration/2026-11-20_autofocus" --output "results/calibration/autofocus_window_review_repeat"
```
