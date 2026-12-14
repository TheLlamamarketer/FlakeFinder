# Winter campaign evidence inventory

| Block | Status before December 15 | Evidence and priority |
|---|---|---|
| A — 20× WSe₂ iris | Missing matched dynamic sweep | December 11 retained one annotated 50× field, including the 1.2 mm return and a clipped 4 mm station. Run annotated and independent 20× fields first. |
| B — high-SNR references | Short bursts acquired; long reference library missing | December 4 contains stationary noise/exposure controls. Reuse A's first/max reference bursts. Prioritize darks and bare oxide matched to real settings. |
| C — magnification and size | Partial; independent flakes required | Historical 20× mosaics and the 50× annotated WSe₂ field are available. Match features across objectives and record oxide identity. Include small fields and substrate negatives. |
| D — matched scouting mosaics | Missing matched pair under a qualified mount | December 7 small-mosaic registration evidence and historical 20× whole-chip evidence do not supply identical wide/small coverage. Use stationary fallback if the mount is unqualified. |
| E — surface | Existing manual/automatic evidence; independent cross chip required | November 27 manual fit and 13 holdouts, December 2 anchored fit, December 7 automatic trial, December 11 A1 rejection. Keep the original algorithm frozen for the new-chip test. |
| F — objective transfer | Partial | No completed December 11 transfer series across objectives. Collect two or three distinct sites and return errors before using the offset automatically. |
| G — defocus | Partial | Friday gold ±10 µm at 2 and 8.5 mm and annotated WSe₂ 50× diffraction exist. Prioritize 20× and independent small WSe₂. |
| H — narrowband | Partial, profile incompatible | November 30 Wafer/IC data exist. Linear gold 500–540 nm and red holdouts plus WSe₂ terraces are the gaps. Preserve the 20 nm nominal FWHM and filter placement. |
| I — flat field | Partial, aperture transfer unverified | December 4 Linear dither across multiple objectives exists. A transferable flat field is not implied by a single uniform image. Acquire matched settings and an independent field. |
| J — exposure / averaging | Partial | December 4 exposure and short noise controls and 20× timing exist; no matched detection ladder across the current WSe₂ areas. Use A/B references instead of repeating long bursts. |
| K — additional materials, PDMS and BD | Optional; independent specimens where available | Preliminary BD evidence exists. Use matched BF/DF settings and substrate references only after the priority blocks. |

## Archive inspection

The checked lab-history root has folders through December 11. December 11 contains **38 stack journals**, **2 run journals** and **8 experiment manifests**, with **18 completed conditions**: 7 aperture-cross, 3 diffraction, 3 layers, 2 surface verification, 1 transfer and 2 wide-defocus. Historical stack journal counts for November 27, November 30, December 4 and December 7 were 72, 65, 17 and 67. Counts include partial and diagnostic journals. They do not imply comparable profiles. See [December results](2026-12-11_RESULTS.md) and [reflection and surface audit](reports/2026-12-11_REFLECTION_AND_MANUAL_SURFACE.md).

The checked-out base and local `origin/main` were `79d8364`. The requested `b83b21b` object was absent. The configured remote is the FU Berlin SSH repository. The SSH request was denied in this environment, so no remote-revision comparison was possible. Local changes to ZSTD and archived raster benchmarking were preserved.

## Physical specimen records to complete at the instrument

- **Annotated WSe₂:** nominal 90 nm SiO₂; record chip identifier, confirmed thickness if available and annotation/image ID.
- **Independent monolayer:** record chip identifier, certification evidence, substrate and thickness independently of the annotated chip.
- **Original gold cross:** 280 nm confirmed oxide used in the audit; Au thickness estimate 100–200 nm; adhesion and fabrication records remain unresolved.
- **New cross chip:** record unique specimen and mount, cross spacing, substrate, metal, visible damage and rotation before comparing models.

See the [operator commands](2026-12-15_OPERATOR_COMMANDS.md). Current measurements and runtime-dependent durations remain to be verified on BOLOTIN18.
