# December 16, 2026 microscope recap

BOLOTIN18, one mounted WSe₂ chip. This note covers December 16 acquisitions. The [supervisor briefing](README.md) contains the December 15 replay and preparation.

## Optical measurements

- **20× annotated field.** The final manifest records all seven iris stops complete after recovery (2.4 → 1.6 → 2.0 → 2.8 → 3.2 → 6.0 → 2.4 mm). The earlier queue summary captured only the first four stops. A separate centered-exposure sweep on the larger terraced flake used 38/100/70/30/23/12/38 ms in the same iris order. Its 32 × 32 px center stayed clear of clipping, while 4.8–5.3% of full-frame pixels clipped.
- **Independent 20× monolayer.** The 2.4 → 8.5 → 2.4 mm sequence completed at 30/6/30 ms. The two 2.4 mm focus estimates differed by 0.026 µm. On the labeled holdout, 1L recall was **95.7% at 2.4 mm**, **43.6% at 8.5 mm**, and **62.5% with both views**. All 2,500 labeled oxide pixels were rejected at 2.4 mm and with both views. The 8.5 mm profile labeled 87.5% of the oxide correctly and assigned 400 of 1,296 labeled 1L pixels to 2L. These results cover a single separate field on the same chip.
- **Defocus and oxide controls.** Both extended 20× stacks completed with 17 Z positions and 34 native frames each. Fitted focus shifted from 3117.26 µm at 2.4 mm to 3115.81 µm at 8.5 mm. At the ends of the ±1.6 µm sweep, the normalized focus score was 0.87–0.91 at 2.4 mm and 0.78–0.80 at 8.5 mm. Eight illuminated bare-oxide frames per iris gave green field percentile spreads (P95–P5) of 8.38% and 9.05%, respectively.
- **Terraces and white balance.** Saved 50× reference images of the isolated monolayer, terraces and larger terraced flake. Terrace thickness assignments remain provisional. At 145 ms, raising red WB from 246 to 480 moved the center median RGB from 68/84/144 to 131/84/145 DN. Restoring WB returned it to 68/84/144 DN.

## Focus and status

- **50× surface qualification failed.** The brackets accepted 4/8 center, 8/8 far and 0/8 monolayer repeats. Mean residuals at the center and far sites were −1.82 and −2.02 µm. Zero accepted repeats met the ±0.50 µm tolerance. The objective-transfer series stayed incomplete, the active plane stayed in place, and the mosaics remained pending.
- The repeat batch stopped on a camera cleanup access violation. A later single-frame recovery check saved a TIFF and completed cleanup before the remaining iris work.

## Source records on BOLOTIN18

Under `C:/src/flakefinder/research/winter-2026`, see `layers/annotated-intermediate-20261216-134817/manifest.json`, `layers/verified-mono-20261216-124602/manifest.json`, and `reviews/offline-20261216-131122/monolayer-verification/separate-monolayer.csv`. The late terrace journals are in `reviews/terrace-center-exposure-20261216-162216-393970` and `reviews/terrace-wb-20261216-162516-682276`. The defocus and oxide CSVs and focus repeatability summary are under `C:/src/flakefinder/lab-queue-20261216-134817`.
