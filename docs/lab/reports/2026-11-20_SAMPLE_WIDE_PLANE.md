# Sample-wide plane check

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

20 November 2026, BOLOTIN18. The operator taught four outer crosses with stationary viewer snapshots at 50x.
The same physical lattice calibration predicts about 39 intervals along each side. The center target was snapped to a lattice cross and checked independently.
The run used a wide coarse focus search and the standard forward and reverse fine verification. The 25-visit every-other-cross plan is included as an offline design.

Run state complete. 4/5 accepted. Acquisition time 211.2 s.

| Site | XY target (mm) | Measured focus Z | Direction gap or status |
| --- | --- | --- | --- |
| top_left | 48.6860, 19.9949 | 621.977 µm | 0.054 µm |
| top_right | 40.8875, 20.1874 | 629.552 µm | 0.011 µm |
| bottom_left | 48.8766, 27.7934 | sampled maximum 620.200 µm | coarse_shifted_peak_at_stack_boundary |
| bottom_right | 41.0782, 27.9854 | 624.971 µm | 0.011 µm |
| center | 44.9796, 23.8879 | 623.124 µm | 0.017 µm |

Plane fitted to 3 accepted outer points. Tilt is -0.985 µm/mm in X and -0.563 µm/mm in Y. The largest fitted corner residual is 0.000 µm.
Three points define a plane exactly. Their residual cannot test planarity.
The plane predicts 617.394 µm at bottom_left. The run retains its measured boundary scores. This predicted value has no independent focus verification.
The held-out center was predicted at 623.434 µm and measured at 623.124 µm, a signed residual of -0.310 µm.
The earlier nine-site patch has median signed error -0.293 µm against this plane. These heights were measured earlier and include any drift between runs.

The outer TIFFs document XY landmarks. Their viewer Z readbacks describe the stationary preview height. The independently acquired focus values are in the scan data.
The sample-wide result probes corners and center. Local variation between those sites remains unmeasured.

The archive preserves the source TIFFs, labeled positions, two offline plans, acquired images, and any available focus curves and per-frame readbacks.
