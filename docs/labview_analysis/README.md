# Glovebox LabVIEW analysis

Start with the [offline vendor audit](OFFLINE_VENDOR_AUDIT.md) and [current hardware qualification](../hardware_capabilities.md) for the conclusions used by FlakeFinder. This page indexes the original 17 November inventory and its supporting data.

Analysis date: 17 November 2026. Original source: `Glovebox v5-3/`. On 18 November the useful material was preserved under hardware_reference/glovebox (`hardware_reference/glovebox/README.md`, [archive manifest](../inventory/archive.csv)). See [COMMUNICATION_REFERENCE.md](COMMUNICATION_REFERENCE.md) for the recovered protocol references, including the LinLab serial command summary.

**Phase 1 is complete as an offline inventory and evidence-based architecture overview.** No VI block diagram was opened, no hardware module was imported, no controller was initialized, and no LabVIEW program, installer or driver was run. Original files were not edited.

Start with:

- [01_inventory.md](01_inventory.md): files, dependencies, configuration contents, historical hardware evidence, and a VI/manual inventory keyed to the archive.
- [02_architecture.md](02_architecture.md): relationships between the programs and devices, startup/shutdown evidence, and the exact LabVIEW inspection needed to resolve remaining questions.

The subsequent vendor audit covers controller command references, Nikon type declarations, NIS help and their correspondence with the active Python implementation. VI block diagrams and live branch behavior remain unresolved.

## Evidence and reproducibility

- [evidence/files.csv](evidence/files.csv): all 138 source files, byte sizes and SHA-256 hashes.
- [evidence/archives.json](evidence/archives.json): directory listings of both ZIPs, without executing or extracting installers.
- [evidence/binary_strings.json](evidence/binary_strings.json): selected printable ASCII and UTF-16LE strings with source byte offsets.
- [evidence/compressed_strings.json](evidence/compressed_strings.json): selected ASCII strings from successfully decompressed zlib streams; each includes the stream's source byte offset and the string's offset within the decoded stream.
- [evidence/pdf_index.json](evidence/pdf_index.json): PDF page counts, first-page text and selected interface excerpts with physical PDF page numbers. All 22 standalone PDFs yielded text. This index is selective, not an exhaustive manual summary.

Recreate the file inventory and strings using the standard-library-only script:

```powershell
python docs/labview_analysis/collect_inventory.py
```

To also recreate the PDF index, specify an existing `pdftotext` installation. The analysis used:

```powershell
python docs/labview_analysis/collect_inventory.py --pdftotext 'C:\Program Files\Git\mingw64\bin\pdftotext.exe'
```

These commands now read the preserved folder and write `evidence_current/`, leaving the original `evidence/` snapshot untouched. They read source files as bytes and do not load native libraries or instantiate COM objects. The script is an inventory tool, **not a VI parser or decompiler**. Its compressed-stream scan accepts only streams that finish within an 8 MB decoded limit; unsupported encodings, compressed formats and unrecognized strings can be missed. A missing extracted name is not proof of an absent capability.

For citations such as `C(129648, 7264)`, look up `stream_file_offset=129648`, `decoded_offset=7264` for the named source file in `compressed_strings.json`. `B(128345)` denotes a direct byte offset in `binary_strings.json`. Offsets refer to the exact source hashes recorded in `files.csv`.

The first attempted PDF utility, from MiKTeX, could not run because its setup was incomplete. The existing Git-bundled PDF utility succeeded without installing anything.
