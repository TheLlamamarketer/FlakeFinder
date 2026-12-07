# Chip initialization pilot retrospective

The initial live pass took about 14 minutes, from the first saved 5× navigation image to the final pose record. A separate fourth-side check followed. Eighteen perimeter attempts yielded six focused sites. The final plane still predicted three independent interior crosses within 0.38 µm, and the follow-up extended the verified area to about 71% of the outline.

## Why usable edge sites were rejected

- The detector required one red-minus-blue transition with a fixed polarity at both magnifications. On the fourth side a straight boundary was visible as a drop in green intensity. The color check rejected all six attempted sites there. Replaying the saved images made the alternate signal clear. One of the two follow-up sites then passed at both magnifications and contributed to the plane.
- Each field used the strongest median-profile transition and a hard straightness threshold. The method could lock onto a competing transition and reject the field even with a usable segment nearby. The rejection message grouped those misses with genuinely irregular edges. A rejected field is weak evidence of contamination by itself.
- Two right-edge sites had valid focus fits and still lay 0.29 and 0.54 µm from the original robust plane. Local edge sharpness and agreement with the interior focal plane need separate checks. Saving both results preserved that distinction.
- The follow-up visited the second reserve in the lower fourth-side group and stopped after it failed. A first reserve in that group had stronger evidence in the saved 5× replay and remained untested at 50×.

## Why the run took too long

- Primary and reserve sites were chosen by spacing and tried in a fixed order. The pilot paid for fresh navigation and sometimes a 50× objective cycle before learning that a location was unsuitable. It exhausted multiple reserves on the weakest side using the same color signal.
- Every accepted field started with a nine-height coarse bracket, even after nearby sites and the fitted plane gave a useful focus seed. Fine recovery already existed. Starting with a small bracket around a good seed and promoting to coarse search only for an unresolved peak would reduce acquisition count.
- The full run lacked timestamps for separate XY moves, objective changes, decisions and coarse/fine acquisition. The 14-minute estimate comes from the saved-file timestamps. It cannot say which step consumed the largest share. The early Python import failure and restart added time outside that estimate.

## Priority for the next run

Rank straight segments in the existing 5× views before moving, and record which signal and image region support each candidate. Validate the highest-ranked candidates at both magnifications, try a nearby clean segment before travelling to another field, and stop visiting reserves once the inlier hull and independent interior checks meet the run's coverage and error targets. Use a short focus bracket when the seed is credible, then expand only when the measured curve calls for it. Time the optics, motion and acquisition separately.

The original evidence and the intensity replay are in C:/src/flakefinder/2026-12-07/chip-initialization. The measured values are also recorded in [the qualification report](2026-12-07_QUALIFICATION.md).
