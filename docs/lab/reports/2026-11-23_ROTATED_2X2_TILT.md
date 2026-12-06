# Stage-rotated plane comparison, 23 November 2026

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

The operator turned the stage 90 degrees without remounting the sample, then identified the same starting cross. The rotated scan visited down first, then left. It used two frames per height, sigma-2 LoG and the same 50x camera mode as the sparse grid. The rotary native position was stable throughout.

Unweighted plane fits use measured motor XY and the increasing-Z focus peak. Slope is in µm/mm. The tilt angle is atan of the gradient magnitude after converting slope to a dimensionless ratio.

| Dataset | Crosses | X slope | Y slope | Tilt (degrees) | RMS residual |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original 2x2 | 4 | -1.3159 | -1.1552 | 0.10032 | 0.0034 µm |
| Original sparse 9x9 | 25 | -1.2209 | -0.9086 | 0.08720 | 0.0576 µm |
| After stage turn 2x2 | 4 | -1.3987 | +0.4012 | 0.08337 | 0.0130 µm |

The earlier 2 by 2 used one frame and sigma 1. The sparse 9 by 9 used the same scoring and repeats as the rotated scan over a larger area. Cross correspondence for the rotated scan is based on the operator's landmark identification. These differences matter when attributing the slopes to the sample, platform or fixed setup.

Rotated run, images, and machine-readable fit: C:\src\flakefinder\rotated_2x2_20261123_170254_553225.

## Sample counter-rotation

All four sites passed after the operator restored the sample's original orientation on the still-rotated holder. Rotary native readback was 161.6000 before and after. The fitted X and Y slopes were −1.4084 and −0.1250 µm/mm, giving 0.08101° tilt. The plane RMS residual was 0.0035 µm, and the largest forward/reverse difference was 0.0503 µm. Capture used 40 ms, gain 100, two frames per height and LoG sigma 2.

The ideal 90° model gives a 0.372 µm/mm sample-following component and a 0.570–0.731 µm/mm rotary-platform-following component, depending on which original plane is used. These magnitudes are invariant to the sign convention for the turn. The fixed vector is sign-dependent. Re-seating, differences in footprint and changes in focus scoring between baselines limit the attribution.

Data and conditional component fits are in C:\src\flakefinder\counter_rotated_2x2_20261123_171114_534033.
