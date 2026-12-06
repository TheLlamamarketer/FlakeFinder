# Wide-area cross focus check, 2026-11-23

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../../operation.md) and [scientific evidence](../../scientific_evidence.md).

Four corner TIFFs established the positions of the same 50× cross lattice after sample counter-rotation. The side lengths measured about 7.8 mm and spanned 39 cross intervals. The plan used those intervals to target a cross near the geometric center and up to four edge midpoints. The approved bounds were X 39.0–47.2 mm, Y 25.4–33.7 mm, Z 600–700 µm.

Each corner began at its taught Z of 624 µm with a coarse ±8 µm search and a 1 µm step. A fine sweep used 0.2 µm spacing in both directions with two frames per height. The score used LoG sigma 2 px. The protocol allowed one adjusted search after an optical rejection. A controller or position fault ended motion.

Run status failed. Accepted 4/9 sites and 4/4 corners. Preserved 348 lossless measurement crops.

| Site | Focus Z (µm) | Direction gap (µm) | Residual to corner plane (µm) | Outcome |
| --- | ---: | ---: | ---: | --- |
| bottom_right | 628.346 | 0.082 | -0.052 | accepted |
| bottom_left | 618.783 | 0.161 | 0.052 | accepted |
| top_left | 619.927 | 0.144 | -0.052 | accepted |
| top_right | 629.699 | 0.212 | 0.052 | accepted |
| center | — | — | — | incomplete. RuntimeError: Invalid Tango position response: '@@@-.' |
| right_middle | — | — | — | unvisited |
| top_middle | — | — | — | unvisited |
| left_middle | — | — | — | unvisited |
| bottom_middle | — | — | — | unvisited |

Plane from 4 corner sites: X slope -1.241 µm/mm, Y slope -0.146 µm/mm, magnitude 1.250 µm/mm (0.0716°).
The earlier counter-rotated 2 × 2 near the planned center had signed residuals from -0.933 to -0.893 µm against the corner plane. These four points were measured earlier at the same holder orientation.

Acquisition stopped on this error: \`RuntimeError: Invalid Tango position response: '@@@-.'\`.

Raw lab data: \`C:\src\flakefinder\sample_plane_20261123_173715_537436\`. \`focus_position_summary.csv\` contains the accepted and provisional values. The full search evidence remains in run.json, sweep_images.jsonl, and the lossless crops.
