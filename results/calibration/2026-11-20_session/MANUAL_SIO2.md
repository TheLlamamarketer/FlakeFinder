# Manual SiO₂ focus plane comparison

[Banded 2D comparison](manual_sio2_tilt_comparison.png) · [Transcribed heights and residuals](manual_sio2_focus.csv)

The manual SiO₂ survey contains all 36 points on a 6 × 6 grid spanning 7.610 × 6.979 mm. In the supplied coordinate convention, an ordinary least-squares fit gives

```text
Z (µm) = 629.9528 − 0.5388 × (X − 3.805) + 0.5837 × (Y − 3.4895)
```

The supplied uncertainties were ±0.0001 mm on X and Y and ±0.05 µm on Z for every measurement. The fit uses equal weights. Residuals are measured Z minus predicted Z. Their RMS is 0.203 µm, median absolute value 0.130 µm, and maximum absolute value 0.461 µm at X 1.522 mm, Y 1.3958 mm. The largest positive residual is +0.444 µm at X 4.566 mm, Y 0 mm. All six sites at Y 1.3958 mm are below the fit except X 6.088 mm, which lies essentially on it. This structure may include manual focus variation, spatial height variation or both. Withholding each complete row in turn gives X slopes from −0.546 to −0.530 and Y slopes from +0.564 to +0.625 µm/mm.

| Dataset | X slope (µm/mm) | Y slope (µm/mm) | Magnitude (µm/mm) | Inclination | Fit evidence |
| --- | ---: | ---: | ---: | ---: | --- |
| Manual SiO₂ | −0.539 | +0.584 | 0.794 | 0.0455° | 36 points, 0.203 µm RMS |
| November 20 outer | −0.985 | −0.563 | 1.135 | 0.0650° | Three fitted corners; independent center −0.310 µm |
| November 20 fast 3 × 3 | −1.041 | −0.498 | 1.154 | 0.0661° | Nine points, 0.042 µm RMS on a roughly 0.4 mm patch |
| Original 3 × 3 | −0.821 | +0.008 | 0.821 | 0.0470° | Five fit inliers out of six verified sites |
| Narrow 2 × 2 | −1.149 | −0.387 | 1.213 | 0.0695° | Four points with fallback |
| Wider 2 × 2 | −1.601 | −0.417 | 1.654 | 0.0948° | Four points; three directional gaps near 0.2 µm |

The outer and fast planes differ by 0.086 µm/mm in their slope vectors and have virtually the same inclination. Their magnitudes are 43% and 45% greater than the manual plane. The outer plane differs from the manual one by 0.341 µm/mm in magnitude, or 0.0195° in inclination. The reported horizontal vectors differ in direction by 77.0° for manual versus outer and 72.9° for manual versus fast, if the supplied manual X/Y directions agree with Tango stage X/Y.

The manual coordinate origin may differ without affecting the slope. Axis directions, orientation and mounting are unrecorded for the manual sample. If manual Y was reversed, the Y slopes nearly agree for manual and outer, within 0.020 µm/mm, while the X slopes still differ by 0.447 µm/mm. An in-plane rotation or reflection preserves tilt magnitude, so the magnitude difference survives any such coordinate correction. Both comparisons assume equivalent coordinate and focus scales. The results cannot isolate what changed mechanically between sessions.

The figure shows the three best-supported comparisons. Gray bands represent fitted height and the shared color scale represents measurement minus plane. The manual and outer bands are 1.0 µm apart. The local fast-map bands are 0.05 µm apart. The outer corner without a verified height is shown with a cross.
