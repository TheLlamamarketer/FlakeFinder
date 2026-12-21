# FlakeFinder acquisition archive

On Hematite, the checkout's sibling `lab-data` directory is organized as **date → collection → experiment**. Browse the physical folders in Explorer or open `START HERE.html` to search across dates and jump to a run, mosaic, snapshot or source journal. The CSV in `_Browse/datasets.csv` carries additional recorded fields for offline analysis.

| Collection | What to look for |
|---|---|
| Mosaics | Full-chip pyramidal OME-TIFFs, registered previews, mosaics and their accompanying layouts |
| Spectra | Recorded filter sweeps, band-resolved capture groups and isolated wavelength checks |
| Layers and aperture | WSe₂ terrace and monolayer fields, iris sweeps and aperture-dependent layer data |
| Calibration | Matched scene-response measurements, flat fields, stationary bursts, darks and substrate controls |
| Focus and surface | Focus stacks, diffraction series, objective transfer, and surface fits and holdouts |
| Snapshots | Images deliberately saved from manual viewing |
| Camera and setup | Instrument checks, timing experiments and positioning evidence |
| Studies and Reviews | Multi-part experiments with shared plans or cross-references, and human-readable reviews |

Use the camera scene filter for Linear (80) and Wafer/IC (16). The index reports the evidence scope. A reference image or initial camera setting describes that observation. TIFF descriptions used as a fallback sample the first and last available TIFFs in a folder. A missing scene remains unknown. Aperture comes from the journal or identified parent spectral run. A mosaic's objective can come from its product name. Band labels retain their recorded values. For December 16, the [narrowband audit](../results/2026-12-16/NARROWBAND.md) identifies the affected archived 540 nm label as a physical 560 nm filter.

Use the Review filter to find incomplete acquisitions and rejected focus fits. Within a spectrum, the band and exposure folders keep each frame beside its acquisition record. Within a mosaic, tile journals retain the stage position and camera metadata for contributing frames.

The December 20 cleanup removed 1,218 loose records and reduced the count of dated directories by 1,013. The removed records include viewer logs, observer dispatch logs, standalone aperture checks, empty logs, and 784 December 1 tile sidecars whose referenced images were absent in that copy of the run. The verified date ZIPs and aperture tables live in `_Browse/Removed records`. The ZIP inventory lists each original path and SHA-256. Transfer and earlier TIFF conversion records live in `_Browse/Original audits`. The relocation map at `_Browse/path-map.json` lets updated replays resolve historic inputs.

## Maintenance

Copy a completed session into a new ISO date folder and verify it against the lab originals. Preview the proposed changes, then apply them on the archive copy using the checkout. The organizer skips completed dates and regenerates the index when it applies changes. Use your configured interpreter if the Windows Python alias is unavailable.

```powershell
python -m flakefinder.analysis.organize_history ../lab-data --date YYYY-MM-DD
python -m flakefinder.analysis.organize_history ../lab-data --date YYYY-MM-DD --apply
python -m flakefinder.analysis.history_browser ../lab-data
```

The archive uses FlakeFinder's ZSTD level 5 TIFF codec with horizontal prediction for recompressed frames. The compression preserved the pixel arrays and non-storage TIFF tags. Existing compressed TIFFs, including pyramidal mosaics, required no recompression. The audit at `_Browse/tiff-recompression.jsonl` includes the old and new SHA-256 values and the original TIFF bytes outside the pixel region. Keep this audit and the path map with the archive so old file-level checksums remain verifiable.

On 20 December 2026, the Hematite migration saved 23,827,459,781 bytes (22.19 GiB) across 4,426 TIFFs. The post-migration pass reconstructed every original TIFF and matched its SHA-256. The 14 dated directories went from 126.28 GiB to 104.09 GiB. Most of the remaining space was in PNG images (74.73 GiB), with TIFFs accounting for 25.38 GiB and temporal-moment NPZ files for 3.37 GiB.

```powershell
python -m flakefinder.analysis.recompress_history ../lab-data --verify
python -m flakefinder.analysis.recompress_history ../lab-data --restore "archive-relative/file.tif" "restored-original.tif"
```

For a new archive batch, `--apply` processes only supported, uncompressed FlakeFinder RGB TIFFs with the known native tag set. It installs smaller replacements after verifying tags and reconstructing the exact original bytes. Source TIFFs in unsupported layouts remain available for individual review.
