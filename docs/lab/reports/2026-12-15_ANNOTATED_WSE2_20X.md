# Annotated WSe2 at 20x brightfield

BOLOTIN18 completed the automatic 1.2 → 8.5 → 1.2 mm sequence on mounting `annotated-20261215-180736`. The Nikon iris reached each requested readback. The existing mounted-iris, objective, interlock, travel and pose checks passed for each change. Each focus measurement returned Z to 1055.75 µm. This qualifies the observed iris changes at 20x on this setup.

The full-frame exposure meter accepted 40 ms at the first 1.2 mm condition, but the center crop had median RGB 14/15/25. A same-mount repeat metered on that crop, rejected 40 ms, and selected 145 ms. Median crop RGB increased to 52/59/97 and the most clipped crop channel reached 0.113%. The 8.5 mm condition selected 4 ms and the saved crop had no saturated pixels. Compare brightness only with the delivered exposures in view.

The two original endpoint bursts saved 54 frames each. The 145 ms repeat saved 55 frames. All three used a 1024 × 1024 crop with ZSTD level 1 and reported zero queue backlogs. The focus stacks, exposure probes, and other references used uncompressed TIFF. The raw manifests are in `C:\src\flakefinder\research\winter-2026\layers\annotated-20x-short-20261215-180736` and `C:\src\flakefinder\research\winter-2026\layers\annotated-20x-1p2-bright-20261215`.

## Fixed-site defocus

At 20? and 1.2 mm iris, the center field was metered at 145 ms. The fitted local focus was 1055.936 ?m. A ?1 ?m sweep saved 22 native frames across 11 heights and returned to 1055.75 ?m. Crop LoG energy fell 8.7% and 9.9% at the two endpoints from its sampled peak. Maximum per-frame crop channel clipping was 0.127%. This measures local sharpness. No verified layer masks were applied. The raw manifest is at C:/src/flakefinder/research/winter-2026/diffraction/annotated-defocus-20x-20261215/manifest.json.

## White balance

Archived layer masks registered to the 20× field with 19 local edge matches and 1.46 px RMS residual. At fixed 1.2 mm iris, 145 ms and gain 200, the sweep measured four frames per profile on verified 0L, 1L and 2L interiors. The camera restored RGB codes 246/100/195 and 145 ms. None of the three boxes clipped. Pixels elsewhere in the full frames did clip.

R360 increased the 1L-to-2L red difference from 3.33 to 4.91 DN. Substrate-normalized red separation changed from 6.2 to 6.3 percentage points. Neither blue setting materially improved normalized separation on this field. Raw results and the registration overlay are under C:/src/flakefinder/research/winter-2026/reviews/wb-preflight-20261215-184719.
