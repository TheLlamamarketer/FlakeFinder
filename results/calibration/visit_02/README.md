# Retained visit 02 evidence

This directory was reduced from approximately 304 MB to 44 MB after analysis.
All measurement CSVs, metadata, error reports, console output and diagnostic plots
remain. Thirteen redundant reference/stability TIFFs were removed.

Three original frames remain as pixel-identical lossless PNGs:

- `first_frame/frame.png`: first successful full-frame capture.
- `camera_long/stability/frame_00000.png`: first sampled stability frame in the run that failed.
- `camera_long/stability/frame_00300.png`: last saved stability frame in that run.

The PNG Description fields retain the original embedded JSON camera metadata.
`first_frame/frame.bin.gz` preserves the complete original SDK buffer with lossless
gzip compression. Decompression reproduces its original bytes exactly.

`IMAGE_RETENTION.json` records original file and pixel hashes, camera metadata,
removed files and verified replacements. Historical CSVs and reports intentionally
retain their original TIFF filenames; use this manifest to locate retained PNGs.
The bright final measurement immediately preceding the camera error was not saved
as a full image during acquisition; its numerical measurements remain in the CSV.
