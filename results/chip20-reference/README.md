# December 2 | 20× reference check

[Chip and terrace detail](chip.png) · [Paired fields](matches.png) · [Site 11](site11.png) · [Sensor profiles](radial.png)

| Field | Outcome with frozen masks | Evidence |
|---|---|---|
| Isolated 1L, site 1 | Recovered | Operator identified by appearance, no PL measurement. Four views, one union. Prior annotated coverage 92%. |
| Main, site 138 | Recovered by subdivision | Operator reports PL confirmation of both 1L and 2L here. A/C 1L-like, B 2L-like in both views. The empirical reference includes this terrace. |
| 63 | Apex missed | Four views of the upper tip. Strong halo. Largest local 1-like component falls from 175 to 26 binned pixels after opening, below 40. |
| 145 | Partially covered | Center maps to the upper shoulder near the frame boundary. The re-centered view contains a retained 2-like band nearby. |
| Right A | Missed | 36% 2-like seeds in the sampling box. A 7 µm connected trace disappears during opening. |
| Right B | Missed | Positive red and green exceed both templates even under a 4 px shift. |
| 11 | Unconfirmed | Irregular speckled streak at a four-tile junction, partial views, no retained core. Residue plausible. |

A/B on the right denote separate published sampling boxes, distinct from main A/B/C. The second and third 12:20:11 snapshots on Dec 16 show the right fragment. Its center is about 212 µm from the main field center. Assignment to a particular thickness requires independent evidence. The three fields are a proposed reference set. Other candidates lack exhaustive labels. See [review](review.csv), [registered visits](visits.csv), [gates](gates.csv) and [shift sensitivity](windows.csv). Distances are RGB percentage-point norms, cutoff sqrt(12). Shifts sample a grid around the estimated translation and illustrate sensitivity, especially A (1.50–8.22 pp at ±2 native pixels).

[Search](landmarks.csv) ranks substrate-supported fields by normalized local texture correlation, without candidate coordinates. Right crop alone scores 0.867 versus 0.655 for the runner-up. [Sources](inventory.csv) and [transforms](registration.csv) include attempted fits. Scores below 0.27 are flagged for review. Narrowband registration can fail under contrast changes. Coordinates are zero-based, native sensor pixels, tile point = scale × reference point + (dx,dy). Overlap offsets are approximate. Displays stretch contrast for visibility. Cyan and pink show the same 20× masks projected onto both views.

[Whole-chip ablation](ablation.csv) counts supported observations before fusion. Frozen sigma 1.6 with 5 or 3 px opening gives 15 each. Sigma 0.8 gives 14 and 16 respectively. The fine 3 px variant separates a slender 2-like shoulder in tiles 228/229 (11.9/11.8 µm long, 3.47/2.90 µm diameter). Both fields already contained detections. No new location or demonstrated recall gain. Keep the existing length and area exception. The original weights and rankings stay frozen.

[Profiles](radial.csv) use 8 px radial bins and subtract a smooth radial trend. Exported RGB radial SD is 0.167/0.155/0.133 DN versus 0.072/0.065/0.055 on raw substrate, 0.042/0.031/0.020 after floating gain and 0.009/0.012/0.007 in the review rendering. Predicted gain rounding correlates with the original export at 0.98 pooled, versus −0.09 for raw. This implicates quantization after gain for the pronounced rings. Residual raw variation has no unique optical attribution. The Dec 4 Linear control has different settings.

Run from repository root with the archived lab-data sibling, cached chip20 frame pairs, overlap geometry, original and review ring maps, and the frozen chip20 and chip20-refinement outputs. Run `python -m tools.lab.chip20_reference` then `python -m tools.lab.chip20_radial`. The masks and coverage come from [the prior frozen analysis](../chip20-refinement/README.md).
